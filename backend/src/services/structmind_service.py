# StructMind Service
# 翔理論 v6.0 Gap C: 構造知識サービス
# グリッド情報のラッパーとして、Executorに構造的コンテキストを提供する

import math
from typing import Any, Dict, List, Optional


class StructMindService:
    """
    構造知識サービス (StructMind)

    Decomposer が検出した `precise_grid_system` をラップし、
    Executor が「構造知識」として参照できるAPIを提供する。

    用途:
    - グリッド交点の取得
    - 最寄りグリッドの検索
    - 構造的妥当性の判定支援
    """

    def __init__(self):
        self._grid_system: Optional[Dict[str, Any]] = None

    def load_grid_system(self, grid_system: Dict[str, Any]) -> None:
        """グリッドシステムをロードする"""
        self._grid_system = grid_system

    def get_grid_intersections(self) -> List[Dict[str, Any]]:
        """
        全てのグリッド交点を返す

        Returns:
            List of {x_label, y_label, x_coord, y_coord}
        """
        if not self._grid_system:
            return []

        x_lines = self._grid_system.get("x_lines", [])
        y_lines = self._grid_system.get("y_lines", [])

        intersections = []
        for x_line in x_lines:
            for y_line in y_lines:
                intersections.append({
                    "x_label": x_line.get("label", "?"),
                    "y_label": y_line.get("label", "?"),
                    "x_coord": x_line.get("coordinate", 0),
                    "y_coord": y_line.get("coordinate", 0),
                })
        return intersections

    def get_nearest_intersection(
        self, x: float, y: float
    ) -> Optional[Dict[str, Any]]:
        """
        指定座標に最も近いグリッド交点を返す

        Args:
            x: X座標 (ピクセル)
            y: Y座標 (ピクセル)

        Returns:
            {x_label, y_label, x_coord, y_coord, distance} or None
        """
        intersections = self.get_grid_intersections()
        if not intersections:
            return None

        nearest = None
        min_dist = float("inf")

        for intersection in intersections:
            dx = intersection["x_coord"] - x
            dy = intersection["y_coord"] - y
            dist = math.sqrt(dx * dx + dy * dy)

            if dist < min_dist:
                min_dist = dist
                nearest = {**intersection, "distance": dist}

        return nearest

    def is_on_grid(self, x: float, y: float, tolerance_px: float = 50.0) -> bool:
        """
        指定座標がグリッド交点上にあるか判定

        Args:
            x: X座標
            y: Y座標
            tolerance_px: 許容誤差 (ピクセル)

        Returns:
            True if within tolerance of a grid intersection
        """
        nearest = self.get_nearest_intersection(x, y)
        if not nearest:
            return False
        return nearest["distance"] <= tolerance_px

    def get_structural_context(self, x: float, y: float) -> str:
        """
        Executor 向けに構造的コンテキストを文字列で返す

        Args:
            x: 検査対象のX座標
            y: 検査対象のY座標

        Returns:
            構造情報を説明する日本語文字列
        """
        nearest = self.get_nearest_intersection(x, y)
        if not nearest:
            return "（グリッド情報なし）"

        on_grid = nearest["distance"] <= 50.0
        grid_label = f"{nearest['x_label']}-{nearest['y_label']}"

        if on_grid:
            return f"グリッド交点 {grid_label} 上（距離: {nearest['distance']:.1f}px）。柱が存在する可能性が高い。"
        else:
            return f"最寄りグリッド: {grid_label}（距離: {nearest['distance']:.1f}px）。交点から離れている。"

    def get_scale(self) -> float:
        """スケール (mm/pixel) を返す"""
        if not self._grid_system:
            return 35.0  # デフォルト
        return self._grid_system.get("scale", 35.0)


# シングルトンインスタンス（オプション）
_structmind_instance: Optional[StructMindService] = None


def get_structmind() -> StructMindService:
    """StructMindService のシングルトンを取得"""
    global _structmind_instance
    if _structmind_instance is None:
        _structmind_instance = StructMindService()
    return _structmind_instance
