"""golden_truth.py の規則の試験（図面を使わない・python3 -I test_golden_truth.py）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import golden_truth as g  # noqa: E402

FRAME = (0.0, 0.0, 500.0, 500.0)


def kinds(result):
    return {(i["kind"], str(i["value"])) for i in result["items"]}


def held(result):
    return {p["text"]: p["reason"] for p in result["pending"]}


def test_page_geometry_skips_glyphs_applies_transforms_and_finds_rings():
    svg = """<svg xmlns="http://www.w3.org/2000/svg"><defs><g id="glyph-0-0"><path d="M 0 0 L 50 0"/></g></defs>
    <path d="M 10 20 L 110 20 L 110 80 Z"/>
    <g transform="matrix(1, 0, 0, 1, 100, 0)"><path d="M 0 300 L 40 300"/></g>
    <path d="M 200 205 C 200 202 203 200 205 200 C 208 200 210 202 210 205 C 210 208 208 210 205 210 C 202 210 200 208 200 205 Z"/>
    </svg>"""
    geo = g.page_geometry(svg)
    assert ("h", 20.0, 10.0, 110.0) in geo["axis"]                # 横の線
    assert ("v", 110.0, 20.0, 80.0) in geo["axis"]                # 縦の線
    assert ("h", 300.0, 100.0, 140.0) in geo["axis"]              # 親の matrix で動かした線
    assert len(geo["axis"]) == 3                                  # 字形（defs）・斜めの閉じ線・曲線は入れない
    assert geo["rings"] == [(200.0, 200.0, 210.0, 210.0)]         # 曲線で閉じた丸


def test_rings_without_z_and_scaled_by_the_path_transform():
    # pdftocairo は丸を Z なしの 4 つの曲線で、拡大した座標と path 自身の matrix で書く事がある
    svg = """<svg xmlns="http://www.w3.org/2000/svg"><path d="M 2000 1000 C 2000 1500 1500 2000 1000 2000
    C 500 2000 0 1500 0 1000 C 0 500 500 0 1000 0 C 1500 0 2000 500 2000 1000" transform="matrix(0.01, 0, 0, -0.01, 50, 100)"/>
    <path d="M 0 0 C 10 0 10 10 20 10"/></svg>"""
    rings = g.page_geometry(svg)["rings"]
    assert [tuple(round(v, 3) for v in r) for r in rings] == [(50.0, 80.0, 70.0, 100.0)]   # 開いた曲線は丸でない


def test_dimension_needs_a_parallel_line_and_ticks_on_both_sides():
    words = [("1,200", 100.0, 100.0, 120.0, 106.0),   # 下に長い横の線・左右に止め → 寸法
             ("450", 200.0, 100.0, 212.0, 106.0),     # 線が短い → 確認待ち
             ("2,600", 300.0, 100.0, 306.0, 120.0),   # 縦書き・左に縦の線・上下に止め → 寸法
             ("750", 400.0, 100.0, 412.0, 106.0)]     # 線はあるが止めが無い → 確認待ち
    geo = g.geometry(axis=[("h", 107.0, 80.0, 150.0), ("h", 107.0, 203.0, 206.0), ("v", 299.0, 90.0, 130.0),
                           ("h", 107.0, 380.0, 440.0)],
                     lines=[(95.0, 104.0, 97.0, 110.0), (125.0, 104.0, 127.0, 110.0),     # 斜めの止め
                            (296.0, 95.0, 302.0, 95.0), (296.0, 125.0, 302.0, 125.0),     # 縦の寸法線の止め
                            (380.0, 107.0, 440.0, 107.0)])                                # 平行な線は止めでない
    r = g.figure_truth(words, FRAME, geo)
    assert kinds(r) == {("寸法", "1200"), ("寸法", "2600")}
    assert "寸法線" in held(r)["450"] and "止め" in held(r)["750"]


def test_dots_are_ticks():
    geo = g.geometry(axis=[("h", 107.0, 80.0, 150.0)], rings=[(94.0, 106.5, 95.0, 107.5), (125.0, 106.5, 126.0, 107.5)])
    r = g.figure_truth([("1,200", 100.0, 100.0, 120.0, 106.0)], FRAME, geo)
    assert kinds(r) == {("寸法", "1200")}


def test_table_numbers_are_not_called_dimensions():
    geo = g.geometry(axis=[("h", 107.0, 50.0, 200.0)], lines=[(90.0, 100.0, 90.0, 115.0), (120.0, 100.0, 120.0, 115.0)])
    r = g.figure_truth([("600", 100.0, 100.0, 112.0, 106.0)], FRAME, geo, table=True)
    assert kinds(r) == {("表の数字", "600")}


def test_split_and_one_digit_numbers_are_held():
    words = [("18", 100.0, 100.0, 108.0, 106.0), ("7", 108.5, 100.0, 112.5, 106.0),   # 同じ行で続く → 分かれた疑い
             ("150", 300.0, 100.0, 306.0, 110.0), ("200", 300.0, 110.5, 306.0, 120.0),  # 3 桁どうしの縦の連なり
             ("(2)", 400.0, 100.0, 408.0, 106.0)]
    geo = g.geometry(axis=[("h", 107.0, 90.0, 120.0), ("v", 299.0, 90.0, 130.0)],
                     lines=[(296.0, 99.0, 302.0, 99.0), (296.0, 110.2, 302.0, 110.2), (296.0, 121.0, 302.0, 121.0)])
    r = g.figure_truth(words, FRAME, geo)
    h = held(r)
    assert "分かれて" in h["18"] and "1 桁" in h["7"] and "1 桁" in h["(2)"]
    assert kinds(r) == {("寸法", "150"), ("寸法", "200")}


def test_structural_codes_sizes_levels_grids_scale():
    words = [("2G1", 10.0, 10.0, 20.0, 16.0), ("FG3A", 30.0, 10.0, 45.0, 16.0), ("OW1", 60.0, 10.0, 70.0, 16.0),
             ("D13", 80.0, 10.0, 90.0, 16.0), ("SD345", 100.0, 10.0, 120.0, 16.0),
             ("600×900", 10.0, 30.0, 40.0, 36.0), ("t=150", 50.0, 30.0, 70.0, 36.0),
             ("2FL", 10.0, 50.0, 20.0, 56.0), ("+1,200", 21.0, 50.0, 40.0, 56.0), ("1FL-350", 60.0, 50.0, 90.0, 56.0),
             ("X3", 10.0, 70.0, 18.0, 76.0), ("YA4", 30.0, 70.0, 42.0, 76.0), ("1/50", 60.0, 70.0, 75.0, 76.0),
             ("RC(A)打放し仕上", 10.0, 90.0, 60.0, 96.0), ("(600)", 600.0, 600.0, 610.0, 606.0)]   # 最後は枠の外
    geo = g.geometry(rings=[(8.0, 67.0, 20.0, 79.0), (29.0, 66.0, 43.0, 80.0)])
    r = g.figure_truth(words, FRAME, geo)
    assert kinds(r) == {("部材の符号", "2G1"), ("部材の符号", "FG3A"), ("そのほかの符号", "OW1"),
                        ("部材の大きさ", "[600, 900]"), ("厚さ", "150"), ("高さの記号", "2FL+1,200"),
                        ("高さの記号", "1FL-350"), ("通り芯", "X3"), ("通り芯", "YA4"), ("縮尺", "1/50"),
                        ("型枠の区分", "打放し")}
    assert r["words_in_frame"] == 14 and r["pending"] == []     # 鉄筋・材料は値にも確認待ちにもしない
    joined = [i for i in r["items"] if i["rule"] == "LEVEL_JOINED"][0]
    assert joined["text"] == "2FL +1,200" and joined["bbox"] == [10.0, 50.0, 40.0, 56.0]


def test_architectural_and_doubtful_values_are_held():
    words = [("F1", 10.0, 10.0, 18.0, 16.0), ("t25", 30.0, 10.0, 42.0, 16.0), ("600×600", 60.0, 10.0, 90.0, 16.0),
             ("X2", 10.0, 30.0, 18.0, 36.0),                                        # 丸の無い X#
             ("1FL", 10.0, 50.0, 20.0, 56.0), ("-10", 26.0, 50.0, 36.0, 56.0),      # 頭と値が離れている
             ("勾配", 10.0, 70.0, 22.0, 76.0), ("1/100", 23.0, 70.0, 40.0, 76.0),
             ("1/100", 200.0, 200.0, 220.0, 206.0), ("1/200", 300.0, 200.0, 320.0, 206.0)]   # 縮尺が 2 つ
    r = g.figure_truth(words, FRAME, g.geometry(), document="意匠図")
    assert kinds(r) == {("そのほかの符号", "F1")}
    h = {(p["text"], p["bbox"][0]): p["reason"] for p in r["pending"]}
    assert "意匠図" in h[("t25", 30.0)] and "部材の大きさ" in h[("600×600", 60.0)] and "丸" in h[("X2", 10.0)]
    assert "つないで" in h[("1FL", 10.0)] and "勾配" in h[("1/100", 23.0)]
    assert "2 つ以上" in h[("1/100", 200.0)] and "2 つ以上" in h[("1/200", 300.0)]


def test_size_in_structural_figure_needs_a_member_code_nearby():
    r = g.figure_truth([("250×14", 10.0, 10.0, 40.0, 16.0)], FRAME, g.geometry())
    assert kinds(r) == set() and "部材の符号" in r["pending"][0]["reason"]


def test_words_without_ink_are_held():
    # 4×4 画素・1 画素＝1pt の頁。左上 2×2 だけ墨
    ink = {"width": 4, "height": 4, "scale": 1.0, "pixels": bytes([0, 0, 255, 255] * 2 + [255] * 8)}
    r = g.figure_truth([("G1", 0.0, 0.0, 1.0, 1.0), ("G2", 2.5, 2.5, 3.5, 3.5)], FRAME, g.geometry(), ink=ink)
    assert kinds(r) == {("部材の符号", "G1")} and "見えない" in held(r)["G2"]


# ---- 規則の版 4（板 T-G2・Codex の独立照合 G19 の型ごと） ----

def test_v4_codes_defined_in_the_list_of_members_and_beam_like_codes():
    words = [("PG1A", 10.0, 10.0, 25.0, 16.0), ("EB100", 40.0, 10.0, 60.0, 16.0), ("SC1", 80.0, 10.0, 90.0, 16.0)]
    r = g.figure_truth(words, FRAME, g.geometry(), defined_prefixes={"PG"})
    assert kinds(r) == {("部材の符号", "PG1A"), ("そのほかの符号", "SC1")}   # (a) 符号表に出る頭は部材の符号
    assert "符号表" in held(r)["EB100"]                                        # 梁の名前の形で符号表に無い → 確認待ち
    r = g.figure_truth(words, FRAME, g.geometry())
    assert "符号表" in held(r)["PG1A"]                                         # 符号表が無ければ決めない
    r = g.figure_truth(words, FRAME, g.geometry(), document="意匠図")
    assert kinds(r) == {("そのほかの符号", "PG1A"), ("そのほかの符号", "EB100"), ("そのほかの符号", "SC1")}


def test_v4_length_names_materials_and_grid_with_capital_suffix():
    words = [("L2", 10.0, 10.0, 18.0, 16.0), ("ALC100", 30.0, 10.0, 50.0, 16.0), ("H150", 60.0, 10.0, 75.0, 16.0),
             ("Y7A", 10.0, 30.0, 22.0, 36.0)]
    geo = g.geometry(rings=[(8.0, 26.0, 24.0, 40.0)])
    r = g.figure_truth(words, FRAME, geo)
    assert kinds(r) == {("通り芯", "Y7A")}                                     # (f)
    assert "長さの名前" in held(r)["L2"] and set(held(r)) == {"L2"}            # (b)・(c) 材料と仕様は値にも確認待ちにもしない
    r = g.figure_truth(words, FRAME, geo, document="意匠図")
    assert ("そのほかの符号", "L2") in kinds(r)                                # 意匠図の L# は区間の名前と決めない


def test_v4_consecutive_small_numbers_are_held():
    words = [("12", 100.0, 100.0, 106.0, 104.0), ("13", 120.0, 96.0, 126.0, 100.0), ("40", 300.0, 100.0, 306.0, 104.0)]
    geo = g.geometry(axis=[("h", 105.0, 80.0, 140.0), ("h", 101.0, 110.0, 140.0), ("h", 105.0, 290.0, 320.0)],
                     lines=[(98.0, 103.0, 98.0, 107.0), (108.0, 103.0, 108.0, 107.0),
                            (118.0, 99.0, 118.0, 103.0), (128.0, 99.0, 128.0, 103.0),
                            (298.0, 103.0, 298.0, 107.0), (308.0, 103.0, 308.0, 107.0)])
    r = g.figure_truth(words, FRAME, geo)
    assert kinds(r) == {("寸法", "40")}                                       # (g) 1 違いが近くに無い数字は寸法のまま
    assert "1 違い" in held(r)["12"] and "1 違い" in held(r)["13"]


def test_v4_titles_of_other_figures():
    frame = (0.0, 0.0, 300.0, 100.0)
    words = [("A通軸組図", 100.0, 40.0, 130.0, 46.0), ("1/200", 135.0, 40.0, 150.0, 46.0),     # この図の題
             ("B通軸組図", 200.0, 85.0, 230.0, 91.0), ("1/200", 235.0, 85.0, 250.0, 91.0),     # 別の図の題（枠の中）
             ("XA10", 50.0, 92.0, 58.0, 98.0),                                                 # 枠の下端の帯
             ("G1", 50.0, 20.0, 56.0, 26.0),
             ("鉄骨伏図", 40.0, 104.0, 60.0, 110.0), ("1/100", 65.0, 104.0, 80.0, 110.0)]      # 枠のすぐ下の別の図の題
    r = g.figure_truth(words, frame, g.geometry(), title_bbox=[100.0, 40.0, 130.0, 46.0])
    assert kinds(r) == {("縮尺", "1/200"), ("部材の符号", "G1")}
    h = {(p["text"], p["bbox"][0]): p["reason"] for p in r["pending"]}
    assert "別の図の題" in h[("1/200", 235.0)] and "帯" in h[("XA10", 50.0)]
    r = g.figure_truth(words, frame, g.geometry())                             # 題の箱が無ければ見ない（版 3 と同じ）
    assert "2 つ以上" not in str(r["pending"]) and ("部材の符号", "G1") in kinds(r)


def test_v4_ink_of_a_line_through_the_word_is_not_a_glyph():
    # 20×20 画素・1 画素＝1pt。語の箱 (5,5)-(15,15)。横の線が箱を貫く頁と、箱の中で終わる短い画の頁
    def page(marks):
        px = bytearray([255] * 400)
        for x, y in marks:
            px[y * 20 + x] = 0
        return {"width": 20, "height": 20, "scale": 1.0, "pixels": bytes(px)}
    line = page([(x, 10) for x in range(0, 20)])
    corner = page([(x, 8) for x in range(0, 10)] + [(9, y) for y in range(8, 20)])
    glyph = page([(x, 10) for x in range(0, 20)] + [(8, 7), (8, 8), (9, 7), (9, 8)])
    word = [("L6a", 5.0, 5.0, 15.0, 15.0)]
    assert "見えない" in held(g.figure_truth(word, FRAME, g.geometry(), document="意匠図", ink=line))["L6a"]
    assert "見えない" in held(g.figure_truth(word, FRAME, g.geometry(), document="意匠図", ink=corner))["L6a"]
    assert kinds(g.figure_truth(word, FRAME, g.geometry(), document="意匠図", ink=glyph)) == {("そのほかの符号", "L6a")}
    tiny = [("C1", 9.0, 9.0, 11.0, 11.0)]                                     # 小さな字は墨が 1 つでもあれば見える
    assert kinds(g.figure_truth(tiny, FRAME, g.geometry(), ink=line)) == {("部材の符号", "C1")}


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
