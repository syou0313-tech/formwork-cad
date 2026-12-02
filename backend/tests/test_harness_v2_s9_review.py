import pytest

from src.services.harness_v2 import ai_roles, gates
from src.services.harness_v2.s9_checks import make_check, human_question
from src.services.harness_v2.s9_reread import reread_request, run_reread
from src.services.harness_v2.s9_gate import build_check_table, exit_gate, review_request, run_review
from src.services.harness_v2.s0_intake import make_record


def original():
    row = make_record("section", "断面", {"幅_mm": 300}, "仮", "AI:Q5", [], "合成",
                      page="試験図", bbox_mm=[0, 0, 200, 200])
    row["AI の答え"] = {"幅": 300, "せい": 500, "見えた文字": "300×500", "根拠": "元の切り出し"}
    return row


def finding(state="仮", check="通らない"):
    return make_check("sum", "9-1", "寸法の和", {"差_mm": 100, "許す差_mm": 20},
                      state, "寸法の比較", [original()], check=check)


def read_request():
    return reread_request(finding()["番号"], "Q5", crop={"資料番号": "別の切り出し"},
                          context={"候補": []})


def verified(answer, request):
    return {"幅_mm": answer["幅"]} if answer["せい"] == 500 and answer["幅"] in (300, 400) else None


def test_reread_reuses_original_prompt_and_compares_checked_value_only():
    request = read_request()
    prior = original()
    response = dict(prior["AI の答え"], 根拠="広げた切り出し")
    seen = []

    def read(payload, *, different_from):
        seen.append((payload, different_from))
        return "second", response

    output = run_reread(request, prior, finding(), original_attempt="first", read=read, check=verified,
                        timestamp="2026-12-01T00:00:00Z")
    payload, excluded = seen[0]
    assert payload["問い"] == ai_roles.spec("Q5")["prompt"]
    assert payload["役"] == "読む役"
    assert payload["見せる資料"] == {"資料番号": "別の切り出し"}
    assert prior["AI の答え"] not in payload.values()
    assert "検算" not in payload["問い"]
    assert excluded == ("first",)
    record = output["record"]
    assert record["状態"] == "確定"
    assert record["出どころ"] == "AI:Q11"
    assert record["AI の答え"] == response
    assert record["差し替え"] == {"前の値": {"幅_mm": 300}, "時刻": "2026-12-01T00:00:00Z"}
    assert record["頼った値"] == ["section", "sum"]
    assert record["値"]["差し替える記録"] == "section"
    assert record["値"]["続き"] == "9-1"
    assert output["questions"] == []


@pytest.mark.parametrize("response,session", [
    ({"幅": 400, "せい": 500, "見えた文字": "400×500", "根拠": "別"}, "second"),
    ({"幅": 300, "せい": 600, "見えた文字": "300×600", "根拠": "別"}, "second"),
    (original()["AI の答え"], "first"),
])
def test_disagreement_failed_numeric_check_or_reused_session_asks_i3(response, session):
    result = run_reread(read_request(), original(), finding(), original_attempt="first",
                        read=lambda req, **kwargs: (session, response), check=verified)
    assert result["record"]["状態"] == "不明"
    assert result["record"]["差し替え"] is None
    assert result["questions"][0]["入力の型"] == "I3"
    assert result["record"]["問いの番号"] == result["questions"][0]["番号"]


def test_shape_retry_once_preserves_raw_answers_and_requires_an_independent_trial():
    answers = iter([("second", {"幅": 300}), ("third", original()["AI の答え"])])
    excluded = []

    def read(req, *, different_from):
        excluded.append(different_from)
        return next(answers)

    result = run_reread(read_request(), original(), finding(), original_attempt="first", read=read, check=verified)
    assert excluded == [("first",), ("first", "second")]
    record = result["record"]
    assert record["AI の試行"][0]["答え"] == {"幅": 300}
    assert record["AI の試行"][0]["形の問題"]
    assert record["状態"] == "確定"


def test_missing_original_type_and_missing_crop_do_not_call_reader():
    for request in [reread_request("sum", None, crop="crop"), reread_request("sum", "Q5", crop=None),
                    reread_request("sum", "Q9", crop="crop")]:
        def read(*args, **kwargs):
            pytest.fail("未接続の依頼を呼んだ")

        result = run_reread(request, original(), finding(), original_attempt="first", read=read, check=verified)
        assert result["record"]["状態"] == "不明"
        assert result["record"]["AI の試行"] == []
        assert result["questions"][0]["入力の型"] == "I3"


def test_gate_counts_resolved_separately_from_open_question_and_never_accepts_closed_one():
    good = finding("確定", "通った")
    bad = dict(finding(), 番号="other")
    q = human_question(bad, "I3", "確かめてください")
    bad["問いの番号"] = q["番号"]
    gate = exit_gate("scope", [good, bad], questions=[q], min_ratio=0.75, max_open=0)
    assert gate["値"]["解消した件数"]["比較"] == "1/2"
    assert gate["値"]["解消または人へ"]["比較"] == "2/2"
    assert gate["値"]["開いた件数"] == 1
    assert gate["値"]["門"] == gates.PROVISIONAL
    assert gate["値"]["管理の問い"] is None
    closed = exit_gate("scope", [good, bad], questions=[dict(q, 状態="閉じた")])
    assert closed["値"]["解消または人へ"]["比較"] == "1/2"
    assert closed["値"]["問いへ未接続"] == ["other"]


