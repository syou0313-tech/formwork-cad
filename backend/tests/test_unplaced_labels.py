"""図面に符号があるのに部材になっていない符号（読取確認の受け皿・計画の追記 2 の確認 3-6）。

DB を使わない。部品 src/services/unplaced_labels.py の、候補の出し方・理由・対象外の印の当て方を確かめる。
期待値は、図面の頁の位置（頁に対する割合）と部材の位置（m）から手で決めたもの。
"""
import pytest

from types import SimpleNamespace

from src.services.unplaced_labels import (
    DismissalError, PAGE_MATCH, REASON_NOT_IN_SCHEDULE, REASON_NOT_READ, REASON_STEEL, SETTING_DISMISSED,
    bare_symbol, candidates_digest, label_position, new_dismissal, saved_dismissed, schedule_labels, split_dismissed,
    suggested_type, summary, types_for_floor, with_reason,
)

# 頁の位置 = 部材の座標 × 0.01 ＋ 0.1（X・Y とも）。部材の座標 (10, 20) は頁の (0.2, 0.3)
OVERLAY = {"x_scale": 0.01, "y_scale": 0.01, "x_offset": 0.1, "y_offset": 0.1}
FLOOR = "floor-2f"
DRAWING = "drawing-1"


def word(text, x_m, y_m):
    """部材の座標 (x_m, y_m) の位置に書かれた文字（幅・高さは頁の 0.004）"""
    px, py = x_m * 0.01 + 0.1, y_m * 0.01 + 0.1
    return {"text": text, "bbox_2d": [px - 0.002, py - 0.002, px + 0.002, py + 0.002]}


def member(member_id, name, kind, x, y, width, depth, label_at=None):
    """label_at: この部材を作った符号の文字の位置（部材の座標）。符号の一覧を使う読取が根拠に残す形で入れる"""
    out = {"id": member_id, "name": name, "type": kind, "pos_x": x, "pos_y": y, "width": width, "depth": depth}
    if label_at is not None:
        px, py = label_at[0] * 0.01 + 0.1, label_at[1] * 0.01 + 0.1
        out["ai_extracted"] = {"input_evidence": {"raw_input_evidence": {"label": {
            "text": name, "x": round(px, 5), "y": round(py, 5)}}}}
    return out


# 建物の範囲: 柱 2 本が (0, 0) と (40, 30)。その間に梁 G1（X 方向・中心 (20, 0)・長さ 40）と床板 S15
MEMBERS = [
    member("c1", "C1", "COL", 0.0, 0.0, 0.8, 0.8),
    member("c2", "C1", "COL", 40.0, 30.0, 0.8, 0.8),
    member("g1", "G1", "GIR", 20.0, 0.0, 40.0, 0.5),
    member("s1", "S15", "SLB", 10.0, 10.0, 8.0, 8.0),
]
SCHEDULE = {"C1": {"COL"}, "G1": {"GIR"}, "G2": {"GIR"}, "S15": {"SLB"}, "SG1": {"STL"}, "B80": {"BEM"},
            "PG7": {"GIR"}, "W20": {"WAL", "STL"}}


def labels(words, members=MEMBERS, schedule=SCHEDULE, grids=()):
    return schedule_labels(members, words, OVERLAY, schedule, grids)


