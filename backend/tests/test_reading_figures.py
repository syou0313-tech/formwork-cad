"""頁の中の図の検出（読取のハーネス 段 2 の B・作業指示書 W5 の (3)）の試験。

合成した墨の画像と語で、図の塊・題のつなぎ・用紙の枠・白い帯での分け方・題の札の結び方を確かめる。実際の PDF を
画像にする通しは Codex の受け入れ試験（tests/test_w5_reading_acceptance.py の (3)）が持つ。
"""
import numpy as np
import pytest

from src.services.reading import figures as F


def word(text, x0, y0, x1, y1, size):
    width, height = size
    return {"text": text, "bbox_2d": [x0 / width, y0 / height, x1 / width, y1 / height]}


def rect(ink, x0, y0, x1, y1):
    ink[y0, x0:x1 + 1] = True
    ink[y1, x0:x1 + 1] = True
    ink[y0:y1 + 1, x0] = True
    ink[y0:y1 + 1, x1] = True


def grid_figure(ink, x0, y0, x1, y1, step=20):
    """格子の図（伏図・断面の代わり）。縦横の線が step ごと"""
    for x in range(x0, x1 + 1, step):
        ink[y0:y1 + 1, x] = True
    for y in range(y0, y1 + 1, step):
        ink[y, x0:x1 + 1] = True


@pytest.mark.parametrize("title,kind", [
    ("基礎伏図", "plan"), ("YA1通り軸組図", "elevation"), ("B-B断面", "section"), ("A断面", "section"),
    ("垂直断面(A-A断面)", "section"), ("A部詳細", "detail"), ("耐圧スラブリスト", "schedule"),
    ("凡例", "legend"), ("地盤改良伏図", "other"), ("地質推定断面図", "notes"), ("柱芯線図", "column_key"),
])
def test_figure_kind_from_title(title, kind):
    assert F.figure_kind(title) == kind


@pytest.mark.parametrize("text", ["全断面", "梁断面", "詳細", "B-B断面図1,400", "断面", "基礎梁は、FG1とする。"])
def test_words_that_are_not_figure_titles(text):
    """断面リストの欄の見出し・寸法の数字がつながった文字・注記の文は題にしない"""
    assert F.figure_kind(text) is None


def test_titles_join_split_words_across_and_down():
    size = (600.0, 400.0)
    words = [
        word("YA1通り", 100, 300, 140, 308, size), word("軸組図", 141, 300, 170, 308, size),
        word("B-B断", 300, 100, 320, 104, size), word("面", 320.5, 100, 324, 104, size),
        word("A断", 20, 200, 24, 206, size), word("面", 20, 206.5, 24, 210, size),       # 縦書き
        word("S=1/50", 172, 300, 200, 308, size),                                         # 縮尺はつながない
    ]
    titles = {t["title"]: t["kind"] for t in F.figure_titles(words, size)}
    assert titles == {"YA1通り軸組図": "elevation", "B-B断面": "section", "A断面": "section"}


def test_title_block_name_is_not_a_figure_title():
    """図枠の「図名」の欄の文字は頁の題（図の題にしない）"""
    size = (600.0, 400.0)
    words = [word("図名", 400, 380, 420, 388, size), word("基礎伏図", 425, 380, 460, 388, size),
             word("基礎伏図", 100, 300, 140, 308, size)]
    titles = F.figure_titles(words, size)
    assert [(t["title"], round(t["bbox"][0])) for t in titles] == [("基礎伏図", 100)]
    area = F.title_block_area(words, size)
    assert area == pytest.approx((400, 380 - F.TITLE_BLOCK_MARGIN * 400, 460, 400))


def test_right_strip_title_block_does_not_take_the_bottom_of_the_page():
    """右の縦長の表題欄の下の方に「図名」がある時、頁の下の幅いっぱいの範囲を表題欄にしない（左下の断面を消さない）"""
    size = (800.0, 600.0)
    words = [word("工事名", 710, 100, 760, 108, size), word("図名", 700, 520, 720, 528, size),
             word("基礎伏図", 725, 520, 770, 528, size), word("A-A断面図", 60, 560, 110, 568, size)]
    area = F.title_block_area(words, size)
    assert area is not None and area[0] >= 650             # 右の帯だけ
    blob = (40, 480, 300, 570)                               # 左下の断面
    assert not (blob[0] >= area[0] and blob[1] >= area[1])


