"""原図候補と人の確定入力を分離する合成取込契約。外部AIは呼ばない。"""
from copy import deepcopy
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Floor, Member, Project
from src.services.ai_vision_service import AIVisionService
from src.services.extraction_validation_service import ExtractionValidationService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.value_contract import VALUE_CONTRACT_KEY
from src.services.value_sources import load_rows


def _foundation(**changes):
    return {"name": "F1", "type": "FND", "width": 2.7, "depth": 2.3,
            "height": 2.4, "pos_z": -.35, "confidence": 1.0,
            "relative_x": 0.0, "relative_y": 0.0, **changes}


def _evidence(reference="top", value=-.35, datum="floor"):
    return {"version": 1, "source_text": "F1 h-350 H2400 -2750",
            "dimension_candidates": [{"basis": "shop", "width": 2.7,
                                      "depth": 2.3, "height": 2.4}],
            "level": {"reference": reference, "value_m": value, "datum": datum},
            "placement": {"grid_x": "X1", "grid_y": "Y2", "offset_x_m": .41},
            "variable_height": None, "unresolved_fields": []}


@pytest.mark.parametrize("reference,value,expected", [
    ("top", -.35, -1.55), ("bottom", -2.75, -1.55), ("center", -1.55, -1.55),
    ("center", 0.0, 0.0),
])
def test_explicit_floor_level_is_converted_with_independent_center_formula(reference, value, expected):
    member = _foundation(input_evidence=_evidence(reference, value))
    evidence = ExtractionValidationService.normalize_input_evidence(member)
    center, source = ImportPipelineService._resolve_member_level(evidence, 2.4)
    assert center == pytest.approx(expected)
    assert source == f"floor_{reference}"
    assert member["pos_z"] == -.35  # 原AI値は書換えない。


@pytest.mark.parametrize("evidence", [None, _evidence(datum="global"), _evidence(reference="unknown")])
def test_unknown_level_is_not_silently_a_center(evidence):
    normalized = ExtractionValidationService.normalize_input_evidence(_foundation(input_evidence=evidence))
    assert ImportPipelineService._resolve_member_level(normalized, 2.4) == (0.0, "unresolved")
    assert normalized["level"]["value_m"] == -.35


def test_unknown_height_is_zero_not_a_three_metre_quantity():
    member = _foundation(height=None)
    assert ImportPipelineService._resolve_member_height(member, None) == (0.0, True)
    assert member["_height_source"] == "missing"


def test_floor_height_remains_a_reviewable_derivation():
    member = _foundation(type="COL", height=None)
    assert ImportPipelineService._resolve_member_height(member, 3.6) == (3.6, True)
    assert member["_height_source"] == "floor_elevation"


def test_variable_height_is_not_replaced_by_an_average():
    evidence = _evidence()
    evidence["variable_height"] = {"min_m": 2.6, "max_m": 2.65,
                                   "source_text": "H2650~2600,2630~2610"}
    member = _foundation(height=2.625, input_evidence=evidence)
    assert ImportPipelineService._resolve_member_height(member, None) == (0.0, True)
    normalized = ExtractionValidationService.normalize_input_evidence(member)
    assert "variable_height" in normalized["unresolved_fields"]
    assert ImportPipelineService._resolve_member_level(normalized, 2.4) == (0.0, "unresolved")


def test_design_and_shop_heights_do_not_mix_with_one_unselected_top():
    evidence = _evidence(value=-.55)
    evidence["dimension_candidates"] = [
        {"basis": "design", "width": .6, "depth": 2.0, "height": 2.0},
        {"basis": "shop", "width": .615, "depth": 2.55, "height": 2.55}]
    normalized = ExtractionValidationService.normalize_input_evidence(_foundation(input_evidence=evidence))
    assert normalized["dimension_candidates"] == evidence["dimension_candidates"]
    assert "dimensions.basis" in normalized["unresolved_fields"]
    assert ImportPipelineService._resolve_member_level(normalized, 2.55) == (0.0, "unresolved")


