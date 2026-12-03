"""読取のハーネス v2 の S1「頁の役目」（板 T-V2-S1・決定 30）。手ごと（1-1・1-2・1-4〜1-8）に、AI を呼ばずに確かめる。
AI の型（Q2・Q12）は差し替えた偽物で、呼ぶ所と答えの確かめだけを見る。"""
import copy

import pytest

from src.services.harness_v2 import gates
from src.services.harness_v2 import s1_page_roles as s1

SIZE = (1191.0, 842.0)


def w(text, x0, y0, x1=None, y1=None, h=0.007):
    """語（頁に対する割合）。幅は文字数から"""
    x1 = x1 if x1 is not None else x0 + 0.006 * len(text)
    y1 = y1 if y1 is not None else y0 + h
    return {"text": text, "bbox_2d": [x0, y0, x1, y1]}


def seen(req):
    """偽の判断する役が「見えたとおり」に書く図名: 切り出しの原文（照らす文字）。無ければプログラムが読んだ図名"""
    return (req.get("照らす文字") or {}).get("文字") or req["図名"]


def block(name=None, number="S-011", date="2026年12月", rev=None, scale="1/200"):
    """表題欄（下の帯）: 工事名・図名の欄が左、設計年月日・縮尺が中、図面番号が右下"""
    words = [w("工事名", 0.24, 0.923, 0.254, 0.929), w("図", 0.24, 0.948, 0.245, 0.955), w("名", 0.249, 0.948, 0.254, 0.955),
             w("（仮称）何々建設工事", 0.269, 0.927, 0.393, 0.938, h=0.011),
             w("設計年月日", 0.425, 0.923, 0.448, 0.929), w("縮尺", 0.425, 0.948, 0.435, 0.955),
             w("図面分類番号", 0.891, 0.923, 0.93, 0.9295), w("図面番号", 0.936, 0.923, 0.955, 0.9295),
             w("ファイル番号", 0.891, 0.948, 0.93, 0.954)]
    if name:
        words.append(w(name, 0.315, 0.951, None, 0.964, h=0.013))
    if number:
        words.append(w(number, 0.948, 0.940, None, 0.951, h=0.011))
    if date:
        words.append(w(date, 0.45, 0.936, 0.473, 0.942))
    if scale:
        words.append(w(scale, 0.446, 0.954, 0.458, 0.961))
    if rev:
        words += [w("改訂", 0.60, 0.923, 0.615, 0.9295), w(rev, 0.60, 0.935, 0.61, 0.942)]
    return words


def members(n=6):
    """伏図の符号: 面に散らばる（行も列も 3 以上・監査 T-V2-S1-A 2 の中身の確かめ）"""
    return [w(f"FG{i}", 0.1 + 0.07 * i, 0.2 + 0.09 * ((i * 2) % 5)) for i in range(1, n + 1)]


# ---------------------------------------------------------------- 1-1 表題欄
def test_title_block_reads_fields_by_label():
    title = s1.read_title_block(block(name="3階伏図"), SIZE)
    assert title["図名"] == "3階伏図" and title["図名の出どころ"] == "表題欄"
    assert title["図番"] == "S-011" and title["日付"] == "2026年12月" and title["縮尺の表記"] == "1/200"
    assert title["工事名"] == "(仮称)何々建設工事"              # 値は NFKC に正規化


def test_title_block_without_name_uses_drawing_list_then_largest_title():
    listing = {"S-019": "軸組図（5）"}
    title = s1.read_title_block(block(name=None, number="S-019"), SIZE, drawing_list=listing)
    assert title["図名"] == "軸組図（5）" and title["図名の出どころ"] == "図面リスト"
    # 表題欄が無い頁: 端の帯の中で一番大きい図名らしい文字（1-1 の ②）
    words = [w("基礎伏図", 0.80, 0.95, h=0.02), w("A-A断面図", 0.30, 0.40, h=0.012), w("FG1", 0.2, 0.2)]
    title = s1.read_title_block(words, SIZE)
    assert title["図名"] == "基礎伏図" and title["図名の出どころ"] == "頁の端の一番大きい図名"
    # どこにも無い（③）: 図名なし
    title = s1.read_title_block([w("FG1", 0.2, 0.2), w("450", 0.3, 0.3)], SIZE)
    assert title["図名"] is None and title["図名の出どころ"] is None


def test_drawing_list_rows():
    rows = [w("1", 0.044, 0.079), w("ST-", 0.054, 0.079), w("001", 0.065, 0.078), w("一般共通事項", 0.084, 0.079),
            w("51", 0.231, 0.079), w("S-", 0.248, 0.079), w("023", 0.255, 0.078), w("PC⼤梁断面リスト（1）", 0.274, 0.078),
            w("70", 0.231, 0.40), w("S-", 0.248, 0.40), w("101", 0.255, 0.40), w("溶媒庫", 0.274, 0.40), w("構造図", 0.30, 0.40)]
    listing = s1.parse_drawing_list(rows, SIZE)
    assert listing == {"ST-001": "一般共通事項", "S-023": "PC大梁断面リスト(1)", "S-101": "溶媒庫構造図"}



def test_title_block_is_searched_bottom_right_first_then_corners_and_edges():
    """監査 T-V2-S1-A 1: 頁の全体から種類ごとに別の場所を選ばない。右下 → 四隅 → 下端・右端 の順に 1 つの欄"""
    right_bottom = [w("図名", 0.80, 0.90), w("基礎伏図", 0.84, 0.90), w("図番", 0.80, 0.94), w("S-10", 0.84, 0.94)]
    left_top = [w("図名", 0.05, 0.05), w("A部詳細図", 0.09, 0.05), w("図番", 0.05, 0.09), w("D-99", 0.09, 0.09)]
    title = s1.read_title_block(left_top + right_bottom, SIZE)
    assert (title["図名"], title["図番"]) == ("基礎伏図", "S-10")              # 右下の欄の値だけ（左上の図番を混ぜない）
    title = s1.read_title_block(left_top, SIZE)
    assert (title["図名"], title["図番"]) == ("A部詳細図", "D-99")              # 右下に無ければ隅を順に
    # 頁の真ん中の見出し（図の中の表など）は表題欄とみない → 頁の端の一番大きい図名の道へ
    middle = [w("図名", 0.45, 0.45), w("何々", 0.49, 0.45), w("図番", 0.45, 0.49), w("X-1", 0.49, 0.49)]
    title = s1.read_title_block(middle + [w("2階伏図", 0.85, 0.96, h=0.02)], SIZE)
    assert title["図名"] == "2階伏図" and title["図名の出どころ"] == "頁の端の一番大きい図名" and title["図番"] is None


def test_drawing_list_conflict_is_asked_not_overwritten():
    """監査 T-V2-S1-A 1: 同じ図番に別の図名が 2 つのリストにある → どちらも採らず根拠つきで人に（I3）"""
    table, conflicts = s1.merge_drawing_lists({1: [("S-019", "軸組図(5)"), ("S-020", "雑詳細図")],
                                               2: [("S-019", "軸組図(6)"), ("S-020", "雑詳細図")]})
    assert table == {"S-020": "雑詳細図"} and conflicts == {"S-019": {"軸組図(5)": [1], "軸組図(6)": [2]}}
    listing = [w("1", 0.044, 0.079), w("S-", 0.054, 0.079), w("019", 0.065, 0.078), w("軸組図（5）", 0.084, 0.079)]
    listing2 = [w("1", 0.044, 0.079), w("S-", 0.054, 0.079), w("019", 0.065, 0.078), w("軸組図（6）", 0.084, 0.079)]
    pages = {1: block(name="図面リスト（1）", number="L-1") + listing, 2: block(name="図面リスト（2）", number="L-2") + listing2,
             3: block(name=None, number="S-019") + members()}
    calls = []
    result = s1.run_pages("set.pdf", "abcdef123456", pages, {p: SIZE for p in pages},
                          judge=lambda req: calls.append(req) or {"役目": "軸組図", "図名の文字": "", "根拠": ""})
    by = {p["page"]: p for p in result["pages"]}
    assert by[3]["図名"] is None and by[3]["役目"] is None and not calls          # 答え待ちの頁に判断する役を呼ばない
    q = next(q for q in result["questions"] if q["種類"] == "図名")
    assert q["入力の型"] == "I3" and q["候補"][:2] == ["軸組図(5)", "軸組図(6)"] and q["根拠"]["図名ごとの頁"]
    assert not [x for x in result["questions"] if x["種類"] == "頁の役目" and x["対象"].endswith("#p3")]
    assert result["gate"]["人に聞く 内訳"].get("図名") == 1 and result["gate"]["人に聞く 内訳"]["頁の役目"] == 0


def test_role_question_for_a_page_without_any_title_offers_pointing_at_the_title_block():
    """監査 T-V2-S1-A 1・12: 図名がどこにも無い頁の問いは I3（役目）と I2（表題欄を指す）"""
    result = s1.run_pages("set.pdf", "abcdef123456", {1: [w("FG1", 0.2, 0.2), w("450", 0.3, 0.3)]}, {1: SIZE})
    q = next(q for q in result["questions"] if q["種類"] == "頁の役目")
    assert q["入力の型"] == "I3" and q["ほかの入力"]["入力の型"] == "I2" and "表題欄" in q["ほかの入力"]["問い"]

# ---------------------------------------------------------------- 1-2 図名の辞書
def test_synonym_db_has_sources_and_states():
    db = s1.load_synonyms()
    assert db and all(set(r) >= {"言い回し", "照らし方", "役目", "種類", "状態", "出どころの案件", "確かめた人", "日付"} for r in db)
    assert {r["状態"] for r in db} <= {"確定", "候補"}
    roles = {r["役目"] for r in db if r["種類"] == "図名"}
    assert roles <= set(s1.Q2_CHOICES)


@pytest.mark.parametrize("name, role", [
    ("3階伏図", "床伏図・梁伏図"), ("基礎伏図", "基礎伏図"), ("R階伏図・PHR階伏図", "床伏図・梁伏図"),
    ("2階梁スリーブ伏図", "型枠に関係しない"), ("地盤改良伏図", "型枠に関係しない"), ("柱リスト", "柱・梁・基礎リスト"),
    ("PC大梁断面リスト（2）", "柱・梁・基礎リスト"), ("軸組図（3）", "軸組図"), ("雑詳細図（1）", "詳細図"),
    ("構造特記仕様書（1）", "特記仕様"), ("地質想定断面図（1）", "型枠に関係しない"), ("A-A断面図", "断面図"),
    ("1階平面図", "床伏図・梁伏図"), ("工区分け図", "工区図"),
])
def test_lookup_role(name, role):
    hit = s1.lookup_role(name, s1.load_synonyms())
    assert hit and hit["役目"] == role and hit["状態"] == "確定"


def test_lookup_misses_unknown_names():
    db = s1.load_synonyms()
    assert s1.lookup_role("PC梁キープラン", db) is None
    assert s1.lookup_role(None, db) is None


def test_content_check_sends_mismatch_to_q2():
    assert s1.content_check("床伏図・梁伏図", members(6))["通った"] is True
    assert s1.content_check("床伏図・梁伏図", [w("注記の文", 0.1, 0.1)])["通った"] is False
    assert s1.content_check("断面図", [])["通った"] is None          # 中身の形の確かめの無い役目
    assert s1.content_check("特記仕様", [])["通った"] is None        # 文字の層の量は図面で違う（文が線で描かれる）


def test_content_check_tells_a_plan_from_a_table_with_the_same_number_of_symbols():
    """監査 T-V2-S1-A 2: 符号の数が同じでも、面に散らばる（伏図）か表の 1 本に並ぶ（リスト）かで分ける"""
    scattered = members(6)
    in_a_row = [w(f"C{i}", 0.1 + 0.08 * i, 0.3) for i in range(1, 7)]
    assert s1.content_check("床伏図・梁伏図", scattered)["通った"] is True
    assert s1.content_check("床伏図・梁伏図", in_a_row)["通った"] is False
    assert s1.content_check("柱・梁・基礎リスト", in_a_row)["通った"] is True
    assert s1.content_check("柱・梁・基礎リスト", scattered)["通った"] is None          # 未確認のまま（食い違いにしない）
    # 通り芯の名前（X1・Y2・XA7）と表題欄の中の図番は数えない
    grid = [w(t, 0.1 + 0.08 * i, 0.1 + 0.1 * (i % 4)) for i, t in enumerate(("X1", "X2", "Y1", "Y2", "XA7", "Y3"))]
    assert s1.content_check("床伏図・梁伏図", grid)["並び"]["符号"] == 0
    number = [w("S011", 0.95, 0.95)]
    assert s1.content_check("床伏図・梁伏図", number, skip_area=[0.9, 0.9, 1.0, 1.0])["並び"]["符号"] == 0


def test_not_read_by_a_partial_word_is_checked_against_a_longer_read_phrase():
    """監査 T-V2-S1-A 2: 「型枠に関係しない」の部分一致（地質）より長い読む言い回し（基礎伏図）にも合い、中身が伏図の形なら
    黙って外さず 1-6 へ。中身がその形でなければ外したまま（理由に残す）"""
    db = s1.load_synonyms()
    assert s1.shadowed_role("地質対策基礎伏図", db)["役目"] == "基礎伏図"
    assert s1.shadowed_role("2階梁スリーブ伏図", db) is None             # 「スリーブ」の方が「伏図」より長い
    plan = {1: block(name="地質対策基礎伏図", number="S-1") + members()}
    by = {p["page"]: p for p in s1.run_pages("set.pdf", "abcdef123456", plan, {1: SIZE})["pages"]}
    assert by[1]["役目"] is None and "食い違う" in by[1]["役目の理由"]
    text = {1: block(name="地質対策基礎伏図", number="S-1") + [w("注記", 0.3, 0.3)]}
    by = {p["page"]: p for p in s1.run_pages("set.pdf", "abcdef123456", text, {1: SIZE})["pages"]}
    assert by[1]["役目"] == s1.NOT_READ and "基礎伏図にも合う" in by[1]["役目の理由"]


def UNSURE_LAYOUT(a, b, c):
    """1 本の行に 5・ほかに 3（行 3・列 8・割合 62%）: 伏図の散らばりとも表の並びとも言えない並び"""
    return ([w(f"{a}{i}", 0.1 + 0.1 * i, 0.3) for i in range(1, 6)]
            + [w(f"{b}1", 0.15, 0.5), w(f"{b}2", 0.35, 0.5), w(f"{c}1", 0.55, 0.7)])


def test_unconfirmed_content_keeps_a_dictionary_role_provisional():
    """監査 T-V2-S0c-A 1（D24・1-2）: 辞書の確定の行で引けても、中身の形で確かめられない（未確認）なら確定にしない（仮）。
    確かめられた時だけ確定"""
    spread = {1: block(name="2階床伏図", number="S-1") + members()}
    by = {p["page"]: p for p in s1.run_pages("set.pdf", "abcdef123456", spread, {1: SIZE})["pages"]}
    assert by[1]["中身の確かめ"]["通った"] is True and by[1]["役目の状態"] == "確定"
    # 符号 8・行 3・列 8・1 本に並ぶ割合 62%: 散らばりとも表とも言えない（未確認）
    unsure = {1: block(name="2階床伏図", number="S-1") + UNSURE_LAYOUT("G", "B", "C")}
    page = s1.run_pages("set.pdf", "abcdef123456", unsure, {1: SIZE})["pages"][0]
    assert page["中身の確かめ"]["通った"] is None
    assert page["役目"] == "床伏図・梁伏図" and page["役目の状態"] == "仮" and "確かめられない" in page["役目の理由"]
    # 中身の形の確かめの無い役目（断面図）も、引けた役目は仮（確定にしない）
    section = {1: block(name="断面図", number="S-9")}
    page = s1.run_pages("set.pdf", "abcdef123456", section, {1: SIZE})["pages"][0]
    assert page["中身の確かめ"]["通った"] is None and page["役目の状態"] == "仮"


