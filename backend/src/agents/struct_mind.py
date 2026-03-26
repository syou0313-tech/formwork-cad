# 翔理論: StructMind - 構造的推論エンジン
# ディープリサーチレポートに基づく「除外推論アルゴリズム」の実装

import numpy as np
from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional
from enum import Enum
import logging

# 相対インポート
try:
    from .grid_scout import GridSystem, GridIntersection
    from .shape_hunter import DetectedShape, ShapeType
except ImportError:
    from grid_scout import GridSystem, GridIntersection
    from shape_hunter import DetectedShape, ShapeType

logger = logging.getLogger(__name__)


class InferenceType(Enum):
    """推論タイプ"""
    SPAN_LIMIT = "span_limit"         # スパン限界から推論
    LOAD_PATH = "load_path"           # 荷重伝達パスから推論
    CONTINUITY = "continuity"         # 連続性から推論
    GRID_ALIGNMENT = "grid_alignment" # グリッド整列から推論


@dataclass
class InferredMember:
    """推論された部材"""
    member_type: str  # "COLUMN", "WALL", "BEAM"
    position: Tuple[float, float]  # 推論された位置
    grid_x: str  # グリッド X ラベル
    grid_y: str  # グリッド Y ラベル
    inference_type: InferenceType
    confidence: float
    reasoning: str  # 推論の根拠（人間可読）
    needs_rescan: bool = True


@dataclass
class SpanAnomaly:
    """スパンの異常"""
    from_support: Tuple[str, str]  # (X, Y) ラベル
    to_support: Tuple[str, str]
    span_mm: float
    max_allowed_mm: float
    missing_position: Tuple[float, float]  # 欠損しているはずの柱位置
    grid_label: Tuple[str, str]


