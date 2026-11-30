"""図面の文字だけから決まること（頁の役割と階・階の高さの候補・柱の符号）の試験（2026-11-11）。

AI は使わない。座標は頁に対する割合（左上が 0,0）。固定すること:
- 図名は図枠の「図名」の欄の右隣の文字。縮尺の欄は図名に含めない
- 図名から役割が決まらない頁は None（呼び出し側が AI の判定へ回す。推測で役割を付けない）
- 階の高さは注記をたどれた階だけ（たどれない階に値を入れない）
- 柱の符号は通り芯の交点へ割り当てる。どちらの通り芯とも言えない文字・通り芯の外の凡例の文字は割り当てない
"""
import pytest

from src.services.drawing_text_reading import (
    ROLE_COLUMN_KEY, ROLE_DETAIL, ROLE_NOTES, ROLE_OTHER, ROLE_PLAN, ROLE_SCHEDULE, ROLE_SECTION,
    beam_top_for, classify_title, column_mark, floor_elevations, floor_label, level_notes, page_title,
    plan_notes, read_column_key,
)


def word(text, x, y, w=0.02, h=0.008):
    return {"text": text, "bbox_2d": [x - w / 2, y - h / 2, x + w / 2, y + h / 2]}


def title_block(title, *, split_label=True, scale="1/200"):
    """図枠の下の帯。「図名」の欄の右に図名、その右に縮尺の欄"""
    label = [word("図", 0.242, 0.951, w=0.006), word("名", 0.252, 0.951, w=0.006)] if split_label else [
        word("図名", 0.247, 0.951)]
    return [
        word("工事名", 0.247, 0.926), word("(仮称)試験用学舎建設工事", 0.33, 0.932, w=0.12),
        *label, word(title, 0.33, 0.958, w=0.06),
        word("縮尺", 0.43, 0.951), word("A1:", 0.442, 0.957, w=0.01), word(scale, 0.452, 0.957, w=0.012),
        word("S-010", 0.957, 0.945),
    ]


class TestPageTitle:
    def test_title_is_the_text_right_of_the_label(self):
        assert page_title(title_block("2階伏図")) == "2階伏図"
        assert page_title(title_block("柱リスト", split_label=False)) == "柱リスト"

    def test_scale_cell_is_not_part_of_the_title(self):
        words = title_block("基礎伏図") + [word("1/100", 0.40, 0.958, w=0.012)]
        assert page_title(words) == "基礎伏図"

    def test_title_in_several_words_is_joined_left_to_right(self):
        words = [w for w in title_block("x") if w["text"] != "x"] + [
            word("伏図", 0.36, 0.958), word("3階", 0.32, 0.958)]
        assert page_title(words) == "3階伏図"

    def test_label_inside_the_drawing_area_is_ignored(self):
        """図の中の「図名」という文字（凡例など）は図枠ではない"""
        words = [word("図名", 0.30, 0.40), word("詳細", 0.34, 0.40)]
        assert page_title(words) is None

    def test_no_text_layer_or_no_title_gives_none(self):
        assert page_title([]) is None
        assert page_title([word("工事名", 0.247, 0.926), word("S-010", 0.957, 0.945)]) is None
        only_label = [word("図", 0.242, 0.951, w=0.006), word("名", 0.252, 0.951, w=0.006)]
        assert page_title(only_label) is None, "図名の欄が空（文字として入っていない頁）は None"