def test_unconfirmed_conflict_between_a_not_read_word_and_a_longer_read_phrase_goes_to_q2():
    """監査 T-V2-S0c-A 1: 短い外す語（地質）と長い読む語（基礎伏図）が競合し、中身で長い方を打ち消せない（未確認）時は
    外さずに 1-6 へ（役目なし・食い違う）"""
    unsure = {1: block(name="地質対策基礎伏図", number="S-1") + UNSURE_LAYOUT("F", "FG", "FC")}
    assert s1.content_check("基礎伏図", unsure[1])["通った"] is None
    page = s1.run_pages("set.pdf", "abcdef123456", unsure, {1: SIZE})["pages"][0]
    assert page["役目"] is None and "打ち消せない" in page["役目の理由"] and "1-6" in page["役目の理由"]


def test_table_headers_are_not_the_title_block():
    # 図面リストの頁: 表の見出し「図面名称」の右の文字を図名にしない（表題欄の見出しは固まる）
    table = [w("通し番号", 0.032, 0.059), w("図面名称", 0.139, 0.059), w("種別番号", 0.20, 0.059)]
    title = s1.read_title_block(table + block(name="図面リスト（2）", number="L-002"), SIZE)
    assert title["図名"] == "図面リスト(2)" and title["図番"] == "L-002"


def test_note_words_are_not_titles():
    title = s1.read_title_block([w("下部地盤改良", 0.40, 0.24, h=0.012), w("FG1", 0.2, 0.2)], SIZE)
    assert title["図名"] is None


# ---------------------------------------------------------------- 1-4 階
@pytest.mark.parametrize("name, floors", [
    ("3階伏図", ["3階"]), ("基礎伏図", ["基礎"]), ("R階伏図・PHR階伏図", ["R階", "PHR階"]), ("二階床伏図", ["2階"]),
    ("2FL伏図", ["2階"]), ("地下1階床伏図", ["B1階"]), ("屋上伏図", ["R階"]), ("梁伏図", []),
])
def test_floor_from_name(name, floors):
    assert s1.floors_of(name, s1.load_synonyms()) == floors


def test_supporting_columns_are_one_floor_below():
    top = 4
    assert s1.supporting_columns("3階", top) == "2階の柱（頭）"
    assert s1.supporting_columns("基礎", top) == "1階の柱（足元）"
    assert s1.supporting_columns("R階", top) == "4階の柱（頭）"
    assert s1.supporting_columns("1階", top) == "基礎の柱（頭）"


def test_level_marks_count_floor_marks_inside_the_area_only():
    """1-4 の ②: 図の中の高さの記号（語の頭）を階ごとに数える。表題欄と範囲の外は数えない（監査 T-V2-S1-A 6）"""
    db = s1.load_synonyms()
    words = [w("3FL+50", 0.2, 0.2), w("3SL-30", 0.3, 0.3), w("3FL", 0.4, 0.4), w("1FL", 0.25, 0.5),
             w("B1FL", 0.3, 0.6), w("RSL", 0.7, 0.2), w("3FL", 0.95, 0.95), w("FG3", 0.3, 0.35)]
    marks = s1.level_marks(words, db, area=[0.1, 0.1, 0.6, 0.7], skip_area=[0.9, 0.9, 1.0, 1.0])
    assert marks[0] == ("3階", 3) and dict(marks) == {"3階": 3, "1階": 1, "B1階": 1}


def test_floor_candidates_come_with_reasons_from_numbers_marks_and_page_order():
    """図名に階が無い伏図: 図番の連番・高さの記号・頁の並びから根拠つきの候補（仮にしない・監査 T-V2-S1-A 6）"""
    plans = [{"page": 3, "図番": "S-03", "階": ["基礎"]}, {"page": 4, "図番": "S-04", "階": ["1階"]},
             {"page": 5, "図番": "S-05", "階": []}, {"page": 6, "図番": "S-06", "階": ["3階"]},
             {"page": 9, "図番": "A-07", "階": ["R階"]}]
    out = s1.floor_candidates(plans[2], plans, 3, [("2階", 5), ("1階", 1)])
    by = {c["階"]: c["根拠"] for c in out}
    assert out[0]["階"] == "2階" and len(by["2階"]) == 5          # 前後の図番・高さの記号・頁の並びの前後がそろって 2 階
    assert any("S-04" in r for r in by["2階"]) and any("S-06" in r for r in by["2階"]) and any("5 個" in r for r in by["2階"])
    assert "1階" not in by                                          # 記号 1 つは基準の高さの注記とみる
    assert not any("A-07" in r for rs in by.values() for r in rs)  # 組の違う図番は使わない
    assert any("頁の並び" in r for r in by["2階"])
    # 一番上の数の階の次は、上の数の階か R 階（両方を候補）
    assert s1.step_floor("3階", 1, 3) == ["4階", "R階"] and s1.step_floor("R階", -1, 3) == ["3階"]
    assert s1.step_floor("1階", -1, 3) == ["基礎"] and s1.step_floor("B1階", 1, 3) == ["1階"]


def _floor_truth(page, figures):
    return {"pages": [{"page": page, "size_pt": list(SIZE), "figures": figures}]}


def _ffig(i, bbox, title=None):
    return {"number": f"S0-abcdef123456-p2-f{i}", "bbox_pt": list(bbox), "kind": "plan" if title else "untitled", "title": title,
            "mm_per_pt": None, "scale_on_page": None, "state": "不明", "basis": None, "figure_range": "図の検出",
            "clusters": [], "own_notes": [], "data": {"lines": [], "texts": []}}


def test_floors_are_per_figure_on_a_page_with_plans_of_two_floors():
    """同じ頁に階の違う伏図: 図ごとに図の題で階と支える柱を持つ。題に階の無い伏図の図は、頁の階と図の中の高さの記号を
    候補に人に聞き（I3）、答えまで読まない。答えで確定し、記録は差し替えを残す（監査 T-V2-S1-A 6）"""
    words = {1: block(name="基礎伏図", number="S-1") + members(),
             2: block(name="2階・3階床伏図", number="S-2") + members()
             + [w("3SL", 0.75, 0.30), w("3SL-50", 0.78, 0.35), w("2SL", 0.2, 0.3), w("2SL+10", 0.22, 0.4), w("2FL", 0.25, 0.5)]}
    figures = [_ffig(1, (60, 60, 400, 700), "2階床伏図"), _ffig(2, (420, 60, 780, 700), "3階床伏図"),
               _ffig(3, (800, 60, 1100, 700), "床伏図（参考）")]
    result = s1.run_pages("set.pdf", "abcdef123456", words, {1: SIZE, 2: SIZE}, s0_truth=_floor_truth(2, figures))
    page = next(p for p in result["pages"] if p["page"] == 2)
    assert page["階"] == ["2階", "3階"] and page["支える柱"] == ["1階の柱（頭）", "2階の柱（頭）"]
    by = {f["number"][-1]: f for f in page["図"]}
    assert by["1"]["階"] == ["2階"] and by["1"]["支える柱"] == ["1階の柱（頭）"]
    assert by["2"]["階"] == ["3階"] and by["2"]["支える柱"] == ["2階の柱（頭）"]
    assert by["3"]["階"] == [] and by["3"]["読む"] is False
    assert all("S2 の後" in by[k]["柱の位置の確かめ"] for k in "123")
    q = next(q for q in result["questions"] if q["種類"] == "階")
    assert q["入力の型"] == "I3" and q["図"] == [by["3"]["number"]] and by["3"]["答え待ち"] == q["番号"]
    cands = {c["階"]: c["根拠"] for c in q["根拠"]}
    assert set(cands) == {"2階", "3階"} and any("高さの記号（2 個）" in r for r in cands["3階"])
    assert not any("高さの記号" in r for r in cands["2階"])        # 図 1 の中の 2SL・2FL は図 3 の根拠にしない（図の範囲だけ）
    assert by["3"]["bbox_pt"] == [800, 60, 1100, 700]
    assert "どれでもない（階を打ち込む）" in q["候補"]
    recs = {r["番号"]: r for r in result["records"]}
    assert recs[f"{by['1']['number']}-floor"]["値"]["床の階"] == ["2階"] and recs[f"{by['1']['number']}-floor"]["確かめ"] == "未"
    assert recs[f"{by['3']['number']}-floor"]["状態"] == "不明" and recs[f"{by['3']['number']}-floor"]["問いの番号"] == q["番号"]
    with pytest.raises(ValueError):
        s1.answer_floor(result, q["番号"], ["三階くらい"])
    assert q["状態"] == "開いている"
    s1.answer_floor(result, q["番号"], ["3階"], who="積算の担当")
    assert q["状態"] == "閉じた" and q["答え"] == ["3階"]
    assert by["3"]["階"] == ["3階"] and by["3"]["階の状態"] == "確定" and by["3"]["読む"] is True and by["3"]["答え待ち"] is None
    rec = recs[f"{by['3']['number']}-floor"]
    assert rec["状態"] == "確定" and rec["出どころ"] == "人" and rec["差し替え"]["前の状態"] == "不明"
    assert rec["値"]["支える柱"] == ["2階の柱（頭）"]


def test_floor_dictionary_candidate_is_only_evidence_and_the_answer_teaches_it():
    """1-4（D24・D26・監査 T-V2-S0c-A 4）: 階の辞書の候補の行（確かめ待ち）は階を決めない。根拠つきの候補として人に聞き、
    答えでその行を確定にする。次の流しは育った辞書で、同じ言い回しの図名を問いなしで決める。人が直したら直した階で確定"""
    def pages_words():
        return {1: block(name="基礎伏図", number="K-1") + members(),
                2: block(name="M3梁伏図", number="S-7") + members()}
    db = s1.add_floor_candidate(s1.load_synonyms(), "M3", "3階", "前の案件", "AI（試験）", day="2026-12-01")
    assert s1.floors_of("M3梁伏図", db) == [] and s1.floor_phrase_candidates("M3梁伏図", db)[0]["階"] == "3階"
    with pytest.raises(ValueError):
        s1.add_floor_candidate(db, "M9", "中くらいの階", "前の案件", "AI（試験）")
    figures = [_ffig(1, (60, 60, 1100, 700), "M3梁伏図")]
    result = s1.run_pages("set.pdf", "abcdef123456", pages_words(), {1: SIZE, 2: SIZE},
                          s0_truth=_floor_truth(2, figures), synonyms=copy.deepcopy(db))
    page = next(p for p in result["pages"] if p["page"] == 2)
    assert page["階"] == [] and page["図"][0]["読む"] is False             # 候補の行だけでは決めない（仮にもしない）
    q = next(q for q in result["questions"] if q["種類"] == "階")
    assert "3階" in q["候補"] and q["辞書の候補"] == [{"階": "3階", "言い回し": "M3"}]
    assert any("辞書の候補の行「M3」" in r for c in q["根拠"] if c["階"] == "3階" for r in c["根拠"])
    grown = result["synonyms"]
    s1.answer_floor(result, q["番号"], ["3階"], who="積算の担当", db=grown)
    row = next(r for r in grown if r["種類"] == "階" and r["言い回し"] == "M3")
    assert row["状態"] == "確定" and row["確かめた人"] == "積算の担当" and row["履歴"][-1]["状態"] == "候補"
    assert q["覚えた言い回し"][0]["言い回し"] == "M3" and page["階"] == ["3階"]
    again = s1.run_pages("set.pdf", "abcdef123456", pages_words(), {1: SIZE, 2: SIZE},
                         s0_truth=_floor_truth(2, figures), synonyms=s1.merge_synonyms(s1.load_synonyms(), grown))
    page2 = next(p for p in again["pages"] if p["page"] == 2)
    assert page2["階"] == ["3階"] and not any(x["種類"] == "階" for x in again["questions"])
    # 人が直した: 候補の行は直した階で確定（前の階は履歴）
    other = s1.run_pages("set.pdf", "abcdef123456", pages_words(), {1: SIZE, 2: SIZE},
                         s0_truth=_floor_truth(2, figures), synonyms=copy.deepcopy(db))
    q2 = next(q for q in other["questions"] if q["種類"] == "階")
    s1.answer_floor(other, q2["番号"], ["2階"], db=other["synonyms"])
    fixed = next(r for r in other["synonyms"] if r["種類"] == "階" and r["言い回し"] == "M3")
    assert fixed["役目"] == "2階" and fixed["状態"] == "確定" and fixed["履歴"][-1]["役目"] == "3階"
    # 答えが 2 つの階なら覚えない
    third = s1.run_pages("set.pdf", "abcdef123456", pages_words(), {1: SIZE, 2: SIZE},
                         s0_truth=_floor_truth(2, figures), synonyms=copy.deepcopy(db))
    q3 = next(q for q in third["questions"] if q["種類"] == "階")
    s1.answer_floor(third, q3["番号"], ["2階", "3階"], db=third["synonyms"])
    assert q3["覚えた言い回し"] == [] and next(r for r in third["synonyms"] if r["言い回し"] == "M3")["状態"] == "候補"


def test_page_without_floor_asks_with_reasons_and_the_answer_closes_it():
    """図名に階が無い伏図の頁: 図番の連番から根拠つきの候補で聞き（仮にしない）、答えで頁と図の階が決まる"""
    words = {1: block(name="2階伏図", number="S-1") + members(),
             2: block(name="梁伏図", number="S-2") + members(),
             3: block(name="4階伏図", number="S-3") + members()}
    figures = [_ffig(1, (60, 60, 1100, 700), "梁伏図")]
    result = s1.run_pages("set.pdf", "abcdef123456", words, {p: SIZE for p in words}, s0_truth=_floor_truth(2, figures))
    page = next(p for p in result["pages"] if p["page"] == 2)
    assert page["階"] == [] and page["図"][0]["読む"] is False
    q = next(q for q in result["questions"] if q["種類"] == "階")
    assert q["候補"][0] == "3階" and len(q["根拠"][0]["根拠"]) >= 2      # 前の図番 S-1（2階）の次・後の図番 S-3（4階）の前
    assert result["summary"]["floor_questions"] == 1 and result["summary"]["gate"]["人に聞く 内訳"].get("階") == 1
    s1.answer_floor(result, q["番号"], ["3階"])
    assert page["階"] == ["3階"] and page["支える柱"] == ["2階の柱（頭）"] and page["図"][0]["階"] == ["3階"]
    assert page["図"][0]["読む"] is True
    rec = next(r for r in result["records"] if r["番号"].endswith("-p2-floor"))
    assert rec["状態"] == "確定" and rec["値"]["床の階"] == ["3階"]


def test_untitled_part_of_a_single_floor_page_takes_the_page_floor():
    """図の題に階が無くても、頁の階が 1 つなら頁の階（問いにしない）"""
    words = {2: block(name="3階伏図", number="S-2") + members()}
    figures = [_ffig(1, (60, 60, 1100, 700), "伏図")]
    result = s1.run_pages("set.pdf", "abcdef123456", words, {2: SIZE}, s0_truth=_floor_truth(2, figures))
    item = result["pages"][0]["図"][0]
    assert item["階"] == ["3階"] and "頁の階" in item["階の出どころ"] and item["読む"] is True
    assert not [q for q in result["questions"] if q["種類"] == "階"]


# ---------------------------------------------------------------- 1-5 版
def test_versions_keep_newest_and_record_the_dropped():
    pages = [{"page": 1, "図番": "S-1", "日付": None, "版": "2026年10月1日"},
             {"page": 2, "図番": "S-1", "日付": None, "版": "2026年11月3日"},
             {"page": 3, "図番": "S-2", "日付": None, "版": "A"}, {"page": 4, "図番": "S-2", "日付": None, "版": "B"},
             {"page": 5, "図番": "S-3", "日付": None, "版": None}, {"page": 6, "図番": "S-3", "日付": None, "版": None},
             {"page": 7, "図番": "S-4", "日付": None, "版": None}]
    out = s1.choose_versions(pages)
    assert out["使う"] == {2, 4, 7}
    assert out["保留"] == {5, 6}                      # 比べられない組は答えが来るまで保留（使う頁にも外した頁にも入れない）
    assert {d["page"] for d in out["外した"]} == {1, 3}
    assert [a["図番"] for a in out["聞く"]] == ["S-3"]


