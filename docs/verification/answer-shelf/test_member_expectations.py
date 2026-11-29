"""member_expectations.py（部材別の期待値との関門・板 T-V0）の試験。作った小さな格子と行だけで確かめる
（顧客の図面と値は使わない）。ホストの python3 で: python3 -I test_member_expectations.py（この置き場で）"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import member_expectations as M  # noqa: E402

GRID_X = [("C3", 0), ("C2", 6000), ("C1", 12000)]     # 図面の mm
GRID_Y = [("R1", 0), ("R2", 5000)]
DEPTH = 1500
# 製品の座標（m）＝ 原点 + 向き × mm / 1000。向きは両軸とも図面と違う物を混ぜる
FRAME = {"X": (-1, 10.0), "Y": (1, -3.0)}
HEAD = ["key", "符号", "向き", "通り", "から", "まで", "せいD", "丸める前の控除後", "許す差(㎡)"]


def spans():
    """(key, 符号, 向き, 通り, から, まで, 始点 mm, 終点 mm, 通りの mm, 丸める前の期待値)"""
    out = []
    for line, lmm in GRID_Y:
        for (a, amm), (b, bmm) in zip(GRID_X, GRID_X[1:]):
            out.append((f"X|{line}|{a}|{b}", "FG1", "X", line, a, b, amm, bmm, lmm, 2 * 5.4 * 1.5 + 0.005))
    for line, lmm in GRID_X:
        (a, amm), (b, bmm) = GRID_Y
        out.append((f"Y|{line}|{a}|{b}", "FG2", "Y", line, a, b, amm, bmm, lmm, 23.725))
    return out


def write_shelf(root: Path, extra_rows=()):
    d = root / "expectations" / "demo" / "beams-v1"
    d.mkdir(parents=True)
    with open(d / "kisobari_rows.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(HEAD)
        for k, sym, dr, line, a, b, *_rest, ex in spans():
            w.writerow([k, sym, dr, line, a, b, DEPTH, ex, ""])
        for row in extra_rows:
            w.writerow(row)
    (d / "stage1_grid.json").write_text(json.dumps({"grid": {
        "x": [{"name": n, "mm": mm} for n, mm in GRID_X], "y": [{"name": n, "mm": mm} for n, mm in GRID_Y]}}),
        encoding="utf-8")
    # 形の違う区分（key の列が無い）と、種類の対応の無い区分は数えない
    with open(d / "kisochu_rows.csv", "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([["符号", "面積"], ["C1", "1.0"]])
    return root


def to_product(mm_x, mm_y):
    (sx, x0), (sy, y0) = FRAME["X"], FRAME["Y"]
    return x0 + sx * mm_x / 1000, y0 + sy * mm_y / 1000


def product_record(case="demo-run", area=None, drop=None, shift_mm=0.0, with_grid=True):
    keys, adopted = {}, {}
    for i, (k, sym, dr, line, a, b, s0, s1, lmm, ex) in enumerate(spans()):
        if k == drop:
            continue
        mid = (s0 + s1) / 2 + (shift_mm if dr == "Y" else 0)
        length = (s1 - s0) / 1000
        if dr == "X":
            x, y = to_product(mid, lmm); sx, sy = length, 0.6
        else:
            x, y = to_product(lmm, mid); sx, sy = 0.6, length
        keys[f"m{i}"] = f"基礎|FGB|{sym}|{x:.3f}|{y:.3f}|-1.000|{sx:.3f}|{sy:.3f}|{DEPTH / 1000:.3f}"
        adopted[f"m{i}"] = round((area or {}).get(k, ex), 2)
    keys["slab"] = "基礎|SLB|FS1|0|0|0|12|5|0.6"; adopted["slab"] = 60.0   # 種類の違う部材は見ない
    record = {"case": case, "member_keys": keys, "adopted": adopted}
    if with_grid:   # 取込が部材に残した通り芯の位置（shelf.py の placement_lines と同じ形）
        record["placement_grid"] = {"X": {n: to_product(mm, 0)[0] for n, mm in GRID_X},
                                    "Y": {n: to_product(0, mm)[1] for n, mm in GRID_Y}}
    return record


class MemberExpectationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.shelf = write_shelf(Path(self.tmp.name))
        self.n = len(spans())

    def tearDown(self):
        self.tmp.cleanup()

    def measure(self, record):
        result, detail = M.measure_record(record, self.shelf)
        self.assertEqual(list(result), ["kisobari"])
        return result["kisobari"], detail["kisobari"]

    def test_expected_input_passes(self):
        v, _ = self.measure(product_record())
        self.assertTrue(v["passed"], v)
        for gate in M.GATES:
            self.assertEqual(v[gate], self.n, gate)
        self.assertEqual((v["expected"], v["extra"]), (self.n, 0))
        self.assertTrue(v["total_ok"])
        self.assertEqual(v["version"], "demo/beams-v1")

    def test_area_off_by_005_fails(self):
        k = spans()[0][0]
        v, detail = self.measure(product_record(area={k: spans()[0][-1] + 0.05}))
        self.assertFalse(v["passed"])
        self.assertEqual(v["area_ok"], self.n - 1)
        self.assertEqual(v["count_ok"], self.n)
        self.assertEqual(next(r for r in detail if r["key"] == k)["failed"], ["面積"])

    def test_missing_member_fails(self):
        k = spans()[-1][0]
        v, detail = self.measure(product_record(drop=k))
        self.assertFalse(v["passed"])
        self.assertEqual(v["count_ok"], self.n - 1)
        self.assertEqual(next(r for r in detail if r["key"] == k)["failed"], ["本数"])

    def test_rounding_order_only_passes(self):
        ys = [s[0] for s in spans() if s[2] == "Y"]   # 丸める前 23.725
        for value in (23.72, 23.73):
            v, _ = self.measure(product_record(area={k: value for k in ys}))
            self.assertTrue(v["passed"], (value, v))

    def test_shifted_ends_fail_only_the_end_gate(self):
        v, _ = self.measure(product_record(shift_mm=300))
        ny = sum(1 for s in spans() if s[2] == "Y")
        self.assertEqual(v["count_ok"], self.n)
        self.assertEqual(v["ends_ok"], self.n - ny)
        self.assertFalse(v["passed"])

    def test_frame_comes_from_placements(self):
        record = product_record()
        frame = M.frame_from_placements(record["placement_grid"], M.load_grid(
            self.shelf / "expectations" / "demo" / "beams-v1" / "stage1_grid.json"))
        self.assertEqual(frame["X"][0], -1); self.assertAlmostEqual(frame["X"][1], 10.0, places=6)
        self.assertEqual(frame["Y"][0], 1); self.assertAlmostEqual(frame["Y"][1], -3.0, places=6)

    def test_no_placements_is_not_counted(self):
        result, _ = M.measure_record(product_record(with_grid=False), self.shelf)
        self.assertIn("error", result["kisobari"])
        self.assertNotIn("count_ok", result["kisobari"])   # 門は数えない（黙って既定の向きを使わない）
        result, _ = M.measure_record(product_record(with_grid=False), self.shelf, frame=FRAME)
        self.assertTrue(result["kisobari"]["passed"])

    def test_case_without_expectations_writes_nothing(self):
        self.assertEqual(M.measure_record(product_record(case="other-run"), self.shelf), ({}, {}))
        self.assertEqual(M.measure_record(product_record(case="demonstration"), self.shelf), ({}, {}))

    def test_unexpected_span_with_same_symbol_is_extra(self):
        record = product_record()
        x, y = to_product(3000, 2500)   # C3〜C2 の間で、通りの上に無い（2.5m 離れる）→ 数えない
        record["member_keys"]["far"] = f"基礎|FGB|FG1|{x:.3f}|{y:.3f}|-1|6|0.6|1.5"
        x, y = to_product(6000, 300)    # R1 から 300mm・C3〜C1 の全長＝期待の区間に当たらない
        record["member_keys"]["long"] = f"基礎|FGB|FG1|{x:.3f}|{y:.3f}|-1|12|0.6|1.5"
        v, _ = self.measure(record)
        self.assertEqual(v["extra"], 1)
        self.assertFalse(v["passed"])


if __name__ == "__main__":
    unittest.main()
