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


def test_legacy_read_name_needs_the_reviewers_check_not_just_a_filled_name():
    # 従来の読み方で AI が「符号を読めなかった」と書いた部材は、名前が入っているだけでは解決にしない
    # （AI が仮に入れた名前のまま、人の確認なしで通らないように）。2026-11-12（確認 C）から、1 件ずつの根拠の登録ではなく、
    # 人が原図と照合した印（寸法と配置の両方）で解決する
    unchecked = _column(["name"], name="C3", properties={"input_review": {**REVIEW, "position_checked": False}})
    issue = _issue(unchecked, "name")
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", False)
    assert build_input_status(unchecked, "design")["quantity_blocking"]

    checked = _column(["name"], name="C3", properties={"input_review": dict(REVIEW)})
    issue = _issue(checked, "name")
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", True)
    assert not build_input_status(checked, "design")["quantity_blocking"]

    # 符号が入っていなければ、印があっても解決にしない
    unnamed = _column(["name"], name=" ", properties={"input_review": dict(REVIEW)})
    assert _issue(unnamed, "name")["resolved"] is False


def test_legacy_unresolved_dimension_is_resolved_by_the_reviewers_dimension_check():
    # 2026-11-12（確認 C）: 従来の読み方で AI が読めなかった寸法は、人が寸法を原図と照合した印があり、
    # その寸法が入っている時に解決する（それまでは 1 件ずつ根拠の登録が要った）
    member = _column(["depth"], properties={"input_review": dict(REVIEW)})
    issue = _issue(member, "depth")
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", True)
    assert "原図と照合して確認すると解決します" in issue["message"]
    assert not build_input_status(member, "design")["quantity_blocking"]

    # 照合の印が無ければ、値が入っていても解決にしない
    unchecked = _column(["depth"], properties={"input_review": {**REVIEW, "dimensions_checked": False}})
    assert (_issue(unchecked, "depth")["resolution_kind"], _issue(unchecked, "depth")["resolved"]) == ("typed_input", False)
    assert build_input_status(unchecked, "design")["quantity_blocking"]

    # 値が入っていなければ、印があっても解決にしない（入力の不足も別に止める）
    empty = _column(["depth"], depth=None, properties={"input_review": dict(REVIEW)})
    assert _issue(empty, "depth")["resolved"] is False
    status = build_input_status(empty, "design")
    assert status["quantity_blocking"] and not status["can_confirm"] and status["missing_fields"] == ["depth"]


@pytest.mark.parametrize("note", ["150+600の意味", "-900の基準", "offset", "field_readings.width.axis",
                                  "存在の確認（X5通りY2-Y3間の梁線のみ）"])
def test_legacy_ai_note_is_resolved_only_by_both_checks_of_the_reviewer(note):
    # AI の申し送り（寸法の読み方・基準・位置・軸の向き・存在の確認など）は、寸法の照合と配置の照合の両方の印で解決する
    for review, resolved in ((dict(REVIEW), True),
                             ({**REVIEW, "dimensions_checked": False}, False),
                             ({**REVIEW, "position_checked": False}, False),
                             ({key: value for key, value in REVIEW.items() if not key.endswith("_checked")}, False)):
        member = _column([note], properties={"input_review": review})
        issue = _issue(member, note)
        assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", resolved)
        assert issue["message"] == f"AI の申し送り: {note}（原図と照合して確認すると解決します）"
        assert build_input_status(member, "design")["quantity_blocking"] is (not resolved)


@pytest.mark.parametrize("code", ["tile.input_evidence", "dimension_candidates.truncated", "unresolved_fields.truncated",
                                  "dimensions.same_basis_conflict",
                                  # 2026-11-12 のレビュー: 分割読取のタイル間の食い違いと、値の読取の記録の食い違い・壊れ・入りきらない
                                  "tile.width", "tile.pos_z", "tile.properties.slope_rise",
                                  "field_readings.width.conflict", "field_readings.width.declared_value_mismatch",
                                  "field_readings.width.truncated", "field_readings.malformed", "field_readings.truncated"])
def test_record_problems_still_need_registered_drawing_evidence(code):
    # 読めなかった項目ではなく、記録が食い違っている・入りきっていないことを言う項目は、照合の印では片付けない
    member = _column([code], properties={"input_review": dict(REVIEW)})
    issue = _issue(member, code)
    assert (issue["resolution_kind"], issue["resolved"]) == ("drawing_evidence", False)
    assert build_input_status(member, "design")["quantity_blocking"]


