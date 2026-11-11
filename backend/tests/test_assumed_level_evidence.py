"""高さの基準が既定値の部材・符号の入っていない部材は、人の入力で解決する（2026-11-11）。

符号の一覧を使う伏図の読取は、図面に高さの記載が無い部材へ既定値を入れて印（level.assumed）を残す。
この印が「1 件ずつ根拠の登録が要る項目」に数えられていたため、読取確認の「まとめて確認」が通らず、
既定値の入った数百の部材がある階は数量が 1 つも出なかった（実務の構造図で実測）。

人が読取確認で採用の高さを記録し、保存済みの中心と一致した時に解決する（図面の高さの項目と同じ扱い）。
"""
from types import SimpleNamespace

import pytest

from src.services.member_evidence_review import evidence_issues
from src.services.member_input_review import build_input_status, confirm_input

REVIEW = {"basis": "design", "note": "読取確認: 既定: 柱は、階の床から立ち上がる", "dimensions_checked": True,
          "position_checked": True, "level_reference": "top", "level_value_m": 5.0, "level_datum": "floor"}


def _column(unresolved, **extra):
    member = dict(
        id="m1", type="COL", name="C1", width=1.1, depth=1.1, height=5.0, pos_x=0.0, pos_y=0.0, pos_z=2.5,
        offset_z=2.5, is_confirmed=False, is_locked=False, review_source=None, needs_review=True,
        review_reason="原図と照合してください",
        source_drawing_id="11111111-1111-1111-1111-111111111111", source_page=39,
        ai_extracted={"level_source": "floor_bottom", "height_source": "floor_elevation",
                      "input_evidence": {"level": {"reference": "bottom", "value_m": 0.0, "datum": "floor",
                                                   "source_text": "既定: 柱は、階の床から立ち上がる"},
                                         "unresolved_fields": list(unresolved)}},
        properties={},
    )
    member.update(extra)
    return member


def _issue(member, code):
    return next(issue for issue in evidence_issues(member) if issue["code"] == code)


@pytest.mark.parametrize("code", ["level.assumed", "level.special"])
def test_assumed_level_is_pending_until_the_reviewer_records_the_level(code):
    member = _column([code])
    issue = _issue(member, code)
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", False)
    state = build_input_status(member, "design")
    assert not state["can_confirm"] and state["quantity_blocking"]
    # 利用者に見せる文は、内部の印の名前でなく日本語の説明
    assert not any(text.startswith("level.") for text in state["issues"])


@pytest.mark.parametrize("code", ["level.assumed", "level.special"])
def test_assumed_level_is_resolved_by_the_reading_review_record(code):
    member = _column([code], properties={"input_review": dict(REVIEW)})
    assert _issue(member, code)["resolved"] is True
    state = build_input_status(member, "design")
    assert state["can_confirm"] and not state["quantity_blocking"]
    assert state["evidence_review"]["pending_count"] == 0
    # 読取確認の「まとめて確認」と同じ確認が通る（確認は部材の行へ書くので、行の代わりの入れ物で確かめる）
    row = SimpleNamespace(**member)
    confirm_input(row, "22222222-2222-2222-2222-222222222222", "design")
    assert row.is_confirmed is True and row.needs_review is False
    assert row.properties["input_confirmation"]["quantity_basis"] == "design"


def test_recorded_level_must_match_the_saved_position():
    # 記録した天端（5.0）と、保存済みの中心（天端 4.0 相当）が食い違っている間は解決にしない
    member = _column(["level.assumed"], pos_z=2.0, offset_z=2.0, properties={"input_review": dict(REVIEW)})
    assert _issue(member, "level.assumed")["resolved"] is False
    assert build_input_status(member, "design")["quantity_blocking"]


def _label_read(member):
    """符号の一覧を使う伏図の読取で読んだ部材の印を付ける。"""
    member["ai_extracted"] = {**member["ai_extracted"],
                              "reading_observation": {"origin": "ai", "source": {"mode": "label", "page": 39}}}
    return member


def test_missing_name_is_resolved_when_a_real_symbol_is_entered():
    unnamed = _label_read(_column(["name"], name="符号未入力", properties={"input_review": dict(REVIEW)}))
    issue = _issue(unnamed, "name")
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", False)
    assert build_input_status(unnamed, "design")["quantity_blocking"]

    named = _label_read(_column(["name"], name="C3", properties={"input_review": dict(REVIEW)}))
    assert _issue(named, "name")["resolved"] is True
    assert not build_input_status(named, "design")["quantity_blocking"]


def test_legacy_read_name_still_needs_registered_evidence():
    # 従来の読み方で AI が「符号を読めなかった」と書いた部材は、名前が入っていても自動では解決にしない
    # （AI が仮に入れた名前のまま、人の確認なしで通らないように。今までどおり根拠の登録が要る）
    member = _column(["name"], name="C3", properties={"input_review": dict(REVIEW)})
    issue = _issue(member, "name")
    assert (issue["resolution_kind"], issue["resolved"]) == ("drawing_evidence", False)
    assert build_input_status(member, "design")["quantity_blocking"]


def test_other_unresolved_readings_still_need_registered_drawing_evidence():
    # 変えたのは既定値の印と符号だけ。AI が読めなかった寸法などは、今までどおり根拠の登録が要る
    member = _column(["depth"], properties={"input_review": dict(REVIEW)})
    issue = _issue(member, "depth")
    assert (issue["resolution_kind"], issue["resolved"]) == ("drawing_evidence", False)
    assert build_input_status(member, "design")["quantity_blocking"]