class TestClassifyTitle:
    @pytest.mark.parametrize("title, role, floor", [
        ("2階伏図", ROLE_PLAN, "2F"),
        ("基礎伏図", ROLE_PLAN, "基礎"),
        ("R階伏図", ROLE_PLAN, "RF"),
        ("屋根伏図", ROLE_PLAN, "RF"),
        ("B1階伏図", ROLE_PLAN, "B1F"),
        ("ピット階伏図", ROLE_PLAN, "ピット"),
        ("伏図", ROLE_PLAN, None),
        ("柱リスト", ROLE_SCHEDULE, None),
        ("大梁リスト（1）", ROLE_SCHEDULE, None),
        ("基礎梁断面表", ROLE_SCHEDULE, None),
        ("柱芯線図", ROLE_COLUMN_KEY, None),
        ("図面リスト", ROLE_NOTES, None),
        ("構造特記仕様書（1）", ROLE_NOTES, None),
        ("鉄筋コンクリート構造配筋標準図", ROLE_NOTES, None),
        ("YA3通り軸組図", ROLE_SECTION, None),
        ("雑詳細図", ROLE_DETAIL, None),
        ("杭伏図", ROLE_OTHER, None),
        ("2階スリーブ伏図", ROLE_OTHER, None),
        # 実測: AI は「3階梁スリーブ図」を 3 階の伏図と答えた。図名で先に決めて、伏図として取り込ませない
        ("3階梁スリーブ図", ROLE_OTHER, None),
        ("基礎梁スリーブ図", ROLE_OTHER, None),
        # 中 2 階を 2 階にしない。複数の階が書かれた図名は最初の階（複数あることは title_floors で分かる）
        ("M2階伏図", ROLE_PLAN, "M2F"),
        ("PH1階伏図", ROLE_PLAN, "PH1F"),
        ("2〜4階伏図", ROLE_PLAN, "2F"),
        ("R階伏図・PHR階伏図", ROLE_PLAN, "RF"),
        # 図名に「リスト」があっても、部材の断面の表でないものは読まない
        ("杭リスト", ROLE_OTHER, None),
        ("鉄骨継手リスト", ROLE_OTHER, None),
        ("ベースプレートリスト", ROLE_OTHER, None),
        ("建具リスト", ROLE_OTHER, None),
        ("基礎梁リスト", ROLE_SCHEDULE, None),
        ("大梁配筋リスト", ROLE_SCHEDULE, None),
        ("RC二次部材・鉄骨部材リスト", ROLE_SCHEDULE, None),
    ])
    def test_role_and_floor_follow_the_title(self, title, role, floor):
        assert classify_title(title) == (role, floor)

    @pytest.mark.parametrize("title", [None, "", "溶媒庫構造図", "一般共通事項", "機械式定着金物配筋要領図"])
    def test_unknown_titles_are_left_to_the_ai(self, title):
        assert classify_title(title) == (None, None)

    def test_floors_written_in_a_title(self):
        from src.services.drawing_text_reading import title_floors

        assert title_floors("2階伏図") == ["2F"]
        assert title_floors("２～４階伏図") == ["2F", "3F", "4F"]
        assert title_floors("2・3階伏図") == ["2F", "3F"] and title_floors("2階・3階伏図") == ["2F", "3F"]
        assert title_floors("R階伏図・PHR階伏図") == ["RF", "PHRF"]
        assert title_floors("柱リスト") == [] and title_floors(None) == []

    def test_spaces_in_the_title_do_not_matter(self):
        assert classify_title("2 階 伏 図") == (ROLE_PLAN, "2F")

    def test_floor_label(self):
        assert [floor_label(v) for v in ("1階", "１０階", "R階", "基礎", "屋上階")] == ["1F", "10F", "RF", "基礎", "RF"]


class TestFloorElevations:
    def test_level_note_split_into_words_is_read_as_one_line(self):
        words = [word("2FL", 0.905, 0.712, w=0.012), word("=", 0.915, 0.712, w=0.004),
                 word("1FL", 0.925, 0.712, w=0.012), word("+5,000", 0.942, 0.712, w=0.02)]
        assert level_notes(words) == {"2F": ("1F", 5.0, "2FL=1FL+5,000")}

    def test_minus_and_plain_digits(self):
        words = [word("B1FL=1FL-4500", 0.5, 0.5, w=0.06), word("3FL＝2FL＋4,500", 0.5, 0.6, w=0.06)]
        assert level_notes(words) == {"B1F": ("1F", -4.5, "B1FL=1FL-4500"), "3F": ("2F", 4.5, "3FL=2FL+4,500")}

    def test_words_far_apart_on_the_same_row_are_not_joined(self):
        """同じ高さでも離れている文字（別の段の注記・図の中の文字）をつないで注記を作らない"""
        words = [word("2FL", 0.10, 0.712, w=0.012), word("=1FL+5,000", 0.60, 0.712, w=0.04)]
        assert level_notes(words) == {}

    def test_notes_that_do_not_relate_two_floors_are_ignored(self):
        words = [word("1FL=GL+300", 0.5, 0.5, w=0.05), word("梁天端は2FL-70とする", 0.5, 0.6, w=0.08)]
        assert level_notes(words) == {}

    def test_elevations_follow_the_chain_from_1f(self):
        notes = {"3F": ("2F", 4.5, ""), "2F": ("1F", 5.0, ""), "B1F": ("1F", -4.5, ""), "RF": ("5F", 4.0, "")}
        assert floor_elevations(notes) == {"1F": 0.0, "2F": 5.0, "3F": 9.5, "B1F": -4.5}, \
            "たどれない階（RF: 5F の高さが分からない）には値を入れない"
        assert floor_elevations({}) == {"1F": 0.0}


def note(text, x, y):
    """注記の 1 行（文字の幅は文字数に比例）"""
    return word(text, x, y, w=0.011 * len(text))