def test_framed_figures_are_separate_blobs():
    ink = np.zeros((300, 500), dtype=bool)
    for box in ((20, 15, 260, 270), (280, 15, 470, 125), (280, 155, 470, 270)):
        rect(ink, *box)
    blobs, _small = F.blobs_from_ink(ink, 4)
    assert len(blobs) == 3
    for got, want in zip(sorted(blobs), sorted(((20, 15, 260, 270), (280, 15, 470, 125), (280, 155, 470, 270)))):
        assert got == pytest.approx(want, abs=2)


def test_sheet_border_touching_a_figure_does_not_swallow_it():
    """図の線が用紙の枠に触れても、枠の線を消してから塊を作るので図が残る（岐阜の基礎伏図）"""
    ink = np.zeros((400, 600), dtype=bool)
    rect(ink, 5, 5, 594, 394)                       # 用紙の枠
    grid_figure(ink, 100, 100, 300, 300)
    ink[200, 5:100] = True                          # 図の通り芯が枠まで延びる
    blobs, _ = F.blobs_from_ink(F.drop_sheet_lines(ink), 4)
    assert any(b[0] <= 100 + 2 and b[2] >= 300 - 2 and b[1] <= 102 and b[3] >= 298 for b in blobs)


def test_inner_frame_with_figures_is_looked_inside():
    """図を囲む内枠（中に図の大きさの塊がある枠）は図にしない。中の図を数える"""
    ink = np.zeros((400, 600), dtype=bool)
    rect(ink, 30, 30, 570, 330)                     # 内枠（頁の 90% 未満）
    grid_figure(ink, 60, 60, 200, 200)
    grid_figure(ink, 300, 60, 500, 250)
    blobs, _ = F.blobs_from_ink(ink, 4)
    assert len(blobs) == 2


def test_inner_frame_with_several_small_figures_is_looked_inside():
    """小さな図がいくつも入った内枠も、中の図の面積の合計で内枠とみて、図を 1 つずつ数える"""
    ink = np.zeros((600, 800), dtype=bool)
    rect(ink, 50, 50, 750, 550)
    for x0 in (80, 300, 520):
        grid_figure(ink, x0, 100, x0 + 120, 200)
    blobs, _ = F.blobs_from_ink(ink, 4)
    assert len(blobs) == 3


def test_image_processing_failure_is_kept_per_page(monkeypatch, tmp_path):
    """画像の処理の失敗（cv2 の例外など）は頁ごとに理由を残し、例外を外へ出さない（ほかの頁・ほかの読みを止めない）"""
    monkeypatch.setattr(F, "render_ink", lambda path, page: np.zeros((10, 10), dtype=bool))

    def broken(*args, **kwargs):
        raise RuntimeError("cv2 failed")

    monkeypatch.setattr(F, "blobs_from_ink", broken)
    result = F.figures_on_page(tmp_path / "x.pdf", 1, [])
    assert result["status"] == "error" and "RuntimeError" in result["reason"] and result["figures"] == []


def test_figures_joined_by_grid_lines_split_at_the_title_band():
    """伏図の脇の断面が通り芯でつながっていても、題の近くの白い帯（細い線が数本横切るだけ）で分ける"""
    size = (600.0, 500.0)
    ink = np.zeros((500, 600), dtype=bool)
    grid_figure(ink, 100, 40, 400, 80)              # 断面（上の細長い図）
    grid_figure(ink, 100, 120, 400, 450)            # 伏図
    for x in (100, 200, 300):                       # 通り芯が両方を貫く
        ink[40:451, x] = True
    words = [word("B-B断", 230, 88, 250, 93, size), word("面", 250.5, 88, 255, 93, size)]
    titles = F.figure_titles(words, size)
    blobs, _ = F.blobs_from_ink(ink, 4)
    assert len(blobs) == 1                           # 塊は 1 つ
    parts = F.split_at_titles(ink, blobs, titles)
    assert len(parts) == 2
    figures = F.figures_from_blobs(parts, titles, words, size)
    section = [f for f in figures if f["kind"] == "section"]
    assert len(section) == 1 and section[0]["bbox"][3] <= 95 and section[0]["title"] == "B-B断面"
    assert [f["kind"] for f in figures if f is not section[0]] == ["untitled"]


