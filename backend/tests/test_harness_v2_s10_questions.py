"""合成記録で S10 の問いの並べ方、答えの行き先、時間を確かめる。"""

from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from src.services.harness_v2 import s0_intake, s10_questions


def row(number, stage, *, refs=(), question=None, state="不明"):
    record = s0_intake.make_record(
        number, number, {"長さ_mm": None}, state, "文字", ("D16", "D73"),
        "寸法が決まらない", page="図1", bbox_mm=[0, 0, 100, 100], depends=refs, question=question,
    )
    return {**record, "段": f"S{stage}"}


def question(number, stage, *, target=None, refs=(), scope=None, form="I1", state="開いている"):
    q = s0_intake.question(number, "確認", target or number, "長さを入力してください",
                           "寸法が決まらない", [100, 200])
    q.update({"段": f"S{stage}", "手": f"{stage}-1", "打ち込む型": form, "頼った値": list(refs),
              "状態": state, "推奨": {"長さ_mm": 100}, "見せる図": [{"頁": "図1", "bbox_mm": [0, 0, 100, 100]}]})
    if scope:
        q["まとめる範囲"] = scope
    return q


def test_orders_by_origin_then_distinct_reachable_questions():
    records = [
        row("early", 2, question="Q-early"),
        row("a", 3, question="Q-a"),
        row("b", 3, question="Q-b"),
        row("bridge", 4, refs=("b",), state="確定"),
        row("left", 5, refs=("b", "bridge"), question="Q-z"),
        row("right", 6, refs=("bridge", "left"), question="Q-x"),
        row("already", 6, refs=("b",), question="Q-closed", state="確定"),
    ]
    questions = [
        question("Q-early", 9), question("Q-b", 3), question("Q-a", 3),
        {**question("Q-z", 5), "答えで決まる": True},
        {**question("Q-x", 6), "答えで決まる": True}, question("Q-closed", 6, state="閉じた"),
    ]
    original = deepcopy((records, questions))
    ordered = s10_questions.order_questions(reversed(records), reversed(questions))
    assert [item["問いの番号"] for item in ordered] == ["Q-early", "Q-b", "Q-a", "Q-z", "Q-x"]
    assert ordered[0]["値"]["原因の段"] == "S2"
    assert ordered[1]["値"]["後ろの問いの候補"] == ["Q-x", "Q-z"]
    assert ordered[1]["値"]["後ろの問いの件数"] == 2
    assert ordered[1]["値"]["入力の型"] == "I1"
    assert ordered[1]["根拠の位置"]["bbox_mm"] == [0, 0, 100, 100]
    assert (records, questions) == original


def test_groups_compatible_answers_and_counts_only_a_whole_later_group():
    records = [
        row("origin", 2, question="Q-origin"),
        row("first", 5, refs=("origin",), question="Q-first"),
        row("second", 5, question="Q-second"),
        row("third", 5, refs=("origin",), question="Q-third"),
    ]
    questions = [
        question("Q-origin", 2),
        question("Q-first", 5, scope="同じ寸法"),
        question("Q-second", 5, scope="同じ寸法"),
        question("Q-third", 5, scope="同じ寸法", form="I3"),
    ]
    questions[2]["見せる図"] = [{"頁": "図2", "bbox_mm": [20, 40, 100, 200]}]
    ordered = s10_questions.order_questions(records, questions)
    bundle = ordered[1]["問いの番号"]
    assert [item["問いの番号"] for item in ordered] == ["Q-origin", bundle, "Q-third"]
    assert bundle.startswith("Q-S10-group-")
    assert ordered[0]["値"]["後ろの問いの候補"] == [bundle, "Q-third"]
    grouped = ordered[1]["値"]
    assert grouped["元の問いの番号"] == ["Q-first", "Q-second"]
    assert grouped["対象の記録"] == ["first", "second"]
    assert [q["見せる図"][0]["頁"] for q in grouped["元の問い"]] == ["図1", "図2"]
    assert s10_questions.answer_plan(records, ordered, bundle)["値"]["差し替える記録"] == ["first", "second"]


def test_same_rules_and_reason_keep_distinct_answer_targets_without_shared_scope():
    records = [row("a", 5, question="Q-a"), row("b", 5, question="Q-b")]
    ordered = s10_questions.order_questions(records, [question("Q-a", 5), question("Q-b", 5)])
    assert len(ordered) == 2


def test_same_target_with_different_evidence_rules_or_choices_stays_separate():
    records = [
        row("a", 4, question="Q-a"),
        {**row("b", 4, question="Q-b"), "決まり": ["D73", "D16"]},
        {**row("c", 4, question="Q-c"), "決まり": ["D19"]},
        row("d", 4, question="Q-d"),
    ]
    questions = [question(f"Q-{part}", 4, target="同じ寸法", scope="同じ断面") for part in "abcd"]
    questions[-1]["候補"] = [140, 170]
    ordered = s10_questions.order_questions(records, questions)
    assert [q["値"]["元の問いの番号"] for q in ordered] == [["Q-a", "Q-b"], ["Q-c"], ["Q-d"]]


