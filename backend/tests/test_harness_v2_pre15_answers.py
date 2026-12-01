"""開発用回答の追加と、単独回答の差分を確かめる。"""

import importlib.util
import json
from pathlib import Path

VERIFY = Path(__file__).resolve().parents[2] / "docs" / "verification"
AREA = VERIFY / "harness-v2-pre15"


def test_added_answers_keep_existing_answers_and_mark_development_use():
    base = json.loads((VERIFY / "harness-v2-e2e/answers/B.json").read_text())
    combined = json.loads((AREA / "B.json").read_text())
    assert combined["原本の指紋"] == base["原本の指紋"]
    assert combined["AI への問い"] == base["AI への問い"]
    before = base["人への問い"]
    after = combined["人への問い"]
    assert {number: after[number] for number in before} == before
    added = set(after) - set(before)
    assert added
    evidence = (AREA / "evidence.md").read_text()
    questions = (AREA / "questions.md").read_text()
    for number in added:
        row = after[number]
        assert row["扱い"] == row["答え"]["理由"] == "開発用の代役・翔さんは未確認"
        assert evidence.count(f"| `{number}` |") == 1
        assert questions.count(f"| `{number}` |") == 1


def test_comparison_registers_a_change_outside_the_answer_dependencies():
    spec = importlib.util.spec_from_file_location("pre15_inspect", AREA / "inspect_run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def link(number, state, source=None):
        return {
            "番号": number, "状態": state, "値": {"断面の記録": source},
            "根拠の位置": {"頁": "p40"}, "頼った値": [source] if source else [],
        }

    target = {"番号": "table", "根拠の位置": {"頁番号": 59}}
    other = {"番号": "other-table", "根拠の位置": {"頁番号": 50}, "値": 1}
    before = {
        "照合": [link("dependent", "仮", "table"), link("independent", "仮")],
        "断面": [target, {**other, "差し替え": {"前の値": 2, "時刻": "01:00"}}],
    }
    after = {
        "照合": [link("dependent", "確定", "table"), link("independent", "確定")],
        "断面": [target, {**other, "差し替え": {"前の値": 2, "時刻": "01:30"}}],
    }
    result = module.compare_links(before, after, 59, "Q-role")
    assert result["答えに頼る符号"] == 1
    assert result["答えに頼らない符号"] == 1
    assert result["答えに頼らない差分"] == ["independent"]
    assert result["ほかの頁の断面台帳の値・状態の差分"] == []
    assert result["ほかの頁の断面台帳で時刻だけが違う件数"] == 1