def test_versions_use_the_revision_column_date_before_the_design_date():
    """監査 T-V2-S1-A 7: 改訂の欄の日付と設計年月日を混ぜない。改訂の欄の日付が先"""
    pages = [{"page": 1, "図番": "S-1", "日付": "2026年12月1日", "版": "△1 2026.10.1"},
             {"page": 2, "図番": "S-1", "日付": "2026年9月1日", "版": "△2 2026.11.3"}]
    out = s1.choose_versions(pages)
    assert out["使う"] == {2} and out["外した"][0]["道"] == "改訂の欄の日付が一番新しい"


def test_versions_do_not_choose_by_the_design_date_alone():
    """監査 T-V2-S0c-A 5（D27・1-5 の②③）: 改訂の欄の日付も版の記号も比べられず、設計年月日だけが違う同じ図番の 2 頁は
    採用 0・除外 0・保留 2・問い 1"""
    pages = [{"page": 1, "図番": "S-1", "日付": "2026年10月1日", "版": None},
             {"page": 2, "図番": "S-1", "日付": "2026年11月3日", "版": None}]
    out = s1.choose_versions(pages)
    assert out["使う"] == set() and out["外した"] == [] and out["保留"] == {1, 2}
    assert len(out["聞く"]) == 1 and "設計年月日では選ばない" in out["聞く"][0]["理由"]
    # 頁の流れでも、同じ図番の 2 頁は読まずに版の問い 1 つ
    two = {1: block(name="2階床伏図", number="S-5", date="2026年10月1日") + members(),
           2: block(name="2階床伏図", number="S-5", date="2026年11月3日") + members()}
    result = s1.run_pages("set.pdf", "abcdef123456", two, {1: SIZE, 2: SIZE})
    by = {p["page"]: p for p in result["pages"]}
    assert not by[1]["使う"] and not by[2]["使う"] and by[1]["版の保留"] and by[2]["版の保留"]
    assert len([q for q in result["questions"] if q["種類"] == "版"]) == 1


def test_versions_ask_when_revision_date_and_symbol_disagree():
    pages = [{"page": 1, "図番": "S-1", "日付": None, "版": "△2 2026.10.1"},
             {"page": 2, "図番": "S-1", "日付": None, "版": "△1 2026.11.3"}]
    out = s1.choose_versions(pages)
    assert out["使う"] == set() and out["保留"] == {1, 2} and "食い違う" in out["聞く"][0]["理由"]


def test_versions_a_tie_among_older_sheets_does_not_hide_a_single_newest():
    pages = [{"page": 1, "図番": "S-1", "日付": None, "版": "2026年10月1日"},
             {"page": 2, "図番": "S-1", "日付": None, "版": "2026年10月1日"},
             {"page": 3, "図番": "S-1", "日付": None, "版": "2026年11月3日"}]
    out = s1.choose_versions(pages)
    assert out["使う"] == {3} and {d["page"] for d in out["外した"]} == {1, 2}
    # 一番新しい日付が 2 枚なら比べられない
    pages[0]["版"] = "2026年11月3日"
    assert s1.choose_versions(pages)["保留"] == {1, 2, 3}
    # 細かさの違う日付（月だけと日まで）で前の桁が同じなら比べられない
    month = [{"page": 1, "図番": "S-1", "日付": None, "版": "2026年10月"},
             {"page": 2, "図番": "S-1", "日付": None, "版": "2026年10月3日"}]
    assert s1.choose_versions(month)["保留"] == {1, 2}


def test_old_and_undecided_versions_are_not_sent_to_q2_and_not_read():
    """監査 T-V2-S1-A 7: 版を選んでから Q2。古い版と答え待ちの版の頁に判断する役を呼ばない・後の段へ渡さない"""
    pages = {1: block(name="謎の図", number="S-9", rev="2026年10月1日"),       # 改訂の欄の日付で選ぶ（設計年月日では選ばない）
             2: block(name="謎の図", number="S-9", rev="2026年11月3日"),
             3: block(name="別の謎の図", number="S-8", date=None),
             4: block(name="別の謎の図", number="S-8", date=None)}
    calls = []
    result = s1.run_pages("v.pdf", "abcdef123456", pages, {p: SIZE for p in pages},
                          judge=lambda req: calls.append(req["頁"]) or {"役目": "不明", "図名の文字": seen(req), "根拠": ""})
    by = {p["page"]: p for p in result["pages"]}
    assert calls == [2]
    assert by[1]["使う"] is False and by[1]["版の保留"] is False
    assert by[3]["使う"] is False and by[3]["版の保留"] is True and by[4]["版の保留"] is True
    kinds = [q["種類"] for q in result["questions"]]
    assert kinds.count("版") == 1 and kinds.count("頁の役目") == 1       # 答え待ちの頁に役目の問いを重ねない
    gate = result["gate"]
    assert gate["全部"] == 3 and gate["人に聞く 内訳"]["版"] == 1        # 古い版は分母に入れない
    held = next(r for r in result["records"] if r["番号"].endswith("p3-role"))
    assert held["問いの番号"] == next(q["番号"] for q in result["questions"] if q["種類"] == "版")


# ---------------------------------------------------------------- 1-6 Q2・1-7 審査・1-8 記録（全体）
def _pages():
    return {1: block(name="基礎伏図", number="S-1") + members(),
            2: block(name="1階伏図", number="S-2") + members(),
            3: block(name="3階伏図", number="S-4") + members(),
            4: block(name="PC梁キープラン", number="S-5") + members(),
            5: [w("FG1", 0.2, 0.2), w("450", 0.3, 0.3)]}


def test_run_without_ai_leaves_questions_and_records():
    result = s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)})
    by = {p["page"]: p for p in result["pages"]}
    assert by[1]["役目"] == "基礎伏図" and by[1]["階"] == ["基礎"] and by[1]["支える柱"] == ["1階の柱（足元）"]
    assert by[3]["役目"] == "床伏図・梁伏図" and by[3]["階"] == ["3階"] and by[3]["支える柱"] == ["2階の柱（頭）"]
    assert by[4]["役目"] is None and by[4]["Q2"] == "呼んでいない" and by[5]["役目"] is None
    assert result["summary"]["ai_calls"] == 0 and result["summary"]["q2_pages"] == 2
    assert result["summary"]["roles_decided"] == 3 and result["summary"]["to_human"] == 2
    kinds = [q["種類"] for q in result["questions"]]
    assert kinds.count("頁の役目") == 2
    # 1-7: 2 階の伏図が無い・リストが無い（プログラムの数の確かめ）
    found = {f["何"] for f in result["review"]}
    assert "伏図の無い階" in found and "リストの頁が無い" in found
    assert any(q["種類"] == "審査" for q in result["questions"])
    # 1-8: 記録の欄がそろう
    for record in result["records"]:
        assert record["段"] == "S1"
        assert set(s1.s0.REQUIRED_KEYS) <= set(record)
        assert record["状態"] in ("確定", "仮", "不明")


def test_q2_answer_becomes_candidate_row_and_provisional_role():
    calls = []

    def judge(request):
        calls.append(request)
        assert request["型"] == "Q2" and request["選択肢"] == s1.Q2_CHOICES
        return {"役目": "柱・梁・基礎リスト" if "キープラン" in (request["図名"] or "") else "不明",
                "図名の文字": request["図名"], "根拠": "表の形"}

    db = s1.load_synonyms()
    before = copy.deepcopy(db)
    result = s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)}, judge=judge, synonyms=db)
    by = {p["page"]: p for p in result["pages"]}
    assert len(calls) == 2 and result["summary"]["ai_calls"] == 2
    assert by[4]["役目"] == "柱・梁・基礎リスト" and by[4]["役目の状態"] == "仮" and by[4]["役目の出どころ"] == "AI:Q2"
    assert by[5]["役目"] is None                       # 不明 → 人
    added = [r for r in result["synonyms"] if r not in before]
    assert added == [{**added[0], "言い回し": "PC梁キープラン", "役目": "柱・梁・基礎リスト", "状態": "候補"}]
    # 次の案件は辞書で引けるが、候補の行なので仮
    hit = s1.lookup_role("PC梁キープラン", result["synonyms"])
    assert hit["状態"] == "候補"
    # 人が確かめたら確定
    confirmed = s1.confirm_synonym(result["synonyms"], "PC梁キープラン", "柱・梁・基礎リスト", who="人", day="2026-12-02")
    assert s1.lookup_role("PC梁キープラン", confirmed)["状態"] == "確定"
    record = next(r for r in result["records"] if r["番号"].endswith("p4-role"))
    assert record["状態"] == "仮" and record["出どころ"] == "AI:Q2" and record["AI の答え"]["役目"] == "柱・梁・基礎リスト"
    assert record["問いの番号"] == "Q2-S1-abcdef123456-p4"           # 判断する役の問いの番号で答えを引ける（監査 11）


def test_q2_answer_against_the_number_sequence_is_not_taken():
    pages = {1: block(name="軸組図（1）", number="S-1") + members(), 2: block(name="軸組図（2）", number="S-2") + members()}
    db = [r for r in s1.load_synonyms() if r["言い回し"] != "軸組図"]
    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE, 2: SIZE}, synonyms=db,
                          judge=lambda req: {"役目": "軸組図" if req["頁"] == 1 else "詳細図", "図名の文字": seen(req), "根拠": ""})
    by = {p["page"]: p for p in result["pages"]}
    assert by[1]["役目"] == "軸組図"
    assert by[2]["役目"] is None and "並び" in by[2]["役目の理由"]


def test_reviewer_points_are_checked_by_the_program():
    def reviewer(request):
        assert request["型"] == "Q12" and "表" in request
        return {"ありえない": [{"行": "2階", "数字": "伏図 0 枚", "合わない相手": "伏図の無い階", "理由": "階が飛ぶ"},
                               {"行": "全体", "数字": "1", "合わない相手": "気分", "理由": "なんとなく"}]}

    result = s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)}, reviewer=reviewer)
    assert result["summary"]["ai_calls"] == 1
    checked = {f["合わない相手"]: f["確かめ"] for f in result["review_ai"]}
    assert checked["伏図の無い階"] == "通った" and checked["気分"] == "未"
    assert any(q["種類"] == "審査" and "気分" in q["問い"] for q in result["questions"])


def test_reviewer_point_of_a_known_kind_with_the_wrong_row_or_number_does_not_pass():
    """監査 T-V2-S1-A 10: 同じ種類の事実が 1 つあるだけで通さない。行と数字まで数え直す"""
    seen = []

    def reviewer(request):
        seen.append(request)
        return {"ありえない": [{"行": "3階", "数字": "伏図 0 枚", "合わない相手": "伏図の無い階", "理由": "3階が無い"},
                               {"行": "2階", "数字": "伏図 5 枚", "合わない相手": "伏図の無い階", "理由": "数が違う"},
                               {"行": "2階", "数字": "伏図 0 枚", "合わない相手": "伏図の無い階", "理由": "階が飛ぶ"},
                               {"行": "全体", "数字": "", "合わない相手": "リストの頁が無い", "理由": "数字なし"},
                               {"行": "全体", "数字": "1", "合わない相手": "未分類", "理由": "照合材料なし"}]}

    result = s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)}, reviewer=reviewer)
    verdicts = [p["確かめ"] for p in result["review_ai"]]
    assert verdicts == ["通らない", "通らない", "通った", "未"]
    assert result["review_ai"][2]["当たった検算"].startswith("Q-S1-") and result["review_ai"][0]["当たった検算"] is None
    asked = [q for q in result["questions"] if q["種類"] == "審査" and "審査役の指摘" in q["問い"]]
    assert len(asked) == 1 and "照合材料なし" in asked[0]["問い"]               # 数え直して違う指摘は問いにしない
    # 審査役に見せるのは表の数字と検算だけ（図名・図番は見せない）
    assert all("図名" not in row and "図番" not in row for row in seen[0]["表"])
    assert {f["何"] for f in seen[0]["検算"]} == {"伏図の無い階", "リストの頁が無い"}
    # 審査役の答えと指摘ごとの確かめを結ぶ記録（監査 11）
    rec = next(r for r in result["records"] if r["番号"].endswith("-review-ai"))
    assert rec["出どころ"] == "AI:Q12" and rec["AI の答え"]["ありえない"] and rec["問いの番号"].startswith("Q12-S1-")
    assert any(point["理由"] == "数字なし" for point in rec["AI の答え"]["ありえない"])
    assert not any(point["理由"] == "数字なし" for point in result["review_ai"])
    assert [p["確かめ"] for p in rec["値"]] == verdicts and rec["確かめ"] == "未"
    # プログラムの事実の問いには止める範囲がある
    fact_q = next(q for q in result["questions"] if q["番号"].endswith("review-f1"))
    assert "2階 の部材" in fact_q["止める範囲"]


# ---------------------------------------------------------------- 1-門 出口の門（D55）
def test_exit_gate_stops_when_too_few_pages_have_a_role():
    result = s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)})
    gate = result["gate"]
    # 人に聞く＝役目の無い頁 2 と、審査の問い 2（2 階の伏図が無い・リストが無い）（監査 T-V2-S1-A 13）
    assert (gate["決まった"], gate["全部"], gate["人に聞く"]) == (3, 5, 4)
    # D71: 役目の無い 2 頁には役目の問いがある（正しく残っている）ので、割合が足りないだけ＝仮で進める
    assert gate["門"] == "仮で進める" and gate["行き先の無い頁"] == [] and gate["上流がずれる原因"] == []
    assert any("決まった割合" in k and v == 2 for k, v in gate["後で詰める"])
    assert gate["人に聞く 内訳"] == {"頁の役目": 2, "審査": 2} and gate["図名あり"] == 4
    assert dict(gate["原因の候補"]) == {"図名が辞書に無い（Q2 を呼んでいない）": 1,
                                       "図名が見つからない（表題欄の形が辞書の見出しに無いか、図名が文字で無い）": 1,
                                       "開いている問い（審査）": 2}
    record = next(r for r in result["records"] if r["番号"].endswith("-gate"))
    assert record["状態"] == "仮" and record["確かめ"] == "通った" and {"D55", "D71"} <= set(record["決まり"])
    assert record["値"]["審査"]["プログラムの事実"] == 2 and not [q for q in result["questions"] if q["種類"] == "門"]
    # 全部の頁に役目があり、仮と人に聞く頁が上限以下なら進める
    rows = [{"page": i, "役目": "詳細図", "役目の状態": "確定"} for i in range(20)]
    assert s1.exit_gate(rows)["門"] == "進める"
    rows[0].update(役目=None)
    role_q = [{"種類": "頁の役目", "状態": "開いている", "頁": 0}]
    assert s1.exit_gate(rows, questions=role_q)["門"] == "進める"
    assert s1.exit_gate(rows, questions=role_q, min_ratio=0.99)["門"] == "仮で進める"
    assert s1.exit_gate([dict(r, 役目の状態="仮") for r in rows[1:]], max_open=5)["門"] == "仮で進める"
    # 役目も問いも無い頁は行き先の無い頁（上流がずれる）＝進めない
    gate = s1.exit_gate(rows)
    assert gate["門"] == "進めない" and gate["行き先の無い頁"] == [0] and gate["進める"] is False


def test_exit_gate_stops_on_no_scale_left_and_asks_the_management():
    """監査 T-V2-S0c-A 9: 1-3b の後も数量に使う役目に縮尺不要が残れば上流がずれる＝進めない。止めたら管理宛ての I6"""
    rows = [{"page": i, "役目": "床伏図・梁伏図", "役目の状態": "確定"} for i in range(5)]
    gate = s1.exit_gate(rows, no_scale_left=2)
    assert gate["門"] == "進めない" and dict(gate["上流がずれる原因"]) == {"数量に使う役目に残った縮尺不要の図（1-3b・D66）": 2}
    assert gate["数量に使う役目に残った縮尺不要"] == 2
    q = gates.management_question("Q-S1-x-gate", "S1", "a.pdf の S1", gate)
    assert q["入力の型"] == "I6" and q["宛て"] == "管理" and q["状態"] == "開いている"
    assert s1.exit_gate(rows, review={"呼んだ": True, "AI の指摘": 3})["審査"]["AI の指摘"] == 3


