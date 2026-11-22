"""独立の手計算（handcalc_general）の独立基礎・設備基礎（型 FND）の試験。わざと作った部材だけで確かめる。
基準 第4編第2章第2節 (1)1)②: 基礎の型枠は「コンクリートの側面の面積」（上面・底面は拾わない）。
ホストの python3 で: python3 -I test_handcalc_fnd.py（この置き場で）"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import handcalc_general as H  # noqa: E402


def row(id_, type_, w, d, h, x, y, z, elevation=0.0, floor="RF", **extra):
    return {"id": id_, "type": type_, "name": id_, "width": w, "depth": d, "height": h, "pos_x": x, "pos_y": y,
            "pos_z": z, "elevation": elevation, "floor_name": floor, "project_id": "p", **extra}


def expected(rows, id_):
    return next(r for r in H.run(rows) if r["id"] == id_)["expected"]


class FoundationFacesTest(unittest.TestCase):
    def test_a_lone_pad_is_its_four_sides(self):
        # 600×600×H600: 周長 2.4m × 0.6m = 1.44㎡（上面・底面は拾わない）
        self.assertEqual(expected([row("pad", "FND", 0.6, 0.6, 0.6, 0, 0, 0.3)], "pad"), "1.44")

    def test_a_pad_on_a_slab_keeps_its_sides_and_the_slab_its_bottom(self):
        slab = row("slab", "SLB", 10.0, 10.0, 0.15, 0, 0, -0.075)
        pad = row("pad", "FND", 0.5, 1.3, 0.6, 2, 2, 0.3)
        out = {r["id"]: r["expected"] for r in H.run([slab, pad])}
        self.assertEqual(out["pad"], "2.16")    # 周長 3.6m × 0.6m
        self.assertEqual(out["slab"], "100.00")  # 上に載る基礎は床板の底面を減らさない

    def test_a_tall_pad_uses_its_height(self):
        # 点検歩廊の基礎 600×600×H1565: 2.4m × 1.565m = 3.756 → 3.76㎡
        self.assertEqual(expected([row("pad", "FND", 0.6, 0.6, 1.565, 0, 0, 0.7825)], "pad"), "3.76")


if __name__ == "__main__":
    unittest.main()