def plan_note_words(extra=()):
    """実務の 2 階伏図の注記と同じ書き方（括弧の開く側は別の文字に分かれて入る）"""
    return [
        note("特記なき限り、下記による。", 0.70, 0.827),
        note("3.大梁および小梁天端は、2FL-10とする。", 0.70, 0.858),
        word("【", 0.585, 0.868, w=0.006), note("】付き符号の梁天端は、2FL-500とする。", 0.70, 0.868),
        word("<", 0.595, 0.878, w=0.006), note(">付き符号の梁天端は、水勾配による。", 0.70, 0.878),
        note("5.スラブは、S15とする。", 0.70, 0.898), note("8.壁は、W18とする。", 0.90, 0.898),
        note("6.スラブ天端は、下記による。", 0.90, 0.837),
        note("1.鉄骨梁天端は、2FL-70とする。", 0.20, 0.754),
        *extra,
    ]


class TestPlanNotes:
    """伏図の注記から、符号の無い床板・壁の符号と、梁の天端の高さの決まりを読む（数値で書かれた決まりだけ）"""

    def test_defaults_are_read_from_the_notes(self):
        notes = plan_notes(plan_note_words())
        assert notes["default_slab"] == {"symbol": "S15", "source_text": "スラブは、S15とする"}
        assert notes["default_wall"] == {"symbol": "W18", "source_text": "壁は、W18とする"}
        assert notes["beam_top"]["default"] == {
            "floor": "2F", "value_m": -0.01, "source_text": "大梁および小梁天端は、2FL-10とする"}
        assert notes["beam_top"]["by_bracket"] == {
            "】": {"floor": "2F", "value_m": -0.5, "source_text": "】付き符号の梁天端は、2FL-500とする"},
            ">": {"floor": None, "value_m": None, "source_text": ">付き符号の梁天端は、水勾配による"},
        }

    def test_beam_top_follows_the_bracket_of_the_symbol(self):
        notes = plan_notes(plan_note_words())
        assert beam_top_for(notes, "B1", "2F") == {
            "value_m": -0.01, "source_text": "大梁および小梁天端は、2FL-10とする"}
        assert beam_top_for(notes, "【b70】", "2F")["value_m"] == -0.5
        assert beam_top_for(notes, "<b80>", "2F") is None, "水勾配による＝数値でない決まりは入れない"
        assert beam_top_for(notes, "〈b80〉", "2F") is None
        assert beam_top_for(notes, "(b1)", "2F") is None, "決まりの無い括弧に、括弧なしの決まりを当てない"
        assert beam_top_for(notes, "B1", "2階")["value_m"] == -0.01, "階の名前の表記の違いは寄せる"

    def test_rule_for_another_floor_is_not_applied(self):
        """注記が別の階の床を基準にしている時は入れない（階の床からの高さに直せない）"""
        notes = plan_notes(plan_note_words())
        assert beam_top_for(notes, "B1", "3F") is None
        assert beam_top_for(notes, "B1", None) is None
        assert beam_top_for(None, "B1", "2F") is None and beam_top_for({}, "B1", "2F") is None

    def test_steel_beam_note_and_other_slab_notes_are_not_defaults(self):
        words = [note("1.鉄骨梁天端は、2FL-70とする。", 0.5, 0.5), note("6.スラブ天端は、下記による。", 0.5, 0.6),
                 note("片持スラブは、CS15とする。", 0.5, 0.7), note("デッキスラブは、DS1とする。", 0.5, 0.8)]
        notes = plan_notes(words)
        assert notes == {"default_slab": None, "default_wall": None, "beam_top": {"default": None, "by_bracket": {}}}

    def test_rule_written_two_ways_is_not_used(self):
        """同じ決まりが 2 通りに書かれている頁（別の小さな図の注記）では、どちらか決められないので使わない"""
        notes = plan_notes(plan_note_words([note("4.スラブは、S18Aとする。", 0.3, 0.3),
                                            note("2.大梁および小梁天端は、2FL-200とする。", 0.3, 0.2)]))
        assert notes["default_slab"] is None and notes["beam_top"]["default"] is None
        assert notes["default_wall"]["symbol"] == "W18" and notes["beam_top"]["by_bracket"]["】"]["value_m"] == -0.5

    @pytest.mark.parametrize("text, symbol", [
        ("6.耐圧スラブはFS65とする。", "FS65"), ("3.耐圧スラブは、FS30とする。", "FS30"),
        ("基礎スラブは、FS45とする。", "FS45"),
    ])
    def test_pressure_slab_note_is_the_default_of_a_foundation_plan(self, text, symbol):
        """基礎伏図の「耐圧スラブは〜とする」も既定の床板（ER-DRW-04・ER-DRW-18。2026-11-30 まで読まなかった）"""
        assert plan_notes([note(text, 0.5, 0.5)])["default_slab"]["symbol"] == symbol

    def test_slab_on_grade_note_is_not_a_default(self):
        assert plan_notes([note("土間スラブは、DS15とする。", 0.5, 0.5)])["default_slab"] is None

    def test_two_default_slab_notes_keep_both_candidates(self):
        """2 通りに書かれた既定の床板は決めないが、候補を書かれた順に残す（読取が仮に採るか決める・決定 22）"""
        notes = plan_notes([note("3.耐圧スラブは、FS30とする。", 0.9, 0.4), note("6.耐圧スラブはFS65とする。", 0.9, 0.6)])
        assert notes["default_slab"] is None
        assert notes["default_slab_candidates"] == [
            {"symbol": "FS30", "source_text": "耐圧スラブは、FS30とする"},
            {"symbol": "FS65", "source_text": "耐圧スラブはFS65とする"}]

    def test_same_rule_repeated_is_still_one_rule(self):
        notes = plan_notes(plan_note_words([note("5.スラブは、S15とする。", 0.3, 0.3)]))
        assert notes["default_slab"]["symbol"] == "S15"

    @pytest.mark.parametrize("text, floor, value", [
        ("梁天端は、RFL+700とする。", "RF", 0.7), ("大梁天端は、3FLとする。", "3F", 0.0),
        ("小梁天端は、B1FL-1,250とする。", "B1F", -1.25),
    ])
    def test_offsets(self, text, floor, value):
        rule = plan_notes([note(text, 0.5, 0.5)])["beam_top"]["default"]
        assert (rule["floor"], rule["value_m"]) == (floor, value)

    def test_page_without_notes(self):
        assert plan_notes([]) == {"default_slab": None, "default_wall": None,
                                  "beam_top": {"default": None, "by_bracket": {}}}