def test_same_numbers_with_different_level_meanings_are_not_deduplicated():
    a = _foundation(input_evidence=_evidence())
    b = _foundation(input_evidence=_evidence(reference="center"))
    gate = ExtractionValidationService.validate(
        {"members": [a, b], "building_dimensions": {"width": 10, "depth": 10}}, [0, 10], [0, 10])
    assert len(gate.members_data) == 2
    assert any(f.code == "W_DUP_MEMBER_CONFLICT" for f in gate.findings)


@pytest.mark.parametrize("field,value", [("value_m", float("nan")), ("value_m", True)])
def test_nonfinite_or_boolean_evidence_never_becomes_a_coordinate(field, value):
    evidence = _evidence()
    evidence["level"][field] = value
    result = ExtractionValidationService.validate_numeric_input({"members": [_foundation(input_evidence=evidence)]})
    assert result is not None and result.verdict == "REJECT"


async def test_layout_and_tile_schemas_expose_the_same_human_review_candidates():
    service = AIVisionService(api_key=None)
    service.gemini.analyze_with_prompt = AsyncMock(return_value={"success": True, "members": []})
    await service.extract_anchor_layout(b"image", uuid4())
    full = service.gemini.analyze_with_prompt.await_args.kwargs
    await service.extract_anchor_tile(b"tile", {}, {}, uuid4())
    tiled = service.gemini.analyze_with_prompt.await_args.kwargs
    schemas = [call["response_schema"]["properties"]["members"]["items"]["properties"]["input_evidence"]
               for call in (full, tiled)]
    assert schemas[0] == schemas[1]
    assert schemas[0]["properties"]["level"]["properties"]["reference"]["enum"] == ["top", "bottom", "center", "unknown"]
    assert all("天端" in call["system_prompt"] and "構造" in call["system_prompt"] for call in (full, tiled))


async def test_new_ai_import_is_reviewable_and_preserves_raw_and_derived_values(
        async_db_session, test_organization, test_user, monkeypatch):
    project = Project(id=uuid4(), organization_id=test_organization.id, name="合成・入力候補",
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    async_db_session.add_all([project, floor])
    await async_db_session.commit()
    extraction = AIVisionService(api_key=None).mock_extraction()
    extraction["members"] = [
        _foundation(is_anchor=True, input_evidence=_evidence()),
        _foundation(name="C1", type="COL", width=.6, depth=.6, height=None, pos_z=None, relative_x=3),
    ]
    monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: deepcopy(extraction))
    result = await ImportPipelineService.run_import_pipeline(
        async_db_session, project.id, b"", floor.id, use_mock=True, run_calculation=False,
        mode="append", page=1)
    assert result["status"] == "SUCCESS"
    rows = (await async_db_session.execute(select(Member).where(Member.floor_id == floor.id))).scalars().all()
    assert len(rows) == 2 and all(m.needs_review and not m.is_confirmed for m in rows)
    found = next(m for m in rows if m.name == "F1")
    assert found.pos_z == pytest.approx(-1.55)
    assert found.ai_extracted["plan_read"]["pos_z"] == -.35
    assert found.ai_extracted["derived"]["pos_z"] == pytest.approx(-1.55)
    assert found.ai_extracted["input_evidence"]["placement"]["offset_x_m"] == .41
    assert found.ai_extracted["input_review_reason"]
    unknown = next(m for m in rows if m.name == "C1")
    assert unknown.height == 0 and unknown.pos_z == 0
    assert unknown.ai_extracted["plan_read"]["height"] is None
    assert "height" in unknown.ai_extracted["input_evidence"]["unresolved_fields"]
    # 値の契約（読取のハーネス 段 1 の (2)）: 状態は画面の値の出どころと同じ・読めないまま 0 の天端は不明
    sources = {row["id"]: row["sources"] for row in await load_rows(async_db_session, project.id, None)}
    for member in rows:
        saved = member.properties[VALUE_CONTRACT_KEY]["fields"]
        assert {f: c["state"] for f, c in saved.items()} == {f: s["state"] for f, s in sources[str(member.id)].items()}
    assert unknown.properties[VALUE_CONTRACT_KEY]["fields"]["level"]["state"] == "unknown"
    assert "value" not in unknown.properties[VALUE_CONTRACT_KEY]["fields"]["level"]