class StructMind:
    """
    構造頭脳エージェント
    
    除外推論（Inference by Exclusion）により、
    「そこになければ建物が成立しない」という背理法で欠損部材を推論する。
    """
    
    # RC造の標準的なスパン限界（mm）
    SLAB_MAX_SPAN = 7000      # スラブ: 7m
    BEAM_MAX_SPAN = 10000     # 大梁: 10m
    GIRDER_MAX_SPAN = 12000   # 主梁: 12m
    
    def __init__(
        self,
        scale_mm_per_pixel: float = 35.0,
        max_column_span_mm: float = 10000,
        min_column_size_mm: float = 300
    ):
        """
        Args:
            scale_mm_per_pixel: スケール（mm/pixel）
            max_column_span_mm: 柱間の最大スパン（mm）
            min_column_size_mm: 柱の最小サイズ（mm）
        """
        self.scale = scale_mm_per_pixel
        self.max_column_span = max_column_span_mm
        self.min_column_size = min_column_size_mm
    
    def inference_by_exclusion(
        self,
        grid_system: GridSystem,
        detected_columns: List[DetectedShape],
        detected_beams: List[DetectedShape] = None
    ) -> List[InferredMember]:
        """
        除外推論アルゴリズム
        
        「そこに柱がなければ建物が成立しない」という論理で欠損柱を推論
        
        手順:
        1. サポートマップ作成（確信度高い柱をマッピング）
        2. スパン計算（隣接する支持点間の距離）
        3. スパン限界チェック
        4. 欠損柱の推論
        """
        inferred_members = []
        
        # 1. サポートマップ作成
        support_map = self._create_support_map(grid_system, detected_columns)
        
        # 2-4. X方向とY方向のスパンチェック
        anomalies = self._check_all_spans(grid_system, support_map)
        
        # 5. 欠損柱の推論
        for anomaly in anomalies:
            inferred = InferredMember(
                member_type="COLUMN",
                position=anomaly.missing_position,
                grid_x=anomaly.grid_label[0],
                grid_y=anomaly.grid_label[1],
                inference_type=InferenceType.SPAN_LIMIT,
                confidence=0.65,
                reasoning=f"スパン{anomaly.span_mm:.0f}mm > 限界{anomaly.max_allowed_mm:.0f}mm。"
                         f"グリッド{anomaly.grid_label[0]}-{anomaly.grid_label[1]}に柱が必要。",
                needs_rescan=True
            )
            inferred_members.append(inferred)
        
        logger.info(f"除外推論: {len(inferred_members)} 本の欠損柱を推論")
        
        return inferred_members
    
    def _create_support_map(
        self,
        grid_system: GridSystem,
        detected_columns: List[DetectedShape]
    ) -> Dict[Tuple[str, str], bool]:
        """
        サポートマップ（支持点マップ）を作成
        
        各グリッド交点に柱があるかどうかをマッピング
        """
        support_map = {}
        
        # 全交点を初期化
        for intersection in grid_system.intersections:
            key = (intersection.x_label, intersection.y_label)
            support_map[key] = False
        
        # 検出された柱をマッピング
        for col in detected_columns:
            # 最も近いグリッド交点を探す
            nearest = self._find_nearest_intersection(
                col.center,
                grid_system.intersections
            )
            if nearest:
                key = (nearest.x_label, nearest.y_label)
                support_map[key] = True
        
        detected_count = sum(1 for v in support_map.values() if v)
        logger.info(f"サポートマップ: {detected_count}/{len(support_map)} 箇所に柱検出")
        
        return support_map
    
    def _find_nearest_intersection(
        self,
        point: Tuple[float, float],
        intersections: List[GridIntersection],
        max_distance: float = 50
    ) -> Optional[GridIntersection]:
        """
        最も近いグリッド交点を探す
        """
        min_dist = float('inf')
        nearest = None
        
        for inter in intersections:
            dist = np.sqrt(
                (point[0] - inter.x_coord) ** 2 +
                (point[1] - inter.y_coord) ** 2
            )
            if dist < min_dist and dist < max_distance:
                min_dist = dist
                nearest = inter
        
        return nearest
    
    def _check_all_spans(
        self,
        grid_system: GridSystem,
        support_map: Dict[Tuple[str, str], bool]
    ) -> List[SpanAnomaly]:
        """
        全方向のスパンをチェック
        """
        anomalies = []
        
        # X方向のスパンチェック（各Y軸上で）
        for y_line in grid_system.y_lines:
            y_label = y_line.label
            x_lines = sorted(grid_system.x_lines, key=lambda l: l.coordinate)
            
            spans = self._check_span_on_line(
                x_lines, y_label, support_map, axis="X"
            )
            anomalies.extend(spans)
        
        # Y方向のスパンチェック（各X軸上で）
        for x_line in grid_system.x_lines:
            x_label = x_line.label
            y_lines = sorted(grid_system.y_lines, key=lambda l: l.coordinate)
            
            spans = self._check_span_on_line(
                y_lines, x_label, support_map, axis="Y"
            )
            anomalies.extend(spans)
        
        return anomalies
    
    def _check_span_on_line(
        self,
        lines: List,
        fixed_label: str,
        support_map: Dict[Tuple[str, str], bool],
        axis: str
    ) -> List[SpanAnomaly]:
        """
        1本のグリッド上でスパンをチェック
        """
        anomalies = []
        supports = []
        
        for line in lines:
            if axis == "X":
                key = (line.label, fixed_label)
            else:
                key = (fixed_label, line.label)
            
            if support_map.get(key, False):
                supports.append((line.label, line.coordinate))
        
        # 隣接する支持点間のスパンをチェック
        for i in range(len(supports) - 1):
            label1, coord1 = supports[i]
            label2, coord2 = supports[i + 1]
            
            span_px = abs(coord2 - coord1)
            span_mm = span_px * self.scale
            
            if span_mm > self.max_column_span:
                # 中間の欠損柱を推論
                mid_coord = (coord1 + coord2) / 2
                
                # 最も近い中間グリッドを探す
                for line in lines:
                    if line.coordinate > coord1 and line.coordinate < coord2:
                        if axis == "X":
                            missing_pos = (line.coordinate, 
                                          self._get_coord_from_label(fixed_label, lines, axis="Y"))
                            grid_label = (line.label, fixed_label)
                            from_sup = (label1, fixed_label)
                            to_sup = (label2, fixed_label)
                        else:
                            missing_pos = (self._get_coord_from_label(fixed_label, lines, axis="X"),
                                          line.coordinate)
                            grid_label = (fixed_label, line.label)
                            from_sup = (fixed_label, label1)
                            to_sup = (fixed_label, label2)
                        
                        anomaly = SpanAnomaly(
                            from_support=from_sup,
                            to_support=to_sup,
                            span_mm=span_mm,
                            max_allowed_mm=self.max_column_span,
                            missing_position=missing_pos,
                            grid_label=grid_label
                        )
                        anomalies.append(anomaly)
                        break
        
        return anomalies
    
    def _get_coord_from_label(
        self, 
        label: str, 
        lines: List, 
        axis: str
    ) -> float:
        """ラベルから座標を取得"""
        for line in lines:
            if line.label == label:
                return line.coordinate
        return 0.0
    
    def verify_load_path(
        self,
        beams: List[DetectedShape],
        columns: List[DetectedShape],
        walls: List[DetectedShape]
    ) -> List[Dict]:
        """
        荷重伝達パスの整合性検証
        
        梁の両端が柱または壁に接続しているかチェック
        """
        issues = []
        
        for beam in beams:
            bx, by, bw, bh = beam.bounding_box
            beam_ends = [
                (bx, by + bh / 2),           # 左端
                (bx + bw, by + bh / 2),      # 右端
                (bx + bw / 2, by),           # 上端
                (bx + bw / 2, by + bh)       # 下端
            ]
            
            # 各端点が支持材に接続しているか
            for end_point in beam_ends:
                connected = self._is_connected_to_support(
                    end_point, columns, walls
                )
                
                if not connected:
                    issues.append({
                        "type": "UNSUPPORTED_BEAM_END",
                        "beam_center": beam.center,
                        "end_point": end_point,
                        "reasoning": "梁端部が支持材に接続していない"
                    })
        
        logger.info(f"荷重パス検証: {len(issues)} 件の問題")
        
        return issues
    
    def _is_connected_to_support(
        self,
        point: Tuple[float, float],
        columns: List[DetectedShape],
        walls: List[DetectedShape],
        tolerance: float = 30
    ) -> bool:
        """
        点が支持材に接続しているかチェック
        """
        for col in columns:
            cx, cy = col.center
            if abs(point[0] - cx) < tolerance and abs(point[1] - cy) < tolerance:
                return True
        
        for wall in walls:
            wx, wy, ww, wh = wall.bounding_box
            if (wx - tolerance <= point[0] <= wx + ww + tolerance and
                wy - tolerance <= point[1] <= wy + wh + tolerance):
                return True
        
        return False
    
    def infer_missing_members(
        self,
        grid_system: GridSystem,
        classified_shapes: Dict
    ) -> Dict:
        """
        全ての推論を実行
        
        Returns:
            {
                "inferred_columns": List[InferredMember],
                "load_path_issues": List[Dict],
                "total_inferred": int
            }
        """
        columns = classified_shapes.get("columns", [])
        walls = classified_shapes.get("walls", [])
        beams = []  # 梁検出は別途
        
        # 除外推論
        inferred_cols = self.inference_by_exclusion(grid_system, columns, beams)
        
        # 荷重パス検証
        load_issues = self.verify_load_path(beams, columns, walls)
        
        return {
            "inferred_columns": inferred_cols,
            "load_path_issues": load_issues,
            "total_inferred": len(inferred_cols)
        }