def test_exit_gate_counts_open_questions_hand_picks_and_empty_input():
    """監査 T-V2-S1-A 13: 役目が埋まっても階・版・境目の問いが上限を超えれば止める。入力 0 頁は進めない。
    手拾いは証明の 4 欄（D50）が欠ければ止める"""
    rows = [{"page": i, "役目": "床伏図・梁伏図", "役目の状態": "確定"} for i in range(30)]
    assert s1.exit_gate(rows)["門"] == "進める"
    floors = [{"種類": "階", "状態": "開いている"} for _ in range(21)]
    gate = s1.exit_gate(rows, questions=floors)
    # 問いが上限を超えるだけ（正しく残っている）なら仮で進める（D71）
    assert gate["門"] == "仮で進める" and gate["人に聞く 内訳"] == {"頁の役目": 0, "階": 21}
    assert s1.exit_gate(rows, questions=[dict(q, 状態="閉じた") for q in floors])["門"] == "進める"
    empty = s1.exit_gate([])
    assert empty["門"] == "進めない" and empty["割合"] == 0.0 and any("読む頁が 0" in key for key, _ in empty["原因の候補"])
    # 古い版で外した頁は分母に入れない
    assert s1.exit_gate(rows + [{"page": 99, "役目": None, "使う": False}])["全部"] == 30
    proof = {"場所": "S-1", "手": "1-1", "試した道": ["表題欄", "図面リスト"], "問いと答え": "聞いていない（画像だけ）"}
    good = {"番号": "a", "状態": "手拾い", "手拾いの証明": proof}
    bad = {"番号": "b", "状態": "手拾い", "手拾いの証明": {**proof, "試した道": []}}
    assert s1.exit_gate(rows, records=[good])["手拾い"] == 1 and s1.exit_gate(rows, records=[good])["門"] == "進める"
    gate = s1.exit_gate(rows, records=[good, bad])
    assert gate["門"] == "進めない" and gate["手拾いの証明の欠け"] == ["b"]


def test_records_carry_the_title_block_position_and_the_real_source():
    """監査 T-V2-S1-A 11: 表題の記録に根拠の位置・中の空の欄は不明・Q2 の失敗の出どころは AI:Q2"""
    result = s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)},
                          judge=lambda req: {"役目": "不明", "図名の文字": seen(req), "根拠": ""})
    title = next(r for r in result["records"] if r["番号"].endswith("p1-title"))
    box = title["根拠の位置"]["紙の上の位置"]["bbox"]           # 紙の上の mm は単位つきの別の欄（実寸の bbox_mm は空・監査 T-V2-S0c-A 7）
    assert isinstance(box, list) and len(box) == 4 and box[0] < box[2] and box[1] < box[3]
    assert title["根拠の位置"]["bbox_mm"] is None and title["根拠の位置"]["実寸"].startswith("不明")
    assert title["値"]["版"] == "不明" and title["値"]["図名"] == "基礎伏図"
    failed = next(r for r in result["records"] if r["番号"].endswith("p4-role"))
    assert failed["出どころ"] == "AI:Q2" and failed["AI の答え"]["役目"] == "不明"
    human = next(q for q in result["questions"] if q["番号"] == failed["問いの番号"])
    assert human["前の問い"].startswith("Q2-S1-")


def test_reviewer_sees_the_gate_numbers():
    seen = []
    s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)},
                 reviewer=lambda req: seen.append(req["門の数"]) or {"ありえない": []})
    assert seen and seen[0]["決まった"] == 3 and seen[0]["全部"] == 5


# ---------------------------------------------------------------------------------------------
# 1-3 図の分け方（D25・D2）。S0 の唯一の正の図を確かめる
# ---------------------------------------------------------------------------------------------
PT = s1.s0.PT_MM


def fig(i, bbox, title=None, kind="untitled", state="不明", scale=None, clusters=(), own=(), texts=(), found=True, lines=()):
    """lines は紙の上の pt の線（唯一の正の形に、決まった図は実寸 mm・決まらない図は紙の上の mm で入れる）"""
    k = scale * PT if scale else None
    unit = k if state == "確定" and k else PT
    return {"number": f"S0-abcdef123456-p1-f{i}", "bbox_pt": list(bbox), "kind": kind, "title": title,
            "mm_per_pt": k, "scale_on_page": scale, "state": state, "basis": "寸法の対と表記" if scale else None,
            "figure_range": "図の検出" if found else "頁の中に図の塊が見つからない",
            "clusters": [{"mm_per_pt": c * PT, "values": v, "pairs": v} for c, v in clusters],
            "own_notes": [{"text": f"1/{n}", "mm_per_pt": n * PT} for n in own],
            "data": {"lines": [[x0 * unit, y0 * unit, x1 * unit, y1 * unit, 0.1, False, "#000"] for x0, y0, x1, y1 in lines],
                     "texts": [{"text": t} for t in texts]}}


def truth_page(figures, page=1):
    return {"page": page, "size_pt": list(SIZE), "paper": "A3", "original_paper": None, "figures": figures}


def row(role, scale_text="1/200", page=1):
    return {"page": page, "役目": role, "縮尺の表記": scale_text, "使う": True}


def test_split_untitled_figure_whose_lines_join_a_titled_figure_is_part_of_it():
    # 図の検出が 1 枚の図を割った（題の無い図 2 の線の端が、図 1「基礎伏図」の線の端とつながる）→ 図 1 の一部
    joined = [(400, 300, 401, 300), (400, 320, 401, 320), (400, 340, 401, 340)]
    page = truth_page([fig(1, (50, 50, 400, 700), title="基礎伏図", kind="plan", lines=[(60, 300, 400, 300), (60, 320, 400, 320)]),
                       fig(2, (400, 50, 800, 700), lines=joined)])
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    by = {f["s0"][-1]: f for f in out["figures"]}
    assert by["2"]["題の無い図"] == "隣の図の一部" and by["2"]["一部とみた図"].endswith("-f1")
    assert (by["2"]["図名"], by["2"]["役目"], by["2"]["役目の状態"]) == ("基礎伏図", "基礎伏図", "確定")
    rec = next(r for r in out["records"] if r["番号"].endswith("f2-split"))
    # 縮尺が決まらない図どうしを結んだ分け方は、そろいを確かめられないので仮（監査 T-V2-S1-A 3）
    assert rec["状態"] == "仮" and rec["確かめ"] == "未" and rec["値"]["題の無い図"] == "隣の図の一部" and not out["questions"]
    # 両方の縮尺が決まって同じなら確定（線のつながりと縮尺の両方で確かめた）
    known = truth_page([fig(1, (50, 50, 400, 700), title="基礎伏図", kind="plan", state="確定", scale=200, clusters=[(200, 6)],
                            lines=[(60, 300, 400, 300), (60, 320, 400, 320)]),
                        fig(2, (400, 50, 800, 700), state="確定", scale=200, clusters=[(200, 4)], lines=joined)])
    rec = next(r for r in s1.split_figures(known, row("基礎伏図"), "set.pdf", "abcdef123456")["records"]
               if r["番号"].endswith("f2-split"))
    assert rec["状態"] == "確定" and rec["確かめ"] == "通った"
    # 線の端の重なりが 1 か所だけなら、つながるとみない（近くて縮尺でも分けられない → 頁ごとに 1 問）
    page = truth_page([fig(1, (50, 50, 400, 700), title="基礎伏図", kind="plan", lines=[(60, 300, 400, 300)]),
                       fig(2, (400, 50, 800, 700), lines=[(400, 300, 401, 300)])])
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    assert out["figures"][1]["題の無い図"] == "聞く"


def test_split_untitled_figure_near_a_titled_figure_of_another_scale_is_another_figure():
    page = truth_page([fig(1, (50, 50, 600, 700), title="基礎伏図", kind="plan", state="確定", scale=200, clusters=[(200, 6)]),
                       fig(2, (620, 50, 800, 300), state="確定", scale=30, clusters=[(30, 4)])])
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    item = out["figures"][1]
    assert item["題の無い図"] == "別の図" and item["図名"] is None and item["役目の状態"] == "仮"
    rec = next(r for r in out["records"] if r["番号"].endswith("f2-split"))
    assert rec["状態"] == "確定" and "縮尺が違う" in rec["理由"] and not out["questions"]


def test_split_untitled_figures_that_cannot_be_decided_ask_once_per_page():
    # 図名の付いた図の近くにあり、線がつながらず縮尺でも分けられない題の無い図 2 枚 → 頁ごとに 1 問（図名の数だけの候補）
    page = truth_page([fig(1, (50, 50, 600, 700), title="基礎伏図", kind="plan"),
                       fig(2, (620, 50, 800, 300)), fig(3, (620, 320, 800, 700)),
                       fig(4, (900, 50, 1100, 300), title="A-A断面", kind="section")])
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    q = [x for x in out["questions"] if x["番号"].endswith("p1-untitled")]
    assert len(q) == 1 and q[0]["候補"] == ["図「基礎伏図」の一部", "図「A-A断面」の一部", "別の図（図名を教える）"]
    for n in ("f2", "f3"):
        rec = next(r for r in out["records"] if r["番号"].endswith(f"{n}-split"))
        assert rec["状態"] == "不明" and rec["問いの番号"] == q[0]["番号"] and rec["値"]["読む"] is False
    assert next(r for r in out["records"] if r["番号"].endswith("f1-split"))["状態"] == "仮"     # 寸法の組が無い
    assert [f["読む"] for f in out["figures"]] == [True, False, False, True]
    # 頁の役目が決まらない頁は、題の無い図を聞かず（頁の役目の問いが先）、記録は不明のまま残す
    none = s1.split_figures(page, row(None), "set.pdf", "abcdef123456")
    assert not none["questions"]
    rec = next(r for r in none["records"] if r["番号"].endswith("f2-split"))
    assert rec["状態"] == "不明" and rec["確かめ"] == "未" and "頁の役目の問いが先" in rec["理由"]


def test_split_untitled_figure_far_from_titled_figures_asks_where_it_belongs():
    # 近くの別図とのつながりがなく、題が分からない範囲を聞く。
    page = truth_page([fig(1, (50, 50, 300, 300), title="基礎伏図", kind="plan"), fig(2, (700, 500, 1100, 800))])
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    item = out["figures"][1]
    assert item["題の無い図"] == "聞く" and not item["読む"]
    assert out["questions"][0]["図"] == [page["figures"][1]["number"]]
    rec = next(r for r in out["records"] if r["番号"].endswith("f2-split"))
    assert rec["状態"] == "不明" and "図名の読み落とし" in rec["理由"]
    # 図が 1 枚だけの頁の題の無い図は、頁の図名の図（監査 T-V2-S1-A 3: 確かめの外に置かない）
    single = s1.split_figures(truth_page([fig(1, (50, 50, 300, 300))]), dict(row("基礎伏図"), 図名="基礎伏図"),
                              "set.pdf", "abcdef123456")
    item = single["figures"][0]
    assert item["題の無い図"] == "頁の図（1 枚）" and item["図名"] == "基礎伏図"
    assert item["図名の出どころ"] == "頁の図名（頁の図は 1 枚）" and item["役目の出どころ"].startswith("頁の図名")
    # 寸法の組が無いので、そろいは確かめられない → 仮（「通った」にしない）
    rec = next(r for r in single["records"] if r["番号"].endswith("f1-split"))
    assert rec["状態"] == "仮" and rec["確かめ"] == "未"


def test_split_oversplit_page_asks_instead_of_reading_another_figure_provisionally():
    # 監査 T-V2-S1-A 4: S0 が割りすぎの恐れを付けた頁では、図名の付いた図と結べない題の無い図を
    # 「別の図（仮）」として黙って読まない。頁ごとの問いに位置つきで入れ、答えまで読まない
    page = truth_page([fig(1, (50, 50, 300, 300), title="基礎伏図", kind="plan"), fig(2, (700, 500, 1100, 800))])
    page["split"] = {"割りすぎの恐れ": True}
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    item = out["figures"][1]
    assert item["題の無い図"] == "聞く" and item["読む"] is False
    (q,) = [x for x in out["questions"] if x["番号"].endswith("p1-untitled")]
    assert "割りすぎ" in q["理由"] and "700" in q["問い"] and item["答え待ち"] == q["番号"]
    rec = next(r for r in out["records"] if r["番号"].endswith("f2-split"))
    assert rec["状態"] == "不明" and rec["問いの番号"] == q["番号"]


def test_split_keyplan_suspect_is_held_until_asked():
    # 監査 T-V2-S1-A 4: S0 が外せなかったキープランの疑い（頁の図が 1 枚・大きな図）は、語の位置つきで人に確かめ、答えまで読まない
    suspect = fig(1, (50, 50, 600, 700), title="基礎伏図", kind="plan", state="確定", scale=200, clusters=[(200, 6)])
    suspect["keyplan_suspect"] = {"語": "キープラン", "位置_pt": [500.0, 600.0, 540.0, 610.0], "理由": "頁の線の図が 1 枚だけ"}
    page = truth_page([suspect])
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    (q,) = [x for x in out["questions"] if x["番号"].endswith("p1-keyplan")]
    assert q["入力の型"] == "I2" and "500" in q["問い"] and "キープラン" in q["問い"]
    item = out["figures"][0]
    assert item["読む"] is False and item["答え待ち"] == q["番号"] and item["キープランの疑い"]["語"] == "キープラン"
    rec = next(r for r in out["records"] if r["番号"].endswith("f1-split"))
    assert rec["状態"] == "不明" and rec["確かめ"] == "通らない" and rec["問いの番号"] == q["番号"]
    # 疑いの無い頁は問いを出さない
    plain = s1.split_figures(truth_page([fig(1, (50, 50, 600, 700), title="基礎伏図", kind="plan")]), row("基礎伏図"),
                             "set.pdf", "abcdef123456")
    assert not [x for x in plain["questions"] if x["番号"].endswith("keyplan")]


def test_split_scales_that_do_not_agree_ask_where_the_figure_splits():
    page = truth_page([fig(1, (50, 50, 900, 700), state="確定", scale=200, clusters=[(200, 5), (50, 4)])])
    out = s1.split_figures(page, row("断面図"), "set.pdf", "abcdef123456")
    item = out["figures"][0]
    assert item["そろい"] == "そろわない"
    q = [x for x in out["questions"] if x["種類"] == "図の分け方"]
    assert len(q) == 1 and "1/200" in q[0]["問い"] and "1/50" in q[0]["問い"]
    rec = next(r for r in out["records"] if r["番号"].endswith("f1-split"))
    assert rec["状態"] == "不明" and rec["問いの番号"] == q[0]["番号"]
    assert item["読む"] is False and item["答え待ち"] == q[0]["番号"]        # 答えが来るまで読まない（監査 3）
    # 弱い組（MIN_PAIRS 種未満）や 3% の中の組はそろいを崩さない
    # 一番強い組の半分に届かない組（読み違えた対の残り）・縮尺が 15% より近い組（線の長さの読みの誤差）も同じ
    for clusters in ([(200, 5), (50, 2)], [(200, 5), (202, 4)], [(250, 16), (357, 4)], [(400, 5), (383, 3)]):
        again = s1.split_figures(truth_page([fig(1, (50, 50, 900, 700), clusters=clusters)]), row("断面図"), "s.pdf", "abcdef123456")
        assert again["figures"][0]["そろい"] == "そろう" and not again["questions"]


