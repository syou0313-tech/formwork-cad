"""読取のハーネス v2 の AI の口（Q2 判断する役・Q12 審査役・板 T-V2-S1 の 1-6・1-7）。外の AI は使わない（偽の AI）。"""
import io
import json
from decimal import Decimal

import httpx
import pytest
from PIL import Image

from src.services.anthropic_service import AnthropicService
from src.services.harness_v2 import ai_roles
from src.services.harness_v2 import s1_page_roles as s1

SIZE = (1000.0, 700.0)
s1_SIZE = (1191.0, 842.0)   # S1 の試験の頁の大きさ（block・members の語の位置に合わせる）


class FakeService:
    """AnthropicService と同じ口。spend（台帳）があれば取り置きと使用量の精算をする"""

    def __init__(self, answers, model="claude-fable-5-1"):
        self.answers = list(answers)
        self.calls = []
        self.spend = None
        self.model = model

    async def analyze_with_prompt(self, image_data, system_prompt, user_prompt, use_pro=True, response_schema=None,
                                  mime_type="image/png"):
        self.calls.append({"image": image_data, "system": system_prompt, "user": user_prompt, "schema": response_schema})
        answer = self.answers.pop(0)
        if answer is None:
            return {"success": False, "error_code": "E_AI_PARSE", "error": "壊れた答え"}
        if answer == "rate":   # 形でない失敗（網の混み）。問い直さない
            return {"success": False, "error_code": "E_AI_RATE_LIMIT", "error": "混んでいる"}
        attempt = await self.spend.reserve(self.model, Decimal(1))
        await attempt.settle({"input_tokens": 10_000, "output_tokens": 1_000})
        return {**answer, "success": True, "model_used": self.model, "raw_response": "x", "model_fallback": False}


def _service(answers):
    service = FakeService(answers)
    ledger = ai_roles.AiLedger()
    service.spend = ledger
    return service, ledger


def _page_image(page):
    return Image.new("RGB", (2000, 1400), "white")


def _request(page=3, area=(800.0, 600.0, 990.0, 690.0)):
    return {"型": "Q2", "頁": page, "図名": "構造概要", "表題欄の範囲": list(area) if area else None}


def test_judge_sends_the_spec_prompt_with_thumbnail_and_title_block():
    service, ledger = _service([{"役目": "特記仕様", "図名の文字": "構造概要", "根拠": "右の表題欄 (120,40)"}])
    judge = ai_roles.make_judge(service, ledger, _page_image, {3: SIZE})
    answer = judge(_request())
    assert answer["役目"] == "特記仕様"
    call = service.calls[0]
    # 役の頭 → COMMON → 積算の考え方（D44）
    assert call["system"].startswith("あなたの役は「判断する役」です。")
    assert "決めるのはプログラムで" in call["system"] and "積算の考え方" not in call["system"].split("\n")[0]
    assert "符号は、同じ形" in call["system"]
    assert s1.Q2_PROMPT in call["user"] and "左が頁全体の縮小図、右が表題欄の切り出し" in call["user"]
    assert call["schema"]["properties"]["役目"]["enum"] == s1.Q2_CHOICES
    with Image.open(io.BytesIO(call["image"])) as image:
        assert image.width > ai_roles.THUMB_LONG_SIDE   # 縮小図の右に切り出しが付いた
        assert max(image.size) <= ai_roles.THUMB_LONG_SIDE + 16 + ai_roles.CROP_LONG_SIDE
    # 実額: 1 万 + 千 トークン × fable-5-1（10・50 米ドル／100 万）= 0.15
    assert ledger.spent == Decimal("0.15")
    assert ledger.calls[0]["成功"] and ledger.calls[0]["米ドル"] == "0.15" and ledger.calls[0]["モデル"] == "claude-fable-5-1"


def test_judge_without_title_block_sends_only_the_thumbnail_and_says_so():
    service, ledger = _service([{"役目": "不明", "図名の文字": "", "根拠": "読めない"}])
    judge = ai_roles.make_judge(service, ledger, _page_image, {3: SIZE})
    judge(_request(area=None))
    call = service.calls[0]
    assert "切り出しはありません" in call["user"]
    with Image.open(io.BytesIO(call["image"])) as image:
        assert max(image.size) == ai_roles.THUMB_LONG_SIDE


