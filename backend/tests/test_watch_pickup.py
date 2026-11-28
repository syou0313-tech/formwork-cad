"""拾いこぼしの見張り（2026-11-19 23:xx 翔さん決定の 2・`docs/PICKUP_LIST.md`）。

部材ごとに、拾う物の一覧の行（`P-` の番号）が「図面から読んだ／人が答えた・入れた／既定値で埋めた／不明」の
どれかを数え、既定と不明を部位 × 階で示す。読み飛ばした頁は役割ごとの枚数で示す。数量の列は書き換えない・
見張りの合計（不足の見込み）にも足さない。
"""
import re
from graphlib import TopologicalSorter
from pathlib import Path

import pytest

from src.services.watches.pickup import (
    ANSWER, DEFAULT, DRAWING_KINDS, MISSING, READ, ROWS, member_states, page_roles_count,
    prerequisite_order, pickup,
)
from src.services.reading.architectural import KINDS as ARCHITECTURAL_KINDS
from src.services.reading.page_ledger import ROLE_LABELS

DOC = Path(__file__).resolve().parents[2] / "docs" / "PICKUP_LIST.md"
FLOORS = [{"id": "f1", "name": "1F", "elevation": 0.0}, {"id": "f2", "name": "2F", "elevation": 4.0}]


def _doc_rows() -> dict[str, str]:
    rows = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\| (P-[A-Z]\d+) \| ([^|]+?) \|", line)
        if match:
            rows[match.group(1)] = match.group(2).replace("**", "").strip()
    return rows


@pytest.mark.skipif(not DOC.exists(), reason="docs が無い環境（公開中の dev のコンテナ）。CI と手元の CI と同じ手順では読む")
def test_rows_match_the_document():
    """番号と数字の名前は文書と同じ（番号は使い回さない・文書を直したらコードも直す）"""
    assert _doc_rows() == {code: row.title for code, row in ROWS.items()}


def _doc_dependencies() -> dict[str, tuple[tuple[str, ...], tuple[str, ...], str]]:
    """第 5 節の表: 番号 → (載る図の種類, 前提の値, 出典)"""
    text = DOC.read_text(encoding="utf-8")
    out = {}
    for line in text[text.index("## 5."):].splitlines():
        match = re.match(r"^\| `(P-[A-Z]\d+)` \| ([^|]+) \| ([^|]+) \| ([^|]*) \|", line)
        if match:
            needs = match.group(3).strip()
            out[match.group(1)] = (tuple(re.findall(r"`([a-z_]+)`", match.group(2))),
                                   () if needs == "—" else tuple(needs.split("・")), match.group(4).strip())
    return out


@pytest.mark.skipif(not DOC.exists(), reason="docs が無い環境（公開中の dev のコンテナ）")
def test_drawings_and_prerequisites_match_the_document_and_every_row_has_a_source():
    """載る図の種類と前提の値は正本（ROWS）と文書の第 5 節が同じ。全部の行に出典がある（2026-11-29 板 T-E0 の (6)）"""
    doc = _doc_dependencies()
    assert {code: (drawings, needs) for code, (drawings, needs, _source) in doc.items()} == {
        code: (row.drawings, row.needs) for code, row in ROWS.items()}
    assert all(source for _drawings, _needs, source in doc.values())


def test_every_row_names_known_drawing_kinds_and_known_prerequisites():
    for code, row in ROWS.items():
        assert row.drawings, code
        assert len(set(row.drawings)) == len(row.drawings), code
        assert set(row.drawings) <= set(DRAWING_KINDS), code
        assert set(row.needs) <= set(ROWS) and code not in row.needs, code
        assert len(set(row.needs)) == len(row.needs), code
    for key, (_label, role, architectural) in DRAWING_KINDS.items():
        assert role is None or role in ROLE_LABELS, key
        assert architectural is None or architectural in ARCHITECTURAL_KINDS, key


