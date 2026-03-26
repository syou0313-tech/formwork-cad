import logging
import cv2
import numpy as np
from dataclasses import dataclass
from typing import List, Tuple

# New Service Injection
try:
    from ..services.opencv_service import OpenCVService
except ImportError:
    # Local path fallback (e.g. running scripts directly)
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from services.opencv_service import OpenCVService

logger = logging.getLogger(__name__)

@dataclass
class GridLine:
    label: str
    coordinate: int
    axis: str # "X" or "Y"

@dataclass
class GridIntersection:
    x_label: str
    y_label: str
    x_coord: int
    y_coord: int

@dataclass
class GridSystem:
    x_lines: List[GridLine]
    y_lines: List[GridLine]
    intersections: List[GridIntersection]
    scale_mm_per_pixel: float = 35.0

class GridScout:
    """
    OpenCVによるグリッド検出 (GridScout)
    
    ### PROTOCOL: GRID_SYSTEM_INTEGRITY [GS-200]
    **MISSION**: Establish the "Absolute Coordinate System" (Xn-Yn).
    **REFERENCE**: Technical Report §2.1 (Grounding)
    
    **RESPONSIBILITY**:
    - Detect pure geometric lines/circles.
    - Provide the "Base Grid" for the Decomposer to snap to.
    - *Distortion Correction*: Apply Homography if grid is rotated (Future Implementation).
    """
    def __init__(self):
        self.opencv = OpenCVService()

    def build_grid_system(self, image: np.ndarray) -> GridSystem:
        """
        画像からグリッドシステムを構築する（実処理実装）
        """
        if image is None:
            return GridSystem([], [], [])

        h, w = image.shape[:2]
        
        # 1. LSDによる線分検出
        detected_lines = self.opencv.detect_grid_lines_lsd(image, min_length=300)
        
        # 2. クラスタリング (Axis Definition)
        # 検出された多数の線分から、「通り芯」となる代表線を抽出する
        # ここでは簡易的にヒストグラム/ビン分割で実装
        
        x_lines = self._cluster_lines(detected_lines["vertical"], axis_len=w, axis_type="X")
        y_lines = self._cluster_lines(detected_lines["horizontal"], axis_len=h, axis_type="Y")

        # Fallback: 何も検出されなかった場合のみ、ダミーを入れる（エラー回避）
        if not x_lines:
            logger.warning("GridScout: No X-Grid detected. Generating fallback.")
            for i, x in enumerate(range(0, w, 2000)):
                x_lines.append(GridLine(f"X{i+1}?", x, "X"))

        if not y_lines:
            logger.warning("GridScout: No Y-Grid detected. Generating fallback.")
            for j, y in enumerate(range(0, h, 2000)):
                y_lines.append(GridLine(f"Y{j+1}?", y, "Y"))

        # 3. 交点生成
        intersections = []
        for xl in x_lines:
            for yl in y_lines:
                intersections.append(GridIntersection(
                    xl.label, yl.label,
                    xl.coordinate, yl.coordinate
                ))
        
        logger.info(f"GridScout: Built system with {len(x_lines)} X-axes and {len(y_lines)} Y-axes.")
        return GridSystem(
            x_lines=x_lines,
            y_lines=y_lines,
            intersections=intersections
        )

    def _cluster_lines(self, lines: List[dict], axis_len: int, axis_type: str) -> List[GridLine]:
        """線分座標をクラスタリングして通り芯定義にする"""
        if not lines:
            return []
            
        # 座標抽出 (X軸ならx座標、Y軸ならy座標)
        coords = [l["x"] if axis_type == "X" else l["y"] for l in lines]
        
        # ソートして差分を見る
        coords.sort()
        
        clusters = []
        if not coords: return []
        
        current_cluster = [coords[0]]
        
        # 閾値: 50px以内なら同じ通り芯とみなす
        THRESHOLD = 50.0 
        
        for c in coords[1:]:
            if c - current_cluster[-1] < THRESHOLD:
                current_cluster.append(c)
            else:
                clusters.append(current_cluster)
                current_cluster = [c]
        clusters.append(current_cluster)
        
        # 代表値算出
        grid_objects = []
        for i, cl in enumerate(clusters):
            avg_coord = int(sum(cl) / len(cl))
            
            # ラベルはここでは仮 (X1, X2...)
            # 本来は丸（バルーン）検出OCRの結果と突き合わせる
            label = f"{axis_type}{i+1}"
            
            grid_objects.append(GridLine(label, avg_coord, axis_type))
            
        return grid_objects