def test_split_figures_get_a_title_and_a_role():
    # 伏図の頁の断面図は図の題で断面図・題の無い図は頁の役目を仮に・題が辞書に無い図も頁の役目を仮に
    page = truth_page([fig(1, (50, 50, 700, 700), title="基礎伏図"), fig(2, (750, 50, 1100, 400), title="B-B断面", kind="section"),
                       fig(3, (750, 450, 1100, 700)), fig(4, (50, 720, 400, 800), title="何々図")])
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    by = {f["s0"][-1]: f for f in out["figures"]}
    assert (by["1"]["役目"], by["1"]["役目の状態"]) == ("基礎伏図", "確定")
    assert (by["2"]["役目"], by["2"]["役目の状態"]) == ("断面図", "確定") and "図の題" in by["2"]["役目の出どころ"]
    assert (by["3"]["役目"], by["3"]["役目の状態"]) == ("基礎伏図", "仮") and "題が無い" in by["3"]["役目の出どころ"]
    assert (by["4"]["役目"], by["4"]["役目の状態"]) == ("基礎伏図", "仮")
    rec = next(r for r in out["records"] if r["番号"].endswith("f2-split"))
    assert rec["値"]["役目"] == "断面図"
    # 頁の役目も決まらなければ不明（頁の役目の問いが先）
    assert s1.split_figures(page, row(None), "set.pdf", "abcdef123456")["figures"][2]["役目の状態"] == "不明"



_NO_SCALE_DB = [{"言い回し": "伏図", "照らし方": "末尾", "役目": "基礎伏図", "種類": "図名", "状態": "確定"},
                {"言い回し": "断面", "照らし方": "末尾", "役目": "断面図", "種類": "図名", "状態": "確定"},
                {"言い回し": "特記仕様", "照らし方": "含む", "役目": "特記仕様", "種類": "図名", "状態": "確定"}]


def _no_scale(fig_, phrase="標準図", back=True):
    reasons = {r: f"{r} で足りない物" for r in s1.s0.ROUTES}
    mark = {"言い回し": phrase, "当たった所": "図名", "文字": fig_.get("title"), "縮尺不要": True, "理由": "…"}
    if back and fig_["state"] != "確定":
        mark["戻した時の後回し"] = {"決め直す手": s1.s0.DEFER_STEP, "道ごとの理由": reasons,
                                   "組": f"Q-S0-abcdef123456-p1-scale-r{fig_['number'][-1]}"}
    return {**fig_, "no_scale": mark, "数量に使う": False}


def test_no_scale_figures_of_quantity_roles_are_released_and_others_stay():
    # 1-3b（D66・D56）: 縮尺不要の図の役目が数量に使う図なら外す（決まった縮尺はそのまま・決まらなければ後回し）。
    # 数量に使わない役目なら縮尺不要のまま。印の無い図には何もしない
    page = truth_page([
        _no_scale(fig(1, (50, 50, 500, 400), title="A-A断面", state="確定", scale=50)),       # 断面図・縮尺が決まった
        _no_scale(fig(2, (550, 50, 1100, 400), title="B-B断面")),                               # 断面図・決まらない
        _no_scale(fig(3, (50, 450, 500, 800), title="特記仕様")),                               # 特記仕様のまま
        fig(4, (550, 450, 1100, 800), title="基礎伏図", state="確定", scale=200)])              # 印の無い図
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456", db=_NO_SCALE_DB)
    by = {f["s0"][-1]: f for f in out["figures"]}
    one, two, three = by["1"]["縮尺不要"], by["2"]["縮尺不要"], by["3"]["縮尺不要"]
    assert (one["判定"], one["縮尺不要"], one["後回し"]) == ("外した", False, None) and by["1"]["縮尺"] == 50
    assert "そのまま使う" in one["理由"]
    assert (two["判定"], two["縮尺不要"]) == ("外した", False) and two["後回し"]["決め直す手"] == s1.s0.DEFER_STEP
    assert by["2"]["後回し"]["道ごとの理由"] and by["2"]["縮尺の状態"] == "不明"
    assert (three["判定"], three["縮尺不要"], three["状態"]) == ("縮尺不要のまま", True, "確定")
    assert by["4"]["縮尺不要"] is None
    recs = {r["番号"].rsplit("-", 2)[-2]: r for r in out["records"] if r["番号"].endswith("-noscale")}
    assert set(recs) == {"f1", "f2", "f3"} and recs["f1"]["値"]["判定"] == "外した"
    # 確かめ（設計書の check）: 数量に使う役目の図に縮尺不要が 1 つも残らない
    assert not any(f["縮尺不要"] and f["縮尺不要"]["縮尺不要"] and f["役目"] in s1.QUANTITY_ROLES for f in out["figures"])


def test_no_scale_figures_wait_for_the_page_role_and_lack_of_reasons_is_nowhere_to_go():
    # 役目が決まらない頁（1-6 で人に回った頁）の図は縮尺不要のまま仮（fb）
    page = truth_page([_no_scale(fig(1, (50, 50, 500, 400), title="配筋標準図"))])
    item = s1.split_figures(page, row(None), "set.pdf", "abcdef123456", db=_NO_SCALE_DB)["figures"][0]
    assert (item["縮尺不要"]["判定"], item["縮尺不要"]["縮尺不要"], item["縮尺不要"]["状態"]) == ("役目待ち", True, "仮")
    # 頁の役目（伏図）を仮に当てた図は外す（仮）。S0 が道ごとの理由を残していなければ行き先の無い図（不明）
    item = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456", db=_NO_SCALE_DB)["figures"][0]
    assert (item["縮尺不要"]["判定"], item["縮尺不要"]["状態"]) == ("外した", "仮")
    page = truth_page([_no_scale(fig(1, (50, 50, 500, 400), title="配筋標準図"), back=False)])
    item = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456", db=_NO_SCALE_DB)["figures"][0]
    assert item["縮尺不要"]["状態"] == "不明" and item["縮尺不要"]["後回し"] is None and "行き先の無い図" in item["縮尺不要"]["理由"]

def test_split_does_not_give_a_scale_from_the_title_block_alone():
    # 設計書 v2.48 の 0-5 ③（D56・D2）: 表題欄の縮尺だけでは決めない（同じ頁の決まった図と合う時だけ・それは S0 の仕事）
    page = truth_page([fig(1, (50, 50, 500, 700)), fig(2, (550, 50, 1100, 700), title="A部詳細", kind="detail")])
    out = s1.split_figures(page, row("詳細図", scale_text="1/20"), "set.pdf", "abcdef123456")
    assert all(f["縮尺の状態"] == "不明" and f["縮尺"] is None for f in out["figures"])
    assert not any(r["番号"].endswith("-scale") for r in out["records"])


def test_split_page_without_detected_figures_asks_once():
    page = truth_page([fig(1, (0, 0, *SIZE), kind="page", found=False)])
    out = s1.split_figures(page, row("断面図"), "set.pdf", "abcdef123456")
    q = [x for x in out["questions"] if x["番号"].endswith("p1-split")]
    assert len(q) == 1
    rec = next(r for r in out["records"] if r["番号"].endswith("f1-split"))
    assert rec["状態"] == "不明" and rec["問いの番号"] == q[0]["番号"]
    # 役目の決まらない頁は境目を聞かない（先に役目の問い）
    assert not s1.split_figures(page, row(None), "set.pdf", "abcdef123456")["questions"]
    assert q[0]["入力の型"] == "I2"


def test_split_page_with_no_figures_asks_instead_of_passing():
    """監査 T-V2-S1-A 3: 図の一覧が空の読む頁を、問い無しで抜けさせない"""
    out = s1.split_figures(truth_page([]), row("断面図"), "set.pdf", "abcdef123456")
    assert [q["番号"].rsplit("-", 1)[-1] for q in out["questions"]] == ["split"]
    rec = next(r for r in out["records"] if r["番号"].endswith("p1-split"))
    assert rec["状態"] == "不明" and rec["確かめ"] == "通らない" and rec["値"]["図"] == 0


def test_touches_counts_distinct_contacts_by_real_distance():
    """監査 T-V2-S1-A 3: 同じ接点に集まる線の端は 1 つ。格子の隣のます（CONNECT_PT より遠い）はつながらない"""
    a = fig(1, (0, 0, 100, 100), lines=[(10, 50, 100, 50), (10, 60, 100, 50), (10, 70, 100, 50)])
    b = fig(2, (100, 0, 200, 100), lines=[(100, 50, 190, 50)])
    assert s1._touches(a, b) == 1
    far = fig(3, (100, 0, 200, 100), lines=[(100 + 2.5 * s1.CONNECT_PT, 50, 190, 50)])
    assert s1._touches(a, far) == 0


def test_run_pages_with_s0_truth_checks_figures_of_read_pages_only():
    pages = _pages()
    pages[6] = block(name="仮設計画図", number="S-9") + members()
    first = truth_page([fig(1, (50, 50, 900, 700), state="確定", scale=200, clusters=[(200, 6)])], page=1)
    first["blocks"] = [{"number": "S0-abcdef123456-p1-b2", "block_kind": "キープラン"}]     # S0 が塊にしたキープラン（0-4c ④）
    truth = {"pages": [first, truth_page([fig(1, (50, 50, 900, 700))], page=6)]}
    result = s1.run_pages("set.pdf", "abcdef123456", pages, {p: SIZE for p in pages}, s0_truth=truth)
    by = {p["page"]: p for p in result["pages"]}
    counts = result["summary"]["figures"]
    assert counts["全部"] == 2 and counts["外したキープラン"] == 1 and "縮尺 仮（表題欄）" not in counts
    # 頁 1 の図は 1 枚（題が無い）→ 頁の図名の図。頁 6（仮設計画図）は辞書に無いので役目は頁から仮
    assert counts["題の無い図 頁の図（1 枚）"] >= 1 and counts["題の無い図"] == 0
    assert [f["読む"] for f in by[1]["図"]] == [True]
    if by[6]["役目"] == s1.NOT_READ:
        assert by[6]["図"] == [] and counts["読む頁の図"] == 1
    assert all(r["段"] == "S1" for r in result["records"])
    # 渡さなければ 1-3 はしない（前の形のまま）
    assert s1.run_pages("set.pdf", "abcdef123456", _pages(), {p: SIZE for p in range(1, 6)})["summary"]["figures"] is None



def test_run_pages_rechecks_no_scale_figures_and_lists_the_released_ones():
    # 1-3b の出口: 縮尺不要を外した図の一覧（理由つき）と数。基礎伏図の頁の題の無い縮尺不要の図は頁の役目で外す（仮）、
    # 型枠に関係しない頁（スリーブ図）の縮尺不要の図は読まずに縮尺不要のまま、役目の決まらない頁（頁 4）の図は役目待ち（仮）
    pages = _pages()
    pages[6] = block(name="スリーブ図", number="S-9") + members()
    truth = {"pages": [truth_page([_no_scale(fig(1, (50, 50, 900, 700), state="確定", scale=100, clusters=[(100, 6)]))], page=1),
                       truth_page([_no_scale(fig(1, (50, 50, 900, 700)))], page=4),
                       truth_page([_no_scale(fig(1, (50, 50, 900, 700)))], page=6)]}
    result = s1.run_pages("set.pdf", "abcdef123456", pages, {p: SIZE for p in pages}, s0_truth=truth)
    counts = result["summary"]["figures"]
    assert counts["1-3b 縮尺不要の図"] == 3 and counts["1-3b 外した"] == 1 and counts["1-3b 外した 縮尺が決まった"] == 1
    assert counts["1-3b 縮尺不要のまま"] == counts["1-3b 縮尺不要のまま 読まない頁"] == 1
    assert counts["1-3b 役目待ち（仮）"] == 1
    assert counts["1-3b 数量に使う役目に残った"] == 0
    assert result["summary"]["no_scale_removed"] == 1
    removed = result["no_scale_removed"][0]
    assert removed["頁"] == 1 and removed["役目"] == "基礎伏図" and removed["縮尺"] == 100 and removed["理由"]
    gate = next(r for r in result["records"] if r["番号"] == "S1-abcdef123456-noscale")
    assert gate["確かめ"] == "通った" and gate["値"]["外した"] == 1

def test_released_no_scale_figure_without_a_question_group_is_nowhere_to_go():
    """監査 T-V2-S0c-A 19: 縮尺不要から戻した図の後回しは、S0 の組（1 組 1 問の案）が付いている時だけ。組の無い後回しは
    行き先の無い図（S0 を流し直す）"""
    figure = _no_scale(fig(2, (550, 50, 1100, 400), title="B-B断面"))
    del figure["no_scale"]["戻した時の後回し"]["組"]
    item = s1.split_figures(truth_page([figure]), row("断面図"), "set.pdf", "abcdef123456", _NO_SCALE_DB)["figures"][0]
    assert item["縮尺不要"]["状態"] == "不明" and item["縮尺不要"]["後回し"] is None and "後回しの組" in item["縮尺不要"]["理由"]
    item = s1.split_figures(truth_page([_no_scale(fig(2, (550, 50, 1100, 400), title="B-B断面"))]), row("断面図"),
                            "set.pdf", "abcdef123456", _NO_SCALE_DB)["figures"][0]
    assert item["縮尺不要"]["後回し"]["組"] == "Q-S0-abcdef123456-p1-scale-r2" and "組 Q-S0-" in item["縮尺不要"]["理由"]


def test_skipped_page_checks_the_titles_of_no_scale_figures_before_dropping_them():
    """監査 T-V2-S0c-A 19（1-3b・D66・D67）: 型枠に関係しない頁でも、縮尺不要の図の題が数量に使う役目なら黙って外さず、
    照合 1・矛盾の保留 1（人に聞く I3）。版の答え待ちの頁は仮、古い版の頁は縮尺不要のまま（確定）"""
    page = truth_page([_no_scale(fig(1, (50, 50, 500, 400), title="B-B断面")),
                       _no_scale(fig(2, (550, 50, 1100, 400), title="特記仕様"))])
    skipped = {"page": 1, "役目": s1.NOT_READ, "役目の状態": "確定", "使う": True, "版の保留": False}
    out = s1.skipped_page_no_scale(page, skipped, "set.pdf#p1", "S1-abcdef123456-p1", _NO_SCALE_DB)
    counts = out["counts"]
    assert counts["1-3b 読まない頁で照らした図"] == 2 and counts["1-3b 読まない頁の数量の図題"] == 1
    assert counts["1-3b 矛盾の保留"] == 1 and counts["1-3b 縮尺不要のまま"] == 1 and counts["1-3b 数量に使う役目に残った"] == 0
    (q,) = out["questions"]
    assert q["入力の型"] == "I3" and q["候補"] == list(s1.NO_SCALE_HOLD_CHOICES) and q["範囲_pt"] == [50, 50, 500, 400]
    by = {r["番号"]: r for r in out["records"]}
    held = by["S0-abcdef123456-p1-f1-noscale"]
    assert held["状態"] == "仮" and held["値"]["判定"] == "矛盾の保留" and held["問いの番号"] == q["番号"]
    assert by["S0-abcdef123456-p1-f2-noscale"]["状態"] == "確定"
    assert out["held"] == [{"図": "S0-abcdef123456-p1-f1", "頁": 1, "図の題": "B-B断面", "役目": "断面図", "問いの番号": q["番号"]}]
    # 版の答え待ち: 図の題に関わらず仮（版が決まってから確かめ直す）。古い版: 読まないので縮尺不要のまま
    pending = s1.skipped_page_no_scale(page, {**skipped, "役目": "断面図", "使う": False, "版の保留": True},
                                       "set.pdf#p1", "S1-abcdef123456-p1", _NO_SCALE_DB)
    assert pending["counts"]["1-3b 版待ち（仮）"] == 2 and not pending["questions"]
    assert {r["状態"] for r in pending["records"]} == {"仮"}
    old = s1.skipped_page_no_scale(page, {**skipped, "役目": "断面図", "使う": False, "版の保留": False},
                                   "set.pdf#p1", "S1-abcdef123456-p1", _NO_SCALE_DB)
    assert old["counts"]["1-3b 縮尺不要のまま 読まない頁"] == 2 and {r["状態"] for r in old["records"]} == {"確定"}