class TestCandidates:
    def test_label_near_same_named_member_is_not_listed(self):
        # G1 の文字が梁 G1 の 1m 上、S15 の文字が床板の中
        assert labels([word("G1", 12.0, 1.0), word("S15", 10.0, 10.0)]) == []

    def test_schedule_symbol_without_member_is_not_read(self):
        found = labels([word("G2", 20.0, 15.0)])
        assert [(i["symbol"], i["reason"], i["type"], i["type_source"]) for i in found] == [
            ("G2", REASON_NOT_READ, "GIR", "schedule")]
        assert (found[0]["x"], found[0]["y"]) == (20.0, 15.0)
        assert (found[0]["page_x"], found[0]["page_y"]) == (0.3, 0.25)
        assert found[0]["sample_member_id"] is None

    def test_same_symbol_far_from_its_member_is_listed_with_sample(self):
        # G1 の部材は Y=0 の線。Y=20 の位置の G1 の文字は 2.5m より遠い → 候補。寸法の写し元として g1 を返す
        found = labels([word("G1", 20.0, 20.0)])
        assert [(i["symbol"], i["reason"], i["sample_member_id"], i["type_source"]) for i in found] == [
            ("G1", REASON_NOT_READ, "g1", "sample")]

    def test_distance_is_measured_from_the_member_rect(self):
        # 梁 G1 の上の縁は Y=0.25。そこから 2.5m 以内（Y=2.74）の文字はその部材の符号、超える（Y=2.76）と候補
        assert labels([word("G1", 20.0, 2.74)]) == []
        assert [i["symbol"] for i in labels([word("G1", 20.0, 2.76)])] == ["G1"]

    def test_nearness_follows_the_drawing_scale(self):
        """符号と部材の間の許容は、紙の上の距離（頁の長辺の 1.8%）で決まる。縮尺の小さい図面ほど、実寸では遠くまで認める。

        A1・1/200 の図面（1m が頁の幅の 0.595%）では 0.018 ÷ 0.00595 ≒ 3.03m。2.5m 固定では、梁から 2.55m の
        符号が「部材が無い」と出た。縮尺の大きい図面（この試験の既定＝1m が頁の 1%）は、これまでどおり 2.5m。
        """
        small_scale = {"x_scale": 0.00595, "y_scale": -0.00841, "x_offset": 0.8, "y_offset": 0.7}

        def at(text, x_m, y_m):
            px, py = x_m * 0.00595 + 0.8, y_m * -0.00841 + 0.7
            return {"text": text, "bbox_2d": [px - 0.002, py - 0.002, px + 0.002, py + 0.002]}

        members = [member("c1", "C1", "COL", 0.0, 0.0, 0.8, 0.8), member("c2", "C1", "COL", -100.0, 50.0, 0.8, 0.8),
                   member("fb", "Fb235", "FGB", -50.0, 10.0, 8.0, 0.35)]
        schedule = {"FB235": {"FGB"}}
        # 梁の上の縁は Y=10.175。2.55m 離れた符号（Y=12.725）は部材の符号、3.2m 離れた符号（Y=13.375）は候補
        assert schedule_labels(members, [at("Fb235", -50.0, 12.725)], small_scale, schedule) == []
        assert [i["symbol"] for i in schedule_labels(members, [at("Fb235", -50.0, 13.375)], small_scale, schedule)] == ["Fb235"]

    def test_single_character_schedule_symbols_are_not_candidates(self):
        # 鉄骨の表の 1 文字の符号（A・C・G）は、図面の通り芯や断面の記号の 1 文字に当たるので候補にしない
        schedule = {**SCHEDULE, "A": {"STL"}, "G": {"STL"}, "階段A": {"STL"}}
        found = labels([word("A", 20.0, 15.0), word("G", 22.0, 15.0), word("階段A", 24.0, 15.0)], schedule=schedule)
        assert [(i["symbol"], i["reason"]) for i in found] == [("階段A", REASON_STEEL)]

    def test_missed_beam_between_two_beams_of_the_same_symbol_is_listed(self):
        """同じ符号の小梁が 2.4m 間隔で 3 本並び、真ん中の 1 本だけ読めなかった時。

        両隣の梁は、それぞれ自分の符号の文字から作られている（根拠に文字の位置がある）。真ん中の文字から作った
        部材は無いので、両隣が 2.5m 以内にあっても候補に出す（距離だけで決めると隠れていた。2026-11-11 レビュー）。
        """
        frame = [m for m in MEMBERS if m["name"] == "C1"]
        beams = [member("b-a", "b80", "BEM", 20.0, 10.0, 6.0, 0.3, label_at=(20.0, 10.4)),
                 member("b-c", "b80", "BEM", 20.0, 14.8, 6.0, 0.3, label_at=(20.0, 15.2))]
        words = [word("b80", 20.0, 10.4), word("b80", 20.0, 12.8), word("b80", 20.0, 15.2)]
        found = labels(words, members=frame + beams)
        assert [(i["symbol"], i["reason"], i["y"], i["sample_member_id"]) for i in found] == [
            ("b80", REASON_NOT_READ, 12.8, "b-a")]

    def test_label_far_from_the_member_it_made_is_not_listed(self):
        # 符号の文字が梁から 2.9m 離れていても、その文字から作った部材があれば候補にしない
        frame = [m for m in MEMBERS if m["name"] == "C1"]
        beam = member("fb", "Fb235", "FGB", 20.0, 10.0, 8.0, 0.35, label_at=(20.0, 13.075))
        assert labels([word("Fb235", 20.0, 13.075)], members=frame + [beam], schedule={"FB235": {"FGB"}}) == []

    def test_second_label_right_beside_a_member_is_its_label_too(self):
        # 1 本の梁に符号が 2 つ書かれている（両端）。2 つ目の文字から作った部材は無いが、梁のすぐそば（1m 以内）
        frame = [m for m in MEMBERS if m["name"] == "C1"]
        beam = member("g2", "G2", "GIR", 20.0, 10.0, 30.0, 0.5, label_at=(10.0, 10.6))
        assert labels([word("G2", 10.0, 10.6), word("G2", 30.0, 10.9)], members=frame + [beam]) == []
        # すぐそばでなければ（1.5m）、別の部材の符号として候補に出す
        assert [i["y"] for i in labels([word("G2", 10.0, 10.6), word("G2", 30.0, 11.75)], members=frame + [beam])] == [11.75]

    def test_case_matters_only_when_the_page_has_both_spellings(self):
        """大梁 B1 と小梁 b1 が別の部材の図面。頁に両方の書き方がある符号だけ、大文字と小文字を区別する"""
        frame = [m for m in MEMBERS if m["name"] == "C1"]
        girder = member("big", "B1", "GIR", 20.0, 10.0, 30.0, 0.5)          # 文字の位置を持たない部材（従来の読み方）
        schedule = {"B1": {"GIR", "BEM"}}
        # 頁に b1 と B1 の両方がある: 小梁 b1 の文字の近くに大梁 B1 があっても、b1 の部材は無いので候補
        both = [word("B1", 12.0, 10.5), word("b1", 20.0, 11.5)]
        assert [(i["symbol"], i["y"]) for i in labels(both, members=frame + [girder], schedule=schedule)] == [("b1", 11.5)]
        # 頁に b1 しか無い（従来の読み方が符号を大文字で返した）: 同じ符号として扱う
        assert labels([word("b1", 20.0, 11.5)], members=frame + [girder], schedule=schedule) == []

    def test_members_moved_to_another_floor_still_count_for_their_page(self):
        # 伏図の柱・壁を 1 つ下の階へ移した案件。この頁から読んだ壁はほかの階にいるが、その符号は「部材が無い」と出さない
        moved = [member("w", "W20", "WAL", 20.0, 15.0, 6.0, 0.2, label_at=(20.0, 15.6))]
        words = [word("W20", 20.0, 15.6)]
        assert [i["symbol"] for i in labels(words)] == ["W20"]
        assert schedule_labels(MEMBERS, words, OVERLAY, SCHEDULE, (), moved) == []

    def test_steel_symbol_gets_steel_reason(self):
        found = labels([word("SG1", 20.0, 15.0)])
        assert [(i["symbol"], i["reason"], i["schedule_types"]) for i in found] == [("SG1", REASON_STEEL, ["STL"])]

    def test_symbol_with_steel_and_concrete_rows_is_not_read(self):
        # 符号表に鉄骨の行と壁の行の両方がある符号は、型枠の対象として出す（種類は壁）
        found = labels([word("W20", 20.0, 15.0)])
        assert [(i["reason"], i["type"]) for i in found] == [(REASON_NOT_READ, "WAL")]

    def test_symbol_shapes_of_real_drawings_are_picked_up(self):
        # 小文字の符号・括弧つき・頭文字が 2 文字の符号（決め打ちの形では拾えなかったもの）
        found = labels([word("b80", 20.0, 15.0), word("【PG7】", 25.0, 15.0)])
        assert sorted((i["symbol"], i["reason"]) for i in found) == [("PG7", REASON_NOT_READ), ("b80", REASON_NOT_READ)]

    def test_unknown_symbol_is_listed_only_for_member_like_prefixes(self):
        found = labels([word("B9", 20.0, 15.0), word("D13", 22.0, 15.0), word("t150", 24.0, 15.0),
                        word("XA3", 26.0, 15.0)])
        assert [(i["symbol"], i["reason"], i["type"], i["type_source"]) for i in found] == [
            ("B9", REASON_NOT_IN_SCHEDULE, "BEM", "prefix")]

    def test_grid_names_are_not_candidates(self):
        # 通り芯の記号 C2 は、符号の形で頭文字も柱と同じだが、候補にしない
        assert labels([word("C2", 20.0, 15.0)], grids=["C2"]) == []
        assert [i["symbol"] for i in labels([word("C2", 20.0, 15.0)])] == ["C2"]

    def test_grid_name_that_is_also_in_schedule_stays_a_candidate(self):
        assert [i["symbol"] for i in labels([word("G2", 20.0, 15.0)], grids=["G2"])] == ["G2"]

    def test_text_outside_the_building_is_ignored(self):
        # 建物の範囲は X -0.4〜40.4・Y -0.4〜30.4。その 2.5m より外（凡例・断面図）は見ない
        assert labels([word("G2", 43.0, 15.0), word("G2", 20.0, 33.0)]) == []
        assert [i["symbol"] for i in labels([word("G2", 42.8, 15.0)])] == ["G2"]

    def test_symbol_only_on_another_floor_is_still_listed(self):
        # この階に同じ符号の部材が 1 つも無くても、符号表にあれば出す（床板が丸ごと読めていない階のため）
        without_slab = [m for m in MEMBERS if m["name"] != "S15"]
        found = labels([word("S15", 10.0, 10.0), word("S15", 30.0, 20.0)], members=without_slab)
        assert [(i["symbol"], i["reason"], i["type"]) for i in found] == [("S15", REASON_NOT_READ, "SLB")] * 2

    def test_member_name_case_and_width_are_normalized(self):
        members = MEMBERS + [member("b1", "ｂ８０", "BEM", 20.0, 15.0, 6.0, 0.3)]
        assert labels([word("b80", 20.0, 15.5)], members=members) == []

    def test_nothing_without_schedule_overlay_or_members(self):
        words = [word("G2", 20.0, 15.0)]
        assert schedule_labels(MEMBERS, words, OVERLAY, {}) == []
        assert schedule_labels(MEMBERS, words, None, SCHEDULE) == []
        assert schedule_labels([], words, OVERLAY, SCHEDULE) == []
        assert schedule_labels(MEMBERS, words, {"x_scale": 0, "y_scale": 0.01, "x_offset": 0, "y_offset": 0}, SCHEDULE) == []

    def test_broken_words_are_skipped(self):
        words = [{"text": "G2"}, {"text": "G2", "bbox_2d": [0.1, 0.2]}, {"text": None, "bbox_2d": [0, 0, 1, 1]},
                 {"text": "G2", "bbox_2d": ["a", 0, 1, 1]}, word("G2", 20.0, 15.0)]
        assert [i["symbol"] for i in labels(words)] == ["G2"]

    def test_sorted_by_reason_then_symbol_then_position(self):
        found = labels([word("SG1", 5.0, 20.0), word("G2", 30.0, 25.0), word("B9", 5.0, 25.0), word("G2", 30.0, 15.0)])
        assert [(i["reason"], i["symbol"], i["y"]) for i in found] == [
            (REASON_NOT_IN_SCHEDULE, "B9", 25.0), (REASON_NOT_READ, "G2", 15.0), (REASON_NOT_READ, "G2", 25.0),
            (REASON_STEEL, "SG1", 20.0)]


