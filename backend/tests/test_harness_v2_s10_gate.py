"""S10 の出口を合成した件数と審査役の代役で確かめる。"""

import pytest

from src.services.harness_v2 import gates, s0_intake, s10_gate, s10_questions


def row(number, state, *, question=None, check="通った", value=None, refs=()):
    return {**s0_intake.make_record(
        number, number, value if value is not None else {"長さ_mm": 100},
        state, "文字", ("D16", "D73"), "元の記録を確かめた",
        page="図1", bbox_mm=[0, 0, 100, 100], depends=refs, question=question, check=check,
    ), "段": "S9"}


def question(number, state="開いている", scope=None):
    return {**s0_intake.question(number, "確認", number, "厚さを確かめてください", "寸法が決まらない"),
            "段": "S9", "状態": state, "入力の型": "I1", "まとめる範囲": scope}


def test_gate_counts_decided_provisional_unknown_manual_and_grouped_questions():
    records = [
        row("decided", "確定"),
        row("temporary", "仮", question="Q-a"),
        row("manual", "手拾い", question="Q-b"),
        row("unknown", "不明"),
    ]
    items = s10_questions.order_questions(
        records, [question("Q-a", scope="同じ厚さ"), question("Q-b", scope="同じ厚さ"),
                  question("Q-c"), question("Q-closed", "閉じた")]
    )
    gate = s10_gate.exit_gate("建物", records, items, min_ratio=0.95, max_open=2)
    assert gate["手"] == "10-門"
    value = gate["値"]
    assert value["確定した件数"] == {"件数": 1, "対象件数": 4, "比較": "1/4", "割合": 0.25}
    assert value["仮の件数が決めた件数以下"] == {"件数": 1, "上限": 2, "比較": "1/2", "満たした": True}
    assert (value["仮"], value["手拾い"], value["不明"], value["人に聞く"], value["開いた件数"]) == (1, 1, 1, 2, 3)
    assert value["門"] == gates.PROVISIONAL
    assert value["管理の問い"] is None
    assert {"decided", "temporary", "manual", "unknown", *[q["番号"] for q in items]} <= set(gate["頼った値"])


def test_gate_includes_exact_thresholds_and_expresses_an_empty_denominator():
    records = [row(f"value-{n}", "確定") for n in range(19)] + [row("temporary", "仮")]
    measured = s10_gate.exit_gate("建物", records, [], max_open=1)
    assert measured["値"]["確定した件数"]["割合"] == 0.95
    assert measured["値"]["門"] == gates.GO
    over_limit = s10_gate.exit_gate("建物", records, [], max_open=0)
    assert over_limit["値"]["門"] == gates.PROVISIONAL
    assert ("元の記録を確かめた", 1) in over_limit["値"]["後で詰める"]
    empty = s10_gate.exit_gate("建物", [], [])
    assert empty["値"]["確定した件数"] == {"件数": 0, "対象件数": 0, "比較": "0/0", "割合": None}
    assert empty["値"]["門"] == gates.GO


def test_gate_stops_only_for_verified_upstream_changes_and_provides_i6():
    records = [row("decided", "確定")]
    plausible = row("plausible", "仮", check="未", value={"上流がずれる": True}, refs=("decided",))
    unsupported = row("unsupported", "確定", value={"上流がずれる": True})
    result = s10_gate.exit_gate("建物", records, [], upstream_evidence=[plausible, unsupported])
    assert result["値"]["門"] == gates.GO
    proof = row("proof", "確定", value={"上流がずれる": True}, refs=("decided",))
    stopped = s10_gate.exit_gate("建物", records, [], upstream_evidence=[proof])
    assert stopped["値"]["門"] == gates.STOP
    assert stopped["値"]["原因の記録"] == ["proof"]
    management = stopped["値"]["管理の問い"]
    assert management["入力の型"] == "I6"
    assert management["宛て"] == "管理"
    assert management["頼った値"] == ["proof"]
    assert "proof" in stopped["頼った値"]


@pytest.mark.parametrize("settings", [{"max_open": -1}, {"max_open": True}, {"min_ratio": float("nan")}, {"min_ratio": 1.1}])
def test_gate_rejects_invalid_thresholds(settings):
    with pytest.raises(ValueError, match="門の設定"):
        s10_gate.exit_gate("建物", [], [], **settings)


def test_q12_request_uses_existing_template_and_current_measurement_with_fake_reviewer():
    gate = s10_gate.exit_gate("建物", [row("a", "確定")], [])
    table = [{"番号": "a", "数値": {"長さ_mm": 100}}]
    request = s10_gate.review_request(gate, table)
    seen = []

    def fake_reviewer(submission):
        seen.append(submission["試行"])
        if len(seen) == 1:
            return {"ありえない": "壊れた形"}
        return {"ありえない": [{"行": "a", "数字": "100", "合わない相手": "寸法", "理由": "要照合"}]}

    answer, attempts = gates.review_attempts(fake_reviewer, request)
    assert seen == [1, 2]
    assert len(attempts) == 2
    assert request["番号"] == "Q12-S10"
    assert request["型"] == "Q12"
    assert "{段の名前}" in request["問い"]
    assert request["表"] == table
    assert request["門の数"]["確定した件数"]["比較"] == "1/1"
    assert {"a", gate["番号"]} <= set(request["頼った値"])
    assert answer["ありえない"][0]["行"] == "a"
    assert gate["値"]["門"] == gates.GO