def key_words(extra=()):
    """通り芯 X1〜X3（x=0.2・0.4・0.6）と Y1〜Y2（y=0.7・0.3）の柱の符号の図"""
    return [
        word("X1", 0.2, 0.9), word("X2", 0.4, 0.9), word("X3", 0.6, 0.9),
        word("Y1", 0.05, 0.7), word("Y2", 0.05, 0.3),
        word("C1", 0.215, 0.69), word("C2", 0.415, 0.69), word("C1A", 0.615, 0.69),
        word("C1", 0.215, 0.29), word("C2", 0.415, 0.29),
        word("8,400", 0.3, 0.86), word("柱芯線図", 0.33, 0.958),
        *extra,
    ]


class TestReadColumnKey:
    def test_marks_are_assigned_to_grid_intersections(self):
        key = read_column_key(key_words())
        assert key["grid_x"] == ["X1", "X2", "X3"] and key["grid_y"] == ["Y2", "Y1"]
        assert key["marks"] == {"X1/Y1": "C1", "X2/Y1": "C2", "X3/Y1": "C1A", "X1/Y2": "C1", "X2/Y2": "C2"}
        assert key["unassigned"] == [] and key["conflicts"] == []

    def test_text_halfway_between_two_lines_is_not_assigned(self):
        key = read_column_key(key_words([word("C3", 0.30, 0.69)]))
        assert "C3" not in key["marks"].values() and key["unassigned"] == ["C3"]

    def test_legend_outside_the_grid_is_not_assigned_to_the_edge(self):
        """通り芯の並びの外にある凡例の「C1」を、端の交点の柱にしない（端から隣の間隔の 45% まで）"""
        key = read_column_key(key_words([word("C2", 0.85, 0.69), word("C1", 0.215, 0.05)]))
        assert key["marks"]["X3/Y1"] == "C1A", "凡例の C2 で端の交点が食い違いにならない"
        assert key["conflicts"] == [] and key["unassigned"] == ["C1", "C2"]

    def test_mark_just_outside_the_edge_line_is_still_assigned(self):
        """端の通り芯のすぐ外側に書かれた符号（柱の外側に文字を置く図面）は、端の交点に入る"""
        key = read_column_key(key_words([word("C5", 0.615, 0.20)]))
        assert key["marks"]["X3/Y2"] == "C5" and key["unassigned"] == []

    def test_two_different_symbols_at_one_intersection_are_reported_not_guessed(self):
        key = read_column_key(key_words([word("C4", 0.195, 0.71)]))
        assert "X1/Y1" not in key["marks"], "どちらが正しいか決められない交点には入れない"
        assert key["conflicts"] == [{"at": "X1/Y1", "symbols": ["C1", "C4"]}]

    def test_schedule_symbols_and_steel_columns_are_kept(self):
        """符号表で柱になっている符号は形が違っても拾う。鉄骨の柱も返す（対象外にするのは使う側）"""
        words = [w for w in key_words() if round(w["bbox_2d"][1] + 0.004, 2) != 0.29] + [
            word("P1", 0.215, 0.29), word("SC1", 0.415, 0.29)]
        without_schedule = read_column_key(words)
        assert "P1" not in without_schedule["marks"].values(), "符号表が無ければ、柱の符号の形の文字だけ"
        assert without_schedule["marks"]["X2/Y2"] == "SC1"
        key = read_column_key(words, {"P1": {"COL"}, "C1": {"COL"}, "SC1": {"STL"}})
        assert key["marks"]["X1/Y2"] == "P1" and key["marks"]["X2/Y2"] == "SC1"
        assert key["marks"]["X2/Y1"] == "C2", "符号表に無くても、柱の符号の形の文字は拾う"
        assert key["conflicts"] == [] and key["unassigned"] == []

    def test_row_of_plain_numbers_is_a_grid_row_only_when_it_counts_up_by_one(self):
        """柱の寄り寸法（350・400・450）が 1 列に並ぶ所を、通り芯の並びにしない。1・2・3 と並ぶ通り芯は読める"""
        offsets = [word(text, x, 0.80) for text, x in (("350", 0.2), ("400", 0.3), ("450", 0.4), ("500", 0.5), ("600", 0.6))]
        assert read_column_key(key_words(offsets))["grid_x"] == ["X1", "X2", "X3"]
        numbered = [word("1", 0.2, 0.9), word("2", 0.4, 0.9), word("3", 0.6, 0.9), word("A", 0.05, 0.7), word("Y2", 0.05, 0.3),
                    word("Y1", 0.05, 0.7), word("C1", 0.215, 0.69), word("C2", 0.415, 0.29), *offsets]
        key = read_column_key(numbered)
        assert key["grid_x"] == ["1", "2", "3"] and key["marks"] == {"1/Y1": "C1", "2/Y2": "C2"}

    def test_text_that_is_a_schedule_column_is_not_taken_as_a_grid_label(self):
        """通り芯の記号の並びにある文字でも、符号表で柱になっている符号は通り芯にしない"""
        words = key_words([word("X9", 0.8, 0.9)])
        assert read_column_key(words)["grid_x"] == ["X1", "X2", "X3", "X9"]
        key = read_column_key(words, {"X9": {"COL"}})
        assert key["grid_x"] == ["X1", "X2", "X3"] and key["unassigned"] == ["X9"]

    @pytest.mark.parametrize("words", [
        [],
        [word("X1", 0.2, 0.9), word("Y1", 0.05, 0.7), word("C1", 0.215, 0.69)],                 # 通り芯が 1 本ずつ
        [word("X1", 0.2, 0.9), word("X2", 0.4, 0.9), word("Y1", 0.05, 0.7), word("Y2", 0.05, 0.3)],  # 柱の符号なし
    ])
    def test_unreadable_pages_give_none(self, words):
        assert read_column_key(words) is None

    def test_column_mark_lookup_ignores_notation_differences(self):
        marks = {"XA1/YA7": "C1", "X3a/Y2": "C2"}
        assert column_mark(marks, "ＸＡ１", "YA7") == "C1"
        assert column_mark(marks, "x3A", "Y2") == "C2"
        assert column_mark(marks, "XA2", "YA7") is None
        assert column_mark(None, "XA1", "YA7") is None and column_mark({}, "XA1", "YA7") is None