def test_question_without_target_uses_its_references_for_priority_only():
    records = [row("a", 2, question="Q-a"), row("derived", 3, refs=("a",)), row("other", 3)]
    questions = [
        question("Q-a", 2), question("Q-derived", 4, refs=("derived",)),
        question("Q-several", 4, refs=("derived", "other")),
    ]
    ordered = s10_questions.order_questions(records, questions)
    assert ordered[0]["値"]["後ろの問いの候補"] == ["Q-derived", "Q-several"]
    assert ordered[0]["値"]["後ろの問いの件数"] == 0
    assert ordered[1]["値"]["対象の記録"] == []


def test_explicit_target_does_not_expand_to_other_records_with_the_same_question_number():
    records = [row("a", 2, question="Q-a"), row("info", 3, question="Q-a")]
    explicit = {**question("Q-a", 2, refs=("info",)), "対象の記録": ["a"]}
    ordered = s10_questions.order_questions(records, [explicit])
    assert s10_questions.answer_plan(records, ordered, "Q-a")["値"]["差し替える記録"] == ["a"]
    assert "info" in ordered[0]["頼った値"]


def test_untyped_question_stays_visible_as_unknown():
    (item,) = s10_questions.order_questions([], [question("Q-a", 2, form=None)])
    assert item["値"]["入力の型"] is None
    assert item["状態"] == "不明"


def test_answer_plan_excludes_independent_evidence_and_respects_dependency_order():
    records = [
        row("c", 7, refs=("a", "z")),
        row("z", 6, refs=("a",)),
        row("a", 3, refs=("evidence",), question="Q-a"),
        row("unrelated", 4, refs=("evidence",)),
        row("evidence", 0),
        row("unrelated-cycle", 4, refs=("unrelated-cycle",)),
    ]
    questions = s10_questions.order_questions(records, [question("Q-a", 9, refs=("evidence",))])
    plan = s10_questions.answer_plan(records, questions, "Q-a")
    assert plan["値"]["最初の段"] == "S3"
    assert plan["値"]["差し替える記録"] == ["a"]
    assert plan["値"]["流し直す順"] == ["z", "c"]
    assert "evidence" in plan["頼った値"]
    assert records[2]["状態"] == "不明"
    with pytest.raises(ValueError, match="Q-stale"):
        s10_questions.answer_plan(records, questions, "Q-stale")


def test_answer_plan_leaves_missing_target_and_affected_cycle_unresolved():
    records = [
        row("a", 2, question="Q-a"),
        row("b", 3, refs=("a", "c")),
        row("c", 3, refs=("b",)),
    ]
    items = s10_questions.order_questions(
        records, [question("Q-a", 2), question("Q-orphan", 3, refs=("a",))]
    )
    for number in ("Q-a", "Q-orphan"):
        plan = s10_questions.answer_plan(records, items, number)
        assert plan["状態"] == "不明"
        assert plan["値"]["流し直す順"] is None
        assert plan["値"]["管理の問い"]["入力の型"] == "I6"
        assert plan["値"]["管理の問い"]["手"] == "10-2"
        assert plan["値"]["管理の問い"]["止める範囲"] == plan["対象"]
        assert plan["値"]["管理の問い"]["頼った値"] == plan["頼った値"]


@pytest.mark.parametrize(
    ("hours", "result"),
    [(0, "待つ"), (1, "待つ"), (2, "積算者に知らせる"), (4, "積算者に知らせる"), (5, "管理に上げる"), (6, "管理に上げる")],
)
def test_waiting_status_at_both_boundaries(hours, result):
    issued = datetime(2026, 12, 1, tzinfo=timezone.utc)
    (item,) = s10_questions.order_questions(
        [row("a", 2, question="Q-a")], [question("Q-a", 2)]
    )
    result_row = s10_questions.waiting_status(
        item, opened_at=issued, now=issued + timedelta(hours=hours),
        remind_after=timedelta(hours=2), escalate_after=timedelta(hours=5),
    )
    assert result_row["値"]["判定"] == result
    assert result_row["値"]["経過時間_秒"] == hours * 3600
    assert result_row["問いの番号"] == "Q-a"
    assert item["番号"] in result_row["頼った値"]


def test_waiting_status_skips_an_existing_answer_and_preserves_unknown_clock():
    issued = datetime(2026, 12, 1, tzinfo=timezone.utc)
    settings = {"now": issued, "remind_after": timedelta(hours=2), "escalate_after": timedelta(hours=5)}
    raw = {**question("Q-a", 2, state="直す待ち"), "答え": {"選んだ": "直す"}}
    (item,) = s10_questions.order_questions([row("a", 2, question="Q-a")], [raw])
    result = s10_questions.waiting_status(item, opened_at=None, **settings)
    assert result["値"] == {"判定": "対象外", "経過時間_秒": None}

    (unanswered,) = s10_questions.order_questions([], [question("Q-b", 3)])
    for timestamp in (None, issued + timedelta(seconds=1), issued.replace(tzinfo=None), "不明"):
        status = s10_questions.waiting_status(unanswered, opened_at=timestamp, **settings)
        assert status["状態"] == "不明"
        assert status["値"] == {"判定": "不明", "経過時間_秒": None}
    with pytest.raises(ValueError, match="経過時間"):
        s10_questions.waiting_status(
            unanswered, opened_at=issued, now=issued,
            remind_after=timedelta(hours=5), escalate_after=timedelta(hours=2),
        )