def test_gate_distinguishes_empty_missed_and_proved_upstream():
    empty = exit_gate("scope", [], expected={"9-1": []})
    assert empty["値"]["解消した件数"]["割合"] is None
    omitted = exit_gate("scope", [], expected={"9-1": [original()]})
    assert omitted["値"]["門"] == gates.STOP
    assert omitted["値"]["管理の問い"]["入力の型"] == "I6"
    assert omitted["値"]["漏れの記録"] == ["section"]
    from_another_step = exit_gate("scope", [finding()], expected={"9-2b": [original()]})
    assert from_another_step["値"]["門"] == gates.STOP
    assert from_another_step["値"]["照合元を引き渡した件数"]["比較"] == "0/1"
    evidence = make_check("confirmed", "9-4", "通り芯", {"上流がずれる": True},
                          "確定", "確定済みの通り芯の位置が違う", [original()], check="通った")
    assert exit_gate("scope", [finding()], verified_upstream=[evidence])["値"]["門"] == gates.STOP
    assert exit_gate("scope", [finding()], verified_upstream=[dict(evidence, 確かめ="未")])["値"]["門"] == gates.PROVISIONAL


def test_review_uses_numbers_and_keeps_verified_unverified_and_refuted_findings():
    check = finding()
    gate = exit_gate("scope", [check])
    table = build_check_table([check], upstream_rows=[original()])
    req = review_request(table, gate)
    assert req["型"] == "Q12"
    assert req["問い"] == ai_roles.spec("Q12")["prompt"]
    assert req["門の数"]["解消した件数"]["比較"] == "0/1"
    assert [r["番号"] for r in req["表"]] == ["section", "sum"]
    assert all("根拠の位置" not in r and "AI の答え" not in r for r in req["表"])
    assert [r["番号"] for r in req["検算"]] == ["sum"]

    def point(target, comparator):
        return {"行": target, "数字": "100 mm", "合わない相手": comparator, "理由": "試験"}

    answer = {"ありえない": [point("sum", "通り芯間"), point("section", "幅"), point("unknown", "幅")]}
    attempts = iter([{}, answer])

    def verify(p):
        if p["行"] == "sum":
            return {"記録": "proof", "結果": "食い違う", "上流がずれる": True}
        assert p["行"] == "section"
        return {"記録": "disproof", "結果": "合う"}

    result = run_review(req, lambda _: next(attempts), verify=verify)
    assert result["summary"]["AI の答え"] == answer
    assert len(result["summary"]["AI の試行"]) == 2
    assert result["summary"]["値"]["指摘の数"] == 3
    assert [row["値"]["結果"] for row in result["records"]] == ["食い違う", "合う", "計算で確かめられない"]
    assert "proof" in result["records"][0]["頼った値"]
    assert result["questions"][0]["入力の型"] == "I6"
    result_gate = exit_gate("scope", [check], review=result)
    assert result_gate["値"]["門"] == gates.STOP
    assert result_gate["値"]["審査の結果"] == result["summary"]["番号"]


def test_review_two_bad_responses_remain_unverified():
    gate = exit_gate("scope", [finding()])
    result = run_review(review_request(build_check_table([finding()]), gate), lambda _: {})
    assert result["summary"]["状態"] == "不明"
    assert len(result["summary"]["AI の試行"]) == 2
    assert result["questions"][0]["入力の型"] == "I6"
    assert result["summary"]["AI の問い"]["状態"] == "不明"


def test_reread_question_accounts_for_original_unresolved_check():
    bad = finding()
    reread = run_reread(read_request(), original(), bad, original_attempt="first",
                        read=lambda *a, **k: ("second", {"幅": 400, "せい": 500,
                                                        "見えた文字": "400×500", "根拠": "別"}),
                        check=verified)
    gate = exit_gate("scope", [bad, reread["record"]], questions=reread["questions"])
    assert gate["値"]["解消した件数"]["比較"] == "0/2"
    assert gate["値"]["解消または人へ"]["比較"] == "2/2"
    assert gate["値"]["問いへ未接続"] == []


def test_gate_can_proceed_with_all_checks_confirmed_and_one_clear_review():
    check = finding("確定", "通った")
    pre_review = exit_gate("scope", [check])
    review = run_review(review_request(build_check_table([check]), pre_review), lambda _: {"ありえない": []})
    gate = exit_gate("scope", [check], review=review)
    assert gate["値"]["門"] == gates.GO
    assert gates.internal_report([gate])[0]["門の記録"] == "S9-gate"
    assert gate["番号"] not in review["summary"]["頼った値"]


def test_failed_transport_with_its_own_shape_retry_is_not_retried_again():
    calls = []

    def reader(request, **options):
        calls.append(request["番号"])
        return "second", {"失敗": "答えの形が検査を通らない", "送信回数": 2}

    result = run_reread(read_request(), original(), finding(), original_attempt="first",
                        read=reader, check=verified)
    assert calls == ["Q11-sum"]
    assert result["record"]["状態"] == "不明"
    assert result["record"]["AI の答え"]["送信回数"] == 2
