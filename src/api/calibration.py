"""
高度なキャリブレーションAPI
最小二乗法によるアフィン変換を使用した高精度キャリブレーション
"""

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from pydantic import BaseModel
from typing import List, Tuple, Optional
import json

from src.db.database import get_db
from src.services.affine_transformer import AffineTransformer

router = APIRouter()


class ControlPoint(BaseModel):
    """制御点（対応点）"""
    pixel: Tuple[float, float]  # ピクセル座標 (x, y)
    real_mm: Tuple[float, float]  # 実寸mm座標 (x, y)
    label: Optional[str] = None  # ラベル（例: "A1通り芯交点"）


class AdvancedCalibrationRequest(BaseModel):
    """高度なキャリブレーションリクエスト"""
    project_id: int
    control_points: List[ControlPoint]  # 4点以上


class AdvancedCalibrationResponse(BaseModel):
    """高度なキャリブレーションレスポンス"""
    project_id: int
    matrix: List[List[float]]  # 2x3 アフィン変換行列
    residuals: float  # 残差の二乗和
    rmse: float  # 二乗平均平方根誤差
    max_error: float  # 最大誤差
    errors: List[float]  # 各点の誤差
    message: str


@router.post("/calibration/advanced", response_model=AdvancedCalibrationResponse)
async def set_advanced_calibration(
    request: AdvancedCalibrationRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    最小二乗法による高精度キャリブレーション
    
    Args:
        request: 4点以上の制御点
        db: データベースセッション
    
    Returns:
        アフィン変換行列と精度情報
    """
    try:
        # 制御点数のチェック
        if len(request.control_points) < 3:
            raise HTTPException(
                status_code=400,
                detail="最小二乗法には最低3点の制御点が必要です"
            )
        
        # 制御点を配列に変換
        src_points = [tuple(cp.pixel) for cp in request.control_points]
        dst_points = [tuple(cp.real_mm) for cp in request.control_points]
        
        # アフィン変換行列を推定
        transformer = AffineTransformer()
        result = transformer.estimate_transform(src_points, dst_points)
        
        # データベースに保存
        query = text("""
            UPDATE projects
            SET affine_matrix = :matrix,
                calibration_residuals = :residuals,
                calibration_rmse = :rmse,
                calibration_points = :points,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :project_id
        """)
        
        # 制御点情報をJSON化
        points_json = json.dumps([
            {
                "pixel": list(cp.pixel),
                "real_mm": list(cp.real_mm),
                "label": cp.label
            }
            for cp in request.control_points
        ])
        
        await db.execute(query, {
            "matrix": json.dumps(result['matrix']),
            "residuals": result['residuals'],
            "rmse": result['rmse'],
            "points": points_json,
            "project_id": request.project_id
        })
        
        await db.commit()
        
        return AdvancedCalibrationResponse(
            project_id=request.project_id,
            matrix=result['matrix'],
            residuals=result['residuals'],
            rmse=result['rmse'],
            max_error=result['max_error'],
            errors=result['errors'],
            message=f"高精度キャリブレーション完了: RMSE={result['rmse']:.4f}mm"
        )
    
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        print(f"❌ Error in advanced calibration: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/calibration/advanced/{project_id}")
async def get_advanced_calibration(
    project_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトのアフィン変換情報を取得
    
    Args:
        project_id: プロジェクトID
        db: データベースセッション
    
    Returns:
        アフィン変換行列と精度情報
    """
    try:
        query = text("""
            SELECT 
                affine_matrix,
                calibration_residuals,
                calibration_rmse,
                calibration_points
            FROM projects
            WHERE id = :project_id
        """)
        
        result = await db.execute(query, {"project_id": project_id})
        row = result.fetchone()
        
        if not row:
            raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
        
        # JSON文字列をパース
        matrix = json.loads(row.affine_matrix) if row.affine_matrix else None
        points = json.loads(row.calibration_points) if row.calibration_points else None
        
        return {
            "project_id": project_id,
            "matrix": matrix,
            "residuals": float(row.calibration_residuals) if row.calibration_residuals else None,
            "rmse": float(row.calibration_rmse) if row.calibration_rmse else None,
            "control_points": points
        }
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error getting advanced calibration: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/calibration/transform-point")
async def transform_point(
    project_id: int,
    pixel_x: float,
    pixel_y: float,
    db: AsyncSession = Depends(get_db)
):
    """
    ピクセル座標を実寸mm座標に変換
    
    Args:
        project_id: プロジェクトID
        pixel_x: ピクセルX座標
        pixel_y: ピクセルY座標
        db: データベースセッション
    
    Returns:
        実寸mm座標
    """
    try:
        # アフィン行列を取得
        query = text("""
            SELECT affine_matrix
            FROM projects
            WHERE id = :project_id
        """)
        
        result = await db.execute(query, {"project_id": project_id})
        row = result.fetchone()
        
        if not row or not row.affine_matrix:
            raise HTTPException(
                status_code=404, 
                detail="キャリブレーション情報が見つかりません。先にキャリブレーションを実行してください。"
            )
        
        # JSON文字列から行列を復元
        transformer = AffineTransformer()
        transformer.matrix_from_json(row.affine_matrix)
        
        # 点を変換
        transformed = transformer.transform_point((pixel_x, pixel_y))
        
        return {
            "pixel": {"x": pixel_x, "y": pixel_y},
            "real_mm": {"x": transformed[0], "y": transformed[1]}
        }
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error transforming point: {e}")
        raise HTTPException(status_code=500, detail=str(e))
