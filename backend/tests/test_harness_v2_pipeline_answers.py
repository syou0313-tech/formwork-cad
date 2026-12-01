import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

RUNNER = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/run_answers.py"
spec = importlib.util.spec_from_file_location("run_answers", RUNNER)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_role_substitute_matches_number_and_type():
    answer = {"役目": "基礎伏図", "図名の文字": "", "根拠": runner.DEVELOPMENT}
    send = runner.AnswerMock({"Q2-test": answer})
    question = SimpleNamespace(number="Q2-test", qid="Q2", base="Q2", shown={})
    selected = asyncio.run(send(question, 1, None, "", ""))
    assert json.loads(selected["raw_response"]) == answer
    question.number = "Q2-other"
    assert asyncio.run(send(question, 1, None, "", ""))["役目"] == "不明"


def test_boundary_uses_existing_question_and_leaves_other_figures_held():
    def default_split(*_args):
        return {
            "figures": [
                {"s0": "main", "number": "S1-main", "読む": True},
                {"s0": "other", "number": "S1-other", "読む": False, "答え待ち": "Q-x-untitled"},
            ],
            "questions": [{"番号": "Q-x-untitled", "状態": "開いている"}],
        }

    boundaries = {
        "Q-x-untitled": {
            "問い": "Q-x-split",
            "差し替える図": ["main"],
            "図名": "1階伏図",
            "役目": "床伏図・梁伏図",
        },
    }
    split = runner.with_boundaries(default_split, boundaries)(
        {"page": 38},
        {"page": 38, "役目の状態": "確定"},
        "test",
        "tag",
        [],
    )
    assert [q["番号"] for q in split["questions"]] == ["Q-x-untitled", "Q-x-split"]
    assert [f.get("答え待ち") for f in split["figures"]] == ["Q-x-split", "Q-x-untitled"]
    assert all(not f["読む"] for f in split["figures"])

    boundaries["Q-x-untitled"]["差し替える図"] = ["not-current"]
    with pytest.raises(ValueError, match="図が一致"):
        runner.with_boundaries(default_split, boundaries)({"page": 38}, {}, "test", "tag", [])
