"""
AI検出結果と型枠計算の統合サービス

検出された部材データから自動的に型枠面積を計算し、
積算データを生成する

フロー:
  AI検出結果 → 型枠面積計算 → コスト算出 → 積算データ生成
"""

from typing import Dict, List, Optional
from pydantic import BaseModel
from datetime import datetime

from app.services.formwork_calculator import FormworkCalculator
from app.services.dimension_collector_service import get_dimension_collector_service


class MemberFormworkData(BaseModel):
    """部材ごとの型枠データ"""
    symbol: str
    member_type: str  # column, girder, beam, wall, slab
    count: int
    width_mm: Optional[int] = None
    depth_mm: Optional[int] = None
    height_mm: Optional[int] = None
    thickness_mm: Optional[int] = None
    floor_height_m: float = 2.8  # デフォルト階高
    floors: List[str] = []
    
    # 計算結果
    formwork_area_sqm: Optional[float] = None
    unit_cost: Optional[float] = None
    total_cost: Optional[float] = None


class SlabCrossCheckResult(BaseModel):
    """スラブ面積クロスチェック結果"""
    grid_area_sqm: float          # グリッド囲い面積
    column_deduction_sqm: float    # 柱断面積の合計
    wall_deduction_sqm: float      # 壁占有面積
    calculated_slab_sqm: float     # 計算によるスラブ面積
    detected_slab_sqm: float       # 検出によるスラブ面積
    difference_sqm: float          # 差分
    difference_percent: float      # 差分率（%）
    status: str                    # ok, warning, error
    message: str                   # 検証メッセージ


class FormworkEstimationResult(BaseModel):
    """型枠積算結果"""
    project_id: str
    generated_at: str
    members: List[MemberFormworkData]
    summary: Dict[str, float]
    total_formwork_area_sqm: float
    total_cost: float
    # クロスチェック結果
    cross_check: Optional[SlabCrossCheckResult] = None


# MLIT基準に基づく定数
class MLITConstants:
    """MLIT「公共建築工事数量積算基準」に基づく定数"""
    
    # 開口部控除閾値
    OPENING_DEDUCTION_THRESHOLD = 0.5  # ㎡ - 0.5㎡超のみ控除
    OPENING_RECORD_THRESHOLD = 0.1     # ㎡ - 0.1㎡超は記録
    
    # 転用回数（仕上げグレード別）
    TURNOVER_EXPOSED = 1    # 打放しコンクリート（新品必須）
    TURNOVER_STANDARD = 3   # 一般階（クロス下地等）
    TURNOVER_FOUNDATION = 4 # 基礎・地中（美観不問）
    
    # 優先順位
    PRIORITY = ["column", "beam", "wall", "slab"]


