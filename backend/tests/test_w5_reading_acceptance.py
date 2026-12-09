"""W5 acceptance contract (work order and reading harness stage 2).

The reader doubles supply observations only. Classification, routing, geometry and adoption belong to the product.
"""

from uuid import uuid4
from io import BytesIO

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas


# Call the services used by saved drawings and by the section import worker.
from src.services.reading.figure_reading import crop_pixel_to_page, read_section
from src.services.reading.figures import detect_figures
from src.services.reading.material_plan import prepare_registration
from src.services.reading.sections import read_document


def draw_title(page, x, y, title):
    font = "HeiseiMin-W3"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    page.setFont(font, 12)
    page.drawString(x, y, title)


def make_pdf(*titles):
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=(400, 300), bottomup=0)
    for title in titles:
        draw_title(page, 25, 25, title)
        page.showPage()
    page.save()
    return stream.getvalue()


# (1) Registration, overridable recommendation and routing policy.
@pytest.mark.parametrize(
    "filename,title,kind,send,split,detect,questions,evidence",
    [
        ("sheet.pdf", "基礎伏図", "structural", True, True, True, "structural", "member"),
        ("sheet.pdf", "意匠平面図", "architectural", True, True, True, "architectural", "member"),
        ("設備図.pdf", "配管経路", "mechanical", True, True, True, "mechanical", "member"),
        ("sheet.pdf", "特記仕様書", "specification", True, False, False, "specification", "verbatim"),
        ("仕上表.pdf", "室内仕上", "finish_schedule", True, False, False, "finish", "verbatim"),
        ("sheet.pdf", "質疑回答書", "clarification", True, False, False, "clarification", "conflict"),
        ("内訳書.pdf", "工事項目", "estimate", False, False, False, None, "comparison_only"),
        ("sheet.pdf", "数量表", "quantity_schedule", False, False, False, None, "comparison_only"),
        ("sheet.pdf", "参考資料", "unknown", False, False, False, None, "local_text"),
    ],
)
def test_material_recommendation_and_workflow(
    filename, title, kind, send, split, detect, questions, evidence
):
    registration = prepare_registration(filename, make_pdf(title))
    assert registration["recommended_kind"] == kind
    policy = registration["workflow"]
    assert (policy["send_to_ai"], policy["classify_pages"], policy["detect_figures"]) == (
        send, split, detect
    )
    assert (policy["question_set"], policy["evidence_use"]) == (questions, evidence)
    assert {"photograph", "other", "unknown"} <= set(registration["available_kinds"])


def test_registration_keeps_human_choice_and_forbids_visual_reader():
    def forbidden_reader(**request):
        pytest.fail("読ませないと指定した資料が読取担当に渡った")

    result = read_document(
        make_pdf("基礎伏図"), filename="構造図.pdf", material_kind="architectural",
        allow_ai=False, visual_reader=forbidden_reader,
    )
    assert result["material_kind"] == "architectural"
    assert result["allow_ai"] is False
    assert any(q["page"] == 1 and q["suggested_kind"] == "structural" for q in result["questions"])


def test_comparison_only_and_unknown_documents_do_not_go_to_visual_reader():
    def forbidden_reader(**request):
        pytest.fail("比較用または判定できない資料を画像読取に渡しました")

    comparison = read_document(make_pdf("数量表"), filename="sheet.pdf", allow_ai=True, visual_reader=forbidden_reader)
    assert not comparison["allow_ai"] and comparison["workflow"]["evidence_use"] == "comparison_only"
    mixed = read_document(make_pdf("基礎伏図", "意匠平面図", "参考資料"), filename="sheet.pdf",
                          allow_ai=True, visual_reader=forbidden_reader)
    assert mixed["material_kind"] == "unknown"
    assert set(mixed["pages"]) == {"1", "2", "3"} and not mixed["allow_ai"]


# (2) Account for every page of one mixed PDF, including the unknown page.
def test_all_pages_have_a_role_and_destination():
    titles = (
        "基礎伏図", "A-A断面図", "X1軸組図", "基礎詳細図", "部材符号表",
        "特記仕様書", "凡例", "意匠平面図", "参考資料",
    )
    expected_roles = (
        "plan", "section", "elevation", "detail", "schedule",
        "specification", "legend", "architectural", "other",
    )
    ledger = prepare_registration("sheet.pdf", make_pdf(*titles), material_kind="structural")["pages"]
    assert sorted((row["page"], row["role"]) for row in ledger) == list(
        enumerate(expected_roles, start=1)
    )
    destinations = {row["role"]: row["destination"] for row in ledger}
    assert all(destinations.values())
    assert len({destinations[role] for role in ("plan", "schedule", "other")}) == 3
    assert next(row for row in ledger if row["page"] == 9)["reason"]


