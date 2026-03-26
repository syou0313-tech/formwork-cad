"""
空間データスキーマパッケージ
"""

# 基本スキーマ（元のschemas.pyから）
from app.schemas.base_schemas import (
    DrawingType,
    Point2D,
    RoomDefinition,
    ScaleInfo,
    FeatureDefinition,
    AnalysisRequest,
    MLITComplianceSettings,
    DeductionDetail,
    MLITComplianceResult,
    FormworkCostBreakdown,
    TakeoffResult,
    FormworkSettings,
    RecalculationRequest
)

# 空間データスキーマ
from app.schemas.spatial_schemas import (
    SpatialColumnCreate,
    SpatialColumnResponse,
    SpatialBeamCreate,
    SpatialBeamResponse,
    SpatialWallCreate,
    SpatialWallResponse,
    SpatialSlabCreate,
    SpatialSlabResponse
)

__all__ = [
    # 基本スキーマ
    "DrawingType",
    "Point2D",
    "RoomDefinition",
    "ScaleInfo",
    "FeatureDefinition",
    "AnalysisRequest",
    "MLITComplianceSettings",
    "DeductionDetail",
    "MLITComplianceResult",
    "FormworkCostBreakdown",
    "TakeoffResult",
    "FormworkSettings",
    "RecalculationRequest",
    # 空間データスキーマ
    "SpatialColumnCreate",
    "SpatialColumnResponse",
    "SpatialBeamCreate",
    "SpatialBeamResponse",
    "SpatialWallCreate",
    "SpatialWallResponse",
    "SpatialSlabCreate",
    "SpatialSlabResponse",
]

