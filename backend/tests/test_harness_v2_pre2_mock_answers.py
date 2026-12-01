"""開発用の文字代役を、実際の問いの受け口に接続して確かめる。"""

from pathlib import Path
import sys

import pytest

from src.services.harness_v2 import s3_stage
from test_harness_v2_pipeline import bridge


@pytest.fixture
def text_mock(monkeypatch):
    folder = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e"
    monkeypatch.syspath_prepend(str(folder))
    from mock_answers_text import DrawingTextAnswers

    return DrawingTextAnswers()


def ask_cell(ai, text, heading, number, *, stage="S3"):
    return ai.for_stage(stage)({
        "型": "Q5",
        "番号": number,
        "符号": ["C1"] if stage == "S3" else "C1",
        "列の見出し": heading,
        "文字データ": text,
        "問い": "寸法の試験",
        "見せる図": {"頁": 1, "bbox_pt": [10, 10, 20, 20]},
    })


@pytest.mark.parametrize(("text", "heading", "width", "depth"), [
    ("１，０５０×６５０", "2階／B×D", 1050, 650),
    ("375", "幅", 375, None),
    ("875", "せい", None, 875),
    ("140", "厚さ", None, None),
])
def test_cell_mock_returns_dimensions_and_the_exact_literal(text_mock, text, heading, width, depth):
    with bridge(text_mock) as ai:
        answer = ask_cell(ai, text, heading, "Q5-plain")
    assert (answer["幅"], answer["せい"], answer["見えた文字"]) == (width, depth, text)
    assert "開発用" in answer["根拠"]


@pytest.mark.parametrize("text", ["", "2-D16@100", "375", "1,05×650", "375×650 420×630"])
def test_cell_mock_leaves_ambiguous_text_unknown(text_mock, text):
    with bridge(text_mock) as ai:
        answer = ask_cell(ai, text, "B×D", "Q5-unknown")
    assert (answer["幅"], answer["せい"], answer["見えた文字"]) == (None, None, "")


def test_cell_mock_does_not_replace_another_stage(text_mock):
    with bridge(text_mock) as ai:
        answer = ask_cell(ai, "375×650", "B×D", "Q5-other", stage="S6")
    assert answer["幅"] is None and answer["見えた文字"] == ""


def test_note_mock_uses_original_scope_and_stays_provisional(text_mock):
    sentence = "２階では、小梁は、特記なき限り４２０×６３０とする。"
    source = {"番号": "note", "頁": 1, "原文": sentence, "範囲_紙pt": [10, 10, 30, 30]}
    with bridge(text_mock) as ai:
        result = s3_stage.read_defaults([source], [], judge=ai.for_stage("S3"))
        receipt, = ai.receipts.values()
    answer, = receipt["AI の問い"]["答え"]["既定"]
    assert answer == {
        "部材": "小梁", "範囲": "２階", "符号": None, "断面": "４２０×６３０", "原文": sentence,
    }
    record, = result["records"]
    assert record["状態"] == "仮"
    assert record["値"]["断面"] == {"幅": 420, "せい": 630}
    assert result["questions"][0]["状態"] == "開いている"


def test_note_mock_ignores_unrelated_sentences_and_preserves_symbol(text_mock):
    first = "仕様の詳細は別紙とする。"
    second = "小梁は、指示なき限りB31による。"
    with bridge(text_mock) as ai:
        answer = ai.for_stage("S3")({
            "型": "Q6", "番号": "Q6-symbol", "資料": {
                "頁": 1, "原文": first + "\n" + second, "範囲_紙pt": [10, 10, 30, 30],
            },
        })
    assert answer == {"既定": [
        {"部材": "小梁", "範囲": "", "符号": "B31", "断面": None, "原文": second},
    ]}