# テスト用スクリプト
if __name__ == "__main__":
    print("StructMind テスト")
    
    # ダミーのグリッドシステム
    grid = GridSystem()
    grid.x_lines = [
        type('', (), {'label': '1', 'coordinate': 100})(),
        type('', (), {'label': '2', 'coordinate': 200})(),
        type('', (), {'label': '3', 'coordinate': 300})(),
        type('', (), {'label': '4', 'coordinate': 400})(),
    ]
    grid.y_lines = [
        type('', (), {'label': 'A', 'coordinate': 100})(),
        type('', (), {'label': 'B', 'coordinate': 200})(),
    ]
    grid.intersections = [
        GridIntersection(x_label='1', y_label='A', x_coord=100, y_coord=100),
        GridIntersection(x_label='2', y_label='A', x_coord=200, y_coord=100),
        GridIntersection(x_label='3', y_label='A', x_coord=300, y_coord=100),
        GridIntersection(x_label='4', y_label='A', x_coord=400, y_coord=100),
    ]
    
    # ダミーの検出柱（1と4のみ、2と3が欠損）
    columns = [
        DetectedShape(
            shape_type=ShapeType.RECTANGLE,
            center=(100, 100),
            bounding_box=(90, 90, 20, 20),
            contour=np.array([]),
            area=400,
            aspect_ratio=1.0
        ),
        DetectedShape(
            shape_type=ShapeType.RECTANGLE,
            center=(400, 100),
            bounding_box=(390, 90, 20, 20),
            contour=np.array([]),
            area=400,
            aspect_ratio=1.0
        ),
    ]
    
    mind = StructMind(scale_mm_per_pixel=35.0, max_column_span_mm=3000)
    inferred = mind.inference_by_exclusion(grid, columns)
    
    print(f"推論された欠損柱: {len(inferred)} 本")
    for inf in inferred:
        print(f"  - {inf.grid_x}-{inf.grid_y}: {inf.reasoning}")
