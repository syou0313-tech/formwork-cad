"""W5 acceptance contract (work order and reading harness stage 2).

Entry point names and transport dictionaries are provisional. Wire these tests to
the product's actual entry points during implementation. The reader doubles supply
observations only. Classification, routing, geometry and adoption belong to the product.
"""

from importlib import import_module
from io import BytesIO

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas


class W5EntryPointMissing(AssertionError):
    """An expected W5 entry point has yet to be implemented."""


# Entry points that exist in the product. Others still resolve to the provisional
# module and stay strict expected failures until their W5 step lands.
IMPLEMENTED = {
    "detect_figures": "src.services.reading.figures",  # W5 (3), 2026-11-28
    "crop_pixel_to_page": "src.services.reading.figure_reading",  # W5 (5), 2026-11-28
    "read_section": "src.services.reading.figure_reading",  # W5 (5), 2026-11-28
}
# Entry points that exist for some steps only. Tests still marked pending keep
# failing as "missing" until their own step lands (strict, as before).
PARTIAL = {
    "read_document": "src.services.reading.sections",  # W5 (5) embedded sections and (6) standalone pages, 2026-11-28
}


def _pending(item):
    return pytest.mark.xfail(
        strict=True, raises=W5EntryPointMissing, reason="W5: production entry point pending"
    )(item)


@pytest.fixture
def w5_entry(request):
    pending = request.node.get_closest_marker("xfail") is not None

    def entry(name):
        if name in PARTIAL and pending:
            raise W5EntryPointMissing(f"{PARTIAL[name]}.{name} for this W5 step")
        module = PARTIAL.get(name) or IMPLEMENTED.get(name, "src.services.drawing_reading")
        try:
            service = import_module(module)
        except ModuleNotFoundError as exc:
            if exc.name != module:
                raise
            service = None

        # Leave the check in the test body so pytest attributes the expected
        # failure to the contract under test, rather than fixture setup.
        function = getattr(service, name, None)
        if function is None:
            raise W5EntryPointMissing(f"{module}.{name}")
        return function

    return entry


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
@_pending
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
    w5_entry, filename, title, kind, send, split, detect, questions, evidence
):
    registration = w5_entry("prepare_registration")(filename, make_pdf(title))
    assert registration["recommended_kind"] == kind
    policy = registration["workflow"]
    assert (policy["send_to_ai"], policy["classify_pages"], policy["detect_figures"]) == (
        send, split, detect
    )
    assert (policy["question_set"], policy["evidence_use"]) == (questions, evidence)
    assert {"photograph", "other", "unknown"} <= set(registration["available_kinds"])


@_pending
def test_registration_keeps_human_choice_and_forbids_visual_reader(w5_entry):
    def forbidden_reader(**request):
        pytest.fail("読ませないと指定した資料が読取担当に渡った")

    result = w5_entry("read_document")(
        make_pdf("基礎伏図"), filename="構造図.pdf", material_kind="architectural",
        allow_ai=False, visual_reader=forbidden_reader,
    )
    assert result["material_kind"] == "architectural"
    assert result["allow_ai"] is False
    assert any(q["page"] == 1 and q["suggested_kind"] == "structural" for q in result["questions"])


# (2) Account for every page of one mixed PDF, including the unknown page.
@_pending
def test_all_pages_have_a_role_and_destination(w5_entry):
    titles = (
        "基礎伏図", "A-A断面図", "X1軸組図", "基礎詳細図", "部材符号表",
        "特記仕様書", "凡例", "意匠平面図", "参考資料",
    )
    expected_roles = (
        "plan", "section", "elevation", "detail", "schedule",
        "specification", "legend", "architectural", "other",
    )
    ledger = w5_entry("classify_document_pages")(make_pdf(*titles), material_kind="structural")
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


def test_detects_separate_figures_and_matches_positioned_titles(w5_entry, framed_plan):
    pdf, figures = framed_plan
    detected = w5_entry("detect_figures")(pdf, page=1)
    assert len(detected) == len(figures)
    by_title = {figure["title"]: figure for figure in detected}
    for role, title, bbox in figures:
        assert by_title[title]["kind"] == role
        assert by_title[title]["bbox"] == pytest.approx(bbox, abs=2)
        assert by_title[title]["title_source"] == "pdf_text"


# (4) Inspect the requests actually sent down both reading paths and the
# resulting provenance. A shared structured block avoids prompt wording tests.
@_pending
@pytest.mark.parametrize("path", ["whole_page", "tiled"])
def test_shared_knowledge_reaches_both_readers_and_is_versioned(w5_entry, framed_plan, path):
    requests = []

    def reader(**request):
        requests.append(request)
        return []

    pdf, _ = framed_plan
    result = w5_entry("read_document")(pdf, reading_path=path, visual_reader=reader)
    knowledge = import_module("src.services.reading.knowledge")  # W5 (4), 2026-11-28
    assert requests
    assert result["readings"]
    assert all(reading["knowledge_version"] == knowledge.VERSION for reading in result["readings"])
    for request in requests:
        assert request["knowledge"] == knowledge.COMMON_KNOWLEDGE
        assert request["knowledge_version"] == knowledge.VERSION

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
def test_crop_pixel_coordinates_return_to_original_page(w5_entry, local, expected):
    to_page = w5_entry("crop_pixel_to_page")
    assert to_page(local, crop_origin=(280, 15), render_scale=2) == pytest.approx(expected)


def test_embedded_section_enumerates_then_measures_and_retains_unresolved_shape(w5_entry):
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

    result = w5_entry("read_section")(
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


def test_read_document_routes_embedded_section(w5_entry, framed_plan):
    requests = []

    def reader(**request):
        requests.append(request)
        return []

    pdf, _ = framed_plan
    w5_entry("read_document")(pdf, visual_reader=reader)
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
def test_standalone_drawing_reaches_figure_reader(w5_entry, title, role):
    requests = []

    def reader(**request):
        requests.append(request)
        return []

    w5_entry("read_document")(make_pdf(title), visual_reader=reader)
    assert any(
        request["page"] == 1 and request["figure_kind"] == role and request["image"]
        for request in requests
    )


# (7) Require actionable instructions to reach the readers. Existing watches
# remain independently covered by their own tests.
@_pending
@pytest.mark.parametrize("path", ["whole_page", "tiled"])
def test_watch_lessons_are_delivered_to_the_reader(w5_entry, framed_plan, path):
    requests = []

    def reader(**request):
        requests.append(request)
        return []

    pdf, _ = framed_plan
    w5_entry("read_document")(pdf, reading_path=path, visual_reader=reader)
    assert requests
    for request in requests:
        lessons = request["knowledge"]["watch_lessons"]
        for key, concepts in {
            "embedded_sections": ("断面", "腰壁", "立上り"),
            "beam_depth_sum": ("せい", "和"),
            "footing_dimensions": ("独立基礎", "縦", "横"),
            "foundation_columns": ("鉄骨", "基礎柱"),
        }.items():
            assert all(concept in lessons[key] for concept in concepts), key