def test_pdf_embedded_text_is_positioned_and_optional():
    from reportlab.pdfgen import canvas
    stream = BytesIO()
    pdf = canvas.Canvas(stream, pagesize=(200, 100))
    pdf.drawString(20, 70, "F1 H2400")
    pdf.showPage()
    pdf.drawString(20, 70, "OTHER PAGE")
    pdf.save()
    words = ImportPipelineService._extract_pdf_text_evidence(stream.getvalue(), 1)
    assert any(word["text"] == "H2400" for word in words)
    assert not any(word["text"] == "OTHER" for word in words)
    assert all(len(word["bbox_2d"]) == 4 and all(0 <= n <= 1 for n in word["bbox_2d"]) for word in words)
    assert ImportPipelineService._extract_pdf_text_evidence(b"image bytes", 1) == []


async def test_replace_preserves_human_edits_after_confirmation_is_revoked(
        async_db_session, test_organization, test_user, monkeypatch):
    project = Project(id=uuid4(), organization_id=test_organization.id, name="合成・人の補正保護",
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    edited = Member(id=uuid4(), floor_id=floor.id, name="人が直したF1", type="FND",
                    width=2.7, depth=2.3, height=2.4, pos_x=.41, pos_y=.125, pos_z=-1.55,
                    is_confirmed=False, properties={"human_modified": True}, formwork_area=24)
    disposable = Member(id=uuid4(), floor_id=floor.id, name="未確認の旧抽出", type="FND",
                        width=1, depth=1, height=1, is_confirmed=False)
    async_db_session.add_all([project, floor, edited, disposable])
    await async_db_session.commit()
    extraction = AIVisionService(api_key=None).mock_extraction()
    extraction["members"] = [_foundation(is_anchor=True, input_evidence=_evidence())]
    monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: deepcopy(extraction))
    result = await ImportPipelineService.run_import_pipeline(
        async_db_session, project.id, b"", floor.id, use_mock=True, run_calculation=False, mode="replace")
    assert result["status"] == "SUCCESS"
    floor_id = floor.id
    async_db_session.expire_all()
    rows = (await async_db_session.execute(select(Member).where(Member.floor_id == floor_id))).scalars().all()
    assert {m.name for m in rows} == {"人が直したF1", "F1"}
    retained = next(m for m in rows if m.name == "人が直したF1")
    assert (retained.pos_x, retained.pos_y, retained.pos_z, retained.formwork_area) == (.41, .125, -1.55, 24)
    assert retained.properties == {"human_modified": True} and not retained.is_confirmed


def test_tiled_meaning_conflicts_keep_both_evidence_candidates():
    from src.services.image_tiling_service import ImageTilingService
    from src.services.tiled_extraction_service import TiledExtractionService
    context = {"building_dimensions": {"width": 10, "depth": 8,
        "grid_labels_x": [{"label": "X1", "position": 0}, {"label": "X2", "position": 10}],
        "grid_labels_y": [{"label": "Y1", "position": 0}, {"label": "Y2", "position": 8}]}}
    tiles = ImageTilingService(tile_size=400, overlap=100, max_tiles=12).plan((700, 400))
    first = _foundation(grid_x="X1", grid_y="Y1", bbox_2d=[.78, .2, .9, .3], input_evidence=_evidence())
    second = _foundation(grid_x="X1", grid_y="Y1", bbox_2d=[.03, .2, .15, .3],
                         input_evidence=_evidence(reference="center"))
    result = TiledExtractionService.merge_tile_results(context, [
        (tiles[0], {"success": True, "members": [first]}),
        (tiles[1], {"success": True, "members": [second]}),
    ])
    assert result.success and len(result.members) == 1
    member = result.members[0]
    assert {c["level"]["reference"] for c in member["_input_evidence_alternatives"]} == {"top", "center"}
    assert "tile.input_evidence" in member["input_evidence"]["unresolved_fields"]
    assert ImportPipelineService._resolve_member_level(member["input_evidence"], 2.4) == (0.0, "unresolved")


