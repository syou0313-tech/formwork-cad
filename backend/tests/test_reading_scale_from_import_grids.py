"""取込の道の通り芯の位置で、図ごとの読みの縮尺を決める（板 T-M0 の 1 まとまり目・判断表 ER-DRW-42・reading/sections.py）。

- 通り芯の記号は、頭の文字が X・Y に英字 1 字の続く書き方（XA1・YB2＝建物・工区ごとの通りの組）も読む。
- 図の中に通りの寸法の文字が無い図は、取込の道が伏図から決めた通り芯の位置（名前 → m）の間 ÷ 記号の間の距離を
  (b) にする。通りの間が 2 つ以上そろい、比べた間の半分を超える時だけ使う（省略して詰めた間は外して残す）。
AI は使わない。"""
import asyncio

import pytest

from src.services.reading import sections

A3 = (1191.0, 842.0)
PT = 25.4 / 72
MM_1_200 = 200 * PT          # 1/200 の頁の 1pt（mm）


def _word(text, cx, cy, size=A3, half=2.0):
    w, h = size
    return {"text": text, "bbox_2d": [(cx - half) / w, (cy - half) / h, (cx + half) / w, (cy + half) / h]}


FIGURE = {"kind": "section", "title": "A-A断面図", "bbox": (80.0, 300.0, 420.0, 470.0),
          "title_bbox": (150.0, 490.0, 180.0, 494.0)}
ELEVATION = {**FIGURE, "kind": "elevation", "title": "YA4通軸組図"}
XS = (100.0, 200.0, 300.0, 400.0)


def _labels(names=("XA1", "XA2", "XA3", "XA4"), xs=XS):
    return [_word(name, x, 480.0) for name, x in zip(names, xs)]


def _known(steps_mm=(1, 1, 1), names=("XA1", "XA2", "XA3", "XA4")):
    """記号の間 100pt が 1/200 の頁で steps_mm 倍の長さになる通り芯の位置（m）"""
    position, out = 0.0, {names[0]: 0.0}
    for name, step in zip(names[1:], steps_mm):
        position += 100 * MM_1_200 * step / 1000
        out[name] = round(position, 6)
    return {"X": out, "Y": {"YA1": 0.0, "YA2": 6.0}}


def _plan(figure, words, known=None):
    plan, = sections.plan_page([figure], words, A3, sections.READ_KINDS, known_grids=known)
    return plan


def test_two_letter_grid_heads_are_grid_labels():
    plan = _plan(FIGURE, _labels())
    assert [name for name, _ in plan["labels"]] == ["XA1", "XA2", "XA3", "XA4"]
    assert plan["grid_basis"] == "pdf_text"


def test_member_like_heads_are_still_not_grid_labels():
    """X・Y で始まらない頭の文字（部材の符号 SA・CA など）は通り芯にしない"""
    plan = _plan(FIGURE, _labels(("SA1", "SA2", "SA3", "SA4")))
    assert "labels" not in plan
    assert plan["grid_basis"] == "none"


def test_two_letter_heads_with_dimension_text_confirm_scale():
    words = _labels() + [_word("7,056", x + 50, 476.0) for x in XS[:3]]
    plan = _plan(FIGURE, words)
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("figure_grid_dimensions", True)
    assert plan["mm_per_page_point"] == pytest.approx(MM_1_200, rel=0.01)


def test_import_grid_positions_decide_scale_without_dimension_text():
    plan = _plan(FIGURE, _labels(), _known())
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("import_grid_positions", True)
    assert plan["mm_per_page_point"] == pytest.approx(MM_1_200, rel=0.001)
    assert plan["scale"]["basis"] == "import_grid_positions"
    assert len(plan["scale"]["spans"]) == 3
    assert any("取込の通り芯の位置" in note for note in plan["notes"])