def test_two_failures_in_a_row_stop_the_calls_and_answer_unknown():
    service, ledger = _service(["rate", "rate", {"役目": "詳細図", "図名の文字": "", "根拠": ""}])
    judge = ai_roles.make_judge(service, ledger, _page_image, {p: SIZE for p in (1, 2, 3)})
    answers = [judge(_request(page=p)) for p in (1, 2, 3)]
    assert [a["役目"] for a in answers] == ["不明", "不明", "不明"]
    assert len(service.calls) == 2                     # 3 つ目は呼んでいない
    assert ledger.stopped and "続けて 2 回失敗" in ledger.stopped
    assert ledger.summary()["呼ばなかった問い"] == 1 and ledger.summary()["失敗"] == 3


def test_one_failure_then_success_does_not_stop():
    service, ledger = _service(["rate", {"役目": "詳細図", "図名の文字": "", "根拠": ""}, "rate"])
    judge = ai_roles.make_judge(service, ledger, _page_image, {p: SIZE for p in (1, 2, 3)})
    assert [judge(_request(page=p))["役目"] for p in (1, 2, 3)] == ["不明", "詳細図", "不明"]
    assert ledger.stopped is None and len(service.calls) == 3


def test_broken_answer_is_asked_again_once_in_another_call():
    """after.json ②: 形が壊れた答え（E_AI_PARSE）は別の 1 本に同じ問いを 1 回だけ投げ直す。台帳に問いの番号と試行が残る"""
    good = {"役目": "詳細図", "図名の文字": "構造概要", "根拠": "右下"}
    service, ledger = _service([None, good])
    judge = ai_roles.make_judge(service, ledger, _page_image, {3: SIZE})
    answer = judge({**_request(), "番号": "Q2-S1-x-p3"})
    assert answer["役目"] == "詳細図" and len(service.calls) == 2
    assert service.calls[0]["user"] == service.calls[1]["user"] and service.calls[0]["image"] == service.calls[1]["image"]
    assert [(c["番号"], c["試行"], c["成功"]) for c in ledger.calls] == [("Q2-S1-x-p3", 1, False), ("Q2-S1-x-p3", 2, True)]
    assert ledger.stopped is None and ledger.failures_in_row == 0


def test_answer_outside_the_choices_is_a_broken_shape_and_two_broken_answers_become_unknown():
    """① 形の検査: 選択肢に無い役目は壊れた答え（捨てずに台帳へ）。② 問い直しも壊れたら「不明」。3 本目は送らない"""
    bad = {"役目": "配置図", "図名の文字": "構造概要", "根拠": "x"}
    service, ledger = _service([bad, {"役目": "詳細図", "図名の文字": "構造概要"}, {"役目": "詳細図", "図名の文字": "", "根拠": ""}])
    judge = ai_roles.make_judge(service, ledger, _page_image, {3: SIZE})
    assert judge(_request())["役目"] == "不明"
    assert len(service.calls) == 2
    assert "選択肢に無い" in ledger.calls[0]["理由"] and ledger.calls[0]["壊れた答え"]["役目"] == "配置図"
    assert "欄「根拠」が無い" in ledger.calls[1]["理由"] and ledger.calls[1]["試行"] == 2
    assert ai_roles.shape_problem("Q2", {"役目": "詳細図", "図名の文字": "a", "根拠": "b"}) is None
    assert ai_roles.shape_problem("Q12", {"ありえない": [{"行": "p1"}]}) == "欄「ありえない」の 1 件に欄が欠ける"


def test_network_failure_is_not_asked_again():
    service, ledger = _service(["rate", {"役目": "詳細図", "図名の文字": "", "根拠": ""}])
    judge = ai_roles.make_judge(service, ledger, _page_image, {3: SIZE})
    assert judge(_request())["役目"] == "不明" and len(service.calls) == 1