# ---------------------------------------------------------------------------- 頁の中の階の手がかり（2026-11-14）
# 1 枚の頁に 2 つ目の伏図が小さく描かれる（岐阜の「R階伏図・PHR階伏図」）。取込は図名の最初の階だけを取り込むので、
# 頁の中の図の題・基準の階からの高さの注記・頁に書かれた符号を拾い、見張りが「図面に有る階が案件に無い」と聞けるようにする
from src.services.drawing_text_reading import level_offset_notes, page_symbols, plan_titles_in_page  # noqa: E402


def test_plan_titles_in_the_page_are_short_lines_with_a_floor_and_notes_are_not_titles():
    words = [word("PHR階伏図", 0.80, 0.42, w=0.05), word("R階伏図", 0.40, 0.80, w=0.04),
             word("床版・梁天端伏図", 0.20, 0.30, w=0.08),                 # 階の無い詳細の題は拾わない
             word("※詳細は3階伏図による。", 0.60, 0.20, w=0.10),          # 注記の文の中の題は拾わない
             word("メカニカルバルコニー伏図", 0.85, 0.60, w=0.10)]          # 階の無い題は拾わない
    assert plan_titles_in_page(words) == ["PHR階伏図", "R階伏図"]   # 上から順
    assert plan_titles_in_page([]) == [] and plan_titles_in_page(None) == []


