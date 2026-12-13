"""断面の有無、壁の登録、図面上での対応はそれぞれ別に確認する。"""
import pytest

from src.services.watches.core import DEFAULT_THRESHOLDS, summarize
from src.services.watches.drawing_words import SECTION_VIEWS_READER
from src.services.watches.plan_sections import plan_sections, section_reconciliation
from src.services.question_list import _watch_rows

FLOORS = [dict(id=f"f{i}", name=f"{i}階", elevation=3 * i) for i in (1, 2, 3)]
BEAM = dict(id="b1", floor_id="f1", type="FGB", source_drawing_id="d", source_page=1)
WALL = dict(id="wall", floor_id="f1", type="WAL", source_drawing_id="d", source_page=1)
MADE = dict(id="made", floor_id="f1", type="HRW", height=.3, width=9,
            watch_fill=dict(question="plan_sections:d:1", part="section_wall"))
CLUE = dict(kind="low_wall", state="derived", grid="X1", shape_id="s1", evidence=dict(page=1),
            figure_kind="section", figure_title="A-A断面", thickness_mm=120, height_mm=300)
READ = dict(drawing_id="d", page=1, floor_id="f1", status="ok", candidates=[CLUE])
MARK = dict(view="A-A", bbox_2d=[.2, .1, .3, .2])
ENTRY = dict(section_views=["A-A", "B-B"], section_view_boxes=[MARK])
DRAWING = dict(id="d", filename="基礎.pdf", page_count=1, content_sha256="a" * 64,
               page_roles=[dict(role="FLOOR_PLAN", page=1)])


def watch(members=(BEAM,), readings=(READ,), entry=ENTRY, drawing=DRAWING, settings=None):
    records = {"d": dict(section_views_reader=SECTION_VIEWS_READER, pages={"1": entry})}
    args = [drawing], records, list(members), FLOORS, list(readings)
    zero, _ = plan_sections(*args)
    review, _ = section_reconciliation(*args)
    assert len(zero + review) <= 1
    return summarize(zero + review, [], settings, DEFAULT_THRESHOLDS)["suspicions"]


def test_wall_on_another_drawing_does_not_cover_the_section():
    row, = watch([BEAM, dict(WALL, source_drawing_id="another", floor_id="f2")])
    assert row["kind"] == "section_reconciliation" and not row["resolved"]
    assert "別の頁や出所を特定できない壁 1 枚" in row["evidence"]
    assert row["fix"] is None and row["recommended"] is None
    assert row["location"]["section_walls"] == []
    assert row["high_m2"] is None and "X1" in row["details"][0]
    unmapped = set()
    questions = _watch_rows({"suspicions": [row]}, unmapped)
    assert not unmapped and len(questions) == 1


def test_independent_questions_for_pages_with_and_without_a_wall():
    draw = dict(DRAWING, page_count=2, page_roles=[dict(role="FLOOR_PLAN", page=n) for n in (1, 2)])
    rec = {"d": dict(section_views_reader=SECTION_VIEWS_READER, pages={"1": ENTRY, "2": ENTRY})}
    second = dict(BEAM, id="b2", source_page=2)
    args = [draw], rec, [BEAM, second, MADE], FLOORS, [READ]
    assert not plan_sections(*args)[0]
    rows, _ = section_reconciliation(*args)
    assert len({r.key for r in rows}) == 2
    assert "仮に配置した壁 1 枚" in rows[0].evidence and "仮に配置した壁 0 枚" in rows[1].evidence
    assert "X1" in str(rows[0].details) and "X1" not in str(rows[1].details)
    assert [w["member_id"] for w in rows[0].location["section_walls"]] == ["made"]
    assert rows[1].location["section_walls"] == []


def test_review_links_are_unique_and_use_only_the_explicit_page_or_question():
    same = dict(WALL, name="腰壁")
    linked = dict(MADE, name="腰壁", source_drawing_id="d", source_page=1)
    other = dict(same, id="unrelated", source_page=2)
    row, = watch([BEAM, same, linked, other])
    assert row["location"]["section_walls"] == [
        dict(member_id="made", floor_id="f1", name="腰壁", from_question=True),
        dict(member_id="wall", floor_id="f1", name="腰壁", from_question=False),
    ]


@pytest.mark.parametrize("floor", ["f1", "f2", "f3"])
def test_linked_provisional_wall_always_prevents_a_second_creation(floor):
    row, = watch([BEAM, dict(MADE, floor_id=floor)])
    assert row["kind"] == "section_reconciliation" and row["fix"] is None
    assert row["location"]["drawing_id"] == "d" and row["location"]["page"] == 1
    assert row["location"]["source_sha256"] == DRAWING["content_sha256"]
    assert row["location"]["section_view_boxes"] == [MARK]
    assert row["location"]["section_walls"] == [
        dict(member_id="made", floor_id=floor, name="壁", from_question=True),
    ]


def test_members_not_made_and_unread_heading_are_visible_without_an_add_action():
    empty, = watch([])
    assert "階を決められません" in empty["evidence"] and empty["fix"] is None
    assert not empty["location"]["floors"] and not empty["details"]
    unlabelled, = watch(entry={})
    assert unlabelled["kind"] == "section_reconciliation" and unlabelled["fix"] is None
    assert "X1" in str(unlabelled["details"])
    assert watch(entry={}, readings=[]) == []
    assert watch(drawing=dict(DRAWING, page_roles=[])) == []