def test_page_that_cannot_be_drawn_becomes_unknown_without_calling_the_ai():
    """画像の描画の例外で流しを止めない。AI を呼ばずに「不明」、台帳に理由（失敗の続きには数えない）"""
    service, ledger = _service([{"役目": "詳細図", "図名の文字": "", "根拠": ""}])

    def broken(page):
        raise OSError("poppler が落ちた")

    judge = ai_roles.make_judge(service, ledger, broken, {3: SIZE})
    answer = judge({**_request(), "番号": "Q2-S1-x-p3"})
    assert answer["役目"] == "不明" and "頁の画像を描けない" in answer["根拠"] and not service.calls
    assert ledger.calls == [{"型": "Q2", "頁": 3, "番号": "Q2-S1-x-p3", "成功": False, "呼ばなかった": True,
                             "理由": "頁の画像を描けない（OSError: poppler が落ちた）"}]
    assert ledger.failures_in_row == 0 and ledger.stopped is None


def test_reread_q11_widens_the_crop_keeps_the_q2_question_and_hides_the_first_answer():
    """⑦ 読み直し（Q11.json）: 元の型の問いの文のまま・前の答えは見せない・切り出しを広げる。台帳は型 Q11・元の型 Q2"""
    answer = {"役目": "詳細図", "図名の文字": "構造概要", "根拠": "x"}
    service, ledger = _service([answer, answer])
    judge = ai_roles.make_judge(service, ledger, _page_image, {3: SIZE})
    judge({**_request(), "番号": "Q2-S1-x-p3"})
    judge({**_request(), "型": "Q11", "元の型": "Q2", "番号": "Q11-S1-x-p3", "読み直し": True})
    first, again = service.calls
    assert first["user"] == again["user"] and first["schema"] == again["schema"]     # 前の答えも「合わなかった」事も書かない
    with Image.open(io.BytesIO(first["image"])) as a, Image.open(io.BytesIO(again["image"])) as b:
        assert b.width > a.width                                                    # 切り出しが広い
    assert (ledger.calls[1]["型"], ledger.calls[1]["元の型"], ledger.calls[1]["番号"]) == ("Q11", "Q2", "Q11-S1-x-p3")


def test_cost_cap_stops_before_sending():
    service = AnthropicService(api_key="test-secret", model_pro="claude-fable-5-1", model_flash="claude-sonnet-5-5")
    ledger = ai_roles.AiLedger(cap_usd=Decimal("0.01"))
    ledger.spent = Decimal("0.01")
    service.spend = ledger
    judge = ai_roles.make_judge(service, ledger, _page_image, {3: SIZE})
    assert judge(_request())["役目"] == "不明"           # 網に出る前に上限で止まる（送っていない）
    assert ledger.stopped and "上限" in ledger.stopped


def test_reviewer_sends_text_only_with_the_table_and_gate_numbers():
    service, ledger = _service([{"ありえない": [{"行": "p3", "数字": "伏図 0", "合わない相手": "伏図の無い階", "理由": "2 階の伏図が無い"}]}])
    reviewer = ai_roles.make_reviewer(service, ledger)
    answer = reviewer({"表": [{"page": 3, "役目": "基礎伏図"}], "門の数": {"決まった": 1, "全部": 1},
                       "検算": [{"何": "リストの頁が無い", "行": "全体", "数字": "リスト 0 枚", "理由": "x"}]})
    call = service.calls[0]
    assert call["image"] is None                         # 審査役に図面の画像は見せない
    assert call["system"].startswith("あなたは型枠の積算士です。\n\n")
    assert call["user"].startswith("次の表は、頁の役目 の段の結果です。")
    assert "頁の役目 の段の結果" in call["user"] and "{段の名前}" not in call["user"]
    assert '"役目": "基礎伏図"' in call["user"] and '"決まった": 1' in call["user"]
    assert '"何": "リストの頁が無い"' in call["user"]                 # プログラムの検算も見せる（監査 T-V2-S1-A 10）
    assert answer["ありえない"][0]["合わない相手"] == "伏図の無い階"


