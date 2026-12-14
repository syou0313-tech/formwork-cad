"""照合値が欠けた保存回答を、誤った画像診断や処理例外に変えない。"""

import json
from hashlib import sha256

import pytest

from src.services.harness_v2 import rerun
from src.services.harness_v2.pipeline_ai import NO_RECORDED_ANSWER, PipelineAI, RecordedAnswers
from src.services.harness_v2.question_payload import Question, prompts
from src.services.harness_v2.reading_diagnosis import classify


def _incomplete_record(field, value="missing"):
    question = Question("Q12", "Q12-S0-synthetic", "受付", "全体", shown={"段の名前": "受付"})
    system, user = prompts(question)
    attempt = {
        "番号": question.number, "型": question.qid, "試行": 1,
        "資料の指紋": sha256(b"").hexdigest(),
        "表示文の指紋": sha256((system + "\0" + user).encode()).hexdigest(),
        "応答": {"success": True, "ありえない": []},
    }
    if value == "missing":
        del attempt[field]
    else:
        attempt[field] = value
    return question, RecordedAnswers([{"記録": {}, "試行": [attempt]}])


@pytest.mark.parametrize("field", ["資料の指紋", "表示文の指紋"])
@pytest.mark.parametrize("value", ["missing", None, ""])
def test_incomplete_signatures_refuse_replay_without_claiming_a_mismatch(field, value):
    question, answers = _incomplete_record(field, value)
    response, mismatch = answers.lookup(question, 1, None, *prompts(question))
    assert response == {"success": False, "error_code": NO_RECORDED_ANSWER}
    assert mismatch == "記録不足"


@pytest.mark.parametrize("field", ["資料の指紋", "表示文の指紋"])
def test_incomplete_replay_reaches_the_receipt_and_rerun_stop(field, tmp_path):
    question, answers = _incomplete_record(field)
    with PipelineAI(answers, None, {}) as ai:
        ai.submit(question).result(timeout=5)
        receipt = ai.receipts[question.number]
    assert classify(receipt) == "再生回答なし"
    assert receipt["試行"][0]["再生不一致"] == "記録不足"
    assert receipt["AI の問い"]["答え"] is None
    (tmp_path / "S0.json").write_text(
        json.dumps({"質問の記録": [receipt]}, ensure_ascii=False), encoding="utf-8"
    )
    assert rerun.replay_misses(tmp_path, ["S0"]) == [question.number]
