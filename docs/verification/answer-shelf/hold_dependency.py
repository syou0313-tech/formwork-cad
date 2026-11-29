#!/usr/bin/env python3
"""見送りが戻った部材が、割れた値に依存していないかを、計算後の DB の写しで確かめる（板 T-X0 の (5)・2026-11-29 第 172 回）。

製品のコードを使わない独立の確かめ。2 つの計算後の写し（前＝階の全部を見送っていた版・後＝今の版）を読み、
  1. 前に数量が無く、後に数量が入った部材（戻った部材）を、後の状態で 確定／仮／外れたまま に分ける
  2. 後の写しで値が割れている部材（`member.duplicate_conflict`・`dimensions.same_basis_conflict`・
     `field_readings.<欄>.conflict`）と、その候補の値と出どころ（資料・頁・位置・文字）を集める
  3. 割れた部材の箱（候補のうち一番大きく変わる量だけ四方に広げた箱）に、立体の外形の箱が 2mm 以内で接する部材を
     「依存し得る」とし、接しない部材を「依存しない（形で接しない）」とする。型枠の控除は接する形どうしでしか起きない
  4. 割れた値の行（拾う物の一覧の番号）に、前提の値でたどって依存する行を、製品の正本 `watches/pickup.py` の ROWS から
     import せずに読んで並べる（どの種類の部材の、どの値が依存するか）
を数える。**依存し得るのに確定で戻った部材の数**が 0 でなければ、封じ込めが漏れている（終了値 1）。

  python3 -I hold_dependency.py <前の写し.sql.gz> <後の写し.sql.gz> [--out <棚の置き場の詳細.json>]

画面には数だけを出す。部材の名前・頁・位置の詳細は --out（棚・権限 700）にだけ書く（案件の中身をリポジトリに置かない）。
"""
from __future__ import annotations

import argparse
import ast
import gzip
import json
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

WORKTREE = Path(__file__).resolve().parents[3]
PICKUP = WORKTREE / "backend" / "src" / "services" / "watches" / "pickup.py"
TOUCH_M = 0.002          # 2mm 以下のすき間は接続とみなす（台帳 10・計算の根拠と同じ）
PROVISIONAL_PREFIX = "仮の計算（確かめ待ち）"
SPLIT_RE = re.compile(r"(member\.duplicate_conflict|dimensions\.same_basis_conflict|field_readings\.([a-z_]+)\.conflict)")
FIELD_OF_DIM = {"width": "width", "depth": "depth", "height": "height", "length_m": "depth"}


def _unescape(value: str):
    if value == "\\N":
        return None
    return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(m.group(1), m.group(1)), value)


def read_snapshot(path: Path) -> dict:
    """生きている部材（階の名前つき）と、部材ごとの `formwork` の根拠の入力（最新）"""
    members, floors, reasons = {}, {}, {}
    mode = cols = None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.startswith("COPY public."):
                mode = line.split()[1]
                cols = line[line.index("(") + 1:line.index(")")].split(", ")
                continue
            if line.startswith("\\."):
                mode = None
                continue
            if mode not in ("public.members", "public.floors", "public.calculation_reasons"):
                continue
            row = dict(zip(cols, (_unescape(v) for v in line.rstrip("\n").split("\t"))))
            if mode == "public.floors":
                floors[row["id"]] = row["name"]
            elif mode == "public.members":
                if row.get("is_deleted") != "t":
                    members[row["id"]] = row
            elif row["calculation_type"] == "formwork":
                old = reasons.get(row["member_id"])
                if old is None or row["created_at"] > old["created_at"]:
                    reasons[row["member_id"]] = row
    for member in members.values():
        member["_floor"] = floors.get(member["floor_id"], "?")
        reason = reasons.get(member["id"])
        member["_inputs"] = json.loads(reason["input_values"] or "{}") if reason else {}
    return members


def status(member: dict) -> str:
    if member.get("formwork_area") is None:
        return "excluded"
    return "provisional" if (member.get("review_reason") or "").startswith(PROVISIONAL_PREFIX) else "calculated"


