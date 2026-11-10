"""Page review is distinct from AI classification and numeric calculation."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.services.drawing_coverage_review import (
    apply_coverage_completion,
    build_drawing_coverage,
    validate_page_reviews,
)


def project():
    return SimpleNamespace(id=uuid4(), settings={}, quantity_basis="design")


def drawing(pages=2, **changes):
    data = dict(
        id=uuid4(),
        filename="synthetic.pdf",
        content_sha256="a" * 64,
        page_count=pages,
        page_roles=None,
    )
    data.update(changes)
    return SimpleNamespace(**data)


def save_review(p, coverage, entries=None, checked=True):
    entries = entries or [
        dict(
            drawing_id=row["drawing_id"], page=row["page"], status="reviewed", note="原図全域と照合"
        )
        for row in coverage["pages"]
    ]
    valid = validate_page_reviews(coverage, entries, checked=checked, note="合成範囲を全頁照合")
    p.settings = {
        "drawing_coverage_review": {
            "version": 2,
            "source_fingerprint": coverage["source_fingerprint"],
            "pages": valid,
            "checked": checked,
            "note": "合成範囲を全頁照合",
            "reviewed_by": "test",
            "reviewed_at": "test",
        }
    }


def completion():
    return dict(status="complete", calculated_count=1, excluded_count=0, unconfirmed_count=0)


def test_three_pdf_inventory_is_unreviewed_even_when_ai_classified():
    p = project()
    drawings = [drawing(2), drawing(1), drawing(3)]
    drawings[0].page_roles = [
        {"page": 1, "role": "FLOOR_PLAN", "ok": True},
        {"page": 2, "role": "DETAIL", "ok": False, "error": "判読失敗"},
    ]
    result = build_drawing_coverage(p, drawings, [])
    assert len(result["pages"]) == 6
    assert len({(r["drawing_id"], r["page"]) for r in result["pages"]}) == 6
    assert result["summary"]["pending_page_count"] == 5
    assert result["summary"]["failed_page_count"] == 1
    assert not result["is_confirmed"]
    data = apply_coverage_completion(completion(), result)
    assert data["status"] == "partial" and data["calculated_count"] == 1
    assert data["unconfirmed_count"] == 0  # page counts are not member counts


def test_manual_project_without_drawings_keeps_existing_contract():
    result = build_drawing_coverage(project(), [], [])
    assert not result["required"] and result["is_confirmed"]
    assert apply_coverage_completion(completion(), result) == completion()


def test_review_and_reasoned_exclusion_are_both_explicit():
    p, d = project(), drawing()
    initial = build_drawing_coverage(p, [d], [])
    entries = [
        dict(drawing_id=str(d.id), page=1, status="reviewed", note="全域照合"),
        dict(drawing_id=str(d.id), page=2, status="excluded", note="表紙。数量対象の記載なし"),
    ]
    save_review(p, initial, entries)
    result = build_drawing_coverage(p, [d], [])
    assert result["is_confirmed"]
    assert result["summary"]["excluded_page_count"] == 1
    assert result["summary"]["reviewed_page_count"] == 1
    assert apply_coverage_completion(completion(), result)["status"] == "complete"
    assert result["fingerprint"] != initial["fingerprint"]


@pytest.mark.parametrize("status", ["reviewed", "excluded", "failed"])
def test_page_reason_is_required(status):
    p, d = project(), drawing(1)
    coverage = build_drawing_coverage(p, [d], [])
    with pytest.raises(ValueError):
        validate_page_reviews(
            coverage,
            [dict(drawing_id=str(d.id), page=1, status=status, note=" ")],
            checked=False,
            note="",
        )


@pytest.mark.parametrize("change", ["missing", "duplicate", "foreign", "outside", "boolean_page"])
def test_invalid_page_inventory_cannot_be_saved(change):
    p, d = project(), drawing(1)
    coverage = build_drawing_coverage(p, [d], [])
    entries = [dict(drawing_id=str(d.id), page=1, status="reviewed", note="確認")]
    if change == "missing":
        entries = []
    elif change == "duplicate":
        entries *= 2
    elif change == "foreign":
        entries[0]["drawing_id"] = str(uuid4())
    elif change == "outside":
        entries[0]["page"] = 2
    else:
        entries[0]["page"] = True
    with pytest.raises(ValueError):
        validate_page_reviews(coverage, entries, checked=True, note="確認")


def test_draft_can_remain_failed_but_cannot_claim_confirmed():
    p, d = project(), drawing(1)
    coverage = build_drawing_coverage(p, [d], [])
    entries = [dict(drawing_id=str(d.id), page=1, status="failed", note="文字が読めない")]
    save_review(p, coverage, entries, checked=False)
    result = build_drawing_coverage(p, [d], [])
    assert not result["is_confirmed"] and result["summary"]["failed_page_count"] == 1
    with pytest.raises(ValueError):
        validate_page_reviews(result, entries, checked=True, note="全体確認")


@pytest.mark.parametrize("change", ["hash", "count", "roles", "basis"])
def test_source_changes_invalidate_review(change):
    p, d = project(), drawing(1)
    save_review(p, build_drawing_coverage(p, [d], []))
    assert build_drawing_coverage(p, [d], [])["is_confirmed"]
    if change == "hash":
        d.content_sha256 = "b" * 64
    elif change == "count":
        d.page_count = 2
    elif change == "roles":
        d.page_roles = [{"page": 1, "role": "SECTION", "ok": True}]
    else:
        p.quantity_basis = "shop"
    result = build_drawing_coverage(p, [d], [])
    assert result["review_state"] == "stale" and not result["is_confirmed"]


@pytest.mark.parametrize(
    "changes", [{"page_count": None}, {"page_count": 0}, {"content_sha256": None}]
)
def test_unknown_inventory_or_content_identity_cannot_be_confirmed(changes):
    p, d = project(), drawing(**changes)
    result = build_drawing_coverage(p, [d], [])
    assert result["issues"] and not result["is_confirmed"]
    with pytest.raises(ValueError):
        save_review(p, result)


def test_legacy_and_approved_records_are_not_rewritten_or_upgraded():
    p, d = project(), drawing(1)
    p.settings = {
        "status": "approved",
        "drawing_coverage_review": {
            "version": 1,
            "fingerprint": "legacy",
            "note": "旧全体確認",
            "reviewed_by": "owner",
        },
    }
    before = deepcopy(p.settings)
    result = build_drawing_coverage(p, [d], [])
    assert result["review_state"] == "legacy" and not result["is_confirmed"]
    assert p.settings == before
    assert any("旧" in issue for issue in result["issues"])


@pytest.mark.parametrize(
    "roles", [[{"page": [], "ok": False}], [{"page": True, "ok": False}], [None, "bad"]]
)
def test_malformed_ai_classification_cannot_invent_review(roles):
    result = build_drawing_coverage(project(), [drawing(1, page_roles=roles)], [])
    assert not result["is_confirmed"]
    assert result["summary"]["pending_page_count"] == 1


def test_saved_draft_with_all_pages_reviewed_still_requires_global_check():
    p, d = project(), drawing(1)
    save_review(p, build_drawing_coverage(p, [d], []), checked=False)
    result = build_drawing_coverage(p, [d], [])
    assert result["summary"]["unresolved_page_count"] == 0
    assert not result["is_confirmed"]
    assert "全体照合" in " ".join(result["issues"])


def test_legacy_approved_report_stays_draft_and_pdf_notice_is_within_page():
    import subprocess
    from xml.etree import ElementTree

    from src.services.export_notice import report_notice
    from src.services.export_service import ExportService

    p, d = project(), drawing(3)
    p.settings = {"status": "approved", "drawing_coverage_review": {"version": 1, "checked": True}}
    data = {
        "report_status": "approved",
        "completion": apply_coverage_completion(completion(), build_drawing_coverage(p, [d], [])),
        "details": [],
        "total_formwork_area": 4.0,
        "total_concrete_volume": 0.001,
    }
    notice = report_notice(data)
    assert notice["is_draft"] and notice["is_partial"]
    assert "図面未確認 3頁" in notice["notice"] and "旧方式" in notice["notice"]
    rendered = subprocess.run(["pdftotext", "-bbox-layout", "-", "-"],
        input=ExportService.export_pdf(data).getvalue(), capture_output=True, check=True).stdout
    document = ElementTree.fromstring(rendered)
    ns = "{http://www.w3.org/1999/xhtml}"
    pages = document.findall(f".//{ns}page")
    assert pages
    text = "".join(word.text or "" for word in document.iter(f"{ns}word"))
    assert "旧方式" in text and "数量は変更していません" in text
    assert "0.001" in text
    for page in pages:
        blocks = page.findall(f".//{ns}block")
        assert blocks
        for block in blocks:
            x0, y0, x1, y1 = (float(block.attrib[name]) for name in ("xMin", "yMin", "xMax", "yMax"))
            assert 0 <= x0 < x1 <= float(page.attrib["width"])
            assert 0 <= y0 < y1 <= float(page.attrib["height"])


@pytest.mark.parametrize("source_page", [None, 0, 3, True])
def test_members_with_invalid_source_page_cannot_be_hidden_by_exclusion(source_page):
    p, d = project(), drawing(2)
    m = SimpleNamespace(
        id=uuid4(),
        floor_id=uuid4(),
        type="COL",
        name="synthetic",
        pos_x=0,
        pos_y=0,
        pos_z=0,
        width=1,
        depth=1,
        height=1,
        is_deleted=False,
        source_drawing_id=d.id,
        source_page=source_page,
        source_bbox=None,
    )
    coverage = build_drawing_coverage(p, [d], [m])
    assert coverage["invalid_source_count"] == coverage["unassigned_count"] == 1
    entries = [
        dict(drawing_id=row["drawing_id"], page=row["page"], status="excluded", note="表紙")
        for row in coverage["pages"]
    ]
    with pytest.raises(ValueError):
        validate_page_reviews(coverage, entries, checked=True, note="全体確認")


def test_deleting_last_drawing_cannot_erase_review_requirement():
    p, d = project(), drawing(1)
    save_review(p, build_drawing_coverage(p, [d], []))
    result = build_drawing_coverage(p, [], [])
    assert result["required"] and not result["is_confirmed"]
    assert result["review_state"] == "stale" and result["inventory_issues"]
    assert apply_coverage_completion(completion(), result)["status"] == "partial"
    with pytest.raises(ValueError):
        validate_page_reviews(result, [], checked=True, note="図面なし")


def test_legacy_ai_provenance_without_any_drawing_is_not_manual_completion():
    p = project()
    m = SimpleNamespace(
        id=uuid4(),
        floor_id=uuid4(),
        type="COL",
        name="synthetic",
        pos_x=0,
        pos_y=0,
        pos_z=0,
        width=1,
        depth=1,
        height=1,
        is_deleted=False,
        source_drawing_id=None,
        source_page=None,
        source_bbox=None,
        ai_extracted={"width": 1.0},
    )
    result = build_drawing_coverage(p, [], [m])
    assert result["required"] and not result["is_confirmed"]
    assert result["invalid_source_count"] == 1
    assert apply_coverage_completion(completion(), result)["status"] == "partial"