def test_level_notes_from_a_datum_floor_keep_story_scale_offsets_only():
    words = [word("1.スラブ天端レベルは、RFL+4,000とする。", 0.80, 0.50, w=0.15),
             word("2.スラブ天端は、FL-10とする。", 0.80, 0.52, w=0.12),        # 基準の階の無い段差（拾わない）
             word("3.天端は、4FL－150とする。", 0.80, 0.54, w=0.12)]          # 1m より小さい差は床の段差
    assert level_offset_notes(words) == [{"datum": "RF", "offset_m": 4.0, "text": "スラブ天端レベルは、RFL+4,000"}]


def test_page_symbols_count_label_words_and_keep_callouts_for_many_members():
    words = [word("W18", 0.1, 0.1), word("W18", 0.2, 0.1), word("【B4】", 0.3, 0.1), word("(G1)", 0.4, 0.1),
             word("片持梁:cb50A", 0.5, 0.1, w=0.05), word("スラブ:CS15", 0.6, 0.1, w=0.05),
             word("8.壁は、W18とする。", 0.7, 0.1, w=0.1)]                     # 注記の文の中の符号は数えない
    counts, callouts = page_symbols(words)
    assert counts == {"W18": 2, "B4": 1, "G1": 1}
    assert callouts == [{"symbol": "cb50A", "text": "片持梁:cb50A"}, {"symbol": "CS15", "text": "スラブ:CS15"}]


# 符号の後ろの丸括弧の数（描き方の知識 39・反省 28）: 岐阜の 2〜R 階の伏図は、天端がほかと違う梁を「B1(-100)」と 1 語で書き、
# 注記「( )内の値は、2FLからの梁天端を示す。」で数の基準を示す。取込の符号の形にも見張りの数えにも合わず、41 語が件数も残さず
# 落ちていた（2026-11-20）。数は天端の値として残し、基準の注記が無い・別の階の時は既定を入れず人が決める
from src.services.drawing_text_reading import beam_top_is_special, beam_top_notes, split_top_value  # noqa: E402


@pytest.mark.parametrize("text, expected", [
    ("B1(-100)", ("B1", "-100")), ("b70(−100)", ("b70", "-100")), ("B1A（－150）", ("B1A", "-150")),
    ("PG2C(-190)", ("PG2C", "-190")), ("【B1】(+50)", ("【B1】", "+50")), ("G1(±0)", ("G1", "±0")),
    ("b80(1,200)", ("b80", "1,200")),
    ("B1", ("B1", None)), ("(G1)", ("(G1)", None)), ("2FL(-100)", ("2FL(-100)", None)),  # 符号の形でない語はそのまま
    ("(-100)", ("(-100)", None)), ("B1(-1a)", ("B1(-1a)", None)),
])
def test_split_top_value_takes_the_number_after_a_symbol(text, expected):
    assert split_top_value(text) == expected


def valued_note_words(datum="2FL", steel=True):
    """岐阜の 2 階伏図の注記の書き方（「(」と「)内の値は…」が離れた別の語。鉄骨の小さな図にも同じ形の注記がある）"""
    words = list(plan_note_words()) + [
        word("4.(", 0.62, 0.888, w=0.01), note(f")内の値は、{datum}からの梁天端を示す。", 0.70, 0.888)]
    if steel:
        words += [word("2.(", 0.10, 0.300, w=0.01), note(f")内の値は、{datum}からの鉄骨梁天端を示す。", 0.20, 0.300)]
    return words


