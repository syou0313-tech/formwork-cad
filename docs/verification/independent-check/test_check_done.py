import unittest
from datetime import datetime
from decimal import Decimal

from check_done import differences, eligible, measurement_rows, stated_commits


class CheckDoneTest(unittest.TestCase):
    def test_commit_mentions_are_taken_only_from_header(self):
        self.assertEqual(stated_commits("123abcd（補足 abcdef0）\n測定: 012abcf"),
                         ["123abcd", "abcdef0"])

    def test_history_is_bounded_by_assignment_and_completion(self):
        start = datetime.fromisoformat("2026-11-29T08:00:00+09:00")
        end = datetime.fromisoformat("2026-11-29T08:20:00+09:00")
        def row(at):
            return {"at_utc": f"2026-11-28T{at}:00+00:00"}
        self.assertFalse(eligible(row("22:59"), start, end))
        self.assertTrue(eligible(row("23:00"), start, end))
        self.assertFalse(eligible(row("23:21"), start, end))
        self.assertTrue(eligible(row("23:10"), None, end))

    def test_rounded_percent_and_area(self):
        self.assertEqual(differences(Decimal("70.3"), Decimal("70.29")), "一致")
        self.assertEqual(differences(Decimal("13,076.2".replace(",", "")), Decimal("13076.15")), "一致")
        self.assertEqual(differences(Decimal("70.4"), Decimal("70.29")), "不一致")
        self.assertEqual(differences(Decimal("0"), None), "履歴に項目なし")

    def test_golden_counts_and_unknown_part_of_line(self):
        rows = measurement_rows(
            "黄金の図の組 正しく読めた 18／3,269（0.55%）・黙って落とした 1,608・"
            "誤って言い切った 3（上限）／追加の値 9",
            [{"mode": "golden", "golden": {"correct_ratio": Decimal("0.0055"),
              "targets": 3269, "silent_drop": 1609, "false_assert": 3}}],
        )
        self.assertEqual([row[1] for row in rows],
                         ["一致", "一致", "一致", "不一致", "一致", "履歴に項目なし"])

    def test_golden_ratio_does_not_prove_count_for_large_denominator(self):
        rows = measurement_rows(
            "黄金の図の組 正しく読めた 55／10,000（0.55%）・黙って落とした 1・誤って言い切った 2",
            [{"mode": "golden", "golden": {"correct_ratio": Decimal("0.0055"),
              "targets": 10000, "silent_drop": 1, "false_assert": 2}}],
        )
        self.assertEqual(rows[0][1], "一致")
        self.assertEqual(measurement_rows(
            "黄金の図の組 正しく読めた 55／100,000（0.55%）・黙って落とした 1・誤って言い切った 2",
            [{"mode": "golden", "golden": {"correct_ratio": Decimal("0.0055"),
              "targets": 100000, "silent_drop": 1, "false_assert": 2}}]
        )[0][1], "履歴に項目なし")

    def test_case_rate_uses_latest_record_and_keeps_missing_case_visible(self):
        case = "structural-set-reimport-20261129-no-answers"
        records = [{"cases": [{"case": case, "answer": {"ratio": Decimal(".6"), "shortfall_m2": "8"}}]},
                   {"cases": [{"case": case, "answer": {"ratio": Decimal(".7"), "shortfall_m2": "7"}}]}]
        rows = measurement_rows("人の答えを入れない率 構造図 70.0%（不足 7㎡）・別案件 0.0%（不足 3㎡）", records)
        self.assertEqual([row[1] for row in rows],
                         ["一致", "一致", "履歴に項目なし", "履歴に項目なし"])

    def test_page_destinations_and_unmarked_area_are_compared(self):
        cases = [
            {"case": "structural-set-reimport-20261129-no-answers",
             "answer": {"ratio": 0},
             "self_flagged": {"pickup": {"pages": {"unsettled": 2, "pages": 4}}},
             "line_gaps": {"totals": {"unmarked_m2": 0}}},
            {"case": "sample-reimport-20261129-no-answers", "answer": {"ratio": 0},
             "self_flagged": {"pickup": {"pages": {"unsettled": 0, "pages": 1}}},
             "line_gaps": {"totals": {"unmarked_m2": 1}}},
        ]
        rows = measurement_rows("行き先の無い頁 構造図 2／4・別案件 0／1／印の付かない差 0㎡・2㎡",
                                [{"cases": cases}])
        self.assertEqual([row[1] for row in rows], ["一致"] * 5 + ["不一致"])
