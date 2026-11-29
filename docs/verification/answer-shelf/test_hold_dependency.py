#!/usr/bin/env python3
"""hold_dependency.py の試験（製品・DB・docker を使わない）。python3 -I test_hold_dependency.py"""
from __future__ import annotations

import gzip
import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hold_dependency as H  # noqa: E402


def box_wkb(x0, y0, z0, x1, y1, z1) -> str:
    """直方体の 6 面の多面体の面（WKB・Z つき）"""
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    out = struct.pack("<BII", 1, 15 | 0x80000000, len(faces))
    for face in faces:
        ring = [v[i] for i in face] + [v[face[0]]]
        out += struct.pack("<BIII", 1, 3 | 0x80000000, 1, len(ring))
        for point in ring:
            out += struct.pack("<ddd", *point)
    return out.hex()


COLS = ["id", "floor_id", "type", "name", "width", "height", "depth", "is_deleted", "formwork_area", "review_reason",
        "properties", "solid_geometry"]


def dump(path: Path, members: list[dict]):
    lines = ["COPY public.floors (id, project_id, name, elevation, story_height) FROM stdin;", "f1\tp\tRF\t0\t\\N", "\\.",
             f"COPY public.members ({', '.join(COLS)}) FROM stdin;"]
    for m in members:
        lines.append("\t".join("\\N" if m.get(c) is None else str(m[c]) for c in COLS))
    lines += ["\\.", "COPY public.calculation_reasons (id, project_id, member_id, calculation_type, rule_applied, "
              "input_values, output_value, reasoning, created_at) FROM stdin;", "\\."]
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def member(mid, kind, box, area=None, reason="", props=None):
    return {"id": mid, "floor_id": "f1", "type": kind, "name": mid, "width": 1, "height": 0.15, "depth": 1,
            "is_deleted": "f", "formwork_area": area, "review_reason": reason,
            "properties": json.dumps(props or {}), "solid_geometry": box_wkb(*box)}


SPLIT_PROPS = {"value_contract": {"fields": {"height": {"value": 0.15, "source": {"page": 3, "text": "150"},
                                                        "candidates": [{"value": 0.2, "source": {"page": 4, "text": "200"}}]}}}}


def run(after_members):
    with tempfile.TemporaryDirectory() as tmp:
        before, after = Path(tmp) / "b.sql.gz", Path(tmp) / "a.sql.gz"
        dump(before, [dict(m, formwork_area=None) for m in after_members])
        dump(after, after_members)
        out = Path(tmp) / "out.json"
        code = H.main([str(before), str(after), "--out", str(out)])
        return code, json.loads(out.read_text())


def test_wkb_box():
    assert H.wkb_box(box_wkb(0, 1, 2, 3, 4, 5)) == (0, 1, 2, 3, 4, 5)
    assert H.wkb_box(None) is None


def test_touch_with_candidate_spread():
    split = member("S", "SLB", (0, 0, 0, 4, 4, 0.15), area="1", reason="仮の計算（確かめ待ち）: x field_readings.height.conflict",
                   props=SPLIT_PROPS)
    beam = member("G", "GIR", (4.0, 0, -0.6, 4.4, 4, 0.15), area="2", reason="仮の計算（確かめ待ち）: 接する")
    near = member("B", "BEM", (0, 4.04, -0.5, 4, 4.3, 0.1), area="2")   # 4cm 離れ・候補の差 5cm の内 → 依存し得る
    far = member("C", "COL", (10, 10, -3, 10.5, 10.5, 0), area="3")
    code, out = run([split, beam, near, far])
    floor = out["floors"]["RF"]
    assert floor["split_itself"] == 1
    assert floor["returned_provisional_touching"] == 1
    assert floor["returned_calculated_apart"] == 1
    assert out["returned_calculated_touching_or_unshaped"] == 1 and code == 1   # 近い梁が確定で戻った＝漏れ
    assert out["dependent_rows"]["P-S2"][:1] == ["P-B3"]
    split_entry = out["split_members"][0]
    assert split_entry["spread_m"] == 0.05 and split_entry["candidates"][0]["page"] == 4


def test_no_leak_when_touching_members_are_provisional():
    split = member("S", "SLB", (0, 0, 0, 4, 4, 0.15), area="1", reason="仮の計算（確かめ待ち）: member.duplicate_conflict")
    dup = dict(split, id="S2")
    beam = member("G", "GIR", (4.0, 0, -0.6, 4.4, 4, 0.15), area="2", reason="仮の計算（確かめ待ち）: 接する")
    far = member("C", "COL", (10, 10, -3, 10.5, 10.5, 0), area="3")
    code, out = run([split, dup, beam, far])
    assert code == 0 and out["returned_calculated_touching_or_unshaped"] == 0
    assert len(out["split_members"]) == 1   # 同じ読みの重なりは 1 つにまとめる
    assert out["floors"]["RF"]["split_itself"] == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