def test_run_pages_holds_a_quantity_figure_on_a_skipped_page_and_takes_the_answer():
    """監査 T-V2-S0c-A 19: 対象外の頁名（スリーブ図）に数量用の図題 1 枚 → 照合 1・矛盾の保留 1。答え（数量に使う）で
    頁の役目を流し直す指示が残る。戻した図の後回しの組は頁に載る"""
    pages = _pages()
    pages[6] = block(name="スリーブ図", number="S-9") + members()
    truth = {"pages": [truth_page([_no_scale(fig(1, (50, 50, 900, 700)))], page=1),
                       truth_page([_no_scale(fig(1, (50, 50, 900, 700), title="A-A断面図"))], page=6)]}
    truth["pages"][0]["deferred_groups"] = [{"組": "Q-S0-abcdef123456-p1-scale-r1", "問いの案": "縮尺を教えてください",
                                             "縮尺不要から戻した時だけ": True}]
    result = s1.run_pages("set.pdf", "abcdef123456", pages, {p: SIZE for p in pages}, s0_truth=truth)
    by = {p["page"]: p for p in result["pages"]}
    assert by[6]["役目"] == s1.NOT_READ
    counts = result["summary"]["figures"]
    assert counts["1-3b 読まない頁の数量の図題"] == 1 and counts["1-3b 矛盾の保留"] == 1
    assert counts["1-3b 数量に使う役目に残った"] == 0 and result["summary"]["no_scale_held"] == 1
    assert counts["1-3b 外した 後回し"] == 1 and counts["1-3b 外した 後回しの組"] == 1
    assert by[1]["戻した図の後回しの組"][0]["組"] == "Q-S0-abcdef123456-p1-scale-r1"
    assert result["no_scale_removed"][0]["後回しの組"] == "Q-S0-abcdef123456-p1-scale-r1"
    number = result["no_scale_held"][0]["問いの番号"]
    q = next(q for q in result["questions"] if q["番号"] == number)
    assert q["受ける形"]["選んだ"] == list(s1.NO_SCALE_HOLD_CHOICES)
    answered = s1.run_pages("set.pdf", "abcdef123456", pages, {p: SIZE for p in pages}, s0_truth=truth,
                            answers={number: {"選んだ": s1.NO_SCALE_HOLD_CHOICES[0]}})
    effect = answered["answers"]["受けた"][number]["影響"]
    assert effect["数量に使う"] is True and effect["流し直す"].startswith("1-2")
    assert any(r["番号"] == f"{number}-answer" for r in answered["records"])
    restored = {p["page"]: p for p in answered["pages"]}[6]
    assert restored["頁の役目と食い違う図"] and len(restored["図"]) == 1
    handed = s1.foundation_inputs(answered["pages"])["figures"][restored["図"][0]["s0"]]
    assert handed["読む"] and handed["縮尺不要"]["後回し"]["決め直す手"]
    assert answered["summary"]["no_scale_held"] == 0


# ---------------------------------------------------------------- 1-6 監査 T-V2-S1-A 8（図番の並び・図名の文字の照合・辞書の見直し）
@pytest.mark.parametrize("text, key", [
    ("ST-001", ("ST", 1)), ("S-11", ("S", 11)), ("S011", ("S", 11)), ("s‐12a", ("S", 12)), ("001", ("", 1)),
    (None, None), ("図番", None),
])
def test_drawing_number_key_is_series_and_number(text, key):
    assert s1.drawing_number_key(text) == key


def _sequence_pages(middle_number, middle_name="柱芯線図"):
    return {1: block(name="軸組図（1）", number="S-1") + members(),
            2: block(name=middle_name, number=middle_number) + members(),
            3: block(name="軸組図（3）", number="S-3") + members()}


def _judge(role, text=None):
    return lambda req: {"役目": role, "図名の文字": seen(req) if text is None else text, "根拠": "偽物"}


def test_q2_answer_between_same_role_numbers_is_not_taken_but_other_series_is():
    """図番だけを変えた反例: 同じ組の前後の図番が同じ役目なのに違う役目なら取らない。別の組の図番なら取る"""
    sizes = {p: SIZE for p in (1, 2, 3)}
    result = s1.run_pages("x.pdf", "abcdef123456", _sequence_pages("S-2"), sizes, judge=_judge("詳細図"))
    by = {p["page"]: p for p in result["pages"]}
    assert by[1]["役目"] == by[3]["役目"] == "軸組図"
    assert by[2]["役目"] is None and "図番の並び" in by[2]["役目の理由"]
    assert by[2]["図番の並び"] == {"組": "S", "前": {"図番": "S-1", "役目": "軸組図"}, "後": {"図番": "S-3", "役目": "軸組図"},
                                 "矛盾": True}
    q = next(q for q in result["questions"] if q["番号"] == "Q-S1-abcdef123456-p2-role")
    assert q["前の問い"] == "Q2-S1-abcdef123456-p2"
    other = s1.run_pages("x.pdf", "abcdef123456", _sequence_pages("T-2"), sizes, judge=_judge("詳細図"))
    by = {p["page"]: p for p in other["pages"]}
    assert by[2]["役目"] == "詳細図" and by[2]["役目の状態"] == "仮"
    assert by[2]["図番の並び"]["矛盾"] is False


def test_q2_answer_with_one_neighbor_only_is_taken():
    """前後の片方だけでは矛盾にしない（並びの切れ目は役目が変わってよい）"""
    pages = {1: block(name="軸組図（1）", number="S-1") + members(), 2: block(name="柱芯線図", number="S-2") + members()}
    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE, 2: SIZE}, judge=_judge("詳細図"))
    by = {p["page"]: p for p in result["pages"]}
    assert by[2]["役目"] == "詳細図" and by[2]["図番の並び"]["矛盾"] is False


def test_q2_answer_against_same_name_stem_in_another_series_is_not_taken():
    """図名だけで決まる反例: 図番の組が違っても、同じ図名の並び（末尾の番号を外した図名）の役目と違えば取らない"""
    pages = {1: block(name="軸組図（1）", number="S-1") + members(), 2: block(name="軸組図（2）", number="T-9") + members()}
    db = [r for r in s1.load_synonyms() if r["言い回し"] != "軸組図"]
    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE, 2: SIZE}, synonyms=db,
                          judge=lambda req: {"役目": "軸組図" if req["頁"] == 1 else "詳細図", "図名の文字": seen(req), "根拠": ""})
    by = {p["page"]: p for p in result["pages"]}
    assert by[1]["役目"] == "軸組図"
    assert by[2]["役目"] is None and "同じ図名の並び" in by[2]["役目の理由"] and by[2]["図番の並び"]["矛盾"] is False


def test_q2_title_text_must_match_the_text_data():
    """after.json ①: 「見えたとおり」の図名の文字は、切り出しの文字データと一字一句合う時だけ役目を受け取る（照合と受理を分ける）"""
    pages = {1: block(name="柱芯線図", number="S-2") + members()}
    bad = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=_judge("詳細図", text="柱位置図"))
    row = bad["pages"][0]
    assert row["役目"] is None and "図名の文字" in row["役目の理由"]
    assert row["図名の照合"] == {"結果": "合わない", "AI": "柱位置図", "文字データ": "柱芯線図"}
    record = next(r for r in bad["records"] if r["番号"] == "S1-abcdef123456-p1-q2name")
    assert record["状態"] == "不明" and record["確かめ"] == "通らない" and record["出どころ"] == "AI:Q2"
    assert not any(r["言い回し"] == "柱芯線図" for r in bad["synonyms"])     # 照合が通らない答えは辞書に足さない
    good = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=_judge("詳細図", text="柱芯線図"))
    row = good["pages"][0]
    assert row["役目"] == "詳細図" and row["図名の照合"]["結果"] == "合う"
    assert next(r for r in good["records"] if r["番号"] == "S1-abcdef123456-p1-q2name")["確かめ"] == "通った"


def test_q2_title_text_without_text_data_becomes_provisional_name_and_candidate_row():
    """元の図名が空でも、AI が見えたとおりに書いた図名で候補の行を作る（照らす文字データが無いので仮）"""
    pages = {1: members()}
    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=_judge("詳細図", text="柱芯線図"))
    row = result["pages"][0]
    assert row["役目"] == "詳細図" and row["役目の状態"] == "仮"
    assert row["図名"] == "柱芯線図" and row["図名の出どころ"] == "AI:Q2"
    assert row["図名の照合"]["結果"] == "文字データ無し"
    added = [r for r in result["synonyms"] if r["言い回し"] == "柱芯線図"]
    assert len(added) == 1 and added[0]["状態"] == "候補" and added[0]["確かめた人"] == "AI:Q2"
    record = next(r for r in result["records"] if r["番号"] == "S1-abcdef123456-p1-q2name")
    assert record["状態"] == "仮" and record["確かめ"] == "未"


def test_conflicting_answer_keeps_the_existing_row_as_a_review_candidate_with_history():
    """同じ言い回しの行と違う役目の答えは捨てずに、既存の行の見直しの候補（履歴つき）にする。人が確かめたら前の役目を履歴に残す"""
    db = [{"言い回し": "柱芯線図", "照らし方": "一致", "役目": "詳細図", "種類": "図名", "状態": "確定",
           "出どころの案件": "前の案件", "確かめた人": "人", "日付": "2026-11-01"}]
    s1.add_candidate(db, "柱芯線図", "詳細図", "x.pdf", day="2026-12-01")
    assert len(db) == 1 and "見直しの候補" not in db[0]                       # 同じ役目なら何もしない
    s1.add_candidate(db, "柱芯線図", "床伏図・梁伏図", "x.pdf", day="2026-12-01")
    assert len(db) == 1 and db[0]["役目"] == "詳細図" and db[0]["状態"] == "確定"
    assert db[0]["見直しの候補"] == [{"役目": "床伏図・梁伏図", "出どころの案件": "x.pdf", "確かめた人": "AI:Q2", "日付": "2026-12-01"}]
    s1.confirm_synonym(db, "柱芯線図", "床伏図・梁伏図", who="人", day="2026-12-02")
    assert db[0]["役目"] == "床伏図・梁伏図" and db[0]["状態"] == "確定" and "見直しの候補" not in db[0]
    assert db[0]["履歴"] == [{"役目": "詳細図", "状態": "確定", "確かめた人": "人", "日付": "2026-11-01",
                              "見直しの候補": [{"役目": "床伏図・梁伏図", "出どころの案件": "x.pdf", "確かめた人": "AI:Q2",
                                          "日付": "2026-12-01"}]}]


def test_page_whose_dictionary_row_fails_the_content_check_records_the_review_candidate():
    """辞書の行（一致）で引けたが中身が食い違い 1-6 へ回った頁の Q2 の答えが辞書と違えば、その行に見直しの候補を付けて数える"""
    db = s1.load_synonyms() + [{"言い回し": "柱芯線図", "照らし方": "一致", "役目": "床伏図・梁伏図", "種類": "図名", "状態": "候補",
                                "出どころの案件": "前の案件", "確かめた人": "AI:Q2", "日付": "2026-11-01"}]
    pages = {1: block(name="柱芯線図", number="S-2") + [w("A", 0.5, 0.5)]}
    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, synonyms=db, judge=_judge("詳細図"))
    row = result["pages"][0]
    assert row["中身の確かめ"]["通った"] is False and row["Q2 の番号"] == "Q2-S1-abcdef123456-p1"   # 伏図なのに符号 0
    assert row["役目"] == "詳細図"
    hit = next(r for r in result["synonyms"] if r["言い回し"] == "柱芯線図")
    assert hit["役目"] == "床伏図・梁伏図" and hit["見直しの候補"][0]["役目"] == "詳細図"
    assert result["summary"]["synonyms_to_review"] == 1


# ---------------------------------------------------------------------------------------------
# 監査 T-V2-S1-A 9: 問い直し（after.json ②）・読み直し Q11（⑦）・描けない頁・確かめた辞書の再利用
# ---------------------------------------------------------------------------------------------
def test_title_text_mismatch_is_asked_again_once_and_the_second_answer_is_taken():
    """① 図名の文字が合わない答えは ② 同じ問いを 1 回だけ投げ直す。2 回目が合えば受け取り、試行を頁に残す"""
    pages = {1: block(name="柱芯線図", number="S-2") + members()}
    calls = []

    def judge(req):
        calls.append(req)
        return {"役目": "詳細図", "図名の文字": "柱位置図" if len(calls) == 1 else "柱芯線図", "根拠": "偽物"}

    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=judge)
    row = result["pages"][0]
    assert [c.get("試行") for c in calls] == [None, 2] and all(c["型"] == "Q2" for c in calls)
    assert row["役目"] == "詳細図" and row["図名の照合"]["結果"] == "合う"
    assert [(t["型"], t["試行"], t["結果"]) for t in row["Q2 の試行"]] == [("Q2", 1, "図名の文字が合わない"), ("Q2", 2, "通った")]
    assert result["summary"]["q2_asked_again"] == 1 and result["summary"]["ai_calls"] == 2


def test_check_failure_is_reread_once_with_q11_and_a_passing_reread_is_taken():
    """③ 図番の並びと食い違う答えは ⑦ 読み直し（Q11）を 1 回。読み直しが確かめを通れば仮で受け取り、出どころは AI:Q11"""
    calls = []

    def judge(req):
        calls.append(req)
        return {"役目": "軸組図" if req["型"] == "Q11" else "詳細図", "図名の文字": seen(req), "根拠": "偽物"}

    result = s1.run_pages("x.pdf", "abcdef123456", _sequence_pages("S-2"), {p: SIZE for p in (1, 2, 3)}, judge=judge)
    by = {p["page"]: p for p in result["pages"]}
    assert [c["型"] for c in calls] == ["Q2", "Q11"]
    assert calls[1]["番号"] == "Q11-S1-abcdef123456-p2" and calls[1]["元の型"] == "Q2" and calls[1]["問い"] == s1.Q2_PROMPT
    assert "Q2" not in calls[1] or not isinstance(calls[1].get("Q2"), dict)            # 前の答えは渡さない
    assert by[2]["役目"] == "軸組図" and by[2]["役目の状態"] == "仮" and by[2]["役目の出どころ"] == "AI:Q11"
    assert "読み直し（Q11）で通った" in by[2]["役目の理由"] and by[2]["図番の並び"]["矛盾"] is False
    reread = next(r for r in result["records"] if r["番号"] == "S1-abcdef123456-p2-q11")
    assert reread["状態"] == "仮" and reread["確かめ"] == "通った" and reread["出どころ"] == "AI:Q11"
    assert reread["問いの番号"] == "Q11-S1-abcdef123456-p2" and reread["AI の答え"]["役目"] == "軸組図"
    role = next(r for r in result["records"] if r["番号"] == "S1-abcdef123456-p2-role")
    assert role["出どころ"] == "AI:Q11" and role["問いの番号"] == "Q11-S1-abcdef123456-p2"
    assert result["summary"]["q11_rereads"] == 1 and result["summary"]["q11_passed"] == 1


def test_reread_that_still_fails_goes_to_a_person_with_both_reasons():
    """読み直しも通らなければ Q2 の通らない時の道（人に聞く）。読み直しの記録は通らない"""
    result = s1.run_pages("x.pdf", "abcdef123456", _sequence_pages("S-2"), {p: SIZE for p in (1, 2, 3)}, judge=_judge("詳細図"))
    by = {p["page"]: p for p in result["pages"]}
    assert by[2]["役目"] is None and "図番の並び" in by[2]["役目の理由"] and "読み直し（Q11）でも通らない" in by[2]["役目の理由"]
    assert [t["型"] for t in by[2]["Q2 の試行"]] == ["Q2", "Q11"]
    reread = next(r for r in result["records"] if r["番号"] == "S1-abcdef123456-p2-q11")
    assert reread["状態"] == "不明" and reread["確かめ"] == "通らない"
    assert any(q["番号"] == "Q-S1-abcdef123456-p2-role" for q in result["questions"])
    assert result["summary"]["q11_passed"] == 0


def test_judge_that_raises_does_not_stop_the_run():
    """描けない頁・口の例外は、その頁だけ「不明」（人へ）にして、ほかの頁は続ける"""
    pages = {1: block(name="柱芯線図", number="S-2") + members(), 2: block(name="柱位置図", number="T-3") + members()}

    def judge(req):
        if req["頁"] == 1:
            raise OSError("描けない")
        return {"役目": "詳細図", "図名の文字": seen(req), "根拠": "偽物"}

    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE, 2: SIZE}, judge=judge)
    by = {p["page"]: p for p in result["pages"]}
    assert by[1]["役目"] is None and "判断する役を呼べない（OSError: 描けない）" in by[1]["Q2"]["根拠"]
    assert by[2]["役目"] == "詳細図"


