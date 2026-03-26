# 翔理論: ShapeHunter - 記号無視の純粋形状検出
# ディープリサーチレポートに基づく実装

import cv2
import numpy as np
from dataclasses import dataclass, field
from typing import List, Tuple, Optional
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class ShapeType(Enum):
    """形状タイプ"""
    RECTANGLE = "rectangle"      # 閉じた矩形（柱候補）
    PARALLEL_LINES = "parallel"  # 平行線（壁候補）
    L_SHAPE = "l_shape"          # L字型
    FILLED_RECT = "filled"       # 黒塗り矩形
    UNKNOWN = "unknown"


@dataclass
class DetectedShape:
    """検出された形状"""
    shape_type: ShapeType
    center: Tuple[float, float]  # 中心座標（ピクセル）
    bounding_box: Tuple[int, int, int, int]  # x, y, w, h
    contour: np.ndarray  # 輪郭点
    area: float
    aspect_ratio: float
    confidence: float = 0.5
    is_filled: bool = False
    width_mm: float = 0.0
    depth_mm: float = 0.0


class ShapeHunter:
    """
    形状ハンターエージェント
    
    記号の意味を考えず、ひたすら「太い四角形」「太い平行線」を検出する。
    形状パターンのみに基づく純粋な幾何学的検出。
    """
    
    def __init__(
        self,
        min_area: int = 500,
        max_area: int = 50000,
        column_aspect_range: Tuple[float, float] = (0.3, 3.0),
        wall_aspect_min: float = 5.0,
        scale_mm_per_pixel: float = 35.0
    ):
        """
        Args:
            min_area: 最小面積（ピクセル²）
            max_area: 最大面積（ピクセル²）
            column_aspect_range: 柱のアスペクト比範囲
            wall_aspect_min: 壁の最小アスペクト比
            scale_mm_per_pixel: スケール（mm/pixel）
        """
        self.min_area = min_area
        self.max_area = max_area
        self.column_aspect_range = column_aspect_range
        self.wall_aspect_min = wall_aspect_min
        self.scale = scale_mm_per_pixel
    
    def detect_closed_rectangles(self, image: np.ndarray) -> List[DetectedShape]:
        """
        閉じた矩形を検出（柱候補）
        
        手順:
        1. 二値化
        2. 輪郭検出
        3. 多角形近似
        4. 4頂点の矩形のみ抽出
        5. アスペクト比でフィルタ
        """
        # 二値化
        _, binary = cv2.threshold(image, 200, 255, cv2.THRESH_BINARY_INV)
        
        # 輪郭検出
        contours, _ = cv2.findContours(
            binary, 
            cv2.RETR_EXTERNAL, 
            cv2.CHAIN_APPROX_SIMPLE
        )
        
        rectangles = []
        
        for contour in contours:
            area = cv2.contourArea(contour)
            
            # 面積フィルタ
            if area < self.min_area or area > self.max_area:
                continue
            
            # 多角形近似
            epsilon = 0.02 * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon, True)
            
            # 4頂点の矩形チェック
            if len(approx) == 4:
                x, y, w, h = cv2.boundingRect(contour)
                aspect_ratio = max(w, h) / min(w, h) if min(w, h) > 0 else 0
                
                # アスペクト比フィルタ（柱は1:1〜1:3程度）
                if self.column_aspect_range[0] <= aspect_ratio <= self.column_aspect_range[1]:
                    # 黒塗りかどうかチェック
                    roi = binary[y:y+h, x:x+w]
                    fill_ratio = np.sum(roi > 0) / (w * h) if (w * h) > 0 else 0
                    is_filled = fill_ratio > 0.7
                    
                    center = (x + w / 2, y + h / 2)
                    
                    shape = DetectedShape(
                        shape_type=ShapeType.FILLED_RECT if is_filled else ShapeType.RECTANGLE,
                        center=center,
                        bounding_box=(x, y, w, h),
                        contour=contour,
                        area=area,
                        aspect_ratio=aspect_ratio,
                        confidence=0.6 if is_filled else 0.5,
                        is_filled=is_filled,
                        width_mm=min(w, h) * self.scale,
                        depth_mm=max(w, h) * self.scale
                    )
                    rectangles.append(shape)
        
        logger.info(f"矩形検出: {len(rectangles)} 個")
        return rectangles
    
    def detect_parallel_lines(self, image: np.ndarray) -> List[DetectedShape]:
        """
        平行線を検出（壁候補）
        
        手順:
        1. エッジ検出
        2. ハフ変換で線分検出
        3. 近接する平行線をペアリング
        4. 壁の厚さ（間隔）でフィルタ
        """
        # Cannyエッジ検出
        edges = cv2.Canny(image, 50, 150, apertureSize=3)
        
        # ハフ変換
        lines = cv2.HoughLinesP(
            edges, 
            rho=1, 
            theta=np.pi/180, 
            threshold=80,
            minLineLength=100,
            maxLineGap=20
        )
        
        if lines is None:
            return []
        
        # 線を水平・垂直に分類
        h_lines = []
        v_lines = []
        
        for line in lines:
            x1, y1, x2, y2 = line[0]
            angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
            length = np.sqrt((x2-x1)**2 + (y2-y1)**2)
            
            if abs(angle) < 10 or abs(angle - 180) < 10:  # 水平
                h_lines.append((y1, y2, x1, x2, length))
            elif abs(abs(angle) - 90) < 10:  # 垂直
                v_lines.append((x1, x2, y1, y2, length))
        
        walls = []
        
        # 水平壁の検出
        walls.extend(self._find_parallel_pairs(h_lines, axis="H", image=image))
        
        # 垂直壁の検出
        walls.extend(self._find_parallel_pairs(v_lines, axis="V", image=image))
        
        logger.info(f"平行線（壁候補）検出: {len(walls)} 個")
        return walls
    
    def _find_parallel_pairs(
        self, 
        lines: List, 
        axis: str, 
        image: np.ndarray,
        min_gap: int = 4,   # 約150mm = 4px @ 35mm/px
        max_gap: int = 10   # 約350mm = 10px @ 35mm/px
    ) -> List[DetectedShape]:
        """
        平行線のペアを見つける
        """
        walls = []
        
        # 座標でソート
        lines_sorted = sorted(lines, key=lambda l: (l[0] + l[1]) / 2)
        
        used = set()
        
        for i, line1 in enumerate(lines_sorted):
            if i in used:
                continue
            
            for j, line2 in enumerate(lines_sorted[i+1:], start=i+1):
                if j in used:
                    continue
                
                # 間隔計算
                coord1 = (line1[0] + line1[1]) / 2
                coord2 = (line2[0] + line2[1]) / 2
                gap = abs(coord2 - coord1)
                
                if min_gap <= gap <= max_gap:
                    # 壁候補として登録
                    if axis == "H":
                        x1 = min(line1[2], line2[2])
                        x2 = max(line1[3], line2[3])
                        y1 = int(coord1)
                        y2 = int(coord2)
                        w = x2 - x1
                        h = abs(y2 - y1)
                    else:
                        y1 = min(line1[2], line2[2])
                        y2 = max(line1[3], line2[3])
                        x1 = int(coord1)
                        x2 = int(coord2)
                        w = abs(x2 - x1)
                        h = y2 - y1
                    
                    center = ((x1 + x2) / 2, (y1 + y2) / 2)
                    bounding_box = (min(x1, x2), min(y1, y2), w, h)
                    aspect_ratio = max(w, h) / min(w, h) if min(w, h) > 0 else 0
                    
                    if aspect_ratio >= self.wall_aspect_min:
                        shape = DetectedShape(
                            shape_type=ShapeType.PARALLEL_LINES,
                            center=center,
                            bounding_box=bounding_box,
                            contour=np.array([]),  # 壁には輪郭なし
                            area=w * h,
                            aspect_ratio=aspect_ratio,
                            confidence=0.55,
                            is_filled=False,
                            width_mm=gap * self.scale,  # 壁厚
                            depth_mm=max(w, h) * self.scale  # 壁長さ
                        )
                        walls.append(shape)
                        used.add(i)
                        used.add(j)
                        break
        
        return walls
    
    def filter_by_aspect_ratio(
        self, 
        shapes: List[DetectedShape], 
        min_ratio: float, 
        max_ratio: float
    ) -> List[DetectedShape]:
        """
        アスペクト比でフィルタリング
        """
        filtered = [
            s for s in shapes 
            if min_ratio <= s.aspect_ratio <= max_ratio
        ]
        return filtered
    
    def filter_by_size(
        self,
        shapes: List[DetectedShape],
        min_size_mm: float = 100,
        max_size_mm: float = 1000
    ) -> List[DetectedShape]:
        """
        サイズでフィルタリング（mm単位）
        
        100mm以下は設備シンボル
        1000mm以上は壁として扱う
        """
        filtered = []
        for shape in shapes:
            size = min(shape.width_mm, shape.depth_mm)
            if min_size_mm <= size <= max_size_mm:
                filtered.append(shape)
        return filtered
    
    def classify_shapes(
        self, 
        shapes: List[DetectedShape]
    ) -> dict:
        """
        検出された形状を分類
        
        Returns:
            {
                "columns": List[DetectedShape],
                "walls": List[DetectedShape],
                "unknown": List[DetectedShape]
            }
        """
        columns = []
        walls = []
        unknown = []
        
        for shape in shapes:
            if shape.shape_type in [ShapeType.RECTANGLE, ShapeType.FILLED_RECT]:
                # アスペクト比1:1〜1:3で200-800mmサイズなら柱
                if (self.column_aspect_range[0] <= shape.aspect_ratio <= self.column_aspect_range[1]
                    and 200 <= shape.width_mm <= 800):
                    columns.append(shape)
                else:
                    unknown.append(shape)
            elif shape.shape_type == ShapeType.PARALLEL_LINES:
                # 壁厚150-350mmなら壁
                if 100 <= shape.width_mm <= 400:
                    walls.append(shape)
                else:
                    unknown.append(shape)
            else:
                unknown.append(shape)
        
        logger.info(f"形状分類: 柱={len(columns)}, 壁={len(walls)}, 不明={len(unknown)}")
        
        return {
            "columns": columns,
            "walls": walls,
            "unknown": unknown
        }
    
    def hunt(self, image: np.ndarray) -> dict:
        """
        形状ハンティングを実行
        
        Returns:
            {
                "rectangles": List[DetectedShape],
                "parallel_lines": List[DetectedShape],
                "classified": dict
            }
        """
        # 矩形検出
        rectangles = self.detect_closed_rectangles(image)
        
        # 平行線検出
        parallel_lines = self.detect_parallel_lines(image)
        
        # 全形状を分類
        all_shapes = rectangles + parallel_lines
        classified = self.classify_shapes(all_shapes)
        
        return {
            "rectangles": rectangles,
            "parallel_lines": parallel_lines,
            "classified": classified
        }
    
    def visualize(self, image: np.ndarray, hunt_result: dict) -> np.ndarray:
        """
        検出結果を可視化
        """
        if len(image.shape) == 2:
            vis = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        else:
            vis = image.copy()
        
        # 柱候補（青）
        for shape in hunt_result["classified"]["columns"]:
            x, y, w, h = shape.bounding_box
            cv2.rectangle(vis, (x, y), (x+w, y+h), (255, 0, 0), 2)
            cv2.putText(vis, "COL?", (x, y-5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 1)
        
        # 壁候補（緑）
        for shape in hunt_result["classified"]["walls"]:
            x, y, w, h = shape.bounding_box
            cv2.rectangle(vis, (x, y), (x+w, y+h), (0, 255, 0), 2)
            cv2.putText(vis, "WAL?", (x, y-5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
        
        return vis


# テスト用スクリプト
if __name__ == "__main__":
    import sys
    from pathlib import Path
    
    if len(sys.argv) < 2:
        print("Usage: python shape_hunter.py <image_path>")
        sys.exit(1)
    
    image_path = sys.argv[1]
    print(f"処理中: {image_path}")
    
    image = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    
    hunter = ShapeHunter()
    result = hunter.hunt(image)
    
    print(f"検出結果:")
    print(f"  矩形: {len(result['rectangles'])} 個")
    print(f"  平行線: {len(result['parallel_lines'])} 個")
    print(f"  柱候補: {len(result['classified']['columns'])} 個")
    print(f"  壁候補: {len(result['classified']['walls'])} 個")
    
    vis = hunter.visualize(image, result)
    output_path = Path(image_path).parent / f"{Path(image_path).stem}_shapes.png"
    cv2.imwrite(str(output_path), vis)
    print(f"出力: {output_path}")
