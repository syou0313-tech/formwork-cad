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


def test_missing_name_is_resolved_when_a_real_symbol_is_entered():
    unnamed = _column(["name"], name="符号未入力", properties={"input_review": dict(REVIEW)})
    issue = _issue(unnamed, "name")
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", False)
    assert build_input_status(unnamed, "design")["quantity_blocking"]

    named = _column(["name"], name="C3", properties={"input_review": dict(REVIEW)})
    assert _issue(named, "name")["resolved"] is True
    assert not build_input_status(named, "design")["quantity_blocking"]


def test_other_unresolved_readings_still_need_registered_drawing_evidence():
    # 変えたのは既定値の印と符号だけ。AI が読めなかった寸法などは、今までどおり根拠の登録が要る
    member = _column(["depth"], properties={"input_review": dict(REVIEW)})
    issue = _issue(member, "depth")
    assert (issue["resolution_kind"], issue["resolved"]) == ("drawing_evidence", False)
    assert build_input_status(member, "design")["quantity_blocking"]
