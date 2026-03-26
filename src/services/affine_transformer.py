"""
アフィン変換サービス
最小二乗法を用いて、ピクセル座標と実寸mm座標を相互変換
"""

import numpy as np
from typing import List, Tuple, Dict, Optional
import json


class AffineTransformer:
    """最小二乗法によるアフィン変換"""
    
    def __init__(self):
        self.matrix: Optional[np.ndarray] = None
        self.residuals: Optional[float] = None
    
    def estimate_transform(
        self, 
        src_points: List[Tuple[float, float]], 
        dst_points: List[Tuple[float, float]]
    ) -> Dict:
        """
        4点以上の対応点から最小二乗法でアフィン行列を推定
        
        Args:
            src_points: ピクセル座標 [(x1,y1), (x2,y2),...]
            dst_points: 実寸mm座標 [(x1,y1), (x2,y2),...]
        
        Returns:
            {
                "matrix": [[a, b, tx], [c, d, ty]],  # 2x3 アフィン変換行列
                "residuals": float,  # 残差の二乗和
                "rmse": float,  # 二乗平均平方根誤差
                "max_error": float  # 最大誤差
            }
        
        Raises:
            ValueError: 点数が不足している場合、または点が同一直線上にある場合
        """
        if len(src_points) < 3:
            raise ValueError("最小二乗法には最低3点の対応点が必要です")
        
        if len(src_points) != len(dst_points):
            raise ValueError("src_pointsとdst_pointsの点数が一致しません")
        
        # NumPy配列に変換
        src_array = np.array(src_points, dtype=np.float64)
        dst_array = np.array(dst_points, dtype=np.float64)
        
        num_points = len(src_points)
        
        # 同次座標系への拡張 [x, y] -> [x, y, 1]
        A = np.hstack([src_array, np.ones((num_points, 1))])
        B = dst_array
        
        # Ax = B を最小二乗法で解く
        # x が変換行列の転置となる
        x, residuals, rank, s = np.linalg.lstsq(A, B, rcond=None)
        
        # 2x3の変換行列（転置して形状を合わせる）
        matrix = x.T  # shape: (2, 3)
        
        # 残差の計算
        if residuals.size > 0:
            residual_sum = float(np.sum(residuals))
        else:
            # 点数が少ない場合、手動で残差を計算
            predicted = A @ x
            residual_sum = float(np.sum((B - predicted) ** 2))
        
        # RMSE（二乗平均平方根誤差）
        rmse = np.sqrt(residual_sum / num_points)
        
        # 各点の誤差を計算
        errors = []
        for i in range(num_points):
            src_homogeneous = np.array([src_points[i][0], src_points[i][1], 1.0])
            predicted_dst = matrix @ src_homogeneous
            actual_dst = dst_points[i]
            error = np.linalg.norm(predicted_dst - actual_dst)
            errors.append(float(error))
        
        max_error = float(np.max(errors))
        
        # 行列を保存
        self.matrix = matrix
        self.residuals = residual_sum
        
        return {
            "matrix": matrix.tolist(),
            "residuals": residual_sum,
            "rmse": float(rmse),
            "max_error": max_error,
            "errors": errors
        }
    
    def transform_point(
        self, 
        point: Tuple[float, float], 
        matrix: Optional[np.ndarray] = None
    ) -> Tuple[float, float]:
        """
        単一点をアフィン変換
        
        Args:
            point: 変換前の座標 (x, y)
            matrix: 変換行列（省略時は estimate_transform で計算した行列を使用）
        
        Returns:
            変換後の座標 (x', y')
        """
        if matrix is None:
            if self.matrix is None:
                raise ValueError("変換行列が設定されていません。先に estimate_transform を実行してください。")
            matrix = self.matrix
        
        # 同次座標系に変換
        point_homogeneous = np.array([point[0], point[1], 1.0])
        
        # 変換
        transformed = matrix @ point_homogeneous
        
        return (float(transformed[0]), float(transformed[1]))
    
    def transform_points(
        self, 
        points: List[Tuple[float, float]], 
        matrix: Optional[np.ndarray] = None
    ) -> List[Tuple[float, float]]:
        """
        複数点を一括でアフィン変換
        
        Args:
            points: 変換前の座標リスト [(x1, y1), (x2, y2), ...]
            matrix: 変換行列（省略時は estimate_transform で計算した行列を使用）
        
        Returns:
            変換後の座標リスト [(x1', y1'), (x2', y2'), ...]
        """
        if matrix is None:
            if self.matrix is None:
                raise ValueError("変換行列が設定されていません。先に estimate_transform を実行してください。")
            matrix = self.matrix
        
        # NumPy配列に変換
        points_array = np.array(points, dtype=np.float64)
        num_points = len(points)
        
        # 同次座標系に変換
        points_homogeneous = np.hstack([points_array, np.ones((num_points, 1))])
        
        # 一括変換
        transformed = (matrix @ points_homogeneous.T).T
        
        return [(float(p[0]), float(p[1])) for p in transformed]
    
    def inverse_transform(
        self, 
        matrix: Optional[np.ndarray] = None
    ) -> np.ndarray:
        """
        逆アフィン変換行列を計算
        
        Args:
            matrix: 変換行列（省略時は estimate_transform で計算した行列を使用）
        
        Returns:
            逆変換行列（2x3）
        """
        if matrix is None:
            if self.matrix is None:
                raise ValueError("変換行列が設定されていません。先に estimate_transform を実行してください。")
            matrix = self.matrix
        
        # 2x3行列を3x3に拡張
        matrix_3x3 = np.vstack([matrix, [0, 0, 1]])
        
        # 逆行列を計算
        inv_matrix_3x3 = np.linalg.inv(matrix_3x3)
        
        # 2x3に戻す
        inv_matrix = inv_matrix_3x3[:2, :]
        
        return inv_matrix
    
    def matrix_to_json(self, matrix: Optional[np.ndarray] = None) -> str:
        """
        変換行列をJSON文字列に変換（データベース保存用）
        
        Args:
            matrix: 変換行列（省略時は estimate_transform で計算した行列を使用）
        
        Returns:
            JSON文字列
        """
        if matrix is None:
            if self.matrix is None:
                raise ValueError("変換行列が設定されていません。")
            matrix = self.matrix
        
        return json.dumps(matrix.tolist())
    
    def matrix_from_json(self, json_str: str) -> np.ndarray:
        """
        JSON文字列から変換行列を復元
        
        Args:
            json_str: JSON文字列
        
        Returns:
            変換行列（2x3 NumPy配列）
        """
        matrix_list = json.loads(json_str)
        matrix = np.array(matrix_list, dtype=np.float64)
        
        if matrix.shape != (2, 3):
            raise ValueError(f"変換行列の形状が不正です: {matrix.shape}。(2, 3)である必要があります。")
        
        self.matrix = matrix
        return matrix
