import cv2
import numpy as np
import math
from typing import List, Tuple, Dict, Any

class OpenCVService:
    """
    OpenCVによる決定論的画像処理サービス
    
    役割:
    - AI (Gemini) の「幻覚」を数学的に補正する
    - 厳密な線分検出 (LSD: Line Segment Detector)
    """

    @staticmethod
    def detect_grid_lines_lsd(image: np.ndarray, min_length: int = 200) -> Dict[str, List[Dict[str, Any]]]:
        """
        LSD (Line Segment Detector) を用いて、垂直・水平な直線を検出する。
        
        Args:
            image: 入力画像 (BGR or Grayscale)
            min_length: 検出する線分の最小長さ (px)
            
        Returns:
            Dict: {"vertical": [...], "horizontal": [...]}
            各線分は {p1: (x,y), p2: (x,y), length: float, x: float(代表), y: float(代表)}
        """
        if image is None:
            return {"vertical": [], "horizontal": []}

        # グレースケール変換
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image

        # LSD生成
        lsd = cv2.createLineSegmentDetector(0) # 0 = LSD_REFINE_STD
        
        # 検出
        lines, width, prec, nfa = lsd.detect(gray)
        
        if lines is None:
            return {"vertical": [], "horizontal": []}

        verticals = []
        horizontals = []

        # 許容角度誤差 (度)
        ANGLE_TOLERANCE = 2.0 

        for line in lines:
            x1, y1, x2, y2 = line[0]
            dx = x2 - x1
            dy = y2 - y1
            length = math.sqrt(dx*dx + dy*dy)

            if length < min_length:
                continue

            angle_deg = math.degrees(math.atan2(dy, dx))
            
            # 正規化 (-90 ~ 90)
            if angle_deg < -90: angle_deg += 180
            if angle_deg > 90: angle_deg -= 180

            # 垂直判定 (|angle| approx 90)
            if abs(abs(angle_deg) - 90) < ANGLE_TOLERANCE:
                # 垂直線
                x_repr = (x1 + x2) / 2
                verticals.append({
                    "p1": (x1, y1), "p2": (x2, y2),
                    "length": length,
                    "x": x_repr # 代表X座標
                })
            
            # 水平判定 (|angle| approx 0)
            elif abs(angle_deg) < ANGLE_TOLERANCE:
                # 水平線
                y_repr = (y1 + y2) / 2
                horizontals.append({
                    "p1": (x1, y1), "p2": (x2, y2),
                    "length": length,
                    "y": y_repr # 代表Y座標
                })

        # 統合処理 (Merge Close Lines)
        # 近接する線分を統合して「一本の通り芯」にする処理が必要だが、
        # まずはRawデータを返す。呼び出し元(GridScout)でクラスタリングする設計。
        
        return {
            "vertical": sorted(verticals, key=lambda l: l["x"]),
            "horizontal": sorted(horizontals, key=lambda l: l["y"])
        }

    @staticmethod
    def visualize_lines(image: np.ndarray, lines_data: Dict[str, List[Dict[str, Any]]]) -> np.ndarray:
        """デバッグ用: 検出された線を描画する"""
        out_img = image.copy()
        if len(out_img.shape) == 2:
            out_img = cv2.cvtColor(out_img, cv2.COLOR_GRAY2BGR)

        # 垂直: 青
        for v in lines_data["vertical"]:
            p1 = (int(v["p1"][0]), int(v["p1"][1]))
            p2 = (int(v["p2"][0]), int(v["p2"][1]))
            cv2.line(out_img, p1, p2, (255, 0, 0), 2)

        # 水平: 赤
        for h in lines_data["horizontal"]:
            p1 = (int(h["p1"][0]), int(h["p1"][1]))
            p2 = (int(h["p2"][0]), int(h["p2"][1]))
            cv2.line(out_img, p1, p2, (0, 0, 255), 2)
            
        return out_img
