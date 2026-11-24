"""「採用の値が AI の読みと合わない」の印（field_readings.<項目>.declared_value_mismatch）が、合わなくなった後も
1 件ずつ根拠の登録を求めていた（2026-11-24 第 107 回・反省の台帳 47）。

取込の時に AI が幅を 1.6 と書きながら、自分の読み（寸法線の「800」）と合わない部材に、この印が付く。印は取込の時の
記録に残るので、人が読取確認や見張りの「直す」で値を読みどおり（または寸法線の答えどおり）に直しても、印は
「記録の問題」のまま残り、部材ごとに原図の根拠を登録するまで階の積算が止まった（イエローハットで 12 部材・約 121 手）。

直した後の決まり: 今の値が、その項目の AI の読みのどれか、または見張りの「直す」で入れた値（input_review の
watch_fixed_values）と合う時は、食い違いはもう無いので、人が原図と照合した印（dimensions_checked）で解決する
（読取確認の「まとめて確認」で通る）。今の値がどれとも合わない時は、今までどおり 1 件ずつ根拠の登録が要る。
"""
from types import SimpleNamespace

from src.services.member_evidence_review import clear_reviewer_checks, evidence_issues
from src.services.member_input_review import build_input_status, confirm_input
from src.services.watches.fixes import fixed_height_review, fixed_size_review

CODE = "field_readings.width.declared_value_mismatch"
# 天端 -0.45（階の床から）・せい 0.45 → 中心 -0.675
REVIEW = {"basis": "design", "note": "読取確認: 図面と照合", "dimensions_checked": True, "position_checked": True,
          "level_reference": "top", "level_value_m": -0.45, "level_datum": "floor"}
WIDTH_READ = {"field": "width", "numeric_value": 800, "unit": "mm", "axis": "X", "basis": "design",
              "source_text": "800", "bbox_2d": [0.4, 0.4, 0.45, 0.42], "source_scope": "current_view"}


def _footing(width, review=None, readings=(WIDTH_READ,)):
    return dict(
        id="m1", type="FND", name="F1", width=width, depth=0.8, height=0.45, pos_x=0.0, pos_y=0.0, pos_z=-0.675,
        offset_z=-0.675, is_confirmed=False, is_locked=False, review_source=None, needs_review=True,
        review_reason="原図と照合してください",
        source_drawing_id="11111111-1111-1111-1111-111111111111", source_page=1,
        ai_extracted={"width": 1.6, "depth": 1.6,
                      "input_evidence": {"unresolved_fields": [CODE], "field_readings": list(readings)}},
        properties={"input_review": dict(review)} if review is not None else {},
    )


def _issue(member):
    return next(issue for issue in evidence_issues(member) if issue["code"] == CODE)


def test_a_value_still_against_the_reading_needs_registered_evidence():
    # AI が書いた 1.6 のまま（読みは 800）。今までどおり、照合の印だけでは片付けない
    member = _footing(1.6, REVIEW)
    issue = _issue(member)
    assert (issue["resolution_kind"], issue["resolved"]) == ("drawing_evidence", False)
    assert build_input_status(member, "design")["quantity_blocking"]


def test_a_value_corrected_to_the_reading_is_resolved_by_the_checks():
    # 人が読取確認で 0.8 に直した。照合の印が付くまでは止める
    unchecked = _footing(0.8, {**REVIEW, "dimensions_checked": False})
    issue = _issue(unchecked)
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", False)
    assert build_input_status(unchecked, "design")["quantity_blocking"]

    member = _footing(0.8, REVIEW)
    issue = _issue(member)
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", True)
    assert "読み" in issue["message"] and "field_readings" not in issue["message"]
    state = build_input_status(member, "design")
    assert state["can_confirm"] and not state["quantity_blocking"]
    # 読取確認の「まとめて確認」と同じ確認が通る
    row = SimpleNamespace(**member)
    confirm_input(row, "22222222-2222-2222-2222-222222222222", "design")
    assert row.is_confirmed is True


def test_a_value_set_by_the_watch_answer_is_resolved_by_the_checks():
    # 見張り「独立基礎の縦横と伏図の寸法線」の「直す」で 1.6×0.8 にした（読みの 800 とは軸が違う）
    after = fixed_size_review(REVIEW, {"to_w_m": 1.6, "to_d_m": 0.8, "because": "伏図の寸法線"}, "2026-11-24T00:00:00")
    assert after["watch_fixed_values"] == {"width": 1.6, "depth": 0.8}
    member = _footing(1.6, after)
    issue = _issue(member)
    assert (issue["resolution_kind"], issue["resolved"]) == ("typed_input", True)
    assert not build_input_status(member, "design")["quantity_blocking"]


def test_a_value_changed_after_the_watch_answer_needs_registered_evidence_again():
    after = fixed_size_review(REVIEW, {"to_w_m": 1.6, "to_d_m": 0.8, "because": "伏図の寸法線"}, "2026-11-24T00:00:00")
    member = _footing(1.2, after)
    issue = _issue(member)
    assert (issue["resolution_kind"], issue["resolved"]) == ("drawing_evidence", False)


def test_without_any_reading_the_record_problem_stays():
    # 読みの記録が無い（数えられない）時は、合うかを言えないので今までどおり
    member = _footing(0.8, REVIEW, readings=())
    assert _issue(member)["resolution_kind"] == "drawing_evidence"


def test_changing_the_value_without_the_checks_clears_them():
    # 照合の印で解ける項目になったので、値が人の照合なしに変わったら印を外す（取り消し・復元など）
    member = _footing(0.8, REVIEW)
    assert clear_reviewer_checks(member) is True
    assert member["properties"]["input_review"]["dimensions_checked"] is False
    assert _issue(member)["resolved"] is False


def test_the_height_answer_also_records_the_value():
    after = fixed_height_review(REVIEW, {"to_m": 0.75, "because": "梁のせいの和"}, "2026-11-24T00:00:00")
    assert after["watch_fixed_values"] == {"height": 0.75}
    again = fixed_size_review(after, {"to_w_m": 1.6, "to_d_m": 0.8}, "2026-11-24T00:00:00")
    assert again["watch_fixed_values"] == {"height": 0.75, "width": 1.6, "depth": 0.8}
