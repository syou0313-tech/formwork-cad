"""Real SQL persistence of synthetic readings; no model call or customer data."""
from copy import deepcopy
import hashlib
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select
from src.db.models import Floor, Member, Project
from src.services.ai_vision_service import AIVisionService
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.member_schedule_service import MemberScheduleService
from src.services.tiled_extraction_service import TiledExtractionService


@pytest.mark.asyncio
@pytest.mark.parametrize("source_format,tiled", [("pdf", False), ("jww", False), ("jww", True), ("pdf", True)])
async def test_reading_contract_survives_real_persistence_before_schedule_adoption(
        async_db_session, test_organization, test_user, monkeypatch, source_format, tiled):
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      name="Synthetic reading contract", created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    async_db_session.add_all([project, floor])
    await async_db_session.commit()
    pid, fid = project.id, floor.id
    await MemberScheduleService.save_extracted(async_db_session, pid, [
        {"symbol": "C1", "member_type": "COL", "width_mm": 800,
         "depth_mm": 900, "confidence": .5}], source_page=12, floor_scope="1F")
    extraction = AIVisionService(api_key=None).mock_extraction()
    c1 = next(m for m in extraction["members"] if m["name"] == "C1")
    c1.update(length_m=6.2, properties={"on_ground": False}, bbox_2d=[.1,.2,.3,.4],
              input_evidence={"source_text": "SYNTHETIC 600 x 600", "unresolved_fields": ["axis"],
                  "field_readings": [{"field": "width", "numeric_value": 600, "unit": "mm",
                    "axis": "local_width", "basis": "design", "source_text": "600",
                    "source_scope": "current_view", "bbox_2d": [.11,.21,.15,.24]},
                    {"field": "height", "numeric_value": None, "unit": "m", "axis": "Z",
                     "basis": "design", "source_text": "See S-12", "source_scope": "referenced_view",
                     "reference_text": "S-12 section A", "bbox_2d": None}]})
    c2 = next(m for m in extraction["members"] if m["name"] == "C2")
    c2.update(width=None, relative_x=None, relative_y=None)
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
        lambda *args, **kwargs: (b"synthetic-png", "image/png", {
            "source": source_format, "use_tiled_extraction": tiled, "page_count": 3})))
    monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda *args: []))
    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", AsyncMock(return_value=deepcopy(extraction)))
    monkeypatch.setattr(TiledExtractionService, "extract", AsyncMock(return_value=deepcopy(extraction)))
    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=pid, floor_id=fid, image_data=b"synthetic-original",
        use_mock=False, mode="append", run_calculation=False, page=3,
        enable_pdf_tiling=(source_format == "pdf" and tiled))
    assert result["status"] == "SUCCESS"
    rows = (await async_db_session.execute(select(Member).where(Member.floor_id == fid))).scalars().all()
    saved = next(m for m in rows if m.name == "C1")
    record = saved.ai_extracted["reading_observation"]
    assert saved.width == .8  # Actual schedule adoption happened.
    assert record["fields"]["width"]["value"] == .6  # Original observation remains.
    assert record["version"] == 2
    assert record["fields"]["width"]["candidates"][0]["canonical_value"] == .6
    assert record["fields"]["width"]["axis"] == "local_width"
    assert record["fields"]["width"]["candidates"][0]["source"]["page"] == 3
    ref = record["fields"]["height"]["candidates"][0]["source"]
    assert ref["drawing_id"] is None and ref["page"] is None
    assert ref["reference_text"] == "S-12 section A"
    assert "field_readings.height.source_reference" in saved.ai_extracted["input_evidence"]["unresolved_fields"]
    assert record["fields"]["length_m"]["value"] == 6.2
    assert record["fields"]["properties.on_ground"]["value"] is False
    assert record["evidence"]["input_evidence"]["source_text"] == "SYNTHETIC 600 x 600"
    assert record["source"]["format"] == source_format
    assert record["source"]["mode"] == ("tiled" if tiled else "single")
    assert record["source"]["page"] == 3
    assert record["source"]["drawing_id"] is None
    assert record["source"]["content_sha256"] == hashlib.sha256(b"synthetic-original").hexdigest()
    assert record["confirmation"] == "unconfirmed" and not saved.is_confirmed
    unknown = next(m for m in rows if m.name == "C2").ai_extracted["reading_observation"]
    assert unknown["fields"]["width"]["value"] is None
    assert unknown["fields"]["relative_x"]["value"] is None
