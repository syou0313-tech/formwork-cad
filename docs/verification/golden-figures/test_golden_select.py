"""golden_select.py の規則の試験（図面を使わない・python3 -I test_golden_select.py）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import golden_select as g  # noqa: E402


def test_title_kind():
    assert g.title_kind("YA4通軸組図", "構造図") == "軸組図"
    assert g.title_kind("C-C断面", "構造図") == "断面"
    assert g.title_kind("断面図", "意匠図") == "意匠の断面図"
    assert g.title_kind("矩計図(2)", "意匠図") == "矩計図"
    assert g.title_kind("内部仕上表", "意匠図") == "仕上表"
    assert g.title_kind("PC大梁断面リスト(1)", "構造図") == "符号表"
    assert g.title_kind("1階平面詳細図(1)", "意匠図") == "平面詳細図"
    assert g.title_kind("仕上表による", "意匠図") is None           # 文の中の語
    assert g.title_kind("・矩計図", "意匠図") is None               # 目次の項目
    assert g.title_kind("地質想定断面図(1)", "構造図") is None     # 躯体の図でない
    assert g.title_kind("設計図に記載がない場合でも,現場にて断面図", "構造図") is None


def test_split_titles_are_joined_but_not_with_long_heads():
    words = [("C-C断", 471.3, 568.7, 474.1, 576.1), ("面", 471.3, 576.5, 474.1, 579.2),     # 縦書き
             ("YA4通", 100.0, 50.0, 120.0, 56.0), ("軸組図", 121.0, 50.0, 140.0, 56.0),      # 横に 2 語
             ("(仮称)なにがし学舎建設工事", 300.0, 800.0, 380.0, 810.0),
             ("1階伏図", 381.0, 800.0, 400.0, 810.0)]
    found = {t: k for t, k, _box in g.titles_on_page(words, "構造図")}
    assert found == {"C-C断面": "断面", "YA4通軸組図": "軸組図", "1階伏図": "伏図"}


def test_candidates_title_inside_below_beside_and_page_title():
    size = (1000.0, 800.0)
    frames = [{"bbox": [100, 100, 400, 300]}, {"bbox": [500, 100, 900, 300]}, {"bbox": [100, 400, 130, 700]},
              {"bbox": [600, 400, 620, 410]}]
    words = [("A-A断面", 200, 310, 230, 318),      # 枠 0 のすぐ下
             ("B-B断面", 700, 200, 730, 208),      # 枠 1 の中
             ("C断面", 90, 500, 96, 520),          # 枠 2 の横（縦書き）
             ("1階伏図", 850, 760, 900, 775)]      # どの枠にも属さない → 頁の題。題の無い枠は小さい → 頁全体
    out = g.page_candidates(words, frames, size, "構造図")
    by_title = {c["title"]: c for c in out if c["title"]}
    assert by_title["A-A断面"]["frame"] == [100, 100, 400, 300]
    assert by_title["B-B断面"]["frame"] == [500, 100, 900, 300]
    assert by_title["C断面"]["frame"] == [100, 400, 130, 700]
    assert by_title["1階伏図"]["kind_from"] == "頁の題" and by_title["1階伏図"]["frame"] == [0.0, 0.0, 1000.0, 800.0]
    pending = [c for c in out if c["kind"] == g.PENDING]
    assert [c["frame"] for c in pending] == [[600, 400, 620, 410]]   # 題の無い枠は確認待ちとして残す（捨てない）


def test_no_text_layer_and_index_page():
    frames = [{"bbox": [0, 0, 10, 10]}, {"bbox": None}]
    out = g.page_candidates([], frames, (100.0, 100.0), "構造図")
    assert [(c["kind"], c["kind_from"]) for c in out] == [(g.PENDING, "文字の層なし")]
    assert g.page_candidates([("図面リスト(1)", 0, 0, 10, 10), ("矩計図(1)", 0, 20, 10, 30)],
                             [{"bbox": [0, 0, 50, 50]}], (100.0, 100.0), "意匠図") == []


def test_spread_prefers_other_pages_and_is_stable():
    cands = [{"page": p, "frame": [0, y, 1, y + 1]} for p in (1, 1, 1, 2, 3) for y in (0,)]
    cands[1]["frame"], cands[2]["frame"] = [0, 5, 1, 6], [0, 9, 1, 10]
    picked = g.spread(cands, 3)
    assert sorted(c["page"] for c in picked) == [1, 2, 3]
    assert g.spread(cands, 3) == picked
    assert len(g.spread(cands, 9)) == 5                                 # 足りなければ全部


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