# (3) Fixture page contains three separate frames with positional PDF text.
@pytest.fixture
def framed_plan():
    figures = (
        ("plan", "基礎伏図", (20, 15, 260, 270)),
        ("section", "A-A断面図", (280, 15, 470, 125)),
        ("legend", "凡例", (280, 155, 470, 270)),
    )
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=(500, 300), bottomup=0)
    for _, title, (left, top, right, bottom) in figures:
        page.rect(left, top, right - left, bottom - top)
        draw_title(page, left + 8, top + 18, title)
    page.save()
    return stream.getvalue(), figures


def test_detects_separate_figures_and_matches_positioned_titles(framed_plan):
    pdf, figures = framed_plan
    detected = detect_figures(pdf, page=1)
    assert len(detected) == len(figures)
    by_title = {figure["title"]: figure for figure in detected}
    for role, title, bbox in figures:
        assert by_title[title]["kind"] == role
        assert by_title[title]["bbox"] == pytest.approx(bbox, abs=2)
        assert by_title[title]["title_source"] == "pdf_text"


# (4) Inspect the requests actually sent down both reading paths and the
# resulting provenance. A shared structured block avoids prompt wording tests.
@pytest.fixture
async def observed_plan_requests(request):
    """Exercise the real provider boundary. The synthetic drawing supplies all reported grid values."""
    from src.services.ai_vision_service import AIVisionService
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.tiled_extraction_service import TiledExtractionService

    stream = BytesIO()
    drawing = canvas.Canvas(stream, pagesize=(500, 300), bottomup=0)
    draw_title(drawing, 25, 25, "基礎伏図")
    drawing.rect(60, 70, 240, 120)
    for x, y, label in [(60, 62, "X1"), (300, 62, "X2"), (35, 70, "Y1"), (35, 190, "Y2"),
                        (150, 55, "4.00 m"), (10, 132, "2.00 m")]:
        drawing.drawString(x, y, label)
    drawing.drawString(68, 90, "C1 0.60 x 0.60 x 3.00 m")
    drawing.setFillColorRGB(1, 0, 0)
    drawing.rect(55, 65, 10, 10, stroke=0, fill=1)
    drawing.save()
    image = DrawingPreprocessService.pdf_page_to_png_bytes(stream.getvalue(), page=1, dpi=72)
    sent = []

    class ObserveProvider:
        async def analyze_with_prompt(self, **call):
            sent.append(call)
            from PIL import Image, ImageChops

            # The marked column only belongs to a tile containing its red symbol.
            with Image.open(BytesIO(call["image_data"])) as crop:
                red, green, _ = crop.convert("RGB").split()
                bbox = ImageChops.subtract(red, green).point(lambda v: 255 if v > 200 else 0).getbbox()
                width, height = crop.size
            members = []
            if bbox:
                members.append({"type": "COL", "name": "C1", "grid_x": "X1", "grid_y": "Y1",
                                "width": 0.6, "depth": 0.6, "height": 3.0,
                                "bbox_2d": [bbox[0] / width, bbox[1] / height, bbox[2] / width, bbox[3] / height]})
            return {"success": True, "page_type": "FLOOR_PLAN", "members": members,
                    "building_dimensions": {"width": 4.0, "depth": 2.0,
                        "grid_labels_x": [{"label": "X1", "position": 0.0}, {"label": "X2", "position": 4.0}],
                        "grid_labels_y": [{"label": "Y1", "position": 0.0}, {"label": "Y2", "position": 2.0}]}}

    vision = AIVisionService(api_key=None)
    vision.gemini = ObserveProvider()
    if request.param == "whole_page":
        result = await vision.extract_anchor_layout(image, uuid4())
        assert len(sent) == 1
    else:
        tiler = TiledExtractionService(tile_size=320, overlap=64)
        result = await tiler.extract(image, vision, uuid4())
        expected_tiles = tiler.tiler.plan(tiler.tiler.png_size(image))
        assert len(expected_tiles) > 1 and len(sent) == 1 + len(expected_tiles)
    assert result["success"], result.get("error")
    assert [row["name"] for row in result["members"]] == ["C1"]
    assert all(call["image_data"].startswith(b"\x89PNG") for call in sent)
    return sent, vision.reading_knowledge