def wkb_box(hexwkb: str | None):
    """WKB（多面体の面・多角形・Z つき）の頂点の外形の箱 (xmin, ymin, zmin, xmax, ymax, zmax)。読めなければ None"""
    if not hexwkb:
        return None
    data = bytes.fromhex(hexwkb)
    points: list[tuple[float, float, float]] = []

    def geom(pos: int) -> int:
        order = "<" if data[pos] == 1 else ">"
        (kind,) = struct.unpack_from(order + "I", data, pos + 1)
        pos += 5
        has_z = bool(kind & 0x80000000) or (kind & 0xFFFF) // 1000 in (1, 3)
        if kind & 0x20000000:   # SRID つき
            pos += 4
        base = (kind & 0xFFFF) % 1000
        dims = 3 if has_z else 2
        if base == 3:           # 多角形
            (rings,) = struct.unpack_from(order + "I", data, pos)
            pos += 4
            for _ in range(rings):
                (count,) = struct.unpack_from(order + "I", data, pos)
                pos += 4
                for _ in range(count):
                    xyz = struct.unpack_from(order + "d" * dims, data, pos)
                    points.append(xyz if dims == 3 else (*xyz, 0.0))
                    pos += 8 * dims
            return pos
        if base in (6, 15, 16):  # 多角形の集まり・多面体の面・TIN
            (count,) = struct.unpack_from(order + "I", data, pos)
            pos += 4
            for _ in range(count):
                pos = geom(pos)
            return pos
        raise ValueError(f"扱わない形の種類 {kind}")

    try:
        geom(0)
    except (ValueError, struct.error):
        return None
    if not points:
        return None
    xs, ys, zs = zip(*points)
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def grow(box, margin: float):
    return tuple(v - margin for v in box[:3]) + tuple(v + margin for v in box[3:])


def touches(a, b, tol: float = TOUCH_M) -> bool:
    return all(a[i] <= b[i + 3] + tol and b[i] <= a[i + 3] + tol for i in range(3))


def pickup_rows() -> tuple[dict[str, tuple[str, ...]], dict[str, dict]]:
    """製品の正本 ROWS（行 → 前提の行）と TYPE_ROWS（種類 → 寸法の行・高さの行）を import せずに読む"""
    rows: dict[str, tuple[str, ...]] = {}
    types: dict[str, dict] = {}
    for node in ast.parse(PICKUP.read_text(encoding="utf-8")).body:
        target = node.target if isinstance(node, ast.AnnAssign) else (node.targets[0] if isinstance(node, ast.Assign) else None)
        name = getattr(target, "id", None)
        if name == "ROWS":
            for key, call in zip(node.value.keys, node.value.values):
                rows[ast.literal_eval(key)] = tuple(ast.literal_eval(call.args[2]))
        elif name == "TYPE_ROWS":
            for key, spec in zip(node.value.keys, node.value.values):
                entry = {}
                for k, v in zip(spec.keys, spec.values):
                    k = ast.literal_eval(k)
                    if k == "size":
                        entry[k] = tuple((ast.literal_eval(pair.elts[0]), pair.elts[1]) for pair in v.elts)
                    elif k == "level":
                        entry[k] = tuple(ast.literal_eval(v))
                types[ast.literal_eval(key)] = entry
    if not rows or not types:
        raise SystemExit(f"{PICKUP}: ROWS・TYPE_ROWS が読めない")
    return rows, types


def dependents(rows: dict[str, tuple[str, ...]], start: str) -> list[str]:
    """start に前提の値でたどって依存する行（start を含まない・番号の順）"""
    found, frontier = set(), {start}
    while frontier:
        frontier = {code for code, needs in rows.items() if set(needs) & frontier and code not in found}
        found |= frontier
    found.discard(start)
    return sorted(found)


def split_row(types: dict, member_type: str, code: str, field: str | None) -> str:
    """割れた値の拾う物の一覧の行。重なり（同じ符号の読みが複数）は位置・範囲の行（部位の 1 番）"""
    spec = types.get(member_type, {})
    if field == "pos_z":
        return (spec.get("level") or ("?",))[0]
    if field in FIELD_OF_DIM:
        for row, _fields in spec.get("size", ()):
            return row
    part = {"FND": "F", "FGB": "G", "COL": "C", "GIR": "B", "BEM": "B", "SLB": "S", "WAL": "W"}.get(member_type, "?")
    return f"P-{part}1"