class TestTopValueAfterSymbol:
    def test_plan_notes_read_the_datum_of_the_numbers_but_not_the_steel_note(self):
        notes = plan_notes(valued_note_words())
        assert notes["beam_top"]["by_value"] == {
            "floor": "2F", "source_text": ")内の値は、2FLからの梁天端を示す"}
        steel_only = [w for w in valued_note_words() if "鉄骨梁天端を示す" in w["text"] or w["text"] == "2.("]
        assert "by_value" not in plan_notes(steel_only)["beam_top"], "鉄骨梁の天端の注記は RC の梁の決まりにしない"
        assert "by_value" not in plan_notes(plan_note_words())["beam_top"]

    def test_beam_top_is_the_number_from_the_datum_floor(self):
        notes = plan_notes(valued_note_words())
        top = beam_top_for(notes, "B1(-100)", "2F")
        assert top["value_m"] == pytest.approx(-0.1)
        assert "B1(-100)" in top["source_text"] and "2FLからの梁天端" in top["source_text"]
        assert beam_top_for(notes, "b80(-50)", "2階")["value_m"] == pytest.approx(-0.05)
        assert beam_top_for(notes, "G1(+30)", "2F")["value_m"] == pytest.approx(0.03)
        assert beam_top_for(notes, "【b70】(-150)", "2F")["value_m"] == pytest.approx(-0.15), "数がある時は数を使う"
        assert not beam_top_is_special(notes, "B1(-100)", "2F")
        # 括弧の数の無い符号は、これまでどおり既定・括弧の決まり
        assert beam_top_for(notes, "B1", "2F")["value_m"] == pytest.approx(-0.01)

    @pytest.mark.parametrize("words, floor", [
        (lambda: plan_note_words(), "2F"),                          # 基準の注記が無い
        (lambda: valued_note_words(), "3F"),                        # 注記の基準が別の階
        (lambda: valued_note_words(datum="SGL"), "2F"),             # 基準が階の床でない（取込では換算しない）
        (lambda: valued_note_words() + [note(")内の値は、3FLからの梁天端を示す。", 0.70, 0.95)], "2F"),  # 2 通り
    ])
    def test_number_without_a_usable_datum_gets_no_default(self, words, floor):
        """数を捨てて既定（2FL-10）を入れない。値を決めず、人が決める（level.special）"""
        notes = plan_notes(words())
        assert beam_top_for(notes, "B1(-100)", floor) is None
        assert beam_top_is_special(notes, "B1(-100)", floor)

    def test_number_relative_to_the_own_floor(self):
        notes = plan_notes(valued_note_words(datum="FL", steel=False))
        assert notes["beam_top"]["by_value"]["floor"] == ""
        assert beam_top_for(notes, "B1(-100)", "3F")["value_m"] == pytest.approx(-0.1)

    def test_watch_notes_keep_the_datum_and_do_not_read_it_as_a_bracket_rule(self):
        notes = beam_top_notes(valued_note_words())
        assert notes["value"] == {"datum": "2FL", "subject": "梁", "text": ")内の値は、2FLからの梁天端を示す"}
        assert "()" not in (notes.get("bracket_texts") or {}), "( )の数の注記は、括弧つきの符号の決まりではない"
        twice = beam_top_notes(valued_note_words() + [note(")内の値は、3FLからの梁天端を示す。", 0.70, 0.95)])
        assert "value" not in twice and any("2 通り" in text for text in twice["unparsed"])

    def test_page_symbols_count_symbols_written_with_a_number(self):
        words = [word("B1(-100)", 0.1, 0.1), word("B1", 0.2, 0.1), word("b70(−50)", 0.3, 0.1),
                 word("(-100)", 0.4, 0.1)]                                  # 数だけの語（床の段差）は符号でない
        counts, _ = page_symbols(words)
        assert counts == {"B1": 2, "b70": 1}


# ---------------------------------------------------------------------------- 符号の形を 1 か所に（2026-11-20・優先表 C0 (1)）
from src.services.drawing_text_reading import (  # noqa: E402
    ODD_COMPOUND, ODD_LEADING_NUMBER, ODD_LIST, ODD_PRIME, ODD_RANGE, odd_symbol_form, page_symbols, strip_brackets,
    symbol_word,
)

SYMBOL_FORMS = ["B1", "b70B", "【b70】", "<b80>", "≪FG1B≫", "《G2》", "〈B3〉", "[CG1]", "(B4)", "<<B5>>", "B6,", "B7、",
                "B1(-100)", "【B8】(+50)", "ＦＧ１", "PG12A"]
NOT_SYMBOLS = ["2G1", "G1'", "B1A2", "W15〜W20", "G1・G2", "8,400", "特記なき限り", "", "(-100)", "D13@200"]


def test_symbol_word_reads_brackets_marks_and_the_top_value_in_one_place():
    assert [symbol_word(t) for t in SYMBOL_FORMS] == [
        "B1", "b70B", "b70", "b80", "FG1B", "G2", "B3", "CG1", "B4", "B5", "B6", "B7", "B1", "B8", "FG1", "PG12A"]
    assert [symbol_word(t) for t in NOT_SYMBOLS] == [None] * len(NOT_SYMBOLS)
    assert strip_brackets("≪≪FG1B≫≫") == "FG1B" and strip_brackets("階段A") == "階段A"


def test_the_take_the_watch_count_and_the_unplaced_labels_agree_on_the_symbol_shape():
    """取込の候補・見張りの数え・受け皿が同じ語を同じ符号として扱う（2026-11-20 まで写しが 3 つあり食い違っていた。
    受け皿は ≪ ≫ 《 》 を知らず、取込は「B6,」を候補にしなかった）"""
    from src.services.label_anchored_extraction_service import LabelAnchoredExtractionService
    from src.services.unplaced_labels import bare_symbol

    words = [word(t, 0.05 * (i + 1), 0.5) for i, t in enumerate(SYMBOL_FORMS + NOT_SYMBOLS)]
    counted, _ = page_symbols(words)
    labels, _ = LabelAnchoredExtractionService.candidate_labels(words, {})
    taken = {}
    for label in labels:
        taken[label.symbol] = taken.get(label.symbol, 0) + 1
    unplaced = {}
    for t in SYMBOL_FORMS + NOT_SYMBOLS:
        if bare_symbol(t):
            unplaced[bare_symbol(t)] = unplaced.get(bare_symbol(t), 0) + 1
    assert counted == taken == unplaced
    assert sum(counted.values()) == len(SYMBOL_FORMS)