@pytest.mark.parametrize("pagesize", [(200, 200), (300, 200), (200, 300)])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_pdf_word_box_matches_the_rendered_page_rotation(rotation, pagesize):
    """文字の枠は、AI へ渡す画像（回転を反映して描いた頁）と同じ向き・同じ縮尺で返ること。

    正方形でない頁を 90・270 度回して持つ PDF（A3 横の図面で普通にある）で、幅と高さを
    取り違えると位置がずれ、頁の端の文字が欠ける。端に置いた文字まで全部返ることを確かめる。
    """
    from pdf2image import convert_from_bytes
    from reportlab.pdfgen import canvas
    stream = BytesIO()
    pdf = canvas.Canvas(stream, pagesize=pagesize)
    pdf.setPageRotation(rotation)
    # reportlab は 90・270 度の時に用紙の幅と高さを入れ替えて持つ。文字はその枠の中（回す前の座標）に置く
    box = pagesize if rotation % 180 == 0 else pagesize[::-1]
    marks = {"H2400": (40, 100), "XA1": (box[0] - 40, box[1] - 30), "YA7": (10, 12)}
    for text, (x, y) in marks.items():
        pdf.drawString(x, y, text)
    pdf.save()
    data = stream.getvalue()
    words = {w["text"]: w for w in ImportPipelineService._extract_pdf_text_evidence(data, 1)}
    assert set(marks) <= set(words)
    image = convert_from_bytes(data, dpi=72, first_page=1, last_page=1)[0].convert("L")
    for text in marks:
        box = words[text]["bbox_2d"]
        assert all(0 <= n <= 1 for n in box)
        bbox = [int(n * (image.width if i % 2 == 0 else image.height)) for i, n in enumerate(box)]
        assert image.crop(tuple(bbox)).getextrema()[0] < 100, text


def test_pdf_words_with_a_broken_box_are_handed_back_when_asked(monkeypatch):
    """位置の枠が壊れた語（面積 0・範囲外）は一覧に入れず、入れ物を渡された時だけそこへ残す（黙って捨てない・C0 (3)）"""
    from reportlab.pdfgen import canvas
    stream = BytesIO()
    pdf = canvas.Canvas(stream, pagesize=(200, 100))
    pdf.drawString(20, 70, "G1 B1")
    pdf.save()
    original = ImportPipelineService._normalize_bbox
    calls = iter([None, "keep"])

    def broken_first(value):
        return None if next(calls, "keep") is None else original(value)
    monkeypatch.setattr(ImportPipelineService, "_normalize_bbox", staticmethod(broken_first))
    dropped: list = []
    words = ImportPipelineService._extract_pdf_text_evidence(stream.getvalue(), 1, True, dropped)
    assert [w["text"] for w in words] == ["B1"] and dropped == [{"text": "G1"}]
    calls = iter([None, "keep"])
    assert [w["text"] for w in ImportPipelineService._extract_pdf_text_evidence(stream.getvalue(), 1, True)] == ["B1"]


def test_pdf_text_timeout_preserves_image_only_import(monkeypatch):
    import subprocess
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("pdftotext", 8)
    monkeypatch.setattr(subprocess, "run", timeout)
    assert ImportPipelineService._extract_pdf_text_evidence(b"%PDF-synthetic", 1) == []


def test_ai_properties_cannot_claim_human_confirmation_or_edit_ownership():
    assert ImportPipelineService._normalize_properties({
        "count": 2, "human_modified": True, "input_review": {"status": "reviewed"},
    }) == {"count": 2}


def test_level_cannot_use_a_height_different_from_its_evidence_candidate():
    assert ImportPipelineService._resolve_member_level(_evidence(), 3.0) == (0.0, "unresolved")


def test_finite_level_inputs_cannot_overflow_into_a_saved_center():
    evidence = _evidence(value=-1e308)
    evidence["dimension_candidates"][0]["height"] = 1.7e308
    assert ImportPipelineService._resolve_member_level(evidence, 1.7e308) == (0.0, "unresolved")