@pytest.mark.parametrize("observed_plan_requests", ["whole_page", "tiled"], indirect=True)
def test_shared_knowledge_reaches_both_readers_and_is_versioned(observed_plan_requests):
    from src.services.reading import knowledge

    requests, provenance = observed_plan_requests
    assert provenance == knowledge.stamp()
    assert provenance["version"] == knowledge.VERSION
    for request in requests:
        assert knowledge.VERSION in request["system_prompt"]
        assert request["system_prompt"].endswith(knowledge.prompt_block())

    common = knowledge.COMMON_KNOWLEDGE
    assert common["instructions"]
    assert common["drawing_conventions"]
    rules = common["formwork_rules"]
    assert rules["order"] == [
        "footing", "foundation_beam", "column", "girder", "secondary_beam", "slab", "wall"
    ]
    assert {tuple(pair) for pair in rules["always_deduct"]} == {
        ("beam", "slab"), ("foundation_beam", "base_slab"),
        ("same_width_column", "beam"), ("wall_in_wall_structure", "slab"),
    }
    assert rules["other_contact_threshold_m2"] == 1.0
    assert rules["opening_threshold_m2"] == 0.5


# (5) An offset crop rendered at twice the page pixel density.
@pytest.mark.parametrize("local,expected", [((0, 0), (280, 15)), ((64, 40), (312, 35))])
def test_crop_pixel_coordinates_return_to_original_page(local, expected):
    to_page = crop_pixel_to_page
    assert to_page(local, crop_origin=(280, 15), render_scale=2) == pytest.approx(expected)


def test_embedded_section_enumerates_then_measures_and_retains_unresolved_shape():
    requests = []

    def reader(**request):
        requests.append(request)
        if request["stage"] == "enumerate":
            return [{"id": "shape-a"}, {"id": "shape-b"}, {"id": "shape-c"}]
        assert request["stage"] == "measure"
        assert {shape["id"] for shape in request["shapes"]} == {"shape-a", "shape-b", "shape-c"}
        return [
            {
                "id": "shape-a",
                "kind": {"X1": "low_wall", "X2": "upstand"}[request["grid"]],
                "pixel_bbox": (10, 10, 30, 40),
            },
            {"id": "shape-b", "kind": None, "pixel_bbox": (55, 10, 65, 30)},
            {"id": "shape-c", "kind": "upstand", "pixel_bbox": (75, 10, 95, 40)},
        ]

    # Each crop has two supported observations and one without drawing lines.
    # Their widths and heights are 20×30 and 10×20 px, at 5 mm/px (fine enough to assert, ER-DRW-43).
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=(500, 300), bottomup=0)
    for x in (280, 380):
        for left, top, right, bottom in ((10, 10, 30, 40), (55, 10, 65, 30)):
            page.rect(x + left, 15 + top, right - left, bottom - top)
    page.save()
    pdf = stream.getvalue()

    result = read_section(
        pdf, page=1, figure_bbox=(280, 15, 480, 85),
        grid_crops={"X1": (280, 15, 380, 85), "X2": (380, 15, 480, 85)},
        # The crop is rendered at 1 px/pt, so 5 mm per page point is 5 mm per crop pixel.
        mm_per_page_point=5, render_scale=1, visual_reader=reader,
    )
    for grid in ("X1", "X2"):
        steps = [r for r in requests if r["grid"] == grid]
        assert [r["stage"] for r in steps] == ["enumerate", "measure"]
        assert all(r["image"] for r in steps)
    assert len(requests) == 4
    assert len(result["candidates"]) == 2
    for grid, x, kind in [("X1", 280, "low_wall"), ("X2", 380, "upstand")]:
        known, = [item for item in result["candidates"] if item["grid"] == grid]
        assert (known["kind"], known["state"]) == (kind, "derived")
        assert (known["thickness_mm"], known["height_mm"]) == (100, 150)
        assert known["evidence"]["page_bbox"] == (x + 10, 25, x + 30, 55)
        assert known["evidence"]["supporting_lines"]
        unknown, = [
            item for item in result["questions"]
            if item["grid"] == grid and item["shape_id"] == "shape-b"
        ]
        assert (unknown["suggested_thickness_mm"], unknown["suggested_height_mm"]) == (50, 100)
        assert unknown["evidence"]["page"] == 1
        assert unknown["evidence"]["page_bbox"] == (x + 55, 25, x + 65, 45)
        unsupported, = [
            item for item in result["questions"]
            if item["grid"] == grid and item["shape_id"] == "shape-c"
        ]
        assert unsupported["reason"] == "missing_line_support"