def test_prerequisites_have_no_cycle_and_every_row_reaches_the_whole_project_rows():
    """前提の値をたどって輪が無い。案件全体（P-L）の前提は P-L の中だけで、ほかの行はたどると必ず P-L に着く（T-E0 の (7)）"""
    order = prerequisite_order()          # 輪があれば CycleError
    assert sorted(order) == sorted(ROWS)
    position = {code: i for i, code in enumerate(order)}
    for code, row in ROWS.items():
        assert all(position[need] < position[code] for need in row.needs), code
        if code.startswith("P-L"):
            assert all(need.startswith("P-L") for need in row.needs), code
            continue
        seen, stack = set(), list(row.needs)
        while stack:
            need = stack.pop()
            if need not in seen:
                seen.add(need)
                stack.extend(ROWS[need].needs)
        assert any(need.startswith("P-L") for need in seen), code


def test_a_cycle_in_the_prerequisites_is_caught():
    """わざと輪を作ると、順を決める道具が止める（試験の守りが効くこと）"""
    import graphlib

    graph = {code: row.needs for code, row in ROWS.items()}
    graph["P-L1"] = ("P-B3",)             # 階の高さが梁の天端を待つ＝輪
    with pytest.raises(graphlib.CycleError):
        list(TopologicalSorter(graph).static_order())


def _ai(*marks, review=None):
    """取込が残す記録の形（入力の確認と同じ input_evidence.unresolved_fields・人の確認は properties.input_review）"""
    return {"ai_extracted": {"input_evidence": {"unresolved_fields": list(marks)}},
            "properties": {"input_review": review} if review else None}


def _member(mid, mtype, floor="f1", w: float | None = 0.5, d: float | None = 6.0, h: float | None = 0.8,
            adopted=10.0, from_reading=True, **extra):
    row = {"id": mid, "type": mtype, "floor_id": floor, "width": w, "depth": d, "height": h, "adopted": adopted,
           "from_reading": from_reading, "ai_extracted": None, "properties": None}
    row.update(extra)
    return row


def test_level_marks_map_to_the_level_row_of_each_part():
    """既定の印（level.assumed）は既定、数の無い括弧（level.special）は不明、人が天端を入れたら答え、印が無ければ読んだ"""
    assert member_states(_member("g", "GIR", **_ai("level.assumed")))["P-B3"] == DEFAULT
    assert member_states(_member("b", "BEM", **_ai("level.special", "level.assumed")))["P-B3"] == MISSING
    assert member_states(_member("b", "BEM", **_ai("level.special", review={"level_value_m": -0.1})))["P-B3"] == ANSWER
    assert member_states(_member("g", "GIR"))["P-B3"] == READ
    assert member_states(_member("s", "SLB", **_ai("level.assumed")))["P-S3"] == DEFAULT
    assert member_states(_member("c", "COL", **_ai("level.assumed")))["P-C4"] == DEFAULT
    assert member_states(_member("f", "FGB", **_ai("level.assumed")))["P-G3"] == DEFAULT


def test_plan_read_size_marks_do_not_count_when_the_value_is_there():
    """伏図の読みが残す寸法の印（width・depth・height・dimensions.basis）は断面リストで埋まる。値があれば読んだ、
    値が無い・0 なら不明（印の有無で数えない。岐阜では読んだ部材の全部にこの印が残っている）"""
    filled = _member("g", "GIR", **_ai("width", "depth", "height", "dimensions.basis"))
    assert member_states(filled)["P-B2"] == READ
    assert member_states(_member("g", "GIR", h=None))["P-B2"] == MISSING
    assert member_states(_member("g", "GIR", w=0.0))["P-B2"] == MISSING


def test_members_not_from_the_reading_are_answers():
    """取込の読みを持たない部材（手で入れた・見張りの答えで作った）は、人が答えた・入れた"""
    states = member_states(_member("s", "SLB", from_reading=False))
    assert states["P-S2"] == ANSWER and states["P-S3"] == ANSWER