class TestHelpers:
    @pytest.mark.parametrize("text, expected", [
        ("G1", "G1"), ("【b70】", "b70"), ("<b80>", "b80"), ("PG1A", "PG1A"), ("Ｇ１", "G1"),
        ("G", ""), ("123", ""), ("階段", ""), ("G1 G2", ""), ("ABCDE1", ""), ("", ""), (None, ""),
        ("B1(-100)", "B1"), ("b70(−50)", "b70"),     # 符号の後ろの丸括弧の数（梁の天端・描き方の知識 39）
    ])
    def test_bare_symbol(self, text, expected):
        assert bare_symbol(text) == expected

    @pytest.mark.parametrize("symbol, types, expected", [
        ("G2", {"GIR"}, ("GIR", "schedule")),
        ("W20", {"WAL", "STL"}, ("WAL", "schedule")),
        ("B9", None, ("BEM", "prefix")),
        ("Fb210", None, ("FGB", "prefix")),
        ("X9", None, (None, None)),
        ("G5", {"GIR", "BEM"}, ("GIR", "prefix")),       # 符号表で 2 種類なら、頭文字で決まる方
        ("Z5", {"GIR", "BEM"}, ("BEM", "schedule")),     # 頭文字で決まらなければ、符号表の最初の種類
        ("SG1", {"STL"}, (None, None)),                  # 鉄骨だけの符号に、種類の候補は無い
    ])
    def test_suggested_type(self, symbol, types, expected):
        assert suggested_type(symbol, types) == expected

    def test_with_reason_keeps_old_candidates_and_adds_fields(self):
        old = [{"symbol": "G3", "type": "GIR", "x": 1.0, "y": 2.0, "bbox_2d": [0.1, 0.2, 0.3, 0.4],
                "sample_member_id": None},
               {"symbol": "C1", "type": "COL", "x": 3.0, "y": 4.0, "bbox_2d": [0.5, 0.5, 0.7, 0.7],
                "sample_member_id": "c1"}]
        out = with_reason(old)
        assert [{k: i[k] for k in old[0]} for i in out] == old
        assert [(i["reason"], i["page_x"], i["page_y"], i["type_source"], i["schedule_types"]) for i in out] == [
            (REASON_NOT_READ, 0.2, 0.3, "prefix", []), (REASON_NOT_READ, 0.6, 0.6, "sample", [])]

    def test_summary_counts(self):
        open_items = [{"reason": REASON_NOT_READ}, {"reason": REASON_NOT_READ}, {"reason": REASON_STEEL},
                      {"reason": REASON_NOT_IN_SCHEDULE}]
        assert summary(open_items, [{}, {}]) == {
            "by_reason": {REASON_NOT_READ: 2, REASON_NOT_IN_SCHEDULE: 1, REASON_STEEL: 1},
            "needs_decision": 3, "dismissed": 2, "checked": True}
        # 調べられなかった時（頁の文字が無い・対応付けが作れない）は、0 件でも checked が偽
        assert summary([], [], checked=False) == {
            "by_reason": {REASON_NOT_READ: 0, REASON_NOT_IN_SCHEDULE: 0, REASON_STEEL: 0},
            "needs_decision": 0, "dismissed": 0, "checked": False}

    def test_label_position_reads_what_the_label_reading_left(self):
        assert label_position(member("a", "G1", "GIR", 0, 0, 1, 1, label_at=(20.0, 15.0))) == (0.3, 0.25)
        assert label_position({"ai_extracted": {"input_evidence": {"label": {"x": 0.5, "y": 0.6}}}}) == (0.5, 0.6)
        for broken in ({}, {"ai_extracted": None}, {"ai_extracted": {"input_evidence": "x"}},
                       {"ai_extracted": {"input_evidence": {"label": {"x": "0.5", "y": 0.6}}}},
                       {"ai_extracted": {"input_evidence": {"raw_input_evidence": {"label": {"x": True, "y": 0.6}}}}},
                       {"ai_extracted": {"input_evidence": {"label": {"x": float("nan"), "y": 0.6}}}}):
            assert label_position(broken) is None

    def test_types_for_floor_follows_the_schedule_lookup_order(self):
        def row(scope, symbol, kind):
            return SimpleNamespace(floor_scope=scope, symbol=symbol, member_type=kind)

        rows = [row("共通", "G1", "GIR"), row("2F", "G1", "STL"),          # その階の行が、共通の行より先
                row("3F", "W9", "WAL"),                                     # ほかの階にしか無い符号
                row("共通", "2C1", "COL"), row("共通", "3C1", "COL"),       # 階を頭に付けた形（伏図の文字は C1）
                row("共通", "C2", "COL"), row("共通", "2C2", "STL")]        # 符号そのものの行があれば、そちら
        assert types_for_floor(rows, "2F", "共通") == {
            "G1": {"STL"}, "W9": {"WAL"}, "2C1": {"COL"}, "3C1": {"COL"}, "C1": {"COL"},
            "C2": {"COL"}, "2C2": {"STL"}}
        assert types_for_floor(rows, "1F", "共通")["G1"] == {"GIR"}
        assert types_for_floor([], "2F", "共通") == {}


