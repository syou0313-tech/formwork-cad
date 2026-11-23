"""line_gaps.py（元請の内訳の行ごとの差と印の付かない差）の試験。わざと作った内訳・帳票の行・印だけで確かめる
（顧客の数字は使わない）。ホストの python3 で: python3 -I -m unittest test_line_gaps（この置き場で）"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import line_gaps as L  # noqa: E402


def bill(*rows):
    return {"rows": [dict(label=f"{c}-{loc}", **{"class": c}, location=loc, area_m2=a) for c, loc, a in rows]}


def product(*rows):
    return [{"label": label, "system": value} for label, value in rows] + [{"label": "合計", "system": 0}]


def watch(kind, key=None, low=None, high=None, state="unanswered", title=None):
    return dict(kind=kind, key=key or kind, title=title or kind, low_m2=low, high_m2=high, state=state)


def group(result, key):
    return next(g for g in result["groups"] if g["group"] == key)


ABOVE = "conv:ABOVE_GROUND"
FOUND = "conv:FOUNDATION"


class RowsTest(unittest.TestCase):
    def test_pairs_class_and_location_and_keeps_product_only_rows(self):
        b = bill(("NORMAL", "ABOVE_GROUND", 100.0), ("FERRO_DECK", None, 50.0))
        b["rows"].append(dict(label="段差", quantity=10, unit="m"))
        rows, not_area = L.line_rows(b, product(("普通型枠 地上部", 90.0), ("フェローデッキ 地上部", 55.0),
                                                ("普通型枠 基礎部", 7.0), ("特殊な型枠 地上部", 3.0)))
        by = {(r["code"], r["location"]): r for r in rows}
        self.assertEqual(by[("NORMAL", "ABOVE_GROUND")]["diff"], -10.0)
        self.assertEqual(by[("NORMAL", "ABOVE_GROUND")]["direction"], L.SHORT)
        self.assertEqual(by[("FERRO_DECK", None)]["diff"], 5.0)     # デッキは部位を持たずに対になる
        self.assertEqual(by[("NORMAL", "FOUNDATION")]["bill"], 0.0)   # 製品だけにある行も出す
        self.assertIn(("（製品の行の名前のまま）特殊な型枠 地上部", None), by)   # 名前で決まらない行を捨てない
        self.assertEqual(not_area, {"m": 1})


class MarksTest(unittest.TestCase):
    def test_group_without_any_mark_is_unmarked(self):
        r = L.measure(bill(("NORMAL", "EQUIPMENT_FOUNDATION", 40.0)), product(), [])
        g = group(r, "conv:EQUIPMENT_FOUNDATION")
        self.assertEqual((g["covered_m2"], g["unknown_only_m2"], g["unmarked_m2"]), (0.0, 0.0, 40.0))
        self.assertEqual(r["totals"]["unmarked_short_m2"], 40.0)

    def test_quantified_mark_covers_up_to_its_high_and_rest_is_unmarked(self):
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 1000.0)), product(("普通型枠 地上部", 700.0)),
                      [watch("expected_parapet", low=10, high=120)])
        g = group(r, ABOVE)
        self.assertEqual((g["covered_m2"], g["unknown_only_m2"], g["unmarked_m2"]), (120.0, 0.0, 180.0))

    def test_unknown_size_mark_moves_rest_to_unknown_only(self):
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 1000.0)), product(("普通型枠 地上部", 700.0)),
                      [watch("expected_parapet", low=10, high=120), watch("beam_tops", key="beam_tops:ask:x:1")])
        g = group(r, ABOVE)
        self.assertEqual((g["covered_m2"], g["unknown_only_m2"], g["unmarked_m2"]), (120.0, 180.0, 0.0))

    def test_plan_section_walls_mark_only_the_above_ground_shortage(self):
        """伏図の頁の断面の図に壁が 0 枚の質問（量の分からない印）は、地上部の不足だけに付き、基礎部の不足には付かない"""
        r = L.measure(bill(("DECORATIVE", "ABOVE_GROUND", 130.0), ("NORMAL", "FOUNDATION", 300.0)),
                      product(("普通型枠 基礎部", 250.0)), [watch("plan_sections", key="plan_sections:d:1")])
        above, found = group(r, ABOVE), group(r, FOUND)
        self.assertEqual((above["unknown_only_m2"], above["unmarked_m2"]), (130.0, 0.0))
        self.assertEqual((found["unknown_only_m2"], found["unmarked_m2"]), (0.0, 50.0))

    def test_one_mark_is_spent_once_across_groups_in_preferred_order(self):
        # 床の不足の印 100㎡ は、デッキ（決めの先頭）から配り、同じ量を 2 つの群で使わない
        r = L.measure(bill(("FERRO_DECK", None, 200.0), ("FLAT_DECK", None, 100.0)),
                      product(("フェローデッキ 地上部", 120.0), ("フラットデッキ 地上部", 50.0)),
                      [watch("floor_coverage", key="floor_coverage:9.5", low=0, high=100)])
        ferro, flat = group(r, "FERRO_DECK"), group(r, "FLAT_DECK")
        self.assertEqual((ferro["covered_m2"], ferro["unmarked_m2"]), (80.0, 0.0))
        self.assertEqual((flat["covered_m2"], flat["unmarked_m2"]), (20.0, 30.0))
        self.assertEqual(r["totals"]["covered_m2"], 100.0)

    def test_marks_counting_the_same_shortfall_take_the_larger_kind_not_the_sum(self):
        # 地上の壁の見張り（100）と、階 × 理由の壁の答えの区間（60＋70）は同じ不足を数える → 130 まで（230 ではない）
        asks = {"groups": [dict(floor="2F", code="no_top", count=1, sized=1, high_m2=60.0),
                           dict(floor="3F", code="no_top", count=1, sized=1, high_m2=70.0)]}
        detail = [watch("expected_walls", low=50, high=100),
                  watch("wall_answer_asks", key="wall_answer_asks:f2:no_top", title="2Fの壁の答えから作れなかった区間"),
                  watch("wall_answer_asks", key="wall_answer_asks:f3:no_top", title="3Fの壁の答えから作れなかった区間")]
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 1000.0)), product(("普通型枠 地上部", 700.0)), detail,
                      wall_asks=asks)
        g = group(r, ABOVE)
        self.assertEqual((g["covered_m2"], g["unmarked_m2"]), (130.0, 170.0))

    def test_wall_ask_with_unsized_sections_stays_unknown(self):
        asks = {"groups": [dict(floor="2F", code="unmatched", count=3, sized=0, high_m2=0.0)]}
        detail = [watch("wall_answer_asks", key="wall_answer_asks:f2:unmatched", title="2Fの壁の答えから作れなかった区間（今の区間に無い）")]
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 100.0)), product(("普通型枠 地上部", 90.0)), detail, wall_asks=asks)
        self.assertEqual(group(r, ABOVE)["unknown_only_m2"], 10.0)

    def test_short_only_mark_does_not_cover_an_over_gap_but_overcount_does(self):
        b = bill(("INSULATION_FORM", None, 100.0))
        p = product(("断熱兼用型枠 地上部", 130.0))
        only_short = L.measure(b, p, [watch("floor_coverage", low=0, high=50)])
        self.assertEqual(group(only_short, "INSULATION_FORM")["unmarked_m2"], 30.0)
        self.assertEqual(only_short["totals"]["unmarked_over_m2"], 30.0)
        over = L.measure(b, p, [], overcount=[dict(kind="base_slab_candidates", title="底盤", over_low_m2=0, over_high_m2=25)])
        g = group(over, "INSULATION_FORM")
        self.assertEqual((g["covered_m2"], g["unmarked_m2"]), (25.0, 5.0))

    def test_a_class_transfer_explains_the_short_foundation_and_the_over_above_ground_by_the_same_amount(self):
        """最下階の床より下の梁: 移すと地上部が減り基礎部が同じだけ増える。両方の差を同じ量で説明し、逆向きの差は説明しない"""
        row = dict(watch("underfloor_beams", key="underfloor_beams:1F"), over_low_m2=0.0, over_high_m2=40.0)
        over_item = dict(kind="underfloor_beams", key="underfloor_beams:1F", title="床下の梁", over_low_m2=0, over_high_m2=40.0)
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 100.0), ("NORMAL", "FOUNDATION", 100.0)),
                      product(("普通型枠 地上部", 150.0), ("普通型枠 基礎部", 50.0)), [row], overcount=[over_item])
        self.assertEqual((group(r, ABOVE)["covered_m2"], group(r, ABOVE)["unmarked_m2"]), (40.0, 10.0))
        self.assertEqual((group(r, FOUND)["covered_m2"], group(r, FOUND)["unmarked_m2"]), (40.0, 10.0))
        self.assertFalse(r.get("unmapped"))
        # 地上部も少ない時: 移すと地上部はもっと少なくなるので、地上部の少ない差は説明しない
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 100.0), ("NORMAL", "FOUNDATION", 100.0)),
                      product(("普通型枠 地上部", 80.0), ("普通型枠 基礎部", 50.0)), [row], overcount=[over_item])
        self.assertEqual(group(r, ABOVE)["unmarked_m2"], 20.0)
        self.assertEqual(group(r, FOUND)["covered_m2"], 40.0)
        # 棚の記録の見張りの行は量を持たない: 同じ鍵の数えすぎの項目の量で基礎部を説明する
        bare = watch("underfloor_beams", key="underfloor_beams:1F")
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 100.0), ("NORMAL", "FOUNDATION", 100.0)),
                      product(("普通型枠 地上部", 150.0), ("普通型枠 基礎部", 50.0)), [bare], overcount=[over_item])
        self.assertEqual((group(r, FOUND)["covered_m2"], group(r, FOUND)["unmarked_m2"]), (40.0, 10.0))

    def test_answered_marks_do_not_explain_a_gap(self):
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 100.0)), product(("普通型枠 地上部", 80.0)),
                      [watch("expected_parapet", low=0, high=50, state="answered")])
        self.assertEqual(group(r, ABOVE)["unmarked_m2"], 20.0)


class SplitAndLeftoversTest(unittest.TestCase):
    def test_class_split_inside_conventional_is_separate_from_quantity(self):
        b = bill(("NORMAL", "FOUNDATION", 100.0), ("EXPOSED", "FOUNDATION", 80.0))
        p = product(("普通型枠 基礎部", 150.0))
        plain = L.measure(b, p, [])
        g = group(plain, FOUND)
        self.assertEqual((g["diff"], g["split_m2"], g["split_marked"]), (-30.0, 50.0, False))
        self.assertEqual(plain["totals"]["split_unmarked_m2"], 50.0)
        marked = L.measure(b, p, [watch("expected_kind", key="expected_kind:exposed", state="notified")])
        self.assertTrue(group(marked, FOUND)["split_marked"])
        self.assertEqual(marked["totals"]["split_unmarked_m2"], 0.0)

    def test_unknown_kinds_are_listed_not_dropped_and_broad_marks_cover_nothing(self):
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 100.0)), product(("普通型枠 地上部", 60.0)),
                      [watch("brand_new_watch", high=40), watch("drawing_set", key="drawing_set:architectural")])
        self.assertEqual([m["kind"] for m in r["unmapped"]], ["brand_new_watch"])
        self.assertEqual([m["key"] for m in r["broad"]], ["drawing_set:architectural"])
        self.assertEqual(group(r, ABOVE)["unmarked_m2"], 40.0)

    def test_marks_with_lows_beyond_the_gap_are_pointed_out(self):
        r = L.measure(bill(("NORMAL", "ABOVE_GROUND", 100.0)), product(("普通型枠 地上部", 90.0)),
                      [watch("expected_stairs", low=36, high=280)])
        self.assertTrue(group(r, ABOVE)["marks_exceed_gap"])

    def test_every_mark_kind_points_at_known_groups(self):
        groups = {L.group_of(c, loc) for c in L.CLASS_NAMES for loc in ("FOUNDATION", "ABOVE_GROUND", "EQUIPMENT_FOUNDATION")}
        for kind, rule in L.MARKS.items():
            self.assertTrue(set(rule["groups"]) <= groups, kind)
            self.assertIn(rule["direction"], (L.SHORT, L.OVER, L.BOTH), kind)


class ProductWatchKindsTest(unittest.TestCase):
    def test_every_kind_the_product_watches_emit_has_a_rule(self):
        """製品の見張りが出す種類（kind=… と KIND = …）が、当て先の決め・広い印・区分の振り分けのどれかにある。
        新しい見張りを足して決めを足し忘れると、その印は unmapped に出るだけで差を覆わない（ここで気づく）"""
        import re
        source = "\n".join(p.read_text(encoding="utf-8") for p in
                           (L.WORKTREE / "backend" / "src" / "services" / "watches").glob("*.py"))
        kinds = set(re.findall(r'kind="([a-z_]+)"', source)) | set(re.findall(r'KIND = "([a-z_]+)"', source))
        kinds -= {"pickup"}   # 拾いこぼしの数え（疑いの行ではない）
        self.assertFalse(kinds - set(L.MARKS) - L.BROAD_KINDS)


if __name__ == "__main__":
    unittest.main()
