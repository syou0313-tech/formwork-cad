from copy import deepcopy
import unittest

from compare_shelf import compare

OLD = "aaaaaaaa-0000-0000-0000-aaaaaaaaaaaa"
NEW = "bbbbbbbb-0000-0000-0000-bbbbbbbbbbbb"


class ShelfComparisonTest(unittest.TestCase):
    def setUp(self):
        self.before = {
            "member_keys": {OLD: "floor|type|member|0.000"},
            "adopted": {OLD: "28.33"},
            "seconds": 40,
            "summary": {"answer": {"ratio": 0.89}, "self_flagged": {"detail": [
                {"ids": [OLD], "hi_m2": 12.55},
            ]}},
        }
        self.after = {
            "member_keys": {NEW: "floor|type|member|0.000"},
            "adopted": {NEW: "28.33"},
            "seconds": 30,
            "summary": {"answer": {"ratio": 0.89}, "self_flagged": {"detail": [
                {"ids": [NEW], "hi_m2": 12.55},
            ]}},
        }

    def test_duration_and_generated_ids_do_not_change_result(self):
        result = compare(self.before, self.after)
        self.assertEqual(result["differing_sections"], [])
        self.assertEqual(*result["result_sha256"])

    def test_all_quantities_ratios_and_marks_remain_comparable(self):
        for section, key, value in (
            ("adopted", NEW, "28.34"),
            ("summary", "answer", {"ratio": 0.9}),
            ("summary", "self_flagged", {"detail": [{"ids": [NEW], "hi_m2": 12.56}]}),
        ):
            with self.subTest(section=section, key=key):
                changed = deepcopy(self.after)
                changed[section][key] = value
                self.assertEqual(compare(self.before, changed)["differing_sections"], [section])

    def test_rejects_ambiguous_generated_member_keys(self):
        self.after["member_keys"]["cccccccc-0000-0000-0000-cccccccccccc"] = self.after["member_keys"][NEW]
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            compare(self.before, self.after)

    def test_reports_unstable_contact_examples_and_compares_totals(self):
        self.before["inner_faces"] = {"side_side_m2": 20, "detail": {"floor": [["a", "b", 1]]}}
        self.after["inner_faces"] = {"side_side_m2": 20, "detail": {"floor": [["c", "d", 2]]}}
        result = compare(self.before, self.after)
        self.assertEqual(result["contact_example_groups_differ"], 1)
        self.assertEqual(result["differing_sections"], [])
        self.after["inner_faces"]["side_side_m2"] = 21
        self.assertEqual(compare(self.before, self.after)["differing_sections"], ["inner_faces"])