def test_odd_symbol_forms_are_named_with_a_reason_and_the_symbols_inside():
    assert odd_symbol_form("W15〜W20") == (ODD_RANGE, ["W15", "W20"])
    assert odd_symbol_form("W15－W20") == (ODD_RANGE, ["W15", "W20"]), "全角の「－」も範囲"
    assert odd_symbol_form("G1・G2") == (ODD_LIST, ["G1", "G2"])
    assert odd_symbol_form("G1,G2,G3") == (ODD_LIST, ["G1", "G2", "G3"])
    assert odd_symbol_form("2G1") == (ODD_LEADING_NUMBER, ["G1"])
    assert odd_symbol_form("G1'") == (ODD_PRIME, ["G1"])
    assert odd_symbol_form("【G1’】") == (ODD_PRIME, ["G1"]), "括弧の中でも"
    assert odd_symbol_form("B1A2") == (ODD_COMPOUND, ["B1A", "B1", "A2"]), "続けて読んだ形と、分けた形の両方"
    for text in ["B1", "【B1】", "B1(-100)", "8,400", "特記なき限り", "", "D13@200", "2階伏図", "F1-F1", "A1〜A1"]:
        assert odd_symbol_form(text) is None, text


from src.services.drawing_text_reading import figure_note_blocks  # noqa: E402


def left_line(text, left, y):
    """行の頭を left にそろえた注記の 1 行"""
    width = 0.011 * len(text)
    return word(text, left + width / 2, y, w=width)


class TestFigureNoteBlocks:
    """1 枚の伏図に本体と別の小さな図が載り、題の下に自分の特記の組が付く（描き方の知識 59・ER-DRW-40）。

    形は岐阜の基礎伏図（37 頁）と同じ: 右の欄の上に「放流施設（西） 基礎伏図」の題と FS30 の組、その下に題の無い本体の組。
    """

    @staticmethod
    def words():
        return [
            left_line("放流施設(西)", 0.872, 0.620), left_line("基礎伏図", 0.925, 0.620),
            left_line("特記なき限り、下記による。", 0.865, 0.640),
            left_line("1.基礎底は、S-036雑詳細図(2)による。", 0.865, 0.650),
            left_line("3.耐圧スラブは、FS30とする。", 0.865, 0.660),
            left_line("特記なき限り、下記による。", 0.850, 0.758),
            left_line("3.基礎底は、SGL-2600とする。", 0.850, 0.768),
            left_line("】付き符号の梁天端は、SGL-500とする。", 0.864, 0.778),
            left_line("6.耐圧スラブはFS65とする。", 0.850, 0.788),
            # 図の中の文字（組の外）。題を探す高さにあっても、組の幅に重ならないので題にしない
            left_line("FG5", 0.80, 0.745),
        ]

    def test_each_block_keeps_its_own_slab_and_only_the_small_figure_has_a_title(self):
        small, main = figure_note_blocks(self.words())
        assert small["title"] == "放流施設(西)基礎伏図" and small["default_slab"]["symbol"] == "FS30"
        assert small["lines"][1] == "1.基礎底は、S-036雑詳細図(2)による。", "組の特記を部材の根拠に残す"
        assert small["title_box"][1] < 0.62 < small["title_box"][3]
        assert main["title"] is None and main["default_slab"]["symbol"] == "FS65"
        assert len(main["lines"]) == 4, "字下げした行も組に入る"

    def test_plan_notes_names_the_note_of_the_small_figure(self):
        notes = plan_notes(self.words())
        assert notes["default_slab"] is None, "2 通りの既定は頁全体では決めない（今までどおり）"
        assert [c["symbol"] for c in notes["default_slab_candidates"]] == ["FS30", "FS65"]
        (figure,) = notes["figure_slab_notes"]
        assert (figure["symbol"], figure["title"]) == ("FS30", "放流施設(西)基礎伏図")

    def test_a_line_above_without_a_figure_word_is_not_a_title(self):
        words = [w for w in self.words() if w["text"] not in ("放流施設(西)", "基礎伏図")]
        words.append(left_line("※ 増打ちの範囲", 0.872, 0.620))
        assert all(block["title"] is None for block in figure_note_blocks(words))
        assert "figure_slab_notes" not in plan_notes(words), "題が無ければどちらの図か決めない"

    def test_one_slab_note_has_no_figure_notes(self):
        words = [w for w in self.words() if "FS30" not in w["text"]]
        notes = plan_notes(words)
        assert notes["default_slab"]["symbol"] == "FS65" and "figure_slab_notes" not in notes