def test_plan_rows_with_many_crossing_lines_are_not_split():
    """伏図の中の柱間の行は梁の線が多く横切るので、題が中にあっても分けない"""
    size = (600.0, 500.0)
    ink = np.zeros((500, 600), dtype=bool)
    grid_figure(ink, 100, 40, 500, 450, step=40)
    for x in range(100, 501, 40):                   # 梁は 2 本線
        ink[40:451, x + 3] = True
    words = [word("A-A断面", 150, 218, 190, 224, size)]
    blobs, _ = F.blobs_from_ink(ink, 4)
    assert F.split_at_titles(ink, blobs, F.figure_titles(words, size)) == blobs


def test_label_strip_is_bound_to_the_figure_above():
    """図の下の題の札が離れて別の塊になった時は、札を近くの題の無い図に結ぶ（軸組図の頁）"""
    size = (600.0, 400.0)
    blobs = [(50, 40, 550, 240), (50, 250, 300, 275)]      # 図と、題の札の行
    words = [word("YA1通り", 60, 258, 100, 266, size), word("軸組図", 101, 258, 130, 266, size)]
    figures = F.figures_from_blobs(blobs, F.figure_titles(words, size), words, size)
    assert len(figures) == 1
    assert figures[0]["kind"] == "elevation" and figures[0]["bbox"] == (50, 40, 550, 275)


def test_title_without_a_figure_nearby_is_kept_without_a_box():
    """近くに図の塊の無い題は、範囲の分からない図として残す（黙って捨てない）"""
    size = (600.0, 400.0)
    words = [word("基礎伏図", 500, 350, 540, 358, size)]
    figures = F.figures_from_blobs([(20, 20, 120, 120)], F.figure_titles(words, size), words, size)
    unplaced = [f for f in figures if f["bbox"] is None]
    assert [(f["kind"], f["bbox_source"]) for f in unplaced] == [("plan", "none")]
    assert unplaced[0]["reason"]


def test_mixed_titles_in_one_blob_are_not_given_a_single_kind():
    size = (600.0, 400.0)
    words = [word("基礎伏図", 100, 100, 140, 108, size), word("A-A断面図", 300, 300, 340, 308, size)]
    figures = F.figures_from_blobs([(20, 20, 580, 380)], F.figure_titles(words, size), words, size)
    assert figures[0]["kind"] == "mixed" and len(figures[0]["titles"]) == 2


def test_compact_record_keeps_page_shares_and_counts():
    result = {"version": 1, "status": "ok", "size": (500.0, 300.0), "small_marks": 3, "title_block_marks": 2,
              "figures": [{"kind": "plan", "title": "基礎伏図", "titles": None, "bbox": (20.0, 15.0, 260.0, 270.0)},
                          {"kind": "plan", "title": "1階伏図", "titles": None, "bbox": None},
                          {"kind": "mixed", "title": "基礎伏図", "titles": ["基礎伏図", "A-A断面図"],
                           "bbox": (0.0, 0.0, 50.0, 30.0)}]}
    out = F.compact_figures(result)
    rows = F.figure_rows(out)
    assert rows[0] == {"kind": "plan", "title": "基礎伏図", "page_bbox": [0.04, 0.05, 0.52, 0.9]}
    assert rows[1]["page_bbox"] is None
    assert rows[2]["title"] == "基礎伏図・A-A断面図"
    assert (out["small_marks"], out["title_block_marks"]) == (3, 2)