@pytest.mark.parametrize("note", ["field_readings.width.axis", "field_readings.width.value", "field_readings.width.ambiguous"])
def test_field_readings_that_could_not_be_read_are_resolved_by_the_checks(note):
    # 値の読取の記録のうち、読めなかった・決まらない印（軸・値が読めない・候補が複数）は、照合の印で解決する
    member = _column([note], properties={"input_review": dict(REVIEW)})
    assert (_issue(member, note)["resolution_kind"], _issue(member, note)["resolved"]) == ("typed_input", True)
    unchecked = _column([note], properties={"input_review": {**REVIEW, "position_checked": False}})
    assert _issue(unchecked, note)["resolved"] is False


def test_legacy_name_item_message_says_the_symbol_was_not_read():
    # 従来の読み方の部材の符号の項目は、符号が入っていても「入っていません」と言わない
    issue = _issue(_column(["name"], name="FG12(記号未読)", properties={}), "name")
    assert issue["message"] == "AI が符号を読めていません。図面で確かめて、違えば直してください（原図と照合して確認すると解決します）"


def test_indirect_change_clears_the_reviewers_checks_of_legacy_read_members_only():
    # 取り消し・復元・階の複製・通り芯の移動などの、人の手を経ない変更の後は、従来の読み方の部材の照合の印を外す
    # （人がもう一度照合して確認するまで、数量を止める）
    from src.services.member_evidence_review import invalidate_source_input

    member = _column(["depth", "150+600の意味"], properties={"input_review": dict(REVIEW)})
    assert not build_input_status(member, "design")["quantity_blocking"]
    assert invalidate_source_input(member) is True
    review = member["properties"]["input_review"]
    assert (review["dimensions_checked"], review["position_checked"]) == (False, False)
    # 採用の区分・根拠の文・高さの記録は残す（照合の印だけを外す）
    assert (review["basis"], review["note"], review["level_value_m"]) == ("design", REVIEW["note"], 5.0)
    status = build_input_status(member, "design")
    assert status["quantity_blocking"] and not status["is_confirmed"]
    # 人がもう一度照合の印を付ければ、解決に戻る
    member["properties"]["input_review"].update(dimensions_checked=True, position_checked=True)
    assert not build_input_status(member, "design")["quantity_blocking"]

    # 符号の一覧を使う読取の部材は、今までどおり印を外さない（確認 2 の扱いを変えない。レビューの指摘 4）
    label = _label_read(_column(["width", "depth", "height"], properties={"input_review": dict(REVIEW)}))
    assert invalidate_source_input(label) is True
    review = label["properties"]["input_review"]
    assert (review["dimensions_checked"], review["position_checked"]) == (True, True)
    status = build_input_status(label, "design")
    assert not status["quantity_blocking"] and not status["is_confirmed"]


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


def test_legacy_read_dimensions_are_resolved_by_the_reviewers_dimension_check():
    # 従来の読み方（伏図から寸法を読む）で AI が読めなかった寸法と採用区分は、2026-11-12（確認 C）から、
    # 人が寸法を原図と照合した印で解決する。採用区分は、区分（構造寸法・施工寸法・個別条件）を選んでいることも要る
    member = _column(["width", "dimensions.basis"], properties={"input_review": dict(REVIEW)})
    member["ai_extracted"]["reading_observation"] = {"origin": "ai", "source": {"mode": "single", "page": 1}}
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(member)}
    assert kinds == {"width": ("typed_input", True), "dimensions.basis": ("typed_input", True)}

    no_basis = _column(["width", "dimensions.basis"],
                       properties={"input_review": {key: value for key, value in REVIEW.items() if key != "basis"}})
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(no_basis)}
    assert kinds == {"width": ("typed_input", True), "dimensions.basis": ("typed_input", False)}

    unchecked = _column(["width", "dimensions.basis"], properties={"input_review": {**REVIEW, "dimensions_checked": False}})
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(unchecked)}
    assert kinds == {"width": ("typed_input", False), "dimensions.basis": ("typed_input", False)}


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


def test_legacy_read_center_level_is_resolved_by_entering_the_level():
    # 従来の読み方の部材の「中心の高さ」も、2026-11-12（確認 C）から、人が採用の高さを記録して
    # 保存済みの中心と一致した時に解決する（高さの基準の項目と同じ）
    member = _column(["level.reference", "level.center"], pos_z=-0.275, offset_z=-0.275, height=0.55,
                     properties={"input_review": {**REVIEW, "level_value_m": 0.0}})
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(member)}
    assert kinds == {"level.reference": ("typed_input", True), "level.center": ("typed_input", True)}
    assert not build_input_status(member, "design")["quantity_blocking"]

    # 記録した高さと保存済みの中心が合わなければ、解決にしない
    off = _column(["level.reference", "level.center"], pos_z=1.0, offset_z=1.0, height=0.55,
                  properties={"input_review": {**REVIEW, "level_value_m": 0.0}})
    kinds = {issue["code"]: (issue["resolution_kind"], issue["resolved"]) for issue in evidence_issues(off)}
    assert kinds == {"level.reference": ("typed_input", False), "level.center": ("typed_input", False)}
