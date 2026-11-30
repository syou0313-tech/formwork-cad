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


# ---- 2 つ目の形（key の列の無い行・通り芯は *_ref.py・製品の x の軸に Y の組の通りが並ぶ。板 T-V2）
REF = """GX = {"Y1": 0, "Y2": 8000}
GY = {"X1": 0, "X2": 6000, "Xd": 9000}
"""
# 製品の座標（m）: x ＝ -8 + Y の組の mm / 1000、y ＝ 9 − X の組の mm / 1000（向きが逆で軸も入れ替わる）
def yh_product(fam_x_mm, fam_y_mm):
    return -8 + fam_y_mm / 1000, 9 - fam_x_mm / 1000


def write_yh(root: Path):
    d = root / "expectations" / "yh" / "kiso-v1"
    d.mkdir(parents=True)
    (d / "yh_ref.py").write_text(REF + "raise SystemExit('実行しない')\n", encoding="utf-8")
    beams = [["区分", "符号", "通り", "区間", "せいD", "側面2面", "許す差(㎡)", "値の状態"],
             ["基礎梁", "FG1", "Y1", "X1〜X2", "720", "8.00", "0.011", "確定"],
             ["基礎梁", "FG1A", "Y1", "Xd〜X2", "750", "4.00", "0.06", "仮（札と断面が違う）"],
             ["基礎梁", "FG2", "X1", "Y1〜Y2", "750", "11.00", "0.011", "確定"],
             ["基礎梁", "FG9", "斜め", "X2・Y1〜Xd・Y2", "750", "9.00", "0.06", "仮（斜め）"]]
    foots = [["区分", "位置", "符号", "幅", "奥行", "厚さ", "側面4面", "許す差(㎡)", "値の状態"],
             ["独立基礎", "X1・Y1", "F1", "800", "800", "450", "1.44", "0.011", "確定"],
             ["独立基礎", "X2・Y2", "F2", "800", "1600", "450", "2.16", "0.011", "確定"]]
    for name, rows in (("yh_kisobari_rows.csv", beams), ("yh_kiso_rows.csv", foots)):
        with open(d / name, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows(rows)
    return root


def yh_record(fg1_area=8.0, f2_size=(0.8, 1.6)):
    keys, adopted = {}, {}
    def put(mid, typ, sym, fx, fy, lfx, lfy, d, area):   # 図面の mm と、X の組・Y の組の向きの長さ m
        x, y = yh_product(fx, fy)
        keys[mid] = f"1F|{typ}|{sym}|{x:.3f}|{y:.3f}|-0.4|{lfy:.3f}|{lfx:.3f}|{d:.3f}"   # 製品の sx は Y の組の向き
        adopted[mid] = area
    put("b1", "FGB", "FG1", 3000, 0, 6.0, 0.4, 0.72, fg1_area)
    put("b2", "FGB", "FG1A", 7500, 0, 3.0, 0.4, 0.75, 4.0)
    put("b3", "FGB", "FG2", 0, 4000, 0.4, 8.0, 0.75, 11.0)
    put("f1", "FND", "F1", 0, 0, 0.8, 0.8, 0.45, 1.44)
    put("f2", "FND", "F2", 6000, 8000, f2_size[1], f2_size[0], 0.45, 2.16)   # 幅＝Y の組の向き 0.8・奥行 1.6
    grid = {"X": {"Y1": -8.0, "Y2": 0.0}, "Y": {"X1": 9.0, "X2": 3.0}}   # Xd は製品に無い
    return {"case": "yh-run", "member_keys": keys, "adopted": adopted, "placement_grid": grid}


class SecondShapeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.shelf = write_yh(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_grid_from_ref_is_read_without_running(self):
        sets = M.find_sets("yh-run", self.shelf)
        self.assertEqual(sorted(sets), ["kiso", "kisobari"])
        grid = M.load_grid(sets["kiso"]["grid"])
        self.assertEqual(grid["X"], [("X1", 0.0), ("X2", 6000.0), ("Xd", 9000.0)])
        self.assertEqual(grid["Y"], [("Y1", 0.0), ("Y2", 8000.0)])

    def test_swapped_axes_frame(self):
        grid = M.load_grid(M.find_sets("yh-run", self.shelf)["kiso"]["grid"])
        frame = M.frame_from_placements(yh_record()["placement_grid"], grid)
        self.assertTrue(frame["swap"])
        self.assertEqual(frame["X"][0], -1); self.assertAlmostEqual(frame["X"][1], 9.0, places=6)
        self.assertEqual(frame["Y"][0], 1); self.assertAlmostEqual(frame["Y"][1], -8.0, places=6)

    def test_expected_input_matches_and_provisional_is_separate(self):
        result, detail = M.measure_record(yh_record(), self.shelf)
        b = result["kisobari"]
        # 4 行のうち斜めの 1 行は区間で数えない。仮の 2 行は主の数に入れたまま、別にも数える
        self.assertEqual((b["expected"], b["count_ok"], b["symbol_ok"], b["depth_ok"], b["ends_ok"], b["area_ok"]),
                         (4, 3, 3, 3, 3, 3))
        self.assertEqual(b["provisional"], {"expected": 2, "count_ok": 1, "symbol_ok": 1, "depth_ok": 1,
                                            "ends_ok": 1, "area_ok": 1})
        self.assertIn("X|Y1|X2|Xd", {r["key"] for r in detail["kisobari"]})   # から・までは mm の小さい順
        k = result["kiso"]
        self.assertTrue(k["passed"], k)
        self.assertEqual((k["expected"], k["count_ok"], k["ends_ok"], k["area_ok"]), (2, 2, 2, 2))

    def test_point_size_is_checked_in_drawing_directions(self):
        result, detail = M.measure_record(yh_record(f2_size=(1.6, 0.8)), self.shelf)   # 幅と奥行が入れ替わった
        self.assertEqual(result["kiso"]["ends_ok"], 1)
        self.assertEqual(next(r for r in detail["kiso"] if r["key"] == "P|X2|Y2")["failed"], ["寸法"])

    def test_area_gate_uses_side_faces(self):
        result, detail = M.measure_record(yh_record(fg1_area=8.05), self.shelf)
        self.assertEqual(result["kisobari"]["area_ok"], 2)
        self.assertEqual(next(r for r in detail["kisobari"] if r["key"] == "X|Y1|X1|X2")["failed"], ["面積"])

    def test_first_shape_tests_keep_their_frame(self):
        frame = M.parse_frame('{"x": [1, 0], "y": [-1, 2], "swap": true}')
        self.assertEqual(frame, {"swap": True, "X": (1, 0.0), "Y": (-1, 2.0)})
        self.assertNotIn("swap", M.parse_frame('{"x": [1, 0], "y": [1, 0]}'))


if __name__ == "__main__":
    unittest.main()
