"""保存値・出所・計算範囲を独立に指定して照合表の取扱いを確かめる。"""
from src.services.takeoff_review import build_takeoff_review


def _review(inputs, details, outside=(), pages=()):
    return build_takeoff_review(
        [("F1", "1階"), ("F2", "2階")], inputs,
        {"details": details, "work_zone": {"outside_ids": list(outside)}},
        {"pages": pages, "summary": {"unresolved_page_count": 0}, "inventory_issues": []},
        stale=False,
    )


def _detail(mid, area, volume, status="calculated"):
    return dict(id=mid, calculation_status=status, formwork_area=area, concrete_volume=volume,
                input_status={"confirmation_required": True, "is_confirmed": status == "calculated"})


def test_zone_outside_unconfirmed_and_zero_are_distinct():
    result = _review([dict(id="a", floor_id="F1"), dict(id="b", floor_id="F1"),
                      dict(id="c", floor_id="F2"), dict(id="d", floor_id="F2")],
                     [_detail("a", 0, 0), _detail("c", .1, .002, "provisional"), _detail("d", .2, .001)], ["b"])
    first, second = result["sources"]
    assert first["outside"] == first["counted"] == 1
    assert first["area"] == first["volume"] == 0 and first["source_id"] is None
    assert second["area"] == .3 and second["volume"] == .003
    assert second["provisional"] == second["unconfirmed"] == 1
    assert result["totals"]["area"] == .3 and result["totals"]["counted"] == 3


def test_moved_column_belongs_to_one_floor_and_replaced_page_is_flagged():
    ai = {"plan_floor_id": "F1", "reading_observation": {"source": {"content_sha256": "a"*64}}}
    result = _review([dict(id="c", floor_id="F2", source_drawing_id="D", source_page=1, ai_extracted=ai,
                           calculation_stale_at="then")], [_detail("c", 3, .2)],
                     pages=[dict(drawing_id="D", filename="plan", page=1, content_sha256="b"*64,
                                 status="pending", member_count=1)])
    first, second = result["sources"]
    assert first["area"] is None and second["area"] == result["totals"]["area"] == 3
    assert second["moved"] and "変わって" in second["note"] and result["stale"]


def test_missing_page_number_never_borrows_a_reviewed_first_page():
    result = _review([dict(id="c", floor_id="F1", source_drawing_id="D", source_page=None)],
                     [_detail("c", 1, 1)], pages=[dict(drawing_id="D", filename="plan", page=1,
                                                       status="reviewed", member_count=0)])
    row = result["sources"][0]
    assert row["filename"] == "plan" and row["page_status"] is row["page"] is None
    assert "特定できません" in row["note"] and len(result["empty_pages"]) == 1