def test_confirmed_dictionary_row_is_used_by_the_next_run(tmp_path):
    """人が確かめた行をファイルに書き戻し、次の流しが置き場の辞書に重ねて使う（AI を呼ばずに確定の行で決まる）"""
    pages = {1: block(name="柱芯線図", number="S-2") + members()}
    first = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=_judge("詳細図"))
    path = tmp_path / "synonyms.json"
    s1.save_synonyms(first["synonyms"], path)
    assert s1.lookup_role("柱芯線図", s1.load_synonyms(path))["状態"] == "候補"
    row = s1.confirm_synonym_file(path, "柱芯線図", "軸組図", who="人", day="2026-12-02")
    assert row["役目"] == "軸組図" and row["状態"] == "確定" and row["履歴"][0]["役目"] == "詳細図"
    assert s1.confirm_synonym_file(path, "無い図名", "軸組図", who="人") is None
    with pytest.raises(ValueError):
        s1.confirm_synonym_file(path, "柱芯線図", "配置図", who="人")
    merged = s1.merge_synonyms(s1.load_synonyms(), s1.load_synonyms(path))
    assert len(merged) == len(s1.load_synonyms()) + 1                      # 置き場の行は残り、育った行が 1 つ足される
    second = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, synonyms=merged)   # judge なし
    row2 = second["pages"][0]
    assert row2["役目"] == "軸組図" and row2["役目の状態"] == "確定"
    assert second["summary"]["ai_calls"] == 0


def test_merge_keeps_new_base_rows_and_takes_the_learned_version_of_the_same_row():
    base = [{"言い回し": "軸組図", "照らし方": "末尾", "役目": "軸組図", "種類": "図名", "状態": "確定"},
            {"言い回し": "新しい図", "照らし方": "一致", "役目": "詳細図", "種類": "図名", "状態": "確定"}]
    learned = [{"言い回し": "軸組図", "照らし方": "末尾", "役目": "軸組図", "種類": "図名", "状態": "確定", "履歴": [{"役目": "x"}]},
               {"言い回し": "柱芯線図", "照らし方": "一致", "役目": "詳細図", "種類": "図名", "状態": "候補"}]
    merged = s1.merge_synonyms(base, learned)
    assert [r["言い回し"] for r in merged] == ["軸組図", "新しい図", "柱芯線図"]
    assert merged[0]["履歴"] == [{"役目": "x"}]


# ---------------------------------------------------------------- 人の答え（D59・監査 T-V2-S1-A 12）
def _run(answers=None, words=None, truth=None, **kw):
    words = words or _pages()
    return s1.run_pages("set.pdf", "abcdef123456", words, {p: SIZE for p in words}, answers=answers, s0_truth=truth, **kw)


def test_every_question_carries_its_input_form_figure_and_answer_contract():
    """問いのデータに 打ち込む形（I2・I3・I6）・見せる図（頁と範囲）・受ける答えの形・答えの入口がある"""
    result = _run()
    assert result["questions"]
    for q in result["questions"]:
        assert q["入力の型"] in ("I2", "I3", "I6") and q["受ける形"] and "answers" in q["答えの入口"]
    role = next(q for q in result["questions"] if q["種類"] == "頁の役目")
    assert role["位置を指す図"]["頁"] == role["頁"] and len(role["位置を指す図"]["範囲_pt"]) == 4
    assert s1.ROLE_NONE in role["候補"] and s1.ROLE_NONE in role["受ける形"]["文字が要る候補"]      # I3 の どれでもない → I4
    review = next(q for q in result["questions"] if q["種類"] == "審査")
    assert review["入力の型"] == "I6" and review["受ける形"]["選んだ"] == ["直す", "このままでよい"]


def test_role_answers_close_the_question_and_recompute_downstream():
    """役目を選ぶ（I3）→ 人の答えで確定・辞書の確定の行・下流の 1-4（階の問い）と 1-門が計算し直される。
    どれでもない＝図名を打ち込む（I4）→ 辞書で引き直して役目と階が決まる"""
    before = _run()
    q4 = next(q for q in before["questions"] if q["種類"] == "頁の役目" and q["頁"] == 4)
    q5 = next(q for q in before["questions"] if q["種類"] == "頁の役目" and q["頁"] == 5)
    db = s1.load_synonyms()
    after = _run({q4["番号"]: {"選んだ": "床伏図・梁伏図"}, q5["番号"]: {"選んだ": s1.ROLE_NONE, "文字": "2階伏図"}},
                 synonyms=db, who="積算の担当")
    by = {p["page"]: p for p in after["pages"]}
    assert by[4]["役目"] == "床伏図・梁伏図" and by[4]["役目の状態"] == "確定" and by[4]["役目の出どころ"] == "人の答え"
    assert by[5]["図名"] == "2階伏図" and by[5]["役目"] == "床伏図・梁伏図" and by[5]["階"] == ["2階"]
    row = next(r for r in db if r["言い回し"] == s1.stem("PC梁キープラン"))
    assert row["状態"] == "確定" and row["確かめた人"] == "積算の担当" and row["役目"] == "床伏図・梁伏図"
    closed = {q["番号"]: q for q in after["questions"]}
    assert closed[q4["番号"]]["状態"] == "閉じた" and closed[q4["番号"]]["答えた人"] == "積算の担当"
    floor_q = [q for q in after["questions"] if q["種類"] == "階" and q["頁"] == 4]
    assert len(floor_q) == 1                                         # 伏図になった頁の階を聞く（下流の 1-4 が流れた）
    recs = {r["番号"]: r for r in after["records"]}
    assert recs["S1-abcdef123456-p4-role"]["出どころ"] == "人" and recs[f"{q4['番号']}-answer"]["状態"] == "確定"
    assert after["gate"]["人に聞く 内訳"]["頁の役目"] == 0 and before["gate"]["人に聞く 内訳"]["頁の役目"] == 2
    assert after["summary"]["answers"] == {"受けた": 2, "受けない": []}


def test_answers_that_fail_the_check_change_nothing_and_are_listed():
    before = _run()
    role = next(q for q in before["questions"] if q["種類"] == "頁の役目")
    review = next(q for q in before["questions"] if q["種類"] == "審査")
    bad = {role["番号"]: {"選んだ": "知らない役目"}, review["番号"]: {"選んだ": "このままでよい", "理由": " "},
           "Q-無い問い": {"選んだ": "x"}}
    after = _run(bad)
    assert [p["役目"] for p in after["pages"]] == [p["役目"] for p in before["pages"]]
    assert after["gate"]["人に聞く"] == before["gate"]["人に聞く"]
    rejected = {r["番号"]: r["理由"] for r in after["summary"]["answers"]["受けない"]}
    assert set(rejected) == set(bad) and "候補に無い" in rejected[role["番号"]] and "理由の欄が空" in rejected[review["番号"]]
    assert all(q["状態"] == "開いている" for q in after["questions"] if q["番号"] in bad)
    with pytest.raises(ValueError):                                  # 文字の要る候補は文字が要る
        s1.check_answer(s1.attach_contract(dict(role), {1: SIZE}), {"選んだ": s1.ROLE_NONE})


def test_review_answers_pass_or_stay_open_until_fixed():
    """I6: このままでよい＝理由つきで検算が通った・直す＝直す待ちで門の開いた問いに残る（管理宛て）"""
    before = _run()
    reviews = [q for q in before["questions"] if q["種類"] == "審査"]
    assert len(reviews) >= 2
    after = _run({reviews[0]["番号"]: {"選んだ": "このままでよい", "理由": "2 階は吹き抜けで床が無い"},
                  reviews[1]["番号"]: {"選んだ": "直す", "理由": "リストの頁が抜けている（受領を確かめる）"}})
    by = {q["番号"]: q for q in after["questions"]}
    assert by[reviews[0]["番号"]]["状態"] == "閉じた" and by[reviews[1]["番号"]]["状態"] == "直す待ち"
    rec = next(r for r in after["records"] if r["問いの番号"] == reviews[0]["番号"] and not r["番号"].endswith("-answer"))
    assert rec["確かめ"] == "通った" and rec["人の確かめ"]["理由"] == "2 階は吹き抜けで床が無い"
    assert after["gate"]["人に聞く 内訳"]["審査"] == before["gate"]["人に聞く 内訳"]["審査"] - 1


def test_version_answer_picks_the_page_and_drops_the_other():
    pages = {3: block(name="1階伏図", number="S-8", date=None) + members(),
             4: block(name="1階伏図", number="S-8", date=None) + members()}
    before = _run(words=pages)
    q = next(q for q in before["questions"] if q["種類"] == "版")
    assert q["入力の型"] == "I3" and q["位置を指す図"]["頁"] == [3, 4]
    after = _run({q["番号"]: {"選んだ": "4"}}, words=pages)
    by = {p["page"]: p for p in after["pages"]}
    assert by[4]["使う"] is True and by[4]["役目"] == "床伏図・梁伏図" and by[3]["使う"] is False and not by[3]["版の保留"]
    assert after["gate"]["人に聞く 内訳"].get("版", 0) == 0 and after["gate"]["全部"] == 1
    dropped = next(r for r in after["records"] if r["番号"] == "S1-abcdef123456-p3-version")
    assert "人の答え" in dropped["理由"]


def test_floor_answer_through_the_answers_entry():
    words = {1: block(name="基礎伏図", number="S-1") + members(),
             2: block(name="2階・3階床伏図", number="S-2") + members()}
    figures = [_ffig(1, (60, 60, 400, 700), "2階床伏図"), _ffig(2, (420, 60, 780, 700), "3階床伏図"),
               _ffig(3, (800, 60, 1100, 700), "床伏図（参考）")]
    truth = _floor_truth(2, figures)
    q = next(q for q in _run(words=words, truth=truth)["questions"] if q["種類"] == "階")
    assert q["位置を指す図"]["範囲_pt"] == [800.0, 60.0, 1100.0, 700.0]
    after = _run({q["番号"]: {"選んだ": "どれでもない（階を打ち込む）", "文字": "PH階"}}, words=words, truth=truth)
    fig = next(f for p in after["pages"] if p["page"] == 2 for f in p["図"] if f["number"].endswith("f3"))
    assert fig["階"] == ["PH階"] and fig["読む"] is True and fig["階の状態"] == "確定"
    assert after["summary"]["answers"]["受けた"] == 1


def test_split_answers_point_at_figures_and_release_or_drop_them():
    """I2: 図の無い読む頁は人が指した箱が図になり（範囲の外は受けない）、キープランの疑いは「無い」で読むに戻る"""
    words = {2: block(name="3階伏図", number="S-2") + members()}
    before = _run(words=words, truth=_floor_truth(2, []))
    q = next(q for q in before["questions"] if q["番号"].endswith("p2-split"))
    assert q["入力の型"] == "I2" and q["位置を指す図"]["範囲_pt"] == [0.0, 0.0, 1191.0, 842.0]
    outside = _run({q["番号"]: {"指した": [[60, 60, 1300, 700]]}}, words=words, truth=_floor_truth(2, []))
    assert "範囲" in outside["summary"]["answers"]["受けない"][0]["理由"]
    after = _run({q["番号"]: {"指した": [[60, 60, 500, 700], [520, 60, 1100, 700]]}}, words=words, truth=_floor_truth(2, []))
    figs = next(p for p in after["pages"] if p["page"] == 2)["図"]
    assert [f["bbox_pt"] for f in figs] == [[60.0, 60.0, 500.0, 700.0], [520.0, 60.0, 1100.0, 700.0]]
    # 指した図は所属・縮尺不要・縮尺を流し直すまで数量に読まない（監査 T-V2-S0c-A 8）
    assert all(not f["読む"] and f["階"] == ["3階"] and f["縮尺の状態"] == "不明" and f["縮尺不要の確かめ"].startswith("未判定")
               and f["流し直し待ち"]["手"] == list(s1.RERUN_STEPS) for f in figs)
    assert after["summary"]["rerun_pending"] == 2 and [o["範囲_pt"] for o in after["rerun_pending"]] == [f["bbox_pt"] for f in figs]
    assert not [x for x in after["questions"] if x["状態"] == "開いている" and x["種類"] == "図の分け方"]
    keyfig = {**_ffig(1, (60, 60, 1100, 700), "3階伏図"),
              "keyplan_suspect": {"語": "KEY PLAN", "位置_pt": [900, 600, 960, 610], "理由": "キープランの語"}}
    kq = next(x for x in _run(words=words, truth=_floor_truth(2, [keyfig]))["questions"] if x["番号"].endswith("-keyplan"))
    assert kq["位置を指す図"]["範囲_pt"] == [60.0, 60.0, 1100.0, 700.0]
    kept = _run({kq["番号"]: {"選んだ": "無い（図を読む）"}}, words=words, truth=_floor_truth(2, [keyfig]))
    item = next(p for p in kept["pages"] if p["page"] == 2)["図"][0]
    assert item["読む"] is True and item["答え待ち"] is None
    rec = next(r for r in kept["records"] if r["番号"] == f"{item['number']}-split")
    assert rec["出どころ"] == "人" and rec["差し替え"]["前の状態"] == "不明"


# ---------------------------------------------------------------------------------------------
# 監査 T-V2-S0c-A 6: 見えたとおりの字面は切り出しの原文と一字一句（空白だけ除く）で照らし、原文と整形値を分けて残す
# ---------------------------------------------------------------------------------------------
def test_title_text_is_checked_against_the_raw_crop_text_not_the_normalized_name():
    """全角の「Ａ」と半角の「A」は整形すれば同じでも一字一句は違う → ② 問い直し。空白の違いは字でないので合う"""
    pages = {1: block(name="柱芯線図Ａ", number="S-2") + members()}
    calls = []

    def judge(req):
        calls.append(req)
        return {"役目": "詳細図", "図名の文字": "柱芯線図A" if len(calls) == 1 else "柱芯線図 Ａ", "根拠": "偽物"}

    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=judge)
    row = result["pages"][0]
    assert calls[0]["照らす文字"] == {"文字": "柱芯線図Ａ", "一字一句": True, "相手": "表題欄の切り出しの文字（原文）"}
    assert [(t["試行"], t["結果"]) for t in row["Q2 の試行"]] == [(1, "図名の文字が合わない"), (2, "通った")]
    assert row["図名の原文"] == "柱芯線図Ａ" and row["図名"] == "柱芯線図A"       # 原文と整形値を分ける
    rec = next(r for r in result["records"] if r["番号"] == "S1-abcdef123456-p1-q2name")
    assert rec["値"]["AI"] == "柱芯線図 Ａ" and rec["値"]["文字データ"] == "柱芯線図Ａ"
    assert rec["値"]["AI の整形"] == "柱芯線図A" and rec["値"]["文字データの整形"] == "柱芯線図A"
    assert rec["値"]["照らし方"] == "一字一句（空白だけ除く）" and rec["状態"] == "確定"


def test_judge_that_checks_the_shape_itself_is_not_asked_again_by_the_page():
    """形の問い直しは同じ問いに通算 1 回。口（make_judge）が台帳の中で ① ② を済ませたら、頁はもう一度呼ばない"""
    pages = {1: block(name="柱芯線図", number="S-2") + members()}
    calls = []

    def judge(req):
        calls.append(req)
        return {"役目": "不明", "図名の文字": "", "根拠": "AI の答えが得られない（形の検査が通らない）"}

    judge.checks_shape = True
    result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=judge)
    row = result["pages"][0]
    assert len(calls) == 1 and row["役目"] is None
    assert [(t["試行"], t["結果"]) for t in row["Q2 の試行"]] == [(1, "決められない")]
    assert any(q["番号"] == "Q-S1-abcdef123456-p1-role" for q in result["questions"])