def test_reviewer_failure_is_recorded_by_s1_not_dropped():
    service, ledger = _service([None, None])    # 壊れた答え → 問い直し（after.json ②）も壊れた
    reviewer = ai_roles.make_reviewer(service, ledger)
    words = {1: [{"text": "FG1", "bbox_2d": [0.2, 0.2, 0.22, 0.21]}]}
    result = s1.run_pages("set.pdf", "abcdef123456", words, {1: SIZE}, reviewer=reviewer)
    assert len(service.calls) == 2 and [c["試行"] for c in ledger.calls] == [1, 2]
    assert result["summary"]["review_ai_error"] and "E_AI_PARSE" in result["summary"]["review_ai_error"]
    failed = [r for r in result["records"] if r["番号"].endswith("-review-ai")]
    assert len(failed) == 1 and failed[0]["状態"] == "不明" and "審査役の答えが得られない" in failed[0]["理由"]
    question = next(q for q in result["questions"] if q["番号"] == failed[0]["問いの番号"])
    assert question["入力の型"] == "I6" and question["状態"] == "開いている"
    assert result["gate"]["門"] == "仮で進める"


@pytest.mark.asyncio
async def test_anthropic_service_sends_text_only_when_no_image(monkeypatch):
    original = httpx.AsyncClient
    requests = []
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 100}}},
              {"type": "content_block_delta", "delta": {"type": "text_delta", "text": '{"ありえない": []}'}},
              {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 5}},
              {"type": "message_stop"}]

    def handle(request):
        requests.append(request)
        return httpx.Response(200, text="".join("data: " + json.dumps(e) + "\n\n" for e in events))

    monkeypatch.setattr("src.services.anthropic_service.httpx.AsyncClient",
                        lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    service = AnthropicService(api_key="test-secret", model_pro="claude-fable-5-1", model_flash="claude-sonnet-5-5")
    ledger = ai_roles.AiLedger()
    service.spend = ledger
    result = await service.analyze_with_prompt(None, "system", "user")
    content = json.loads(requests[0].content)["messages"][0]["content"]
    assert result["success"] is True and result["ありえない"] == []
    assert [c["type"] for c in content] == ["text"]
    assert ledger.last_usage["米ドル"] is not None      # 使用量が台帳に届いた


def test_broken_shape_then_wrong_title_text_is_one_retry_in_total():
    """監査 T-V2-S0c-A 6: 1 本目が壊れた形（E_AI_PARSE）・2 本目が字面の合わない答え → 送るのは 2 本だけ（頁がもう一度呼ばない）。
    合わない答えは捨てずに台帳へ。役目は決めずに人に聞く"""
    from tests.test_harness_v2_s1 import block, members

    wrong = {"役目": "詳細図", "図名の文字": "柱位置図", "根拠": "右下"}
    service, ledger = _service([None, wrong, {"役目": "詳細図", "図名の文字": "柱芯線図", "根拠": "右下"}])
    judge = ai_roles.make_judge(service, ledger, _page_image, {1: s1_SIZE})
    result = s1.run_pages("x.pdf", "abcdef123456", {1: block(name="柱芯線図", number="S-2") + members()}, {1: s1_SIZE},
                          judge=judge)
    assert len(service.calls) == 2
    assert [(c["試行"], c["成功"]) for c in ledger.calls] == [(1, False), (2, False)]
    assert "一字一句" in ledger.calls[1]["理由"] and ledger.calls[1]["壊れた答え"]["図名の文字"] == "柱位置図"
    row = result["pages"][0]
    assert row["役目"] is None and len(row["Q2 の試行"]) == 1
    assert any(q["番号"] == "Q-S1-abcdef123456-p1-role" for q in result["questions"])


def test_literal_check_keeps_every_character_but_ignores_spaces():
    exact = {"文字": "柱芯線図（１）", "一字一句": True}
    ok = {"役目": "詳細図", "図名の文字": "柱芯線図 （１）", "根拠": "x"}
    assert ai_roles.shape_problem("Q2", ok, literal=exact) is None
    assert "一字一句" in ai_roles.shape_problem("Q2", {**ok, "図名の文字": "柱芯線図(1)"}, literal=exact)
    assert ai_roles.shape_problem("Q2", {**ok, "図名の文字": "柱芯線図(1)"},
                                  literal={"文字": "柱芯線図（１）", "一字一句": False}) is None
