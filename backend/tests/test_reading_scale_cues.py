"""図ごとの読みで、縮尺の手がかりを AI に候補として返させ、コードが照合して縮尺を決める（`reading/scale_cues.py`・板 T-P1 の (3)）。

- 既定（設定 READING_SCALE_CUES が空）は前の指示・答えの形をそのまま送る
- 設定した種類で、図の中から縮尺が決まらない時だけ、挙げる段に手がかりの文と答えの形を足す（縮尺の分かる図には聞かない）
- 照合: 縮尺の文字に寸法の手がかりが合えば確定、片方だけ・合わない時は仮（寸法は推奨の確かめ `scale_from_cue`）
- 手がかりが無ければ前と同じ `scale_unknown`（黙って捨てない）
"""
import pytest

from src.config import settings
from src.services.reading import figure_reading as fr
from src.services.reading import scale_cues as sc
from tests.test_reading_figure_reading import FakeService, _pdf


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "READING_SCALE_CUES", "all")


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(settings, "READING_SCALE_CUES", "")


def _read(reader, mm_per_page_point=None, **options):
    return fr.read_section(_pdf(((40, 20, 60, 80),)), page=1, figure_bbox=(0, 0, 400, 200),
                           grid_crops={"X1": (0, 0, 200, 200)}, mm_per_page_point=mm_per_page_point,
                           render_scale=1, visual_reader=reader, **options)


def _answers(cues):
    enumerate_answer = {"shapes": [{"id": "s1", "seen": "縦の形"}]}
    if cues is not None:
        enumerate_answer["scale_cues"] = cues
    shape = {"id": "s1", "left": 40, "top": 20, "right": 60, "bottom": 80, "kind": "low_wall", "symbol": "", "seen": ""}
    return [enumerate_answer, {"shapes": [shape]}]


NOTE_1_50 = {"kind": "scale_note", "text": "S=1/50", "x0": 0, "y0": 0, "x1": 0, "y1": 0}


def _dim(mm, length_px):
    return {"kind": "dimension", "text": f"{mm:,}", "x0": 10, "y0": 100, "x1": 10 + length_px, "y1": 100}


def test_default_asks_no_cues_and_sends_the_previous_enumerate_prompt(off):
    assert settings.READING_SCALE_CUES == ""
    service = FakeService(_answers(None))
    reader = fr.SectionReader(service)
    result = _read(reader)
    enumerate_call = service.calls[0]
    assert enumerate_call["response_schema"] == fr.ENUMERATE_SCHEMA
    assert sc.TASK_NOTE not in enumerate_call["user_prompt"]
    assert result["scale_cues"] == {"version": None, "figure_kind": "section", "asked": False}
    question, = result["questions"]
    assert question["reason"] == "scale_unknown"
    assert all("scale_cues" not in r for r in reader.requests)


def test_figure_with_its_own_scale_is_not_asked_for_cues(on):
    service = FakeService(_answers(None))
    result = _read(fr.SectionReader(service), mm_per_page_point=5)
    assert service.calls[0]["response_schema"] == fr.ENUMERATE_SCHEMA
    assert result["scale_cues"]["asked"] is False
    wall, = result["candidates"]
    assert wall["thickness_mm"] == 100


def test_note_and_agreeing_dimension_confirm_the_scale(on):
    note = sc.note_mm_per_pt("1/50")              # 1pt = 17.639mm
    assert note
    length_px = round(3000 / note)                # render_scale 1: 1 画素 = 1pt
    service = FakeService(_answers([NOTE_1_50, _dim(3000, length_px)]))
    reader = fr.SectionReader(service)
    result = _read(reader)
    enumerate_call = service.calls[0]
    assert sc.TASK_NOTE in enumerate_call["user_prompt"]
    assert enumerate_call["response_schema"] == sc.enumerate_schema(fr.ENUMERATE_SCHEMA)
    assert reader.requests[0]["scale_cues"] == sc.VERSION and "scale_cues" not in reader.requests[1]
    assert (result["mm_per_page_point"], result["scale_confirmed"], result["scale_basis"]) == (note, True, "ai_scale_cues")
    # 縮尺は確定でも 1 画素 約 17.6mm は図から計って言い切れない（ER-DRW-43）: 同じ寸法を仮の推奨にして確かめる
    assert result["candidates"] == []
    wall, = result["questions"]
    assert wall["reason"] == "drawn_too_coarse"
    assert (wall["suggested_thickness_mm"], wall["suggested_height_mm"]) == (round(20 * note), round(60 * note))
    assert result["scale_cues"]["decision"]["confirmed"] is True
    assert len(result["scale_cues"]["cues"]) == 2


def test_dimension_only_is_a_provisional_scale_with_suggested_sizes(on):
    result = _read(fr.SectionReader(FakeService(_answers([_dim(1000, 200), _dim(2000, 400)]))))
    assert (result["mm_per_page_point"], result["scale_confirmed"]) == (5.0, False)
    assert result["candidates"] == []
    question, = result["questions"]
    assert question["reason"] == "scale_from_cue"
    assert (question["suggested_thickness_mm"], question["suggested_height_mm"]) == (100, 300)