LABEL_READ = ["level.assumed", "dimensions.basis", "width", "depth", "height"]


def _label_column(**extra):
    """符号の一覧を使う伏図の読取で読んだ柱（断面は符号表・高さは階の高さから。伏図に寸法は書かれていない）。"""
    member = _column(LABEL_READ, **extra)
    member["ai_extracted"] = {
        **member["ai_extracted"],
        "reading_observation": {"origin": "ai", "source": {"mode": "label", "page": 39}},
        "schedule_status": "matched",
    }
    member["ai_extracted"]["input_evidence"]["dimension_candidates"] = [
        {"basis": "unknown", "width": None, "depth": None, "height": None}]
    return member


def test_label_read_dimensions_are_resolved_by_the_reading_review_not_by_registered_evidence():
    before = _label_column()
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(before)}
    assert kinds == {code: ("typed_input", False) for code in LABEL_READ}
    assert build_input_status(before, "design")["quantity_blocking"]

    after = _label_column(properties={"input_review": dict(REVIEW)})
    assert all(issue["resolved"] for issue in evidence_issues(after))
    state = build_input_status(after, "design")
    assert state["can_confirm"] and not state["quantity_blocking"]
    row = SimpleNamespace(**after)
    confirm_input(row, "22222222-2222-2222-2222-222222222222", "design")
    assert row.is_confirmed is True


def test_label_read_member_without_a_section_stays_unresolved_even_after_review():
    # 符号表にその階の断面が無い柱（幅・奥行が入っていない）。読取確認の記録があっても解決にしない
    member = _label_column(width=0.0, depth=0.0, properties={"input_review": dict(REVIEW)})
    resolved = {issue["code"]: issue["resolved"] for issue in evidence_issues(member)}
    assert resolved["width"] is False and resolved["depth"] is False and resolved["dimensions.basis"] is False
    assert resolved["height"] is True and resolved["level.assumed"] is True
    assert build_input_status(member, "design")["quantity_blocking"]


def test_legacy_read_dimensions_still_need_registered_evidence():
    # 従来の読み方（伏図から寸法を読む）で AI が読めなかった寸法は、今までどおり根拠の登録が要る
    member = _column(["width", "dimensions.basis"], properties={"input_review": dict(REVIEW)})
    member["ai_extracted"]["reading_observation"] = {"origin": "ai", "source": {"mode": "single", "page": 1}}
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(member)}
    assert kinds == {"width": ("drawing_evidence", False), "dimensions.basis": ("drawing_evidence", False)}


UNDECIDED_LEVEL = ["level.special", "level.reference", "level.datum", "level.value_m", "level.center"]


def _undecided_beam(**extra):
    """高さの決まりが図面から読めなかった梁（括弧つきの符号で、注記に数値の決まりが無い）。

    取込は中心を階の床の高さ（0）に置き、高さの項目をすべて未解決にする（実務の構造図で 12 本）。
    """
    member = _label_read(_column(UNDECIDED_LEVEL, type="BEM", name="b55", width=0.35, depth=6.0, height=0.55,
                                 pos_z=0.0, offset_z=0.0))
    member["ai_extracted"]["level_source"] = "unresolved"
    member["ai_extracted"]["input_evidence"]["level"] = {"reference": "unknown", "value_m": None, "datum": "unknown"}
    member.update(extra)
    return member


def test_undecided_level_is_fully_resolved_by_entering_the_level_in_the_reading_review():
    before = _undecided_beam()
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(before)}
    assert kinds == {code: ("typed_input", False) for code in UNDECIDED_LEVEL}
    state = build_input_status(before, "design")
    assert state["quantity_blocking"] and not state["can_confirm"]
    # 利用者に見せる文に、内部の印の名前（level.reference など）を出さない
    assert not any(text.startswith("level.") for text in state["issues"])

    # 人が読取確認で天端（階の床の高さ = 0）を入れ、中心が保存された後（中心 = 0 − 0.55 / 2）
    top_at_floor = {**REVIEW, "level_value_m": 0.0}
    after = _undecided_beam(pos_z=-0.275, offset_z=-0.275, properties={"input_review": top_at_floor})
    assert all(issue["resolved"] for issue in evidence_issues(after))
    state = build_input_status(after, "design")
    assert state["can_confirm"] and not state["quantity_blocking"]
    row = SimpleNamespace(**after)
    confirm_input(row, "22222222-2222-2222-2222-222222222222", "design")
    assert row.is_confirmed is True


def test_undecided_level_stays_pending_until_the_saved_center_matches():
    # 高さを記録しただけで、中心がまだ床の高さ（0）のままなら解決にしない
    member = _undecided_beam(properties={"input_review": {**REVIEW, "level_value_m": 0.0}})
    assert not any(issue["resolved"] for issue in evidence_issues(member))
    assert build_input_status(member, "design")["quantity_blocking"]


def test_legacy_read_center_level_still_needs_registered_evidence():
    # 従来の読み方の部材の「中心の高さ」は、今までどおり根拠の登録が要る（高さを入れても自動では解決にしない）
    member = _column(["level.reference", "level.center"], pos_z=-0.275, offset_z=-0.275, height=0.55,
                     properties={"input_review": {**REVIEW, "level_value_m": 0.0}})
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(member)}
    assert kinds == {"level.reference": ("typed_input", True), "level.center": ("drawing_evidence", False)}
    assert build_input_status(member, "design")["quantity_blocking"]
