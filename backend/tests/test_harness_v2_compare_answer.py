"""第1段の人の答えを外し、同じ頁で判断役に戻った場合の依存を測る。"""
from pathlib import Path
from runpy import run_path

import pytest


command = run_path(str(Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/compare_answer.py"))
compare = command["compare"]


def role_pair(kind):
    question = {"番号": "人の問い", "種類": "頁の役目", "状態": "閉じた", "頁": 1}
    answer = {"役目": "伏図", "図名の文字": "図名", "根拠": "合成"}

    def row(n, origin, value, status, q=None, refs=()):
        return {"番号": n, "出どころ": origin, "値": value, "状態": status, "問いの番号": q,
                "頼った値": list(refs), "確かめ": "未"}

    before = {
        "records": [row("回答", "人", {"選んだ": "伏図"}, "確定", "人の問い"),
                    row("役目の行", "人", "伏図", "確定", "人の問い", ["回答"])],
        "questions": [question], "人の答え": {"人の問い": {"選んだ": "伏図"}},
        "answers": {"受けた": {"人の問い": {}}},
        "pages": [{"page": 1, "役目": "伏図", "役目の状態": "確定", "役目の出どころ": "人の答え"}],
        "質問の記録": [],
    }
    after = {"records": [], "questions": [], "人の答え": {}, "answers": {"受けた": {}}, "質問の記録": [],
             "pages": [{"page": 1, "役目": "伏図", "役目の状態": "仮", "役目の出どころ": "AI:" + kind,
                        "Q2 の試行": []}]}
    for qid in (("Q2",) if kind == "Q2" else ("Q2", "Q11")):
        number = qid + "-頁1"
        current = qid == kind
        saved_answer = answer if current else {**answer, "役目": "別の図"}
        after["pages"][0]["Q2 の試行"].append({"型": qid, "番号": number, "結果": "通った" if current else "食い違う",
                                             "答え": saved_answer})
        rows = [row(qid + "-照合", "AI:" + qid, saved_answer, "仮", number)]
        if current:
            rows.append(row("役目の行", "AI:" + qid, "伏図", "仮", number))
        after["records"].extend(rows)
        after["質問の記録"].append({"記録": {"番号": number}, "指示文": {"型": qid, "元の型": "Q2" if qid == "Q11" else None},
                                 "AI の問い": {"答え": saved_answer}, "試行": [{"番号": number, "型": qid}],
                                 "採用した段の記録": [{**r, "問い": number} for r in rows]})
    after["records"].append(row("依存先", "文字", "別の値", "仮", refs=["役目の行"]))
    return before, after


@pytest.mark.parametrize("kind", ["Q2", "Q11"])
def test_alternate_role_uses_only_records_linked_to_the_actual_page_receipts(kind):
    before, after = role_pair(kind)
    result = compare(before, after, "人の問い")
    assert result["依存先だけが変わった"]
    assert result["回答なしの状態"] == kind + "で仮"
    assert result["変更記録"] == result["依存する変更記録"]


@pytest.mark.parametrize("which", ["受領票なし", "採用なし", "応答の役目が別", "人の受領が残る", "検査不合格", "別頁の試行"])
def test_missing_or_mismatched_role_evidence_cannot_certify_disappearing_question(which):
    before, after = role_pair("Q2")
    receipt = after["質問の記録"][0]
    if which == "受領票なし":
        after["質問の記録"] = []
    elif which == "採用なし":
        receipt["採用した段の記録"].pop()
    elif which == "応答の役目が別":
        receipt["AI の問い"]["答え"] = {"役目": "違う"}
    elif which == "人の受領が残る":
        after["answers"]["受けた"]["人の問い"] = {}
    elif which == "検査不合格":
        after["pages"][0]["Q2 の試行"][0]["結果"] = "食い違う"
    else:
        after["pages"][0]["page"] = 2
    with pytest.raises(ValueError):
        compare(before, after, "人の問い")


def test_row_with_an_unrelated_or_unverified_question_link_is_still_outside_dependencies():
    before, after = role_pair("Q2")
    after["records"].append({"番号": "独立", "状態": "確定", "出どころ": "AI:Q2",
                             "問いの番号": "Q2-頁1", "頼った値": []})
    result = compare(before, after, "人の問い")
    assert result["依存外の変更記録の番号"] == ["独立"]
    assert not result["依存先だけが変わった"]


def test_select_question_uses_a_prepared_role_or_an_openable_split():
    role, split = "Q-S1-figure-p1-role", "Q-S1-figure-p3-split"
    result = {"人の答え": {role: {}, split: {}}, "questions": [
        {"番号": role, "状態": "閉じた"}, {"番号": split, "状態": "閉じた"}]}
    fixture = {"人への問い": {key: {"答え": {"選んだ": "回答"}} for key in (role, split)}, "AI への問い": {}}
    assert command["select_question"](result, fixture) == split
    fixture["AI への問い"]["Q2-S1-figure-p1"] = {"答え": {"役目": "回答"}}
    assert command["select_question"](result, fixture) == role