def test_note_that_disagrees_with_dimensions_stays_provisional_on_the_dimensions(on):
    # 縮小して PDF にした図面（1/50 と書いてあるが頁は紙の半分）: 寸法の手がかりの側を仮に使い、確定にしない
    result = _read(fr.SectionReader(FakeService(_answers([NOTE_1_50, _dim(1000, 200), _dim(2000, 400)]))))
    assert (result["mm_per_page_point"], result["scale_confirmed"]) == (5.0, False)
    assert result["questions"][0]["reason"] == "scale_from_cue"


def test_note_only_is_provisional(on):
    result = _read(fr.SectionReader(FakeService(_answers([NOTE_1_50]))))
    assert (result["mm_per_page_point"], result["scale_confirmed"]) == (sc.note_mm_per_pt("1/50"), False)
    assert result["questions"][0]["reason"] == "scale_from_cue"


def test_no_usable_cue_keeps_the_scale_unknown_question(on):
    cues = [{"kind": "dimension", "text": "W15", "x0": 0, "y0": 0, "x1": 100, "y1": 0},
            {"kind": "dimension", "text": "1200", "x0": 0, "y0": 0, "x1": 5, "y1": 0}]
    result = _read(fr.SectionReader(FakeService(_answers(cues))))
    assert result["mm_per_page_point"] is None and result["scale_confirmed"] is False
    assert result["questions"][0]["reason"] == "scale_unknown"
    assert all(c.get("unused") for c in result["scale_cues"]["cues"])
    assert result["scale_cues"]["decision"]["reason"] == "使える手がかりが無い"


def test_a_fake_reader_returning_a_plain_list_still_works(on):
    def reader(**request):
        if request["stage"] == "enumerate":
            assert request.get("scale_cues") is True
            return [{"id": "s1", "seen": ""}]
        return [{"id": "s1", "kind": "low_wall", "pixel_bbox": (40, 20, 60, 80)}]

    result = _read(reader)
    assert result["questions"][0]["reason"] == "scale_unknown"
    assert result["scale_cues"]["decision"]["mm_per_page_point"] is None


@pytest.mark.parametrize("text, expected", [("1/50", 50), ("S=1:30", 30), ("Ｓ＝１／１００", 100), ("1/50・1/100", None),
                                            ("A-A断面", None), ("1/0", None)])
def test_note_parsing(text, expected):
    value = sc.note_mm_per_pt(text)
    assert value == (round(expected * sc.PT_MM, 4) if expected else None)


@pytest.mark.parametrize("text, expected", [("1,200", 1200), ("1200", 1200), ("１２００mm", 1200), ("50", None),
                                            ("W15", None), ("@200", None), ("1200+300", None)])
def test_dimension_parsing(text, expected):
    assert sc.dimension_mm(text) == expected


def test_dimension_length_uses_render_scale_and_rejects_short_lines():
    cue, = sc.parse([_dim(1000, 400)], render_scale=2, grid="X1")
    assert cue["mm_per_pt"] == 5.0 and cue["grid"] == "X1"
    short, = sc.parse([_dim(1000, 10)], render_scale=2, grid=None)
    assert "mm_per_pt" not in short and short["unused"]


def test_conflicting_notes_are_not_used():
    cues = sc.parse([NOTE_1_50, {**NOTE_1_50, "text": "1/100"}], render_scale=1, grid=None)
    decision = sc.decide(cues)
    assert decision["mm_per_page_point"] is None and decision["note_conflict"]


def test_scattered_dimensions_do_not_make_a_scale():
    decision = sc.decide(sc.parse([_dim(1000, 200), _dim(1000, 300), _dim(1000, 450)], render_scale=1, grid=None))
    assert decision["mm_per_page_point"] is None and decision["reason"] == "寸法の手がかりがそろわない"


def test_schema_with_cues_stays_within_api_grammar_limits():
    from src.services.anthropic_service import normalize_schema, schema_within_api_limits

    schema = sc.enumerate_schema(fr.ENUMERATE_SCHEMA)
    assert schema_within_api_limits(normalize_schema(schema))
    assert "scale_cues" in schema["required"] and "scale_cues" not in fr.ENUMERATE_SCHEMA["properties"]


def test_scale_from_cue_question_has_words_for_people():
    from src.services.reading.sections import QUESTION_REASONS

    assert QUESTION_REASONS["scale_from_cue"]


def test_setting_with_an_unknown_kind_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "READING_SCALE_CUES", "section,plan")
    with pytest.raises(ValueError):
        sc.enabled_kinds()
    monkeypatch.setattr(settings, "READING_SCALE_CUES", " elevation ")
    assert sc.applies("elevation") and not sc.applies("section")
