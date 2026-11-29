"""図ごとの縮尺の受け入れ試験。入力は合成データで、実際の AI は使わない。"""

import asyncio
import math

import pytest
from reportlab.pdfgen import canvas

from src.services.reading import sections

PAGE = (1190.55, 841.89)  # 横向きの A3 を pt で表す
FIGURE_BOX = (35, 30, 390, 145)
MM_PER_POINT = 25.4 / 72


def _word(text, x, y):
    width, height = PAGE
    return {"text": text, "bbox_2d": [(x - 2) / width, (y - 2) / height,
                                      (x + 2) / width, (y + 2) / height]}


def _figure(title="断面図", **attributes):
    return {"kind": "section", "title": title, "bbox": FIGURE_BOX, **attributes}


def _span(ratio, *, spans=1):
    """実寸 6,000 mm の間隔を、指定の比で図上の座標にする。"""
    distance = 6000 / ratio
    words = [_word(f"X{i + 1}", 50 + i * distance, 120) for i in range(spans + 1)]
    words += [_word("6,000", 50 + (i + 0.5) * distance, 110) for i in range(spans)]
    return words


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="T-S0: 図の明記を縮尺として採用する")
@pytest.mark.parametrize("notation", ["S=1/100", "1:100"])
def test_explicit_scale_in_figure_title(notation):
    title = f"断面図 {notation}"
    plan, = sections.plan_page([_figure(title)], [_word(title, 190, 50)], PAGE)

    assert plan["mm_per_page_point"] == pytest.approx(100 * MM_PER_POINT)
    assert plan["scale_confirmed"] is True
    assert plan["scale_basis"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="T-S0: 用紙と対応する表題欄の縮尺を選ぶ")
def test_title_block_uses_current_paper_size():
    words = [_word("A1 1/100 A3 1/200", 1050, 800)]
    plan, = sections.plan_page([_figure()], words, PAGE)

    assert plan["mm_per_page_point"] == pytest.approx(200 * MM_PER_POINT)
    assert plan["scale_basis"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="T-S0: 通り芯の間の寸法だけで縮尺を確定する")
def test_grid_dimension_without_written_scale():
    plan, = sections.plan_page([_figure()], _span(40), PAGE)

    assert plan["mm_per_page_point"] == pytest.approx(40)
    assert plan["scale_confirmed"] is True
    assert plan["scale_basis"] == "figure_grid_dimensions"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="T-S0: 明記と通り芯の寸法を 3% 以内で照合する")
def test_written_scale_and_grid_dimension_agree_within_three_percent():
    ratio = 100 * MM_PER_POINT
    title = "断面図 S=1/100"
    plan, = sections.plan_page([_figure(title)], [_word(title, 190, 50), *_span(ratio * 1.029)], PAGE)

    assert plan["mm_per_page_point"] == pytest.approx(ratio, rel=0.03)
    assert plan["scale_confirmed"] is True


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="T-S0: 用紙縮小で説明できるときは寸法の比で確定する")
@pytest.mark.parametrize("reduction", [math.sqrt(2), 2], ids=["one-paper-step", "two-paper-steps"])
def test_paper_reduction_explains_scale_disagreement(reduction):
    title = "断面図 S=1/100"
    ratio = 100 * MM_PER_POINT * reduction
    plan, = sections.plan_page([_figure(title)], [_word(title, 190, 50), *_span(ratio)], PAGE)

    assert plan["mm_per_page_point"] == pytest.approx(ratio, abs=0.01)
    assert plan["scale_confirmed"] is True
    assert plan["notes"]


def _read_page(tmp_path, figure, words):
    path = tmp_path / "synthetic.pdf"
    pdf = canvas.Canvas(str(path), pagesize=PAGE, bottomup=0)
    pdf.rect(130, 55, 40, 20)
    pdf.save()
    result = asyncio.run(sections.read_page_sections(
        path, 1, words, visual_reader=lambda **request: [], figures=[figure],
    ))
    if result["status"] != "ok" or any(f["status"] != "read" for f in result["figures"]):
        raise RuntimeError(f"合成図面の読み取りに失敗: {result}")
    if any(q["reason"] == "reader_failed" for q in result["questions"]):
        raise RuntimeError(f"読取担当の代役を使った検証に失敗: {result}")
    return result


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="T-S0: 図の種類の既定を仮の縮尺として残す")
def test_kind_default_is_provisional_and_kept_for_review(tmp_path):
    # 図の種類に設定された既定の受け渡しは、幹で採用する設定の入口に合わせる。
    figure = _figure(default_scale_denominator=50)
    result = _read_page(tmp_path, figure, [])
    read, = result["figures"]

    assert read["mm_per_page_point"] == pytest.approx(50 * MM_PER_POINT)
    assert read["scale_confirmed"] is False
    assert read["scale_basis"]
    assert any(q["figure_title"] == figure["title"] and "scale" in q["reason"] for q in result["questions"])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="T-S0: 解消できない縮尺を図の根拠つきで確認する")
@pytest.mark.parametrize("conflict", [False, True], ids=["no-evidence", "outside-tolerance"])
def test_unresolved_scale_is_a_question_for_the_figure(tmp_path, conflict):
    title = "断面図 S=1/100" if conflict else "断面図"
    # 3.1% 差は照合の許容外で、用紙縮小の倍率でも説明できない。
    words = [_word(title, 190, 50), *_span(100 * MM_PER_POINT * 1.031, spans=2)] if conflict else []
    result = _read_page(tmp_path, _figure(title), words)
    read, = result["figures"]

    questions = [q for q in result["questions"] if "scale" in q["reason"]]
    assert len(questions) == 1
    question, = questions
    assert question["figure_title"] == title
    assert question["evidence"]["page"] == 1
    assert question["evidence"]["page_bbox"] == FIGURE_BOX
    assert read["scale_confirmed"] is False
    if not conflict:
        assert read["mm_per_page_point"] is None
