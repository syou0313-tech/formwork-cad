"""図ごとの読みで、切り出しが型枠の積算に関係するかを AI に理由つきで返させる（`reading/relevance.py`・板 T-P1 の (3)）。

- 既定（設定 READING_RELEVANCE が空）は前の指示・答えの形をそのまま送り、全部の切り出しを測る
- 設定した種類で、関係しないと答えた切り出しは測る段を送らず、通りの記録と図の結果に理由を残す（黙って捨てない）
- 関係すると答えた・欄の無い答えは前と同じに測る
"""
import pytest

from src.config import settings
from src.services.reading import figure_reading as fr
from src.services.reading import relevance as rel
from src.services.reading import scale_cues as sc
from tests.test_reading_figure_reading import FakeService, _pdf

SHAPE = {"id": "s1", "left": 40, "top": 20, "right": 60, "bottom": 80, "kind": "low_wall", "symbol": "", "seen": ""}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "READING_RELEVANCE", "all")
    monkeypatch.setattr(settings, "READING_SCALE_CUES", "")


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(settings, "READING_RELEVANCE", "")
    monkeypatch.setattr(settings, "READING_SCALE_CUES", "")


def _read(reader, figure_kind="section"):
    return fr.read_section(_pdf(((40, 20, 60, 80),)), page=1, figure_bbox=(0, 0, 400, 200),
                           grid_crops={"X1": (0, 0, 200, 200), "X2": (200, 0, 400, 200)}, mm_per_page_point=1.0,
                           render_scale=1, visual_reader=reader, figure_kind=figure_kind)


def test_default_sends_the_previous_enumerate_prompt_and_measures_every_crop(off):
    assert settings.READING_RELEVANCE == ""
    service = FakeService([{"shapes": [{"id": "s1", "seen": ""}]}, {"shapes": [SHAPE]}] * 2)
    reader = fr.SectionReader(service)
    result = _read(reader)
    enumerate_calls = [c for c in service.calls if c["response_schema"] == fr.ENUMERATE_SCHEMA]
    assert len(enumerate_calls) == 2 and len(service.calls) == 4
    assert all(rel.TASK_NOTE not in c["user_prompt"] for c in service.calls)
    assert result["relevance"] == {"version": None, "figure_kind": "section", "asked": False, "skipped": []}
    assert all("relevance" not in r for r in reader.requests)
    assert [g["status"] for g in result["grids"]] == ["ok", "ok"]


def test_crop_answered_not_relevant_is_not_measured_and_keeps_the_reason(on):
    service = FakeService([
        {"shapes": [{"id": "s1", "seen": "配管"}], "formwork_relevant": False, "relevance_reason": "設備の配管だけで躯体が無い"},
        {"shapes": [{"id": "s1", "seen": ""}], "formwork_relevant": True, "relevance_reason": "腰壁がある"},
        {"shapes": [SHAPE]},
    ])
    reader = fr.SectionReader(service)
    result = _read(reader)
    assert len(service.calls) == 3                                  # 関係しない X1 の測る段は送らない
    first = service.calls[0]
    assert rel.TASK_NOTE in first["user_prompt"]
    assert set(rel.SCHEMA_PROPERTIES) <= set(first["response_schema"]["properties"])
    x1, x2 = result["grids"]
    assert x1["status"] == "not_relevant" and x1["reason"] == "設備の配管だけで躯体が無い"
    assert x2["status"] == "ok" and x2["measured"] == 1
    assert result["relevance"]["version"] == rel.VERSION and result["relevance"]["asked"] is True
    skipped, = result["relevance"]["skipped"]
    assert skipped["grid"] == "X1" and skipped["enumerated"] == 1 and skipped["reason"].startswith("設備")
    assert all(c["grid"] == "X2" for c in result["candidates"])
    assert [r.get("relevance") for r in reader.requests if r["stage"] == "enumerate"] == [rel.VERSION] * 2
    assert all("relevance" not in r for r in reader.requests if r["stage"] == "measure")


