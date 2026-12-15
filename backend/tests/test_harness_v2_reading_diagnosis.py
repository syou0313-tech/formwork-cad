"""保存回答の再利用可否・AI自身の判断・後続検算を取り違えない。"""
from types import SimpleNamespace
from hashlib import sha256

import pytest

from src.services.harness_v2.pipeline_ai import NO_RECORDED_ANSWER, RecordedAnswers
from src.services.harness_v2.reading_diagnosis import classify, counts, member_issues


@pytest.mark.parametrize("attempt, expected", [
    ({"呼ばなかった": True}, "未送信"),
    ({"理由": NO_RECORDED_ANSWER}, "再生回答なし"),
    ({"理由": NO_RECORDED_ANSWER, "再生不一致": "画像"}, "再生画像の不一致"),
    ({"理由": NO_RECORDED_ANSWER, "再生不一致": "記録なし"}, "再生記録なし"),
    ({"理由": NO_RECORDED_ANSWER, "再生不一致": "指示文"}, "再生指示文の不一致"),
    ({"理由": "TimeoutError"}, "応答取得失敗"),
    ({"理由": "E_AI_PARSE"}, "回答形式の不一致"),
    ({"壊れた答え": {}}, "回答形式の不一致"),
])
def test_no_answer(attempt, expected):
    row = {"AI の問い": {"答え": None}, "試行": [{"成功": False, **attempt}]}
    assert classify(row) == expected


def test_answer_verification_and_retries():
    receipt = {"指示文": {"型": "Q8"}, "AI の問い": {"答え": {"種類": "不明"}},
               "試行": [{"成功": False, "理由": "E_AI_PARSE"}, {"成功": True}]}
    assert classify(receipt) == "AIが判読不能と回答"
    receipt["AI の問い"]["答え"] = {"種類": "独立基礎"}
    assert classify(receipt) == "対応先なし"
    receipt["段の検算"] = {"結果": "通らない", "採否": "通らない"}
    assert classify(receipt) == "検算不一致"
    receipt["段の検算"]["結果"] = "通った"
    assert classify(receipt) == "判定記録不足"
    receipt["段の検算"]["読み直す前の答え"] = {"種類": "柱"}
    assert classify(receipt) == "再読取の不一致"
    receipt["段の検算"]["採否"] = "通った"
    receipt["採用した段の記録"] = [{"状態": "確定", "確かめ": "通った", "出どころ": "AI:Q8"}]
    assert counts([receipt]) == {"照合して採用": 1}
    receipt["採用した段の記録"][0]["支えの候補外"] = True
    assert classify(receipt) == "支えの候補外"
    assert classify({}) == "判定記録不足"


def test_replay_does_not_relax_image_or_prompt_checks():
    question = SimpleNamespace(number="q", qid="Q7", base="Q7")
    reply = {"success": True}
    saved = RecordedAnswers([{"記録": {}, "試行": [{"番号": "q", "型": "Q7", "試行": 1,
        "資料の指紋": sha256(b"image").hexdigest(), "表示文の指紋": sha256(b"system\0user").hexdigest(),
        "応答": reply}]}])
    assert saved.lookup(question, 1, b"image", "system", "user") == (reply, None)
    for n, image, text, why in [(1, b"other", "user", "画像"), (1, b"image", "other", "指示文"),
                                (2, b"image", "user", "記録なし")]:
        assert saved.lookup(question, n, image, "system", text) == (
            {"success": False, "error_code": NO_RECORDED_ANSWER}, why)


def test_quantity_diagnosis_requires_evidence_and_retains_all_distinct_issues():
    row = {"状態": "不明", "問いの番号": "q", "不足した欄": ["S6 符号", "S6 種類"],
           "値": {"積算入力の食い違い": {"高さ_mm": [1, 2]}}}
    pending = {"q": "厚さの回答待ち"}
    assert member_issues(row, pending) == ["符号", "種類", "厚さの回答待ち", "高さの根拠の矛盾"]
    assert member_issues({**row, "状態": "確定"}, pending) == []
    assert member_issues({"状態": "不明", "問いの番号": "other"}, pending) == []


def test_reread_without_an_answer_cannot_be_a_disagreement():
    receipt = {"指示文": {"型": "Q8"}, "AI の問い": {"答え": {"種類": "柱"}},
               "記録": {"確かめ": "通らない"}, "読み直しの問い": {"答え": None},
               "試行": [{"成功": True}, {"型": "Q11", "成功": False, "理由": NO_RECORDED_ANSWER,
                                        "再生不一致": "画像"}]}
    assert classify(receipt) == "再生画像の不一致"
    receipt["読み直しの問い"]["答え"] = {"種類": "柱", "根拠": "別の位置"}
    receipt["試行"][-1] = {"型": "Q11", "成功": True}
    assert classify(receipt) == "検算不一致"
    receipt["読み直しの問い"]["答え"] = {"種類": "独立基礎"}
    assert classify(receipt) == "再読取の不一致"


@pytest.mark.parametrize("cause", ["画像", "指示文", "記録なし", "記録不足", None, ["画像"]])
def test_replaying_a_refusal_preserves_only_known_causes(cause):
    question = SimpleNamespace(number="q", qid="Q7", base="Q7")
    failure = {"success": False, "error_code": NO_RECORDED_ANSWER}
    attempt = {
        "番号": "q", "型": "Q7", "試行": 1, "資料の指紋": sha256(b"image").hexdigest(),
        "表示文の指紋": sha256(b"system\0user").hexdigest(), "応答": failure,
    }
    if cause is not None:
        attempt["再生不一致"] = cause
    saved = RecordedAnswers([{"記録": {}, "試行": [attempt]}])
    expected = cause if isinstance(cause, str) else None
    assert saved.lookup(question, 1, b"image", "system", "user") == (failure, expected)
    assert saved.lookup(question, 1, b"other", "system", "user") == (failure, "画像")
    assert saved.lookup(question, 1, b"image", "system", "changed") == (failure, "指示文")