def split_members(members: dict, types: dict) -> list[dict]:
    """値が割れている部材と、候補・出どころ・広げる量"""
    out = []
    for member in members.values():
        for match in SPLIT_RE.finditer(member.get("review_reason") or ""):
            code, field = match.group(1), match.group(2)
            props = json.loads(member.get("properties") or "{}")
            contract = (props.get("value_contract") or {}).get("fields") or {}
            target = FIELD_OF_DIM.get(field or "", field)
            current = contract.get(target) or {}
            candidates = [c for c in current.get("candidates") or [] if isinstance(c.get("value"), (int, float))]
            try:
                now = float(member.get(target) or current.get("value") or 0) if target else 0.0
            except ValueError:
                now = 0.0
            spread = max((abs(float(c["value"]) - now) for c in candidates), default=0.0)

            def where(entry):
                src = entry.get("source") or {}
                return {"page": src.get("page"), "box": src.get("box"), "text": src.get("text")}
            out.append({
                "id": member["id"], "name": member.get("name"), "type": member["type"], "floor": member["_floor"],
                "code": code, "field": target, "row": split_row(types, member["type"], code, target),
                "current": {"value": current.get("value", now), **where(current)},
                "candidates": [{"value": c["value"], **where(c)} for c in candidates],
                "spread_m": round(spread, 4), "box": wkb_box(member.get("solid_geometry")),
            })
    # 重なり（同じ読みが複数）は、同じ階の同じ種類・名前で重なる組の 1 つにまとめる
    merged, seen = [], set()
    for item in out:
        key = (item["code"], item["floor"], item["type"], item["name"], item["box"])
        if item["code"] == "member.duplicate_conflict" and key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    rows, types = pickup_rows()
    before, after = read_snapshot(args.before), read_snapshot(args.after)
    splits = split_members(after, types)
    split_ids = {s["id"] for s in splits} | {m["id"] for m in after.values()
                                             if SPLIT_RE.search(m.get("review_reason") or "")}
    split_boxes = [(s, grow(s["box"], s["spread_m"])) for s in splits if s["box"]]

    floors: dict[str, Counter] = defaultdict(Counter)
    leaks, detail_members = [], []
    for member in after.values():
        floor = member["_floor"]
        now = status(member)
        was = status(before[member["id"]]) if member["id"] in before else "absent"
        returned = was == "excluded" and now != "excluded"
        floors[floor][f"now_{now}"] += 1
        if was == "excluded":
            floors[floor]["before_excluded"] += 1
        if member["id"] in split_ids:
            floors[floor]["split_itself"] += 1
            continue
        box = wkb_box(member.get("solid_geometry"))
        touching = [s for s, grown in split_boxes if box and s["floor"] == floor and touches(box, grown)]
        rng = member["_inputs"].get("candidate_range")
        width = None
        if isinstance(rng, dict) and "area_min" in rng:   # 製品の形（quantity_validation.candidate_range_text）
            width = round(float(rng["area_max"]) - float(rng["area_min"]), 4)
        if returned:
            side = "touching" if touching else ("no_shape" if box is None else "apart")
            floors[floor][f"returned_{now}_{side}"] += 1
            if now == "calculated" and side != "apart":
                leaks.append(member["id"])
            if rng is not None:
                floors[floor]["returned_with_range_" + ("unavailable" if "unavailable" in rng else
                                                        ("zero" if width == 0 else "nonzero"))] += 1
        detail_members.append({"name": member.get("name"), "type": member["type"], "floor": floor, "before": was,
                               "now": now, "touching": [s["name"] for s in touching], "range": rng})

    by_row = sorted({s["row"] for s in splits})
    summary = {
        "splits": Counter(f"{s['floor']}:{s['type']}:{s['code']}:{s['row']}" for s in splits),
        "dependent_rows": {row: dependents(rows, row) for row in by_row},
        "floors": {floor: dict(sorted(c.items())) for floor, c in sorted(floors.items())},
        "returned_calculated_touching_or_unshaped": len(leaks),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if args.out:
        args.out.write_text(json.dumps({**summary, "split_members": splits, "members": detail_members},
                                       ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main())
