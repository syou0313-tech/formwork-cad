#!/usr/bin/env python3
"""工区ごとの小計を、計算後の DB の写しで測る（板 T-K0 の (6)・2026-11-29）。

製品の切り方（`src/services/work_zones.py` の split_members・通り芯の位置は `grid_positions.grids_from_placements`）を
そのまま使い、DB を立てずに写しを読む。部材の採用の面積は答えの棚の流しの詳細（`runs/<時刻>/<案件>.json` の
adopted）を使い、仮・外すの別は写しの部材の印（答えの棚の hold_dependency と同じ読み方）で決める。

  python3 -I backend/scripts/work_zone_measure.py <計算後の写し.sql.gz> <棚の流しの詳細.json> \
      --axis X --grid XA7 --zone A:XA8 --zone B:XA6

画面には工区ごとの数だけを出す（部材の名前・位置は出さない）。終了値 1 は「両工区＋位置が読めない部材の合計が、
工区を分けない総量と一致しない」か「工区を分けない総量が棚の流しの総量と一致しない」。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "docs" / "verification" / "answer-shelf"))

import hold_dependency as snapshot  # noqa: E402  写しの読み方（棚の道具）
from src.services import work_zones  # noqa: E402
from src.services.grid_positions import grids_from_placements  # noqa: E402


def _float(value):
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot")
    parser.add_argument("run_detail")
    parser.add_argument("--axis", required=True, choices=work_zones.AXES)
    parser.add_argument("--grid", required=True)
    parser.add_argument("--zone", action="append", required=True, help="工区の名前:その側の通り芯")
    args = parser.parse_args(argv)

    zones = [dict(zip(("name", "toward"), item.split(":", 1))) for item in args.zone]
    spec, errors = work_zones.parse_spec({"axis": args.axis, "grid": args.grid, "zones": zones})
    if spec is None:
        print(json.dumps({"errors": errors}, ensure_ascii=False))
        return 2
    members = snapshot.read_snapshot(Path(args.snapshot))
    detail = json.loads(Path(args.run_detail).read_text(encoding="utf-8"))
    adopted = detail.get("adopted") or {}
    placements, rows = [], []
    for mid, member in members.items():
        ai = json.loads(member.get("ai_extracted") or "null")
        placement = ((ai or {}).get("input_evidence") or {}).get("placement") if isinstance(ai, dict) else None
        placements.append({"floor_id": member["floor_id"], "type": member["type"], "pos_x": _float(member["pos_x"]),
                           "pos_y": _float(member["pos_y"]), "placement": placement})
        box = snapshot.wkb_box(member.get("geometry"))
        status = snapshot.status(member)
        rows.append({"id": mid, "floor_id": member["floor_id"], "floor_name": member["_floor"],
                     "type": member["type"], "formwork_area": _float(adopted.get(mid)),
                     "concrete_volume": _float(member.get("concrete_volume")),
                     "calculation_status": "excluded" if adopted.get(mid) is None else status,
                     "box": None if box is None else (box[0], box[3], box[1], box[4])})
    grids = grids_from_placements(placements)
    split = work_zones.split_members(rows, spec, grids)
    split.pop("members")
    # 拾う工区を 1 つ選んだ時の合計（製品の集計が使う Selection.take と同じ取り分・板 T-K0 の (4) の 2 まとまり目）
    shares, reasons = work_zones.member_shares(rows, spec, grids)
    selected_totals = {}
    for name, _ in spec.zones:
        selection = work_zones.Selection(spec=work_zones.ZoneSpec(
            axis=spec.axis, grid=spec.grid, zones=spec.zones, selected=name), shares=shares, reasons=reasons)
        area = 0.0
        for row in rows:
            if row["calculation_status"] == "excluded":
                continue
            area += selection.take(row["id"], work_zones.jis_round(row["formwork_area"] or 0.0, 2), 0.0)[0]
        selected_totals[name] = {"area_m2": work_zones.jis_round(area, 2), **selection.summary()["counts"]}
    selected_sum = work_zones.jis_round(sum(item["area_m2"] for item in selected_totals.values()), 2)
    shelf_total = (detail.get("summary") or {}).get("answer", {}).get("product_total_members")
    out = {"case": detail.get("case"), "commit": detail.get("commit"),
           "shelf_product_total_members": shelf_total, **split, "selected_totals": selected_totals,
           # 片方ずつ選んだ合計の和 − 両方（位置が読めない部材は片方を選んでも全部を入れるので、その分だけ正になる）
           "selected_sum_minus_both_m2": work_zones.jis_round(selected_sum - split["both"]["area_m2"], 2)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    ok = split["sum_minus_both_m2"] == 0 and (
        shelf_total is None or abs(float(shelf_total) - split["both"]["area_m2"]) < 0.005) and (
        abs(out["selected_sum_minus_both_m2"] - split["unplaced"]["area_m2"]) < 0.005)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