def test_read_document_routes_embedded_section(framed_plan):
    requests = []

    def reader(**request):
        requests.append(request)
        return []

    pdf, _ = framed_plan
    read_document(pdf, visual_reader=reader)
    assert any(
        request["page"] == 1 and request["figure_kind"] == "section"
        and request["image"] and request["figure_bbox"] == pytest.approx((280, 15, 470, 125), abs=2)
        for request in requests
    )


# (6) Route standalone pages to figure-specific reading instead of ignoring them.
# Landed 2026-11-28 (W5 (6), part 1: read_document routes section, detail and elevation pages).
@pytest.mark.parametrize(
    "title,role", [("A-A断面図", "section"), ("基礎詳細図", "detail"), ("X1軸組図", "elevation")]
)
def test_standalone_drawing_reaches_figure_reader(title, role):
    requests = []

    def reader(**request):
        requests.append(request)
        return []

    read_document(make_pdf(title), visual_reader=reader)
    assert any(
        request["page"] == 1 and request["figure_kind"] == role and request["image"]
        for request in requests
    )


# (7) Require actionable instructions to reach the readers. Existing watches
# remain independently covered by their own tests.
@pytest.mark.parametrize("observed_plan_requests", ["whole_page", "tiled"], indirect=True)
def test_watch_lessons_are_delivered_to_the_reader(observed_plan_requests):
    from src.services.reading import knowledge

    requests, _ = observed_plan_requests
    for request in requests:
        lessons = knowledge.COMMON_KNOWLEDGE["watch_lessons"]
        for key, concepts in {
            "embedded_sections": ("断面", "腰壁", "立上り"),
            "beam_depth_sum": ("せい", "和"),
            "footing_dimensions": ("独立基礎", "縦", "横"),
            "foundation_columns": ("鉄骨", "基礎柱"),
        }.items():
            assert all(concept in lessons[key] for concept in concepts), key
            assert lessons[key] in request["system_prompt"]


@pytest.mark.asyncio
async def test_saved_drawing_plan_uses_local_file_and_does_not_persist_per_call_choices(
    client, async_db_session, test_user, test_organization, tmp_path, monkeypatch,
):
    import src.services.drawing_service as storage
    from src.core.security import create_access_token
    from src.db.models import Project, Organization
    from src.services.drawing_service import DrawingService

    monkeypatch.setattr(storage, "_upload_root", lambda: str(tmp_path))
    project = Project(id=uuid4(), organization_id=test_organization.id, name="Synthetic project", created_by=test_user.id)
    other_org = Organization(id=uuid4(), name="Synthetic other organization", slug="reading-" + uuid4().hex)
    async_db_session.add_all([project, other_org])
    await async_db_session.flush()
    foreign = Project(id=uuid4(), organization_id=other_org.id, name="Other project", created_by=test_user.id)
    async_db_session.add(foreign)
    await async_db_session.commit()
    drawing = await DrawingService.save_upload(async_db_session, project.id, "構造図.pdf", make_pdf("基礎伏図", "特記仕様書"))
    client.cookies.set("access_token", create_access_token(
        user_id=test_user.id, organization_id=test_organization.id, role=test_user.role,
    ))
    path = f"/api/projects/{project.id}/drawings/{drawing.id}/reading-plan"
    response = await client.get(path, params={"material_kind": "architectural", "allow_ai": "false"})
    assert response.status_code == 200
    result = response.json()
    assert result["recommended_kind_label"] == "構造図"
    assert result["material_kind"] == "architectural" and result["allow_ai"] is False
    assert [row["role"] for row in result["pages"]] == ["plan", "specification"]
    assert all(row["role_label"] and row["destination_label"] for row in result["pages"])
    assert result["questions"][0]["page"] == 1
    default = (await client.get(path)).json()
    assert default["material_kind"] == "structural" and default["allow_ai"]
    assert (await client.get(path, params={"material_kind": "invalid"})).status_code == 422
    assert (await client.get(path.replace(str(project.id), str(foreign.id)))).status_code == 404