def test_reviewer_that_raises_or_answers_in_a_wrong_shape_is_recorded_as_unknown():
    """審査役の呼び出しが例外でも、答えが辞書でなくても、流しを止めずに「不明」の記録へつなぐ（after.json ①・D16）"""
    pages = {1: block(name="柱芯線図", number="S-2") + members()}

    def boom(req):
        raise RuntimeError("口が壊れた")

    for reviewer, why in ((boom, "審査役を呼べない（RuntimeError: 口が壊れた）"), (lambda req: ["x"], "審査役の答えが辞書でない"),
                          (lambda req: {"ありえない": "x"}, "審査役の答えの「ありえない」が並びでない")):
        result = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=_judge("詳細図"), reviewer=reviewer)
        assert result["summary"]["review_ai_error"] == why
        failed = [r for r in result["records"] if r["番号"].endswith("-review-ai")]
        assert len(failed) == 1 and failed[0]["状態"] == "不明" and why in failed[0]["理由"]


def test_record_position_keeps_paper_mm_apart_from_real_mm_and_ai_questions_are_ledgered():
    """1-8・0-10（D16・record_schema.json の根拠の位置・after.json ⑤⑥・監査 T-V2-S0c-A 7）: 実寸の bbox_mm は縮尺が確定した図だけ。
    紙の上の位置は単位つきの別の欄、実寸の無い時は欠けている訳。図の位置を持つ記録（分け方・階）は位置を渡す。
    AI の問いの番号ごとに、記録・頼った値・閉じ方を追える"""
    from src.services.harness_v2 import s0_intake as s0
    loc = s0.evidence_location("x#p1", [72, 72, 144, 144])
    assert loc["bbox_mm"] is None and loc["実寸"].startswith("不明（縮尺が決まる前")
    assert loc["紙の上の位置"]["bbox"] == [25.4, 25.4, 50.8, 50.8] and "実寸ではない" in loc["紙の上の位置"]["単位"]
    real = s0.evidence_location("x#p1", [72, 72, 144, 144], mm_per_pt=s0.PT_MM * 100)
    assert real["bbox_mm"] == [2540.0, 2540.0, 5080.0, 5080.0] and real["実寸"].startswith("算出済み")
    assert s0.evidence_location("x#p1")["実寸"] == "不明（位置を持たない値）"
    words = {1: block(name="基礎伏図", number="S-1") + members(),
             2: block(name="2階・3階床伏図", number="S-2") + members()}
    fig1 = _ffig(1, (60, 60, 400, 700), "2階床伏図")
    fig1.update({"mm_per_pt": s0.PT_MM * 100, "scale_on_page": 100, "state": "確定"})
    figures = [fig1, _ffig(2, (420, 60, 780, 700), "3階床伏図")]
    result = s1.run_pages("set.pdf", "abcdef123456", words, {1: SIZE, 2: SIZE}, s0_truth=_floor_truth(2, figures))
    recs = {r["番号"]: r for r in result["records"]}
    page = next(p for p in result["pages"] if p["page"] == 2)
    n1, n2 = (f["number"] for f in page["図"])
    for suffix in ("-floor", "-split"):
        one, two = recs[n1 + suffix]["根拠の位置"], recs[n2 + suffix]["根拠の位置"]
        assert one["bbox_mm"] == [round(v * s0.PT_MM * 100, 1) for v in (60, 60, 400, 700)]
        assert two["bbox_mm"] is None and two["実寸"].startswith("不明") and two["紙の上の位置"]["bbox_pt"] == [420, 60, 780, 700]
    role = recs["S1-abcdef123456-p2-role"]["根拠の位置"]
    assert role["bbox_mm"] is None and role["紙の上の位置"] is not None          # 表題欄は紙の上だけ（実寸にしない）
    # AI の問いの台帳
    pages = {1: block(name="柱芯線図", number="S-2") + members()}
    out = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, judge=_judge("詳細図"),
                       reviewer=lambda req: {"ありえない": []})
    ledger = {e["番号"]: e for e in out["ai_questions"]}
    q2 = ledger["Q2-S1-abcdef123456-p1"]
    assert q2["状態"] == "閉じた" and "S1-abcdef123456-p1-q2name" in q2["記録"] and "S1-abcdef123456-p1-title" in q2["頼った値"]
    assert ledger["Q12-S1-abcdef123456"]["状態"] == "閉じた"
    assert out["summary"]["ai_questions"] == {"全部": len(ledger), "開いている": 0}
    lone = s1.ai_question_ledger([], [], ["Q2-S1-x-p9"])
    assert lone[0]["状態"] == "開いている" and lone[0]["記録"] == []


def test_keyplan_answer_drops_only_the_pointed_range_and_holds_the_parent_until_rerun():
    """1-3・1-3b・D19・D25（監査 T-V2-S0c-A 8）: 疑いの図の中の小さな範囲をキープランと指したら、親の図ごと外さず、指した範囲だけを除いて
    所属・縮尺・縮尺不要を流し直すまで数量に読まない（流し直しの指示を返す）。図のほぼ全部を指せば図ごとキープラン"""
    words = {2: block(name="3階伏図", number="S-2") + members()}
    keyfig = {**_ffig(1, (60, 60, 1100, 700), "3階伏図"),
              "keyplan_suspect": {"語": "KEY PLAN", "位置_pt": [900, 600, 960, 610], "理由": "キープランの語"}}
    truth = _floor_truth(2, [keyfig])
    kq = next(x for x in _run(words=words, truth=truth)["questions"] if x["番号"].endswith("-keyplan"))
    small = _run({kq["番号"]: {"選んだ": "キープランがある（範囲を指す）", "指した": [[880, 580, 1000, 660]]}}, words=words, truth=truth)
    item = next(p for p in small["pages"] if p["page"] == 2)["図"][0]
    assert item["読む"] is False and item["外した理由"] is None and item["除く範囲_pt"] == [[880.0, 580.0, 1000.0, 660.0]]
    assert item["流し直し待ち"]["除く範囲_pt"] == item["除く範囲_pt"] and item["流し直し待ち"]["範囲_pt"] == [60, 60, 1100, 700]
    assert small["summary"]["rerun_pending"] == 1
    effect = small["answers"]["受けた"][kq["番号"]]["影響"]
    assert effect["流し直す"][0]["手"] == list(s1.RERUN_STEPS) and effect["読むに戻した図"] == []
    rec = next(r for r in small["records"] if r["番号"] == f"{item['number']}-split")
    assert rec["値"]["除く範囲_pt"] == item["除く範囲_pt"]
    whole = _run({kq["番号"]: {"選んだ": "キープランがある（範囲を指す）", "指した": [[60, 60, 1100, 700]]}}, words=words, truth=truth)
    item2 = next(p for p in whole["pages"] if p["page"] == 2)["図"][0]
    assert item2["読む"] is False and item2["外した理由"].startswith("キープラン") and not item2.get("流し直し待ち")
    assert whole["summary"]["rerun_pending"] == 0


def test_split_reads_the_s0_split_as_data_not_the_figure_detection_text():
    # 監査 T-V2-S0c-A 13: 設計の順（枠・すき間）で分けた図を、文字列「図の検出」でないからと「検出できない」にしない
    a = fig(1, (50, 50, 400, 700), title="基礎伏図", kind="plan", state="確定", scale=200, clusters=[(200, 6)])
    b = fig(2, (500, 50, 900, 700), title="A-A断面図", kind="section", state="確定", scale=200, clusters=[(200, 6)])
    for f, route in ((a, "枠"), (b, "すき間")):
        f["figure_range"] = route
        f["分け方"] = {"道": route, "結果": "成功", "分けられた": True, "保留": None}
    page = truth_page([a, b])
    page["split"] = {"結果": "成功", "割りすぎの恐れ": False}
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    assert not [q for q in out["questions"] if q["番号"].endswith("p1-split")]
    assert out["figures"][0]["分け方"].startswith("① 枠") and out["figures"][1]["分け方"].startswith("② 図名とすき間")
    assert out["figures"][0]["分け方の結果"] == "成功"
    # 頁全体の仮（分けられなかった）は、道の文字列にかかわらず頁の分け方を聞く
    whole = fig(1, (0, 0, 1191, 842), title=None)
    whole["figure_range"] = "用紙の枠のほかに線が無い"
    whole["分け方"] = {"道": "頁全体", "結果": "仮", "分けられた": False, "保留": None}
    out = s1.split_figures(truth_page([whole]), row("基礎伏図"), "set.pdf", "abcdef123456")
    assert [q for q in out["questions"] if q["番号"].endswith("p1-split")]
    # 割りすぎは頁の「結果」で見る（古い真偽の欄が無くても）
    page = truth_page([fig(1, (50, 50, 300, 300), title="基礎伏図", kind="plan"), fig(2, (700, 500, 1100, 800))])
    page["split"] = {"結果": "割りすぎ"}
    out = s1.split_figures(page, row("基礎伏図"), "set.pdf", "abcdef123456")
    assert out["figures"][1]["題の無い図"] == "聞く" and out["figures"][1]["読む"] is False
    # 版 16 より前の唯一の正（figure_range だけ）も読める
    assert s1.figure_split({"figure_range": "図の検出"})["分けられた"] is True
    assert s1.figure_split({"figure_range": "頁の中に図の塊が見つからない"})["分けられた"] is False


def test_unknown_floor_phrase_is_validated_and_only_learned_after_human_confirmation():
    pages = {1: block(name="中層床伏図", number="S-2") + members()}
    db = s1.load_synonyms()
    calls = []

    def judge(request):
        calls.append(request)
        assert request["型"] == "Q16"
        return {"言い回し": "存在しない語" if len(calls) == 1 else "中層",
                "階": "2階", "根拠": "高さ記号の階を照合した候補"}

    first = s1.run_pages("x.pdf", "abcdef123456", pages, {1: SIZE}, synonyms=db, judge=judge)
    q = next(q for q in first["questions"] if q["種類"] == "階")
    assert [c["試行"] for c in calls] == [1, 2]
    assert q["辞書の候補"] == [{"階": "2階", "言い回し": "中層"}]
    assert not s1.floors_of("中層床伏図", db)
    record = next(r for r in first["records"] if r["出どころ"] == "AI:Q16")
    assert len(record["AI の試行"]) == 2
    s1.answer_floor(first, q["番号"], ["2階"], db=db)
    assert s1.floors_of("中層床伏図", db) == ["2階"]


def test_page_review_checks_shape_before_using_points():
    attempts = []

    def review(request):
        attempts.append(request["試行"])
        return {"ありえない": [{"行": "p1"}]} if len(attempts) == 1 else {"ありえない": []}

    out = s1.run_pages("x.pdf", "abcdef123456", {1: block(name="基礎伏図") + members()},
                       {1: SIZE}, reviewer=review)
    assert attempts == [1, 2]
    record = next(r for r in out["records"] if r["出どころ"] == "AI:Q12")
    assert record["AI の試行"] == [{"ありえない": [{"行": "p1"}]}, {"ありえない": []}]
    assert out["summary"]["review_ai_error"] is None



def test_drawn_split_rebuilds_ownership_using_original_paper_coordinates():
    words = {2: block(name="3階伏図", number="S-2") + members()}
    first = _run(words=words, truth=_floor_truth(2, []))
    q = next(x for x in first["questions"] if x["番号"].endswith("p2-split"))
    raw = s1.s0.PageRaw(page=2, size=SIZE)
    for offset in (80, 550):
        raw.segments.extend([(offset, 80, offset + 50, 80, .25, False, "#000"),
                             (offset, 100, offset + 50, 100, .25, False, "#000")])
    answered = _run({q["番号"]: {"指した": [[60, 60, 500, 700], [520, 60, 1100, 700]]}},
                    words=words, truth=_floor_truth(2, []), raw_pages={2: raw})
    rebuilt = answered["図の再検算"][2]["figures"]
    assert len(rebuilt) == 2 and all(f["deferred"]["決め直す手"].startswith("2-4b") for f in rebuilt)
    assert [len(f["data"]["lines"]) for f in rebuilt] == [2, 2]
    assert all(f["読む"] for f in answered["pages"][0]["図"])


@pytest.mark.parametrize("answered", [False, True])
def test_exit_gate_links_sources_of_an_open_or_answered_split_question(answered):
    source = {2: block(name="3階伏図", number="S-2") + members()}
    split = "Q-S1-abcdef123456-p2-split"
    answers = {split: {"指した": [[60, 60, 500, 700], [520, 60, 1100, 700]]}} if answered else {}
    result = _run(answers, words=source, truth=_floor_truth(2, []))
    q = next(q for q in result["questions"] if q["番号"] == split)
    assert q["状態"] == ("閉じた" if answered else "開いている")
    assert result["gate"]["人に聞く 内訳"].get("図の分け方", 0) == (0 if answered else 1)
    records = {r["番号"]: r for r in result["records"]}
    gate = records["S1-abcdef123456-gate"]
    roots = {k for k, r in records.items() if r.get("問いの番号") == split}
    assert roots and roots <= set(gate["頼った値"])
    assert (split + "-answer" in gate["頼った値"]) == answered
    assert set(gate["頼った値"]) <= records.keys() - {gate["番号"]}


def test_floor_only_replay_rebuilds_gate_dependencies_from_current_questions():
    pages = {1: block(name="基礎伏図", number="S-1") + members(),
             2: block(name="2階・3階床伏図", number="S-2") + members()}
    figures = [_ffig(1, (60, 60, 400, 700), "2階床伏図"), _ffig(2, (420, 60, 780, 700), "3階床伏図"),
               _ffig(3, (800, 60, 1100, 700), "床伏図（参考）")]
    def run(answers=None):
        return _run(answers, words=pages, truth=_floor_truth(2, copy.deepcopy(figures)), reviewer=lambda _: {"ありえない": []})

    previous = run()
    floor = next(q for q in previous["questions"] if q["種類"] == "階")["番号"]
    gate_id = "S1-abcdef123456-gate"
    # 過去の保存結果には問いの対象や回答元が門から引けない。消えた行は引き継がない。
    gate = next(r for r in previous["records"] if r["番号"] == gate_id)
    gate["頼った値"] = ["S1-abcdef123456-p1-role", "S1-abcdef123456-p2-role", "消えた審査の記録"]
    answers = {floor: {"選んだ": "どれでもない（階を打ち込む）", "文字": "PH階"}}
    fresh = run(answers)
    saved = s1.recalculate_floors(previous, {floor}, answers, {n: SIZE for n in pages}, "set.pdf", "abcdef123456",
                                  lambda _: {"ありえない": []})
    for result in (fresh, saved):
        records = {r["番号"]: r for r in result["records"]}
        refs = records[gate_id]["頼った値"]
        assert floor + "-answer" in refs
        assert set(refs) <= records.keys() - {gate_id}
    rebuilt = next(r for r in saved["records"] if r["番号"] == gate_id)
    whole = next(r for r in fresh["records"] if r["番号"] == gate_id)
    assert rebuilt["頼った値"] == whole["頼った値"]
    assert rebuilt["値"] == whole["値"] and rebuilt["理由"] == whole["理由"]


def test_gate_sources_skip_management_missing_and_unrelated_rows():
    rows = [{"番号": "S1-x-p1-role"}, {"番号": "S1-x-gate", "問いの番号": "開"},
            {"番号": "開いた問いの対象", "問いの番号": "開"}, {"番号": "閉じた問いの回答", "問いの番号": "閉"},
            {"番号": "管理", "問いの番号": "門の問い"}, {"番号": "古い対象", "問いの番号": "台帳に無い問い"},
            {"番号": "手拾いの対象", "状態": "手拾い"}, {"番号": "無関係"}]
    questions = [{"番号": "開", "種類": "図の分け方", "状態": "開いている"},
                 {"番号": "閉", "種類": "階", "状態": "閉じた"}, {"番号": "門の問い", "種類": "門"}]
    refs = s1._gate_sources("x", [{"page": 1}, {"page": 2}], questions, rows)
    assert set(refs) == {"S1-x-p1-role", "開いた問いの対象", "閉じた問いの回答", "手拾いの対象"}