def test_new_reading_invalidates_only_the_decision_not_an_unchanged_location():
    blank, = watch(readings=[])
    assert blank["recommended"] is None and blank["answer_fingerprint"]
    settings = {"watch_answers": {blank["key"]: dict(answer="none", fingerprint=blank["answer_fingerprint"])}}
    same, = watch(readings=[], settings=settings)
    assert same["resolved"]
    fresh, = watch(settings=settings)
    assert fresh["key"] == blank["key"] and fresh["fingerprint"] == blank["fingerprint"]
    assert fresh["state"] == "stale" and not fresh["resolved"] and fresh["recommended"] == "add"
    assert fresh["answer_fingerprint"] != blank["answer_fingerprint"]
    reread, = watch(readings=[dict(READ, at="later")])
    assert fresh["answer_fingerprint"] == reread["answer_fingerprint"]
    changed, = watch(readings=[dict(READ, candidates=[dict(CLUE, height_mm=500)])])
    assert fresh["answer_fingerprint"] != changed["answer_fingerprint"]


def test_a_wall_change_reopens_the_correspondence_check():
    row, = watch([BEAM, MADE])
    answers = {"watch_answers": {row["key"]: dict(answer="checked", fingerprint=row["fingerprint"])}}
    same, = watch([MADE, BEAM], settings=answers)
    assert same["resolved"] and not same["fix"]
    changed, = watch([BEAM, dict(MADE, height=.7)], settings=answers)
    assert changed["state"] == "stale" and not changed["resolved"]
    removed, = watch([BEAM], settings=answers)
    assert removed["kind"] == "plan_sections" and not removed["resolved"]


@pytest.mark.parametrize("key,value", [
    ("kind", "parapet"), ("state", "provisional"), ("figure_kind", "detail"),
    ("figure_title", "D-D断面"), ("grid", None), ("evidence", {"page": 3}),
])
def test_unrelated_or_provisional_shapes_never_recommend_add(key, value):
    row, = watch(readings=[dict(READ, candidates=[{**CLUE, key: value}])])
    assert row["recommended"] is None


def test_other_floor_and_omitted_only_do_not_recommend_add():
    other, = watch(readings=[dict(READ, floor_id="f2")])
    assert other["recommended"] is None and not other["details"] and "転用していません" in other["evidence"]
    omitted, = watch(readings=[dict(READ, candidates=[], candidates_omitted=40)])
    assert omitted["recommended"] is None


def test_invalid_or_unverified_boxes_are_not_shown():
    boxes = [dict(MARK, view="C-C"), dict(MARK, bbox_2d=[0, 0, 2, 1]), None,
             dict(MARK, bbox_2d=[False, .1, .6, .2]), dict(MARK, bbox_2d=[0, .4, 1, .4]), MARK]
    row, = watch(entry=dict(ENTRY, section_view_boxes=boxes))
    assert row["location"]["section_view_boxes"] == [MARK]
    row, = watch(drawing=dict(DRAWING, content_sha256=None))
    assert "section_view_boxes" not in row["location"]


@pytest.mark.parametrize("read", [
    dict(READ, candidates=[], questions=[{"kind": "low_wall", "figure_kind": "section"}]),
    dict(READ, candidates=[], candidates_omitted=3),
    dict(READ, candidates=[], questions_omitted=2),
])
def test_partial_reading_without_a_heading_or_member_is_not_a_clean_page(read):
    row, = watch([], readings=[read], entry={})
    assert not row["resolved"] and row["fix"] is None
    assert "checked" not in {o["value"] for o in row["options"]}


def test_confirmations_share_the_decision_digest():
    from src.services.confirmations import drafts_from_watch

    before, = drafts_from_watch({"suspicions": watch(readings=[])})
    row, = watch()
    after, = drafts_from_watch({"suspicions": [row]})
    assert before.fingerprint == after.fingerprint
    assert before.basis_digest != after.basis_digest == row["answer_fingerprint"]


def test_source_replacement_and_legacy_reading_not_silently_confused():
    older, = watch(readings=[dict(READ, source_sha256="b" * 64)])
    assert older["recommended"] is None and not older["details"] and "転用していません" in older["evidence"]
    legacy, = watch()
    assert "旧記録" in legacy["evidence"]
    assert "転用していません" in older["location"]["section_warnings"][0]
    assert "旧記録" in legacy["location"]["section_warnings"][0]
    current, = watch(readings=[dict(READ, source_sha256="a" * 64)])
    assert "旧記録" not in current["evidence"] and current["recommended"] == "add"
    assert len({r["answer_fingerprint"] for r in (older, legacy, current)}) == 3
    assert current["location"]["section_warnings"] == []


def test_warnings_remain_visible_without_expanding_the_reading_details():
    failed, = watch([BEAM, MADE], readings=[dict(READ, status="failed")])
    assert "旧記録" in failed["location"]["section_warnings"][0]
    assert "読めません" in failed["location"]["section_warnings"][1]
    empty, = watch([])
    assert "階と取込範囲" in empty["location"]["section_warnings"][0]
    partial, = watch([BEAM, MADE], readings=[dict(READ, questions=[{}], questions_omitted=2)])
    assert "確かめが要る形 3 件" in partial["location"]["section_warnings"][-1]


def test_member_change_on_same_page_invalidates_answer_but_order_does_not():
    beam = dict(BEAM, id="extra", width=1)
    row, = watch([BEAM, beam])
    same, = watch([beam, BEAM])
    changed, = watch([BEAM, dict(beam, width=2)])
    assert row["answer_fingerprint"] == same["answer_fingerprint"] != changed["answer_fingerprint"]