class FormworkIntegrationService:
    """
    AI検出結果と型枠計算を統合するサービス
    
    【積算士の知識】
    - 柱型枠面積 = 周長 × 階高 × 本数
    - 梁型枠面積 = (梁成×2 + 梁幅) × 梁長さ × 本数
    - 壁型枠面積 = 壁長さ × 階高 × 2面 × 枚数
    - 床型枠面積 = 床面積（開口控除後）
    
    【MLIT基準準拠】
    - 開口控除: 0.5㎡超のみ
    - 転用回数: 打放し1回、一般3回、基礎4回
    - 優先順位: 柱 > 梁 > 壁 > スラブ
    """
    
    def __init__(self):
        self.calculator = FormworkCalculator()
        self.constants = MLITConstants()
        
        # 寸法収集サービス（複数ソースから動的取得）
        self.dimension_collector = get_dimension_collector_service()
        
        # 寸法情報を初期化（モックデータで仮設定）
        self.dimension_collector.collect_dimensions()
    
    def get_turnover_rate(self, finish_type: str = "standard") -> int:
        """
        仕上げタイプに応じた転用回数を返す
        
        Args:
            finish_type: "exposed"=打放し, "standard"=一般, "foundation"=基礎
            
        Returns:
            転用回数
        """
        turnover_map = {
            "exposed": MLITConstants.TURNOVER_EXPOSED,
            "standard": MLITConstants.TURNOVER_STANDARD,
            "foundation": MLITConstants.TURNOVER_FOUNDATION,
        }
        return turnover_map.get(finish_type, MLITConstants.TURNOVER_STANDARD)
    
    def calculate_column_formwork(
        self,
        width_mm: int,
        depth_mm: int,
        height_m: float,
        count: int,
        beam_connections: int = 0,  # 梁接続数（1本につき4方向まで）
        beam_height_mm: int = 0,    # 接続する梁の成
        wall_connections: int = 0,  # 壁接続数
        wall_length_m: float = 0    # 接続する壁の長さ
    ) -> float:
        """
        柱型枠面積を計算（干渉控除込み）
        
        柱型枠 = 周長 × 高さ × 本数 - 梁接続控除 - 壁接続控除
        
        【MLIT基準】
        - 梁が接続する部分: 1㎡超の場合のみ控除
        - 壁が接続する部分: 壁厚 × 柱幅の面積を控除
        
        Args:
            width_mm: 柱幅（mm）
            depth_mm: 柱奥行（mm）
            height_m: 階高（m）
            count: 本数
            beam_connections: 1本あたりの梁接続数（0-4）
            beam_height_mm: 接続する梁の成（mm）
            wall_connections: 1本あたりの壁接続数（0-4）
            wall_length_m: 接続する壁の長さ（m）
            
        Returns:
            型枠面積（㎡）- 干渉控除後
        """
        # 柱の周長
        perimeter_m = 2 * (width_mm + depth_mm) / 1000.0
        
        # 粗型枠面積
        gross_area = perimeter_m * height_m * count
        
        total_deduction = 0.0
        
        # MLIT基準の閾値定数
        # 開口部準用: 0.5㎡超の場合のみ控除
        MLIT_THRESHOLD_AREA = 0.5  # ㎡
        
        # 梁接続控除（0.5㎡超のみ適用 - MLIT基準）
        if beam_connections > 0 and beam_height_mm > 0:
            column_width_m = width_mm / 1000.0
            beam_height_m = beam_height_mm / 1000.0
            # 1接続あたりの控除面積 = 柱幅 × 梁成
            deduction_per_connection = column_width_m * beam_height_m
            
            # MLIT基準: 0.5㎡超の場合のみ控除（開口部準用）
            if deduction_per_connection > MLIT_THRESHOLD_AREA:
                total_deduction += deduction_per_connection * beam_connections * count
        
        # 壁接続控除
        if wall_connections > 0 and wall_length_m > 0:
            column_width_m = width_mm / 1000.0
            # 壁が柱に取り付く面の控除
            wall_deduction = column_width_m * height_m * wall_connections * count
            total_deduction += wall_deduction
        
        net_area = gross_area - total_deduction
        return round(max(0, net_area), 2)
    
    def calculate_beam_formwork(
        self,
        width_mm: int,
        height_mm: int,
        length_m: float,
        count: int,
        column_width_mm: int = 0,  # 柱幅（内法計算用）
        use_clear_span: bool = True  # True=内法計算（推奨）, False=芯々計算
    ) -> float:
        """
        梁型枠面積を計算（内法計算方式 - MLIT推奨）
        
        梁型枠 = (梁成×2 + 梁幅) × 梁長さ × 本数
        ※ 上面はスラブと一体のため除外
        
        【内法計算方式（Clear Span）】
        - length_m を「柱面から柱面の距離」として入力
        - 控除計算が不要になり、シンプルかつ正確
        
        【芯々計算方式（Center-to-Center）- レガシー】
        - length_m を「柱芯から柱芯の距離」として入力
        - 柱幅の半分 × 2箇所を後から控除
        
        Args:
            width_mm: 梁幅（mm）
            height_mm: 梁成（mm）
            length_m: 梁長さ（m）- 内法または芯々
            count: 本数
            column_width_mm: 接続する柱の幅（mm）- 芯々計算時のみ使用
            use_clear_span: True=内法計算（推奨）
            
        Returns:
            型枠面積（㎡）
        """
        # 梁の断面周長（底面 + 側面×2）
        section_perimeter_m = (width_mm + height_mm * 2) / 1000.0
        
        # 内法計算方式 vs 芯々計算方式
        if use_clear_span:
            # 【内法計算】length_m は既に柱面間の距離
            # 控除不要 - Zero Waste
            net_length = length_m
        else:
            # 【芯々計算 - レガシー】両端の柱幅の半分を控除
            if column_width_mm > 0:
                column_width_m = column_width_mm / 1000.0
                # 芯々 → 内法: 両端で柱幅/2を引く
                net_length = length_m - column_width_m
            else:
                net_length = length_m
        
        # 型枠面積
        net_area = section_perimeter_m * net_length * count
        
        return round(max(0, net_area), 2)
    
    def calculate_column_beam_interference(
        self,
        beam_width_mm: int,
        beam_height_mm: int,
        column_width_mm: int,
        connection_count: int
    ) -> float:
        """
        柱-梁干渉控除量を計算
        
        【積算士の知識】
        梁が柱を貫通する部分の型枠は、柱側・梁側どちらか一方のみ計上
        通常は「梁から控除」する
        
        Args:
            beam_width_mm: 梁幅（mm）
            beam_height_mm: 梁成（mm）
            column_width_mm: 柱幅（mm）
            connection_count: 接続箇所数
            
        Returns:
            控除面積（㎡）
        """
        # 梁の断面周長
        section_perimeter_m = (beam_width_mm + beam_height_mm * 2) / 1000.0
        column_width_m = column_width_mm / 1000.0
        
        # 控除量 = 断面周長 × 柱幅 × 接続箇所数
        deduction = section_perimeter_m * column_width_m * connection_count
        
        return round(deduction, 2)
    
    def calculate_wall_formwork(
        self,
        length_m: float,
        height_m: float,
        count: int,
        column_connections: int = 0,     # 柱接続数（両端など）
        column_width_mm: int = 0,        # 接続する柱の幅
        beam_connections: int = 0,       # 梁接続数（上下）
        beam_height_mm: int = 0,         # 接続する梁の成
        opening_area_sqm: float = 0      # 開口面積（0.5㎡超のみ）
    ) -> float:
        """
        壁型枠面積を計算（干渉控除込み）
        
        壁型枠 = 壁長さ × 高さ × 2面 × 枚数 - 柱控除 - 梁控除 - 開口控除
        
        【MLIT基準】
        - 開口面積0.5㎡超: 内法面積を全額控除
        - 開口面積0.5㎡以下: 控除なし
        - 開口部4周の壁厚型枠: 計上しない
        
        Args:
            length_m: 壁長さ（m）
            height_m: 階高（m）
            count: 枚数
            column_connections: 柱接続数
            column_width_mm: 柱幅（mm）
            beam_connections: 梁接続数（上下）
            beam_height_mm: 梁成（mm）
            opening_area_sqm: 開口面積（0.5㎡超のみ指定）
            
        Returns:
            型枠面積（㎡）- 干渉控除後
        """
        # 粗面積（2面）
        gross_area = length_m * height_m * 2 * count
        
        total_deduction = 0.0
        
        # 柱接続控除
        if column_connections > 0 and column_width_mm > 0:
            column_width_m = column_width_mm / 1000.0
            # 壁が柱に取り付く部分 = 柱幅 × 階高 × 2面
            deduction = column_width_m * height_m * 2 * column_connections * count
            total_deduction += deduction
        
        # 梁接続控除（上下の梁）
        if beam_connections > 0 and beam_height_mm > 0:
            beam_height_m = beam_height_mm / 1000.0
            # 壁の上下で梁に取り付く部分 = 壁長さ × 梁成 × 2面
            deduction = length_m * beam_height_m * 2 * beam_connections * count
            total_deduction += deduction
        
        # 開口控除（MLIT基準: 0.5㎡超のみ）
        if opening_area_sqm > 0.5:
            # 開口部は両面から控除
            total_deduction += opening_area_sqm * 2 * count
        
        net_area = gross_area - total_deduction
        return round(max(0, net_area), 2)
    
    def calculate_slab_formwork(
        self,
        area_sqm: float,
        count: int,
        column_count: int = 0,           # 貫通する柱の数
        column_width_mm: int = 0,        # 柱幅
        column_depth_mm: int = 0,        # 柱奥行
        beam_deduction_sqm: float = 0    # 梁占有面積の控除
    ) -> float:
        """
        床（スラブ）型枠面積を計算（干渉控除込み）
        
        スラブ型枠 = 床面積 × 枚数 - 柱貫通控除 - 梁控除
        
        【MLIT基準】
        - 柱が貫通する部分: 柱の断面積を控除
        - 梁と接する部分: 梁型枠に含むため控除
        
        Args:
            area_sqm: 床面積（㎡）
            count: 枚数
            column_count: 貫通する柱の数
            column_width_mm: 柱幅（mm）
            column_depth_mm: 柱奥行（mm）
            beam_deduction_sqm: 梁占有面積（㎡）
            
        Returns:
            型枠面積（㎡）- 干渉控除後
        """
        # 粗面積
        gross_area = area_sqm * count
        
        total_deduction = 0.0
        
        # 柱貫通控除
        if column_count > 0 and column_width_mm > 0 and column_depth_mm > 0:
            column_area = (column_width_mm / 1000.0) * (column_depth_mm / 1000.0)
            total_deduction += column_area * column_count * count
        
        # 梁占有面積控除
        if beam_deduction_sqm > 0:
            total_deduction += beam_deduction_sqm * count
        
        net_area = gross_area - total_deduction
        return round(max(0, net_area), 2)
    
    def process_detection_result(
        self,
        project_id: str,
        merged_data: Dict[str, Dict],
        floor_height_m: Optional[float] = None,  # None=動的取得
        beam_span_m: Optional[float] = None       # None=動的取得
    ) -> FormworkEstimationResult:
        """
        AI検出結果から型枠積算を実行
        
        Args:
            project_id: プロジェクトID
            merged_data: merge_dimensions_with_detectionの結果
            floor_height_m: 階高（m）- None=DimensionCollectorから動的取得
            beam_span_m: 梁スパン（m）- None=DimensionCollectorから動的取得
            
        Returns:
            型枠積算結果
        """
        members = []
        summary = {
            "column": 0.0,
            "girder": 0.0,
            "beam": 0.0,
            "wall": 0.0,
            "slab": 0.0,
            "deduction": 0.0  # 干渉控除量
        }
        
        # 【動的寸法取得】DimensionCollectorから階高・スパンを取得
        if floor_height_m is None:
            # 代表階高を取得（1Fは通常高いので、2F以降を基準に）
            floor_height_m = self.dimension_collector.get_floor_height("2F")
        
        if beam_span_m is None:
            # グリッドスパンを取得
            beam_span_m = self.dimension_collector.get_grid_span("X1-X2")
        
        # 柱の代表寸法を取得（柱-梁干渉控除用）
        representative_column_width = self._get_representative_column_width(merged_data)
        
        for symbol, data in merged_data.items():
            count = data.get("total", 0)
            dims = data.get("dimensions", {})
            floors = list(data.get("floors", {}).keys())
            
            member_type = dims.get("type", "")
            if not member_type:
                # 符号から推定
                if symbol.startswith("C"):
                    member_type = "column"
                elif symbol.startswith("G"):
                    member_type = "girder"
                elif symbol.startswith("B"):
                    member_type = "beam"
                elif symbol.startswith("W"):
                    member_type = "wall"
                elif symbol.startswith("S"):
                    member_type = "slab"
            
            width_mm = dims.get("width_mm")
            depth_mm = dims.get("depth_mm")
            height_mm = dims.get("height_mm")
            thickness_mm = dims.get("thickness_mm")
            
            formwork_area = 0.0
            
            if member_type == "column" and width_mm and depth_mm:
                formwork_area = self.calculate_column_formwork(
                    width_mm, depth_mm, floor_height_m, count
                )
                summary["column"] += formwork_area
                
            elif member_type in ["girder", "beam"] and width_mm and height_mm:
                # 【内法計算方式】beam_span_m は柱面間距離（Clear Span）
                # 控除不要 - Zero Waste
                
                # 内法スパン = 芯々スパン - 柱幅
                clear_span_m = beam_span_m - (representative_column_width / 1000.0)
                clear_span_m = max(0, clear_span_m)  # 負にならないように
                
                formwork_area = self.calculate_beam_formwork(
                    width_mm, height_mm, clear_span_m, count,
                    use_clear_span=True  # 内法計算方式
                )
                
                summary["girder" if member_type == "girder" else "beam"] += formwork_area
                
            elif member_type == "wall":
                # 【動的取得】壁長さをグリッド位置から計算
                grid_position = data.get("positions", [""])[0] if data.get("positions") else ""
                wall_length_m = self.dimension_collector.calculate_wall_length(grid_position)
                
                formwork_area = self.calculate_wall_formwork(
                    wall_length_m, floor_height_m, count
                )
                summary["wall"] += formwork_area
                
            elif member_type == "slab":
                # 【動的取得】スラブ面積をグリッドから計算
                slab_area_sqm = self.dimension_collector.get_total_grid_area()
                
                # スラブ枚数は階数（1階につき1枚）
                # countは階数分なので、1階分のみ計算
                formwork_area = self.calculate_slab_formwork(slab_area_sqm, count // max(1, len(floors)))
                # 全階分に調整
                formwork_area = formwork_area * len(floors) if floors else formwork_area
                summary["slab"] += formwork_area
            
            # コスト計算
            unit_cost = 0.0
            total_cost = 0.0
            
            if formwork_area > 0:
                formwork_type_map = {
                    "column": "column",
                    "girder": "beam",
                    "beam": "beam",
                    "wall": "wall",
                    "slab": "slab"
                }
                fw_type = formwork_type_map.get(member_type, "wall")
                
                cost_result = self.calculator.calculate_formwork_cost(
                    area_sqm=formwork_area,
                    ceiling_height_m=floor_height_m,
                    reuse_count=3,
                    formwork_type=fw_type
                )
                unit_cost = cost_result.final_unit_cost
                total_cost = cost_result.total_cost
            
            members.append(MemberFormworkData(
                symbol=symbol,
                member_type=member_type,
                count=count,
                width_mm=width_mm,
                depth_mm=depth_mm,
                height_mm=height_mm,
                thickness_mm=thickness_mm,
                floor_height_m=floor_height_m,
                floors=floors,
                formwork_area_sqm=formwork_area,
                unit_cost=unit_cost,
                total_cost=total_cost
            ))
        
        total_area = sum(summary.values())
        total_cost = sum(m.total_cost or 0 for m in members)
        
        # クロスチェック: スラブ面積を柱・壁から逆算して検証
        cross_check = self._cross_check_slab_area(members, merged_data)
        
        return FormworkEstimationResult(
            project_id=project_id,
            generated_at=datetime.now().isoformat(),
            members=members,
            summary=summary,
            total_formwork_area_sqm=round(total_area, 2),
            total_cost=round(total_cost, 0),
            cross_check=cross_check
        )
    
    def _get_representative_column_width(self, merged_data: Dict[str, Dict]) -> int:
        """
        柱の代表寸法を取得（柱-梁干渉控除用）
        
        複数の柱タイプがある場合、最も多い柱の幅を採用
        
        Args:
            merged_data: 統合された検出データ
            
        Returns:
            代表柱幅（mm）、柱がない場合は0
        """
        columns = []
        
        for symbol, data in merged_data.items():
            if symbol.startswith("C") and not symbol.startswith("FC"):
                dims = data.get("dimensions", {})
                width = dims.get("width_mm", 0)
                count = data.get("total", 0)
                if width > 0:
                    columns.append((width, count))
        
        if not columns:
            return 0
        
        # 最も本数が多い柱の幅を採用
        columns.sort(key=lambda x: x[1], reverse=True)
        return columns[0][0]
    
    def _cross_check_slab_area(
        self,
        members: List[MemberFormworkData],
        merged_data: Dict[str, Dict]
    ) -> Optional[SlabCrossCheckResult]:
        """
        スラブ面積のクロスチェック（検算）
        
        【積算士の検算ロジック】
        スラブ面積 = グリッド囲い面積 - 柱断面積 - 壁占有面積
        
        この計算値と検出されたスラブ面積を比較し、
        差異が大きい場合は警告を出す
        
        Args:
            members: 部材リスト
            merged_data: 統合検出データ
            
        Returns:
            クロスチェック結果
        """
        # 【動的取得】グリッド情報からフロア面積を計算
        grid_area = self.dimension_collector.get_total_grid_area()
        
        # 柱断面積を計算
        column_deduction = 0.0
        for m in members:
            if m.member_type == "column" and m.width_mm and m.depth_mm:
                column_area = (m.width_mm / 1000.0) * (m.depth_mm / 1000.0)
                # 1階分の柱数を計算（全本数 / 階数）
                floors_count = len(m.floors) if m.floors else 1
                columns_per_floor = m.count / floors_count if floors_count > 0 else m.count
                column_deduction += column_area * columns_per_floor
        
        # 壁占有面積を計算（壁厚 × 壁長さ）
        wall_deduction = 0.0
        for m in members:
            if m.member_type == "wall" and m.thickness_mm:
                wall_thickness_m = m.thickness_mm / 1000.0
                # 【動的取得】壁長さをDimensionCollectorから取得
                wall_length_m = self.dimension_collector.get_grid_span("Y1-Y3")
                # 1階分の壁数
                floors_count = len(m.floors) if m.floors else 1
                walls_per_floor = m.count / floors_count if floors_count > 0 else m.count
                wall_deduction += wall_thickness_m * wall_length_m * walls_per_floor
        
        # 計算によるスラブ面積
        calculated_slab = grid_area - column_deduction - wall_deduction
        calculated_slab = max(0, calculated_slab)
        
        # 検出されたスラブ面積
        detected_slab = 0.0
        for m in members:
            if m.member_type == "slab" and m.formwork_area_sqm:
                # 1階分のスラブ面積
                floors_count = len(m.floors) if m.floors else 1
                detected_slab = m.formwork_area_sqm / max(1, floors_count)
                break
        
        # 差分計算
        difference = abs(calculated_slab - detected_slab)
        difference_percent = (difference / calculated_slab * 100) if calculated_slab > 0 else 0
        
        # 判定
        if difference_percent < 5:
            status = "ok"
            message = "✓ スラブ面積の検算OK（誤差5%未満）"
        elif difference_percent < 15:
            status = "warning"
            message = f"⚠️ スラブ面積に{difference_percent:.1f}%の差異（要確認）"
        else:
            status = "error"
            message = f"❌ スラブ面積に大きな差異（{difference_percent:.1f}%）- 幾何学検証が必要"
        
        return SlabCrossCheckResult(
            grid_area_sqm=round(grid_area, 2),
            column_deduction_sqm=round(column_deduction, 2),
            wall_deduction_sqm=round(wall_deduction, 2),
            calculated_slab_sqm=round(calculated_slab, 2),
            detected_slab_sqm=round(detected_slab, 2),
            difference_sqm=round(difference, 2),
            difference_percent=round(difference_percent, 1),
            status=status,
            message=message
        )


# シングルトンインスタンス
_integration_service: Optional[FormworkIntegrationService] = None

def get_formwork_integration_service() -> FormworkIntegrationService:
    """型枠統合サービスを取得"""
    global _integration_service
    if _integration_service is None:
        _integration_service = FormworkIntegrationService()
    return _integration_service
