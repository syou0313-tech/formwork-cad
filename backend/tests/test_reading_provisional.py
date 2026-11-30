"""図ごとの読みで、決めきれない種類を「仮」で返させる（`reading/provisional.py`・板 T-P1 の (3)・決定 22）。

- 既定（設定 READING_PROVISIONAL_KINDS が空）は前の指示・答えの形をそのまま送る（指紋で照合）
- 設定した種類だけ、共通の指示の 2 つ目が仮の文になり、測る段の unknown の行が替わり、答えの形に provisional が入る
- 仮と答えた形は候補（導出）にせず、仮の種類と推奨の寸法つきの確かめ（kind_provisional）になる（黙って捨てない）
- 読んだ結果と要求の記録に、仮を許したかが残る
"""
import hashlib

import pytest

from src.config import settings
from src.services.reading import estimator_role as role
from src.services.reading import figure_reading as fr
from src.services.reading import knowledge
from src.services.reading import provisional as prov
from tests.test_reading_figure_reading import FakeService, _read

# T-P1 の (3) の前の共通の知識の文（`d6c0ee67` の prompt_block()）と、測る段の指示の指紋。既定はこれをそのまま送る
PLAIN_BLOCK_SHA256 = "226874f9694049563b5183a44fdf7c8d1a5c225e2e17c70d6ddf1d535d027a7c"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "READING_PROVISIONAL_KINDS", "all")


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(settings, "READING_PROVISIONAL_KINDS", "")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_default_allows_no_provisional_and_sends_the_previous_knowledge():
    assert settings.READING_PROVISIONAL_KINDS == ""
    assert prov.enabled_kinds() == frozenset()
    assert _sha(knowledge.prompt_block()) == PLAIN_BLOCK_SHA256
    assert knowledge.prompt_block(False) == knowledge.prompt_block()
    assert knowledge.stamp() == {"version": knowledge.VERSION, "sha256": knowledge.fingerprint()}


def test_provisional_block_replaces_only_the_second_instruction():
    plain, provisional = knowledge.prompt_block(), knowledge.prompt_block(True)
    old = "- " + knowledge.INSTRUCTIONS[1]
    assert old in plain and old not in provisional
    assert provisional == plain.replace(old, "- " + knowledge.PROVISIONAL_INSTRUCTION)
    assert knowledge.stamp(True)["version"] == knowledge.VERSION + "+provisional"
    assert knowledge.stamp(True)["sha256"] != knowledge.stamp()["sha256"]


@pytest.mark.parametrize("kind", prov.FIGURE_KINDS)
def test_every_measure_task_has_the_unknown_line_to_replace(kind, on):
    task = fr.PROMPTS[kind][2]
    assert prov.PLAIN_UNKNOWN_LINE in task
    changed = prov.measure_task(task, kind)
    assert changed == task.replace(prov.PLAIN_UNKNOWN_LINE, prov.PROVISIONAL_UNKNOWN_LINE, 1)
    assert changed.count(prov.PLAIN_UNKNOWN_LINE) == 1 and prov.PROVISIONAL_UNKNOWN_LINE in changed


def test_provisional_2_marks_only_shapes_that_would_have_been_unknown():
    # provisional-1 は「確かに言える時だけ false」で、迷いの無い形まで仮にした（正しく 21→7）。仮は unknown の代わりだけ
    assert prov.VERSION == "provisional-2"
    assert "確かに言える時だけ" not in prov.PROVISIONAL_UNKNOWN_LINE
    assert "unknown と答えるしか無い形だけ" in prov.PROVISIONAL_UNKNOWN_LINE
    assert "少し迷いがあっても false" in prov.PROVISIONAL_UNKNOWN_LINE
    assert "読みにくい値" not in knowledge.PROVISIONAL_INSTRUCTION
    assert "「分からない」と答えるしか無い形だけ" in knowledge.PROVISIONAL_INSTRUCTION


@pytest.mark.parametrize("kind", prov.FIGURE_KINDS)
def test_schema_with_provisional_stays_within_api_grammar_limits(kind):
    from src.services.anthropic_service import normalize_schema, schema_within_api_limits

    schema = fr.measure_schema(kind, provisional=True)
    assert schema_within_api_limits(normalize_schema(schema))
    item = schema["properties"]["shapes"]["items"]
    assert item["properties"]["provisional"] == {"type": "BOOLEAN"} and "provisional" in item["required"]
    assert "provisional" not in fr.measure_schema(kind)["properties"]["shapes"]["items"]["properties"]


def _answers(provisional_flag):
    shape = {"id": "s1", "left": 40, "top": 20, "right": 60, "bottom": 80, "kind": "low_wall",
             "symbol": "", "seen": "上が閉じている・次の候補は立上り"}
    if provisional_flag is not None:
        shape["provisional"] = provisional_flag
    return [{"shapes": [{"id": "s1", "seen": "縦の形"}]}, {"shapes": [shape]}]


def test_off_sends_the_previous_measure_prompt_and_schema(off):
    service = FakeService(_answers(None))
    reader = fr.SectionReader(service)
    result = _read(reader)
    measure = service.calls[1]
    assert measure["system_prompt"] == role.PLAIN_HEAD + fr.SECTION_SYSTEM + knowledge.prompt_block()
    assert prov.PLAIN_UNKNOWN_LINE in measure["user_prompt"]
    assert measure["response_schema"] == fr.MEASURE_SCHEMA
    assert result["candidates"] and result["questions"] == []
    assert result["provisional"] == {"version": None, "figure_kind": "section", "enabled": False}
    assert result["knowledge"] == knowledge.stamp()
    assert [r["provisional"] for r in reader.requests] == [False, False]


def test_on_sends_the_provisional_prompt_and_a_provisional_kind_becomes_a_confirmation(on):
    service = FakeService(_answers(True))
    reader = fr.SectionReader(service)
    result = _read(reader)
    enumerate_call, measure = service.calls
    for call in (enumerate_call, measure):
        assert knowledge.PROVISIONAL_INSTRUCTION in call["system_prompt"]
        assert knowledge.INSTRUCTIONS[1] not in call["system_prompt"]
    assert prov.PROVISIONAL_UNKNOWN_LINE in measure["user_prompt"]
    assert measure["response_schema"] == fr.measure_schema("section", provisional=True)
    assert result["candidates"] == []
    question, = result["questions"]
    assert (question["reason"], question["kind"], question["provisional"]) == ("kind_provisional", "low_wall", True)
    assert (question["suggested_thickness_mm"], question["suggested_height_mm"]) == (100, 300)
    assert question["evidence"]["seen"].endswith("次の候補は立上り")
    assert result["provisional"] == {"version": prov.VERSION, "figure_kind": "section", "enabled": True}
    assert result["knowledge"] == knowledge.stamp(True)
    assert [r["provisional"] for r in reader.requests] == [True, True]


def test_on_a_sure_answer_stays_a_derived_candidate(on):
    result = _read(fr.SectionReader(FakeService(_answers(False))))
    wall, = result["candidates"]
    assert (wall["kind"], wall["state"]) == ("low_wall", "derived") and result["questions"] == []


def test_provisional_question_has_words_for_people():
    from src.services.reading.sections import QUESTION_REASONS

    assert QUESTION_REASONS["kind_provisional"]


def test_setting_with_an_unknown_kind_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "READING_PROVISIONAL_KINDS", "section,plan")
    with pytest.raises(ValueError):
        prov.enabled_kinds()
    monkeypatch.setattr(settings, "READING_PROVISIONAL_KINDS", " detail ")
    assert prov.enabled_kinds() == {"detail"}
    assert prov.applies("detail") and not prov.applies("section")