@pytest.mark.parametrize("answer", [
    {"shapes": [{"id": "s1", "seen": ""}]},                                         # 欄が無い
    {"shapes": [{"id": "s1", "seen": ""}], "formwork_relevant": None},              # 真偽でない
    {"shapes": [{"id": "s1", "seen": ""}], "formwork_relevant": "false"},           # 文字の false は言い切りにしない
])
def test_missing_or_odd_verdict_is_measured_as_before(on, answer):
    service = FakeService([answer, {"shapes": [SHAPE]}, answer, {"shapes": [SHAPE]}])
    result = _read(fr.SectionReader(service))
    assert len(service.calls) == 4
    assert result["relevance"]["skipped"] == []


def test_not_relevant_without_a_reason_is_marked(on):
    def reader(**request):
        assert request.get("relevance") is True and request["stage"] == "enumerate"
        return {"shapes": [], "formwork_relevant": False, "relevance_reason": "  "}

    result = _read(reader)
    assert [s["reason"] for s in result["relevance"]["skipped"]] == ["理由の記載なし"] * 2
    assert result["candidates"] == [] and result["questions"] == []


def test_a_fake_reader_returning_a_plain_list_is_measured(on):
    def reader(**request):
        if request["stage"] == "enumerate":
            return [{"id": "s1", "seen": ""}]
        return [{"id": "s1", "kind": "low_wall", "pixel_bbox": (40, 20, 60, 80)}]

    result = _read(reader)
    assert result["relevance"]["skipped"] == []
    assert [(g["status"], g["measured"]) for g in result["grids"]] == [("ok", 1), ("ok", 1)]


def test_only_selected_kinds_are_asked(monkeypatch):
    monkeypatch.setattr(settings, "READING_RELEVANCE", " detail ")
    monkeypatch.setattr(settings, "READING_SCALE_CUES", "")
    assert rel.applies("detail") and not rel.applies("section") and not rel.applies("elevation")
    service = FakeService([{"shapes": [{"id": "s1", "seen": ""}]}, {"shapes": [SHAPE]}] * 2)
    result = _read(fr.SectionReader(service), figure_kind="section")
    assert result["relevance"]["asked"] is False
    assert all(rel.TASK_NOTE not in c["user_prompt"] for c in service.calls)


def test_relevance_and_scale_cues_together_return_both_fields(monkeypatch):
    monkeypatch.setattr(settings, "READING_RELEVANCE", "all")
    monkeypatch.setattr(settings, "READING_SCALE_CUES", "all")
    service = FakeService([{"shapes": [], "formwork_relevant": True, "relevance_reason": "壁", "scale_cues": []}])

    reader = fr.SectionReader(service)
    answer = __import__("asyncio").run(reader(stage="enumerate", figure_kind="section", image=b"x", image_size=(10, 10),
                                              grid="X1", scale_cues=True, relevance=True))
    assert answer == {"shapes": [], "scale_cues": [], "formwork_relevant": True, "relevance_reason": "壁"}
    call, = service.calls
    assert sc.TASK_NOTE in call["user_prompt"] and rel.TASK_NOTE in call["user_prompt"]
    assert {"scale_cues", *rel.SCHEMA_PROPERTIES} <= set(call["response_schema"]["required"])


def test_schema_stays_within_api_grammar_limits():
    from src.services.anthropic_service import normalize_schema, schema_within_api_limits

    schema = rel.enumerate_schema(fr.ENUMERATE_SCHEMA)
    assert schema_within_api_limits(normalize_schema(schema))
    assert schema_within_api_limits(normalize_schema(rel.enumerate_schema(sc.enumerate_schema(fr.ENUMERATE_SCHEMA))))
    assert "formwork_relevant" not in fr.ENUMERATE_SCHEMA["properties"]


def test_setting_with_an_unknown_kind_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "READING_RELEVANCE", "section,plan")
    with pytest.raises(ValueError, match="READING_RELEVANCE"):
        rel.enabled_kinds()