def test_walls_full_height_assumed_or_answered():
    """AI の壁で高さの基準が既定なら、種類（全高とみなす）・下端・上端が既定。答えから作った壁は答え"""
    ai_wall = member_states(_member("w", "WAL", **_ai("level.assumed")))
    assert (ai_wall["P-W3"], ai_wall["P-W4"], ai_wall["P-W5"]) == (DEFAULT, DEFAULT, DEFAULT)
    built = member_states(_member("w", "WAL", from_reading=False, wall_answer=True))
    assert (built["P-W3"], built["P-W4"], built["P-W5"]) == (ANSWER, ANSWER, ANSWER)


def test_foundation_height_and_level_have_no_reading_path():
    """独立基礎は高さが 0・無しなら不明（読む道が無い）。天端は取込の既定にも無いので、読んだ基礎でも不明"""
    states = member_states(_member("f", "FND", w=2.0, d=2.0, h=0.0))
    assert states["P-F2"] == READ and states["P-F3"] == MISSING and states["P-F4"] == MISSING
    manual = member_states(_member("f", "FND", w=2.0, d=2.0, h=0.8, from_reading=False))
    assert manual["P-F3"] == ANSWER and manual["P-F4"] == ANSWER


def test_page_roles_from_saved_roles_or_titles():
    """頁の役割は、保存した仕分け（page_roles）を先に、無ければ図面の文字の記録の図名で決める。部材を読む役割
    （伏図・断面リスト・柱の符号の図）の外は飛ばした頁。文字の無い頁と図名の無い頁は別に数える"""
    drawings = [
        {"id": "d1", "filename": "a.pdf", "page_count": 3,
         "page_roles": [{"page": 1, "role": "FLOOR_PLAN"}, {"page": 2, "role": "SECTION"}, {"page": 3, "role": "DETAIL"}]},
        {"id": "d2", "filename": "b.pdf", "page_count": 5, "page_roles": None},
        {"id": "d3", "filename": "c.pdf", "page_count": 2, "page_roles": None},
    ]
    records = {"d2": {"pages": {"1": {"title": "2階伏図"}, "2": {"title": "Y1通り軸組図"}, "3": {"title": "大梁リスト"},
                                "4": {"cues": ["stair"]}},
                      "unreadable": [5]}}
    counted = page_roles_count(drawings, records)
    assert counted["read"] == {"FLOOR_PLAN": 2, "SCHEDULE": 1}
    assert counted["skipped"] == {"SECTION": 2, "DETAIL": 1}
    assert counted["untitled"] == 1 and counted["unreadable"] == 1 and counted["unread_drawing_pages"] == 2
    assert counted["pages"] == 10


def test_summary_by_part_and_floor_with_areas_and_wall_sections():
    """既定と不明を部位 × 階で数え、その数字に頼る型枠（採用値の合計）を添える。壁の答えから作れなかった区間
    （記録 wall_answer_asks）は不明の壁の区間として、件数と見込みの上限を出す。見張りの合計には足さない"""
    members = [
        _member("g1", "GIR", floor="f2", adopted=12.5, **_ai("level.assumed")),
        _member("g2", "GIR", floor="f2", adopted=7.5, **_ai("level.assumed")),
        _member("b1", "BEM", floor="f2", adopted=4.0, **_ai("level.special")),
        _member("s1", "SLB", floor="f1", adopted=30.0),
    ]
    settings = {"wall_answer_asks": {"groups": [
        {"floor_id": "f2", "code": "no_bottom", "reason": "下が無い", "count": 3, "sized": 2, "high_m2": 40.0,
         "keys": [], "fingerprint": "x"},
        {"floor_id": "f2", "code": "unmatched", "reason": "無い", "count": 1, "sized": 0, "high_m2": 0.0,
         "keys": [], "fingerprint": "y"}]}}
    result, checks = pickup(members, FLOORS, [], {}, settings)
    rows = {(r["code"], r["floor"], r["state"]): r for r in result["rows"]}
    assert rows[("P-B3", "2F", DEFAULT)]["count"] == 2 and rows[("P-B3", "2F", DEFAULT)]["members_m2"] == 20.0
    assert rows[("P-B3", "2F", MISSING)]["count"] == 1 and rows[("P-B3", "2F", MISSING)]["members_m2"] == 4.0
    assert ("P-S3", "1F", READ) not in rows          # 読んだ物は行に出さない（数だけ合計に入る）
    assert rows[("P-W4", "2F", MISSING)]["sections"] == 3 and rows[("P-W4", "2F", MISSING)]["high_m2"] == 40.0
    assert rows[("P-W1", "2F", MISSING)]["sections"] == 1 and rows[("P-W1", "2F", MISSING)]["high_m2"] is None
    totals = result["totals"]
    assert totals["missing"] == 1 and totals["missing_sections"] == 4 and totals["missing_high_m2"] == 40.0
    assert totals["default"] == 2 and totals["default_m2"] == 20.0
    assert checks[0]["watch"] == "pickup" and checks[0]["result"] == "suspect"
    assert "不明" in checks[0]["detail"] and "既定" in checks[0]["detail"]