class TestDismissal:
    def candidates(self):
        return labels([word("G2", 20.0, 15.0), word("G2", 30.0, 25.0), word("B9", 5.0, 25.0)])

    def make(self, **overrides):
        args = dict(floor_id=FLOOR, drawing_id=DRAWING, page=39, symbol="G2", all_same_symbol=False,
                    page_x=0.3, page_y=0.25, reason="この位置には部材を作らない", user_id="user-1",
                    candidates=self.candidates())
        args.update(overrides)
        return new_dismissal(**args)

    def test_one_label(self):
        entry = self.make()
        assert {k: entry[k] for k in ("floor_id", "drawing_id", "page", "symbol", "scope", "page_x", "page_y",
                                      "reason", "by")} == {
            "floor_id": FLOOR, "drawing_id": DRAWING, "page": 39, "symbol": "G2", "scope": "label",
            "page_x": 0.3, "page_y": 0.25, "reason": "この位置には部材を作らない", "by": "user-1"}
        assert len(entry["id"]) == 32 and entry["at"].endswith("+00:00")
        open_items, closed = split_dismissed(self.candidates(), [entry], FLOOR, DRAWING, 39)
        assert [(i["symbol"], i["y"]) for i in open_items] == [("B9", 25.0), ("G2", 25.0)]
        assert [(i["symbol"], i["y"], i["dismissed_id"], i["dismissed_reason"], i["dismissed_scope"]) for i in closed] == [
            ("G2", 15.0, entry["id"], "この位置には部材を作らない", "label")]

    def test_all_labels_of_the_symbol(self):
        entry = self.make(all_same_symbol=True, page_x=None, page_y=None)
        assert entry["scope"] == "symbol" and "page_x" not in entry
        # まとめての印は、付けた時の候補の位置と、理由の種類を残す
        assert entry["kind"] == REASON_NOT_READ and entry["positions"] == [[0.3, 0.25], [0.4, 0.35]]
        open_items, closed = split_dismissed(self.candidates(), [entry], FLOOR, DRAWING, 39)
        assert [i["symbol"] for i in open_items] == ["B9"]
        assert [i["symbol"] for i in closed] == ["G2", "G2"]

    def test_bulk_entry_does_not_hide_a_label_that_appears_later(self):
        """まとめて対象外にした後で、同じ符号を読み落とした（新しく候補になった）時は、黙って対象外にしない"""
        entry = self.make(all_same_symbol=True, page_x=None, page_y=None)
        later = labels([word("G2", 20.0, 15.0), word("G2", 30.0, 25.0), word("G2", 10.0, 20.0)])
        open_items, closed = split_dismissed(later, [entry], FLOOR, DRAWING, 39)
        assert [(i["symbol"], i["y"]) for i in open_items] == [("G2", 20.0)]
        assert [i["y"] for i in closed] == [15.0, 25.0]

    def test_bulk_entry_stops_applying_when_the_reason_kind_changes(self):
        # 鉄骨としてまとめて対象外にした符号が、符号表を直して鉄骨でなくなった → 古い理由のまま隠さない
        steel = labels([word("SG1", 20.0, 15.0), word("SG1", 30.0, 25.0)])
        entry = new_dismissal(floor_id=FLOOR, drawing_id=DRAWING, page=39, symbol="SG1", all_same_symbol=True,
                              page_x=None, page_y=None, reason="鉄骨の部材", user_id="user-1", candidates=steel)
        assert entry["kind"] == REASON_STEEL
        # 鉄骨のままなら、後から増えた同じ符号の文字にも当たる（符号ごと）
        more = labels([word("SG1", 20.0, 15.0), word("SG1", 30.0, 25.0), word("SG1", 10.0, 20.0)])
        assert [len(part) for part in split_dismissed(more, [entry], FLOOR, DRAWING, 39)] == [0, 3]
        # この階では RC になった
        changed = labels([word("SG1", 20.0, 15.0)], schedule={**SCHEDULE, "SG1": {"GIR"}})
        assert [len(part) for part in split_dismissed(changed, [entry], FLOOR, DRAWING, 39)] == [1, 0]

    def test_case_is_kept_when_matching_entries(self):
        """B1 と b1 は別の符号。片方をまとめて対象外にしても、もう片方は残る"""
        both = labels([word("B9", 5.0, 25.0), word("b9", 8.0, 25.0)])
        assert sorted(i["symbol"] for i in both) == ["B9", "b9"]
        entry = new_dismissal(floor_id=FLOOR, drawing_id=DRAWING, page=39, symbol="b9", all_same_symbol=True,
                              page_x=None, page_y=None, reason="注記", user_id="user-1", candidates=both)
        assert entry["symbol"] == "b9" and entry["positions"] == [[0.18, 0.35]]
        open_items, closed = split_dismissed(both, [entry], FLOOR, DRAWING, 39)
        assert [i["symbol"] for i in open_items] == ["B9"] and [i["symbol"] for i in closed] == ["b9"]

    def test_position_tolerance(self):
        entry = self.make(page_x=0.3 + PAGE_MATCH * 0.9, page_y=0.25 - PAGE_MATCH * 0.9)
        assert (entry["page_x"], entry["page_y"]) == (0.3, 0.25)   # 印には、文字の位置を残す
        with pytest.raises(DismissalError, match="この位置の符号"):
            self.make(page_x=0.3 + PAGE_MATCH * 1.5)

    def test_symbol_is_matched_without_width_but_with_case(self):
        assert self.make(symbol="Ｇ２")["symbol"] == "G2"
        with pytest.raises(DismissalError, match="一覧にありません"):
            self.make(symbol="g2")

    @pytest.mark.parametrize("overrides, message", [
        ({"reason": ""}, "理由を入れてください"),
        ({"reason": "   "}, "理由を入れてください"),
        ({"reason": "あ" * 201}, "200 文字まで"),
        ({"symbol": "G9"}, "一覧にありません"),
        ({"symbol": ""}, "一覧にありません"),
        ({"page_x": None}, "位置が指定されていません"),
        ({"page_x": True}, "位置が指定されていません"),
        ({"page_y": float("nan")}, "位置が指定されていません"),
    ])
    def test_rejected_input(self, overrides, message):
        with pytest.raises(DismissalError, match=message):
            self.make(**overrides)

    def test_entry_of_another_floor_drawing_or_page_does_not_apply(self):
        entry = self.make(all_same_symbol=True)
        for floor_id, drawing_id, page in ((FLOOR + "x", DRAWING, 39), (FLOOR, "drawing-2", 39), (FLOOR, DRAWING, 40),
                                           (FLOOR, None, None)):
            open_items, closed = split_dismissed(self.candidates(), [entry], floor_id, drawing_id, page)
            assert (len(open_items), len(closed)) == (3, 0), (floor_id, drawing_id, page)

    def test_saved_dismissed_reads_only_well_formed_entries(self):
        good = self.make()
        settings = {SETTING_DISMISSED: [good, "x", {"id": 1}, {**good, "scope": "all"}, {**good, "symbol": None}]}
        assert saved_dismissed(settings) == [good]
        assert saved_dismissed({SETTING_DISMISSED: "x"}) == []
        assert saved_dismissed({}) == [] and saved_dismissed(None) == []

    def test_broken_position_in_a_saved_entry_never_matches(self):
        entry = {**self.make(), "page_x": "0.3"}
        open_items, closed = split_dismissed(self.candidates(), [entry], FLOOR, DRAWING, 39)
        assert (len(open_items), len(closed)) == (3, 0)


