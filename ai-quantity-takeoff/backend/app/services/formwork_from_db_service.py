"""
型枠積算計算サービス（DBベース）

データベースの空間テーブル（spatial_columns, spatial_beams, spatial_walls等）から
直接データを取得し、各部材の height_mm を使用して正確な型枠面積を計算する。

【積算の鬼ルール】
- 柱型枠 = 周長 × height_mm
- 梁型枠 = (成×2 + 幅) × 長さ
- 壁型枠 = 長さ × height_mm × 2面
- 最低0.5㎡未満の開口は控除しない（MLIT基準）
"""

from typing import Dict, List, Optional
from pydantic import BaseModel
from uuid import UUID
from datetime import datetime
import psycopg2
import os


class MemberFormworkResult(BaseModel):
    """部材ごとの型枠計算結果"""
    id: int
    member_name: Optional[str]
    member_type: str  # column, beam, wall, slab, stair
    floor: Optional[str]
    floor_level_mm: Optional[float] = None
    height_mm: Optional[float] = None
    
    # 寸法
    width_mm: Optional[float] = None
    depth_mm: Optional[float] = None
    length_mm: Optional[float] = None
    thickness_mm: Optional[float] = None
    
    # 計算結果
    gross_formwork_sqm: float = 0  # 粗面積
    deduction_sqm: float = 0       # 控除面積
    net_formwork_sqm: float = 0    # 純面積
    
    # メタデータ
    layer: Optional[str] = None


class FormworkSummary(BaseModel):
    """プロジェクト型枠積算サマリー"""
    project_id: str
    calculated_at: str
    
    # 部材種別ごとの集計
    columns: Dict[str, float]  # {"count": 10, "total_sqm": 123.45}
    beams: Dict[str, float]
    walls: Dict[str, float]
    slabs: Dict[str, float]
    stairs: Dict[str, float]
    
    # 全体集計
    total_formwork_sqm: float
    total_deduction_sqm: float
    net_formwork_sqm: float
    
    # 詳細データ
    details: List[MemberFormworkResult]


# Database connection
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db')
if 'postgresql+asyncpg' in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace('postgresql+asyncpg', 'postgresql')