def test_import_grid_positions_agree_with_title_scale_and_confirm():
    words = _labels() + [_word("S=1/200", 200.0, 492.0)]
    plan = _plan(FIGURE, words, _known())
    assert plan["scale_confirmed"] is True
    assert plan["scale_basis"] == "figure_title_text_and_import_grid_positions"
    assert plan["written_scale"]["text"] == "S=1/200"


def test_import_grid_positions_against_disagreeing_title_make_a_drawing_query():
    words = _labels() + [_word("S=1/120", 200.0, 492.0)]   # 比 1.67 は印刷の縮みでない
    plan = _plan(FIGURE, words, _known())
    assert plan["scale_confirmed"] is False
    assert plan["unconfirmed_reason"] == "scale_conflict"
    assert plan["scale_basis"] == "import_grid_positions"
    assert plan["scale_query"]["grid_mm_per_page_point"] == pytest.approx(MM_1_200, rel=0.001)


def test_shortened_span_is_left_out_and_kept():
    """途中を省略して詰めた間（実物は 2 倍）は縮尺に使わず、外した間として残す"""
    plan = _plan(FIGURE, _labels(), _known((1, 2, 1)))
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("import_grid_positions", True)
    assert plan["mm_per_page_point"] == pytest.approx(MM_1_200, rel=0.001)
    assert [(s["from"], s["to"]) for s in plan["scale"]["skipped_spans"]] == [("XA2", "XA3")]


def test_one_comparable_span_is_not_enough():
    known = {"X": {"XA1": 0.0, "XA2": 100 * MM_1_200 / 1000}, "Y": {}}
    plan = _plan(FIGURE, _labels(), known)
    assert plan["mm_per_page_point"] is None
    assert plan["import_grid_scale"]["mm_per_page_point"] is None
    assert len(plan["import_grid_scale"]["spans"]) == 1


def test_spans_that_do_not_agree_are_kept_and_not_used():
    plan = _plan(FIGURE, _labels(), _known((1, 2, 3)))
    assert plan["mm_per_page_point"] is None
    assert "そろわない" in plan["import_grid_scale"]["reason"]


def test_unknown_names_do_not_decide_scale():
    known = {"X": {"X1": 0.0, "X2": 7.0, "X3": 14.0}, "Y": {}}
    plan = _plan(FIGURE, _labels(), known)
    assert plan["mm_per_page_point"] is None
    assert "import_grid_scale" not in plan


def test_figure_dimension_text_wins_over_import_positions():
    """図の中の通りの寸法で決まる図は、取込の通り芯の位置を使わない（図面の文字が先）"""
    words = _labels() + [_word("7,056", x + 50, 476.0) for x in XS[:3]]
    plan = _plan(FIGURE, words, _known((2, 2, 2)))
    assert plan["scale_basis"] == "figure_grid_dimensions"
    assert plan["mm_per_page_point"] == pytest.approx(MM_1_200, rel=0.01)


def test_elevation_uses_import_positions_and_still_cuts_spans():
    plan = _plan(ELEVATION, _labels(), _known())
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("import_grid_positions", True)
    assert list(plan["grid_crops"]) == ["XA1-XA2", "XA2-XA3", "XA3-XA4"]


def test_import_grid_lines_reads_the_project_lines(monkeypatch):
    from src.services import grid_positions

    async def fake_load(db, project_id):
        return {"f1": {"X": {"XA1": 0.0, "XA2": 7.2}}, "f2": {"X": {"XA1": 0.0, "XA2": 7.2}, "Y": {"YA1": 0.0}}}

    class Db:
        commits = 0

        async def commit(self):
            Db.commits += 1

    monkeypatch.setattr(grid_positions, "load_grids", fake_load)
    lines = asyncio.run(sections.import_grid_lines(Db(), "p"))
    assert lines == {"X": {"XA1": 0.0, "XA2": 7.2}, "Y": {"YA1": 0.0}}
    assert Db.commits == 1

    async def empty(db, project_id):
        return {}

    monkeypatch.setattr(grid_positions, "load_grids", empty)
    assert asyncio.run(sections.import_grid_lines(Db(), "p")) is None
