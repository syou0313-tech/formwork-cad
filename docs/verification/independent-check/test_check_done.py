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

    def test_pairs_use_same_case_and_do_not_reuse_before_as_after(self):
        from check_done import measurement_pairs

        def record(minute, stamp, case, count):
            return {"at_utc": f"2026-11-29T00:{minute}:00+00:00", "stamp": stamp, "mode": "full",
                    "cases": [{"case": case, "members": {"no_value": count}}]}

        records = [
            record("01", "first", "sample-b", 8),
            record("03", "baseline", "sample-a", 9),
            record("05", "intermediate", "sample-a", 2),
            record("06", "latest", "sample-a", 1),
        ]
        pairs = measurement_pairs(records, datetime.fromisoformat("2026-11-29T00:02:00+00:00"))
        self.assertEqual([(old["stamp"], new["stamp"]) for old, new, _, _ in pairs],
                         [("baseline", "latest")])

    def test_direct_dependency_test_counts_only_completed_checks(self):
        from check_done import script_result

        path = "docs/verification/answer-shelf/test_hold_dependency.py"
        self.assertEqual(script_result(path, 0, "ok test_a\nok test_b\n", ""),
                         ("合格", "終了値 0・2 件"))
        self.assertEqual(script_result(path, 1, "ok test_a\n", "")[0], "不合格")
        self.assertEqual(script_result(path, 0, "", "")[0], "不合格")

    def test_paired_claims_use_run_order_and_leave_missing_import_recheck_visible(self):
        from check_done import paired_measurement_rows

        def record(time, stamp, key, ratio, count):
            return {"at_utc": f"2026-11-29T{time}:00+00:00", "stamp": stamp, "mode": "full",
                    "cases": [{"case": key, "answer": {"ratio": ratio}, "members": {"no_value": count},
                               "line_gaps": {"totals": {"unmarked_m2": 0}}}]}

        records = [
            record("00:01", "20261129T000100Z", "north", ".3", 7),
            {"at_utc": "2026-11-29T00:02:00+00:00", "golden": {"import": {"false_assert": 12}}},
            record("00:04", "20261129T000400Z", "south", ".2", 5),
            record("00:05", "20261129T000500Z", "south", ".4", 1),
            record("00:06", "20261129T000600Z", "north", ".6", 0),
        ]
        rows = paired_measurement_rows(
            "外れた部材 南 5 → 1・北 7 → 0・戻った部材のうち（確定で戻って割れた部材に接する）"
            "0（南 4・北 7 は全部 仮）・取込の道の誤って言い切った 12 → 12（読取は不変）"
            "・印の付かない差 南 0.0 → 0.0㎡／北 0.0 → 1.0㎡"
            "・北 比（総量・人の答えを入れない率）30.0% → 60.0%・南 比 20.0% → 40.0%"
            "（answer-shelf runs 20261129T000600Z・20261129T000500Z・hold_dependency.py）",
            records, datetime.fromisoformat("2026-11-29T00:03:00+00:00"),
            lambda label, *_: (7 if label == "案件 1" else 4, 0),
        )
        by_label = {label: (status, detail) for label, status, detail in rows}
        self.assertEqual(by_label["案件 1 の割合（%）"][0], "一致")
        self.assertTrue(by_label["案件 1 の割合（%）"][1].endswith("差 30.0"))
        self.assertEqual(by_label["案件 1 の印の付かない差（㎡）"][0], "不一致")
        self.assertEqual(by_label["案件 2 の未計算の件数"][0], "一致")
        self.assertEqual(by_label["案件 2 の仮で戻った件数"][0], "一致")
        self.assertEqual(by_label["取込の道の誤って言い切った件数"],
                         ("未測定", "済 12 → 12 ／ 履歴 12 → 未測定"))