class FormworkFromDBService:
    """
    DBから空間データを取得し、型枠面積を計算するサービス
    
    【重要】
    - 各部材の height_mm を正確に使用して計算
    - floor_level_mm は3D表示用のため計算には使用しないが、参照用に含める
    """
    
    def __init__(self):
        self.conn = None
    
    def _get_connection(self):
        if self.conn is None or self.conn.closed:
            self.conn = psycopg2.connect(DATABASE_URL)
            self.conn.autocommit = True  # トランザクションブロック問題を回避
        return self.conn
    
    def calculate_project_formwork(self, project_id: str) -> FormworkSummary:
        """
        プロジェクトの全型枠面積を計算（干渉控除込み）
        
        【積算の鬼ルール】
        - 柱を先に計算し、代表柱寸法を取得
        - 梁: 柱接続部分を控除
        - スラブ: 柱貫通部分を控除
        - 壁: 開口 + 柱接続を控除
        
        Args:
            project_id: プロジェクトUUID
            
        Returns:
            FormworkSummary: 型枠積算結果
        """
        conn = self._get_connection()
        cur = conn.cursor()
        
        details = []
        
        # 1. 柱の型枠面積を計算 + 代表柱寸法を取得
        column_results = self._calculate_columns(cur, project_id)
        details.extend(column_results)
        
        # 代表柱寸法を取得（干渉控除用）
        rep_col_width, rep_col_depth, column_count_per_floor = self._get_representative_column_dims(column_results)
        
        # 2. 梁の型枠面積を計算（柱接続控除込み）
        beam_results = self._calculate_beams(cur, project_id, rep_col_width)
        details.extend(beam_results)
        
        # 3. 壁の型枠面積を計算（開口+柱接続控除）
        wall_results = self._calculate_walls(cur, project_id, rep_col_width)
        details.extend(wall_results)
        
        # 4. スラブの型枠面積を計算（柱貫通控除込み）
        slab_results = self._calculate_slabs(cur, project_id, rep_col_width, rep_col_depth, column_count_per_floor)
        details.extend(slab_results)
        
        # 5. 階段の型枠面積を計算
        stair_results = self._calculate_stairs(cur, project_id)
        details.extend(stair_results)
        
        cur.close()
        
        # 集計
        columns_summary = self._summarize_by_type(column_results)
        beams_summary = self._summarize_by_type(beam_results)
        walls_summary = self._summarize_by_type(wall_results)
        slabs_summary = self._summarize_by_type(slab_results)
        stairs_summary = self._summarize_by_type(stair_results)
        
        total_gross = sum(d.gross_formwork_sqm for d in details)
        total_deduction = sum(d.deduction_sqm for d in details)
        total_net = sum(d.net_formwork_sqm for d in details)
        
        return FormworkSummary(
            project_id=project_id,
            calculated_at=datetime.now().isoformat(),
            columns=columns_summary,
            beams=beams_summary,
            walls=walls_summary,
            slabs=slabs_summary,
            stairs=stairs_summary,
            total_formwork_sqm=round(total_gross, 2),
            total_deduction_sqm=round(total_deduction, 2),
            net_formwork_sqm=round(total_net, 2),
            details=details
        )
    
    def _get_representative_column_dims(self, column_results: List[MemberFormworkResult]) -> tuple:
        """
        代表柱寸法を取得（干渉控除計算用）
        
        Returns:
            (代表柱幅mm, 代表柱奥行mm, 階あたり柱本数)
        """
        if not column_results:
            return 600, 600, 0  # デフォルト
        
        # 最も多い柱寸法を採用
        dims_count = {}
        floor_counts = {}
        
        for col in column_results:
            w = col.width_mm or 600
            d = col.depth_mm or 600
            key = (w, d)
            dims_count[key] = dims_count.get(key, 0) + 1
            
            fl = col.floor or "1F"
            floor_counts[fl] = floor_counts.get(fl, 0) + 1
        
        # 最頻寸法
        if dims_count:
            most_common = max(dims_count.keys(), key=lambda k: dims_count[k])
            rep_width, rep_depth = most_common
        else:
            rep_width, rep_depth = 600, 600
        
        # 階あたり柱本数（平均）
        if floor_counts:
            avg_count = sum(floor_counts.values()) / len(floor_counts)
        else:
            avg_count = 0
        
        return rep_width, rep_depth, int(avg_count)
    
    def _calculate_columns(self, cur, project_id: str) -> List[MemberFormworkResult]:
        """柱の型枠面積を計算: 周長 × height_mm"""
        results = []
        
        cur.execute("""
            SELECT id, member_name, floor, floor_level_mm, height_mm, 
                   width_mm, depth_mm, layer
            FROM spatial_columns
            WHERE project_id = %s
        """, (project_id,))
        
        for row in cur.fetchall():
            id_, name, floor, fl_mm, h_mm, w_mm, d_mm, layer = row
            
            # height_mm が None または 0 の場合はデフォルト値を使用
            height_m = (h_mm or 3000) / 1000.0
            width_m = (w_mm or 0) / 1000.0
            depth_m = (d_mm or 0) / 1000.0
            
            # 柱型枠 = 周長 × 高さ
            perimeter = 2 * (width_m + depth_m)
            gross_sqm = perimeter * height_m
            
            # 控除（現段階では梁接続控除は別途計算）
            deduction = 0
            net_sqm = gross_sqm - deduction
            
            results.append(MemberFormworkResult(
                id=id_,
                member_name=name,
                member_type="column",
                floor=floor,
                floor_level_mm=fl_mm,
                height_mm=h_mm,
                width_mm=w_mm,
                depth_mm=d_mm,
                gross_formwork_sqm=round(gross_sqm, 4),
                deduction_sqm=round(deduction, 4),
                net_formwork_sqm=round(net_sqm, 4),
                layer=layer
            ))
        
        return results
    
    def _calculate_beams(self, cur, project_id: str, column_width_mm: float = 600) -> List[MemberFormworkResult]:
        """
        梁の型枠面積を計算: (成×2 + 幅) × 長さ - 柱接続控除
        
        【MLIT基準】
        - 梁が柱に取り付く部分の型枠は控除
        - 控除面積 = 柱幅 × 梁成 × 接続箇所数（通常2箇所=両端）
        - 0.5㎡以下は控除なし
        """
        results = []
        
        # MLIT基準: 控除閾値
        MLIT_THRESHOLD = 0.5  # ㎡
        
        cur.execute("""
            SELECT id, member_name, floor, floor_level_mm, height_mm, 
                   width_mm, length_mm, layer
            FROM spatial_beams
            WHERE project_id = %s
        """, (project_id,))
        
        for row in cur.fetchall():
            id_, name, floor, fl_mm, h_mm, w_mm, l_mm, layer = row
            
            # 梁の「成」= height_mm
            beam_depth_m = (h_mm or 500) / 1000.0
            beam_width_m = (w_mm or 300) / 1000.0
            length_m = (l_mm or 0) / 1000.0
            
            # 梁型枠 = (成×2 + 幅) × 長さ （上面はスラブと一体のため除外）
            section_perimeter = (beam_depth_m * 2 + beam_width_m)
            gross_sqm = section_perimeter * length_m
            
            # 柱接続控除
            # 梁の両端は柱に接続 = 2箇所
            # 控除量 = 柱幅 × 梁成 × 2箇所
            col_width_m = column_width_mm / 1000.0
            deduction_per_connection = col_width_m * beam_depth_m
            
            # MLIT基準: 0.5㎡超のみ控除
            if deduction_per_connection > MLIT_THRESHOLD:
                deduction = deduction_per_connection * 2  # 両端
            else:
                deduction = 0.0
            
            net_sqm = max(0, gross_sqm - deduction)
            
            results.append(MemberFormworkResult(
                id=id_,
                member_name=name,
                member_type="beam",
                floor=floor,
                floor_level_mm=fl_mm,
                height_mm=h_mm,
                width_mm=w_mm,
                length_mm=l_mm,
                gross_formwork_sqm=round(gross_sqm, 4),
                deduction_sqm=round(deduction, 4),
                net_formwork_sqm=round(net_sqm, 4),
                layer=layer
            ))
        
        return results
    
    def _calculate_walls(self, cur, project_id: str, column_width_mm: float = 600) -> List[MemberFormworkResult]:
        """
        壁の型枠面積を計算: 長さ × height_mm × 2面 - 開口控除 - 柱接続控除
        
        【MLIT基準】
        - 開口面積 0.5㎡超: 控除対象（両面なので2倍控除）
        - 開口面積 0.5㎡以下: 控除なし
        - 柱接続部: 壁が柱に突き当たる部分は控除
        - 開口部4周の壁厚型枠は加算しない（相殺ルール）
        """
        results = []
        
        # 壁はポリゴン（矩形）として格納されているため、
        # 長辺を壁長さ、短辺を壁厚として扱う
        cur.execute("""
            SELECT id, member_name, floor, floor_level_mm, height_mm, 
                   thickness_mm, layer,
                   GREATEST(ST_XMax(geometry) - ST_XMin(geometry), 
                            ST_YMax(geometry) - ST_YMin(geometry)) as length_m,
                   original_ai_data,
                   start_grid_x, start_grid_y, end_grid_x, end_grid_y
            FROM spatial_walls
            WHERE project_id = %s
        """, (project_id,))
        
        # MLIT基準: 開口控除閾値
        MLIT_OPENING_THRESHOLD = 0.5  # ㎡
        
        for row in cur.fetchall():
            id_, name, floor, fl_mm, h_mm, t_mm, layer, length_m, ai_data, start_x, start_y, end_x, end_y = row
            
            height_m = (h_mm or 3000) / 1000.0
            
            # 壁型枠 = 長さ × 高さ × 2面
            gross_sqm = (length_m or 0) * height_m * 2
            
            deduction = 0.0
            
            # 1. 開口控除計算
            if ai_data and isinstance(ai_data, dict):
                openings = ai_data.get('openings', [])
                for opening in openings:
                    ow = opening.get('width_mm', 0) / 1000.0  # mm → m
                    oh = opening.get('height_mm', 0) / 1000.0
                    opening_area = ow * oh
                    
                    # MLIT基準: 0.5㎡超のみ控除
                    if opening_area > MLIT_OPENING_THRESHOLD:
                        # 両面から控除
                        deduction += opening_area * 2
            
            # 2. 柱接続控除
            # 壁の両端は通常柱に接続 = 2箇所
            # 控除量 = 柱幅 × 壁高さ × 2面 × 接続箇所数
            col_width_m = column_width_mm / 1000.0
            column_deduction_per_end = col_width_m * height_m * 2  # 両面
            
            # MLIT基準: 0.5㎡超のみ控除（片側あたり）
            if column_deduction_per_end / 2 > MLIT_OPENING_THRESHOLD:
                deduction += column_deduction_per_end * 2  # 両端
            
            net_sqm = max(0, gross_sqm - deduction)
            
            results.append(MemberFormworkResult(
                id=id_,
                member_name=name,
                member_type="wall",
                floor=floor,
                floor_level_mm=fl_mm,
                height_mm=h_mm,
                thickness_mm=t_mm,
                length_mm=length_m * 1000 if length_m else None,  # mをmmに変換
                gross_formwork_sqm=round(gross_sqm, 4),
                deduction_sqm=round(deduction, 4),
                net_formwork_sqm=round(net_sqm, 4),
                layer=layer
            ))
        
        return results
    
    def _calculate_slabs(self, cur, project_id: str, 
                         column_width_mm: float = 600, 
                         column_depth_mm: float = 600,
                         columns_per_floor: int = 0) -> List[MemberFormworkResult]:
        """
        スラブの型枠面積を計算: 面積（底面のみ） - 柱貫通控除
        
        【MLIT基準】
        - 柱がスラブを貫通する部分は控除
        - 控除面積 = 柱幅 × 柱奥行 × 柱本数
        - 0.5㎡以下は控除なし（ただし柱1本単位で判定）
        """
        results = []
        
        # MLIT基準: 控除閾値
        MLIT_THRESHOLD = 0.5  # ㎡
        
        cur.execute("""
            SELECT id, member_name, floor, floor_level_mm, thickness_mm, 
                   layer, ST_Area(geometry::geography) as area_sqm
            FROM spatial_slabs
            WHERE project_id = %s
        """, (project_id,))
        
        # 柱1本あたりの控除面積
        col_w_m = column_width_mm / 1000.0
        col_d_m = column_depth_mm / 1000.0
        column_area = col_w_m * col_d_m  # 柱断面積
        
        for row in cur.fetchall():
            id_, name, floor, fl_mm, t_mm, layer, area_sqm = row
            
            # スラブ型枠 = 底面積のみ
            gross_sqm = area_sqm or 0
            
            # 柱貫通控除
            # 各柱の断面積は0.5㎡以下なので通常は控除対象外
            # ただし合計で判定する設計もあり得る（ここでは柱1本単位で判定）
            if column_area > MLIT_THRESHOLD:
                deduction = column_area * columns_per_floor
            else:
                deduction = 0.0  # 柱断面積が0.5㎡以下なので控除なし
            
            net_sqm = max(0, gross_sqm - deduction)
            
            results.append(MemberFormworkResult(
                id=id_,
                member_name=name,
                member_type="slab",
                floor=floor,
                floor_level_mm=fl_mm,
                thickness_mm=t_mm,
                gross_formwork_sqm=round(gross_sqm, 4),
                deduction_sqm=round(deduction, 4),
                net_formwork_sqm=round(net_sqm, 4),
                layer=layer
            ))
        
        return results
    
    def _calculate_stairs(self, cur, project_id: str) -> List[MemberFormworkResult]:
        """階段の型枠面積を計算"""
        results = []
        
        try:
            cur.execute("""
                SELECT id, member_name, start_floor, floor_level_mm, height_mm, 
                       width_mm, riser_mm, tread_mm, number_of_steps,
                       formwork_area_sqm, layer
                FROM spatial_stairs
                WHERE project_id = %s
            """, (project_id,))
            
            for row in cur.fetchall():
                id_, name, floor, fl_mm, h_mm, w_mm, riser, tread, steps, fw_area, layer = row
                
                # 既に計算済みの型枠面積がある場合はそれを使用
                if fw_area:
                    gross_sqm = fw_area
                else:
                    # 簡易計算: 階段型枠 = 幅 × (蹴上げ + 踏面) × 段数
                    width_m = (w_mm or 1200) / 1000.0
                    riser_m = (riser or 180) / 1000.0
                    tread_m = (tread or 250) / 1000.0
                    num_steps = steps or 17
                    
                    # 側面 + 底面（ささら桁）
                    gross_sqm = width_m * (riser_m + tread_m) * num_steps
                
                deduction = 0
                net_sqm = gross_sqm - deduction
                
                results.append(MemberFormworkResult(
                    id=id_,
                    member_name=name,
                    member_type="stair",
                    floor=floor,
                    floor_level_mm=fl_mm,
                    height_mm=h_mm,
                    width_mm=w_mm,
                    gross_formwork_sqm=round(gross_sqm, 4),
                    deduction_sqm=round(deduction, 4),
                    net_formwork_sqm=round(net_sqm, 4),
                    layer=layer
                ))
        except Exception as e:
            print(f"[WARN] 階段テーブルの読み取りに失敗: {e}")
        
        return results
    
    def _summarize_by_type(self, results: List[MemberFormworkResult]) -> Dict[str, float]:
        """部材種別ごとの集計"""
        count = len(results)
        total_gross = sum(r.gross_formwork_sqm for r in results)
        total_net = sum(r.net_formwork_sqm for r in results)
        
        return {
            "count": count,
            "gross_sqm": round(total_gross, 2),
            "net_sqm": round(total_net, 2)
        }


# シングルトン
_service: Optional[FormworkFromDBService] = None

def get_formwork_from_db_service() -> FormworkFromDBService:
    global _service
    if _service is None:
        _service = FormworkFromDBService()
    return _service
