
import logging
from uuid import UUID
from typing import Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from src.services.ai_vision_service import AIVisionService
from src.services.coordinate_resolver_service import CoordinateResolverService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.models import Member, Anchor

logger = logging.getLogger(__name__)


class ImportPipelineService:
    """
    Import Pipeline — アンカーベース座標系対応

    処理フロー:
    1. AI抽出（図面 → アンカー基準の部材リスト + 建物寸法）
    2. Anchorテーブルに建物寸法を記録
    3. 部材をDBに登録（pickup_order・relative_x/y付き）
    4. 座標解決（アンカー(0,0)基準で絶対座標を算出）
    5. 検証（建物寸法とBounding Boxの整合性チェック）
    6. 積算実行
    """

    @staticmethod
    async def run_import_pipeline(
        db: AsyncSession,
        project_id: UUID,
        image_data: bytes,
        floor_id: UUID,
        use_mock: bool = False
    ) -> Dict[str, Any]:
        """アンカーベース・インポートパイプラインを実行"""
        logger.info(f"Starting Anchor-Based Import Pipeline for Project {project_id}")

        ai_service = AIVisionService()

        # 1. AI抽出
        if use_mock:
            logger.info("Using AI Vision Mock Data")
            extraction_result = ai_service.mock_extraction()
        else:
            logger.info("Calling Real AI Vision Service")
            extraction_result = await ai_service.extract_anchor_layout(image_data, project_id)

        if not extraction_result.get("success"):
            return {"status": "FAILED", "step": "AI_VISION", "error": extraction_result.get("error")}

        members_data = extraction_result.get("members", [])
        building_dims = extraction_result.get("building_dimensions", {})
        logger.info(f"AI extracted {len(members_data)} members, building: {building_dims}")

        try:
            # 2. Anchorテーブルに建物寸法を記録
            await db.execute(
                text("DELETE FROM anchors WHERE project_id = :pid"),
                {"pid": project_id}
            )

            if building_dims.get("width"):
                db.add(Anchor(
                    project_id=project_id,
                    type="WIDTH",
                    start_x=0.0, start_y=0.0,
                    end_x=building_dims["width"], end_y=0.0,
                    length=building_dims["width"],
                    original_length=building_dims["width"],
                    confidence=1.0
                ))

            if building_dims.get("depth"):
                db.add(Anchor(
                    project_id=project_id,
                    type="DEPTH",
                    start_x=0.0, start_y=0.0,
                    end_x=0.0, end_y=building_dims["depth"],
                    length=building_dims["depth"],
                    original_length=building_dims["depth"],
                    confidence=1.0
                ))

            # 3. 部材をDBに登録
            await db.execute(
                text("DELETE FROM members WHERE floor_id = :fid"),
                {"fid": floor_id}
            )
            logger.info(f"Cleared existing members for floor {floor_id}")

            new_members = []
            for m in members_data:
                new_member = Member(
                    floor_id=floor_id,
                    type=m.get("type", "OTH"),
                    name=m.get("name", "Unknown"),
                    width=float(m.get("width", 0.0)),
                    depth=float(m.get("depth", 0.0)),
                    height=float(m.get("height", 3.0)),
                    is_anchor=m.get("is_anchor", False),
                    relative_x=float(m.get("relative_x", 0.0)),
                    relative_y=float(m.get("relative_y", 0.0)),
                    pickup_order=m.get("pickup_order"),
                    confidence_score=float(m.get("confidence", 1.0)),
                    pos_x=0.0,
                    pos_y=0.0,
                    pos_z=float(m.get("pos_z", 0.0)) if m.get("pos_z") is not None else 0.0,
                )
                db.add(new_member)
                new_members.append(new_member)

            await db.flush()
            logger.info(f"Inserted {len(new_members)} members to DB")
            await db.commit()

            # 4. 座標解決
            logger.info("Resolving coordinates from anchor...")
            resolved_count = await CoordinateResolverService.resolve_coordinates(db, project_id)
            logger.info(f"Resolved {resolved_count} members")

            # 5. 検証
            validation = await CoordinateResolverService.validate_total_length(db, project_id)
            if validation.get("status") == "WARNING":
                logger.warning(f"Dimension validation warning: {validation.get('message')}")

            # 6. 積算実行
            logger.info("Running Spatial Calculation...")
            calc_result = await SpatialCalculationServiceV2.run_full_pipeline(db, project_id)

            return {
                "status": "SUCCESS",
                "extracted_count": len(members_data),
                "building_dimensions": building_dims,
                "resolved_count": resolved_count,
                "dimension_validation": validation,
                "calculation_result": calc_result
            }

        except Exception as e:
            logger.exception(f"Pipeline failed: {e}")
            await db.rollback()
            return {"status": "FAILED", "step": "PIPELINE_EXEC", "error": str(e)}
