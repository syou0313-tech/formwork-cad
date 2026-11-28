"""独立の手計算（handcalc_general）の、階の中間にある壁付きの梁の上面（2026-11-28・通則(2)5)）の試験。
製品の backend/tests/test_wall_carried_beam_top.py と同じ形を、製品のコードを使わずに確かめる。
ホストの python3 で: python3 -I test_handcalc_wall_top.py（この置き場で）"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import handcalc_general as H  # noqa: E402


def row(id_, type_, w, d, h, x, y, z, elevation=0.0, floor="1F"):
    return {"id": id_, "type": type_, "name": id_, "width": w, "depth": d, "height": h, "pos_x": x, "pos_y": y,
            "pos_z": z, "elevation": elevation, "floor_name": floor, "project_id": "p"}


def scene(beam_top=1.8):
    """柱 0.6 角 × 3.5（x=0・6）、大梁 6.0 × 0.4 × 0.6（上面 beam_top）、壁 5.4 × 0.15（上面から 3.5 まで）、2F（3.5）の階"""
    wall_h = 3.5 - beam_top
    return [row("C1", "COL", 0.6, 0.6, 3.5, 0, 0, 1.75), row("C2", "COL", 0.6, 0.6, 3.5, 6, 0, 1.75),
            row("G1", "GIR", 6.0, 0.4, 0.6, 3, 0, beam_top - 0.3),
            row("W1", "WAL", 5.4, 0.15, wall_h, 3, 0, beam_top + wall_h / 2),
            row("W9", "WAL", 0.15, 0.15, 3.0, 50, 50, 1.5, elevation=3.5, floor="2F")]


def expected(rows, id_):
    return next(r for r in H.run(rows) if r["id"] == id_)["expected"]


class WallCarriedBeamTopTest(unittest.TestCase):
    def test_the_strips_beside_the_wall_are_counted(self):
        # 柱の面から面 5.4: 底面 2.16 + 側面 6.48 = 8.64、上面 2.40 − 柱 0.24 − 壁 0.81 = 1.35 → 9.99
        self.assertEqual(expected(scene(), "G1"), "9.99")

    def test_a_beam_within_the_floor_band_is_a_floor_beam(self):
        # 上面 3.49（2F の床の高さ 3.5 の 10mm 下）は床の梁: 上面を数えない → 8.64
        self.assertEqual(expected(scene(3.49), "G1"), "8.64")

    def test_a_slab_holding_the_beam_top_is_the_pour_surface(self):
        # 床板（厚さ 0.15・z 1.7〜1.85）が梁の脇に接する → 床の打ち上がり。梁は 8.64（床板と梁の側面の接続は
        # 面積によらず引く: 側面の 0.1 × 5.4 = 0.54 → 8.10）
        rows = scene() + [row("S1", "SLB", 5.4, 1.8, 0.15, 3, 1.1, 1.775)]
        self.assertEqual(expected(rows, "G1"), "8.10")

    def test_the_crossing_belongs_to_the_earlier_beam(self):
        # 小梁 B1 0.3 × 4.0（上面 1.8）に壁 W3（y 0.2〜2.0）。B1 の上面 1.20 − 大梁との交わり 0.12 − 壁 0.27 = 0.81
        rows = scene() + [row("B1", "BEM", 0.3, 4.0, 0.6, 3, 0, 1.5), row("W3", "WAL", 0.15, 1.8, 1.7, 3, 1.1, 2.65)]
        out = {r["id"]: r for r in H.run(rows)}
        top = lambda i: next(s for s in out[i]["faces"] if s["face"].startswith("top"))["counted"]  # noqa: E731
        self.assertEqual((top("G1"), top("B1")), ("1.35", "0.81"))

    def test_off_keeps_the_previous_reading(self):
        H.WALL_TOP_BAND = None
        try:
            self.assertEqual(expected(scene(), "G1"), "8.64")
        finally:
            H.WALL_TOP_BAND = H.D("0.15")


if __name__ == "__main__":
    unittest.main()