def test_nothing_defaulted_or_missing_is_ok():
    result, checks = pickup([_member("g1", "GIR")], FLOORS, [], {}, {})
    assert result["totals"]["default"] == 0 and result["totals"]["missing"] == 0
    assert checks[0]["result"] == "ok"


def test_watch_result_carries_pickup_without_changing_totals():
    """見張りの結果に拾いこぼしの数えを載せる。疑いの合計（不足の見込み）は変えない"""
    from src.services.watches.core import summarize, thresholds_from

    _result, checks = pickup([_member("b1", "BEM", **_ai("level.special"))], FLOORS, [], {}, {})
    summary = summarize([], checks, {}, thresholds_from({}))
    assert summary["totals"]["count"] == 0 and summary["totals"]["flagged_high_m2"] in (0, 0.0, None)


def test_members_with_unknown_size_add_no_area():
    """寸法が不明の部材は数量が決まらない。保存値（前の計算の残り）を「頼る型枠」に足さない（帳票も数えない値）"""
    result, checks = pickup([_member("f1", "FGB", h=None, adopted=999.0, **_ai("level.assumed"))], FLOORS, [], {}, {})
    rows = {(r["code"], r["state"]): r for r in result["rows"]}
    assert rows[("P-G2", MISSING)]["count"] == 1 and rows[("P-G2", MISSING)]["members_m2"] == 0.0
    assert rows[("P-G3", DEFAULT)]["members_m2"] == 0.0
    assert "999" not in checks[0]["detail"]


def test_defaults_confirmed_by_a_person_are_answers_but_counted_apart():
    """既定の高さを人が確かめた・直した数字は答え。ただし出所が既定だったことを別に数える（岐阜の棚は全部が確かめ済み）"""
    reviewed = _member("g1", "GIR", **_ai("level.assumed", review={"level_value_m": 0.0}))
    assert member_states(reviewed)["P-B3"] == ANSWER
    result, checks = pickup([reviewed, _member("g2", "GIR", **_ai("level.assumed"))], FLOORS, [], {}, {})
    assert result["totals"]["answer_confirmed_default"] == 1 and result["totals"][DEFAULT] == 1
    assert "既定値を確かめた" in checks[0]["detail"]


def test_walls_kept_while_the_drawing_is_reread_are_not_counted_as_missing_sections():
    """読み直し待ちで据え置いた答えの壁（記録の理由 record_stale・2026-11-21 C1 (2)）は部材として残っているので、
    不明の壁の区間に数えない（数えると、ある壁を「無い」と二重に出す）。疑いは見張り wall_answer_asks が出す"""
    from src.services.watches.wall_answer_asks import STALE

    settings = {"wall_answer_asks": {"groups": [
        {"floor_id": "f2", "code": STALE, "reason": "読み直し待ち", "count": 2, "sized": 0, "high_m2": 0.0,
         "keys": [], "fingerprint": "z"}]}}
    result, _checks = pickup([], FLOORS, [], {}, settings)
    assert result["rows"] == [] and result["totals"]["missing_sections"] == 0