def test_bare_symbol_knows_every_bracket_of_the_take():
    """取込が候補にする括弧（≪ ≫ 《 》 も）を受け皿も外す（2026-11-20 まで受け皿の写しが ≪ ≫ 《 》 を知らなかった）"""
    from src.services.unplaced_labels import bare_symbol
    assert [bare_symbol(t) for t in ["≪FG1B≫", "《G2》", "<<B5>>", "B6,", "B1(-100)", "2G1"]] == [
        "FG1B", "G2", "B5", "B6", "B1", ""]


def test_partial_label_already_on_page_uses_narrow_tolerance_even_if_leader_is_long():
    beam = member("lb", "G2", "GIR", 10., 10., 3., .5, label_at=(20., 15.))
    items = schedule_labels([*MEMBERS, beam], [word("G2", 20., 15.), word("G2", 20.1, 15.)],
                            OVERLAY, SCHEDULE, partial=True)
    assert [item["x"] for item in items] == [20.1]


def test_unverifiable_local_label_cannot_hide_full_page_label_at_same_ratio():
    beam = member("lb", "G2", "GIR", 10., 10., 3., .5, label_at=(13.5, 10.))
    beam["ai_extracted"]["jww_regions"] = [{"x1": 10, "y1": 20, "x2": 60, "y2": 70}]
    # 取込時の描画条件が不明。全図上の比率が同じでも、その部材がこの文字からできたとは決めない。
    items = schedule_labels([*MEMBERS, beam], [word("G2", 13.5, 10.)], OVERLAY, SCHEDULE, partial=True)
    assert [item["symbol"] for item in items] == ["G2"]


def test_candidates_digest_rejects_same_count_at_other_positions_and_changed_placement():
    first, second = labels([word("G2", 20., 15.), word("G2", 30., 25.)])
    shown = candidates_digest([first, second])
    assert shown == candidates_digest([second, first])
    for change in ({"page_x": .300001}, {"reason": REASON_STEEL}, {"sample_member_id": "other"},
                   {"x": 21.5}, {"other_source_member_ids": ["near"]}):
        assert shown != candidates_digest([{**first, **change}, second])


def test_new_bulk_steel_dismissal_stays_at_confirmed_positions():
    visible = labels([word("SG1", 20., 15.)])
    mark = new_dismissal(floor_id=FLOOR, drawing_id=DRAWING, page=39, symbol="SG1", all_same_symbol=True,
                         page_x=None, page_y=None, reason="鉄骨の部材", user_id="user-1", candidates=visible,
                         source_id="a" * 64)
    now = labels([word("SG1", 20., 15.), word("SG1", 30., 25.)])
    remaining, closed = split_dismissed(now, [mark], FLOOR, DRAWING, 39)
    assert [item["page_x"] for item in remaining] == [.4]
    assert [item["page_x"] for item in closed] == [.3]
