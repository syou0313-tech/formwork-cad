"""見張り「梁の芯と通り芯」（`watches/off_grid_beams`）を、棚の計算後の DB の写しに当てて数える（答えの棚の道具・2026-11-18・反省の台帳 27）。

読むだけ（DB へ書かない・網なしの使い捨てのコンテナの中で動かす）。速い流し方（`shelf.py run --fast`）が使えない枝
（計算に関わる所が写しの版から変わった枝）でも、見張りの数を写しごとに確かめられるようにする。
製品と同じ材料で流す: 部材の行は service の `_MEMBERS` と同じ形（beam_reading の placement・on_grid）、通り芯の位置は
`grid_positions.grids_from_placements`（外した部材も含めて渡す）に通り芯の表を重ね `with_borrowed_lines`（`load_grids` と同じ順）。

使い方（網なし・製品のコードは読むだけで載せる）:
  docker run --rm --network none --memory 3g -v <作業ツリー>/backend:/app:ro -v <作業ツリー>/docs/verification/answer-shelf:/tool:ro \\
    -v ~/backups/formwork-cad/answer-shelf:/shelf:ro -w /app -e PYTHONDONTWRITEBYTECODE=1 \\
    --entrypoint python formwork-cad-backend:constraints-check-20261110 /tool/off_grid_beam_check.py \\
    /shelf/snapshots/<案件>/<計算後の写し>.sql.gz:<案件の id> [...]
  案件の id の代わりに * を渡すと、写しの中の案件ごとに数える（公開環境の毎日の退避で気づきすぎを見る。案件の id は出さない）
出力: 写しごとの要約（数・階ごとの本数・離れの幅。部材の名前は出さない）を標準出力に JSON で。
  先頭に --rows を付けると、疑いの行ごとの中身（部材の名前・両隣の通り芯・同じ通りの間に通り芯の上の同じ種類の梁があるか・
  符号の文字の位置）も出す（2026-11-18・計画 §15。部材の名前を含むので、出力は repo の外の非公開の記録に置く）。
  --label-reach を付けると、符号の文字から一番近い通り芯までの距離と、取込の直し（`_snap_by_label`）が置く本数も出す
  （2026-11-18・計画 §17。部材の名前は出さない）。
  --ends を付けると、芯は通り芯に付くのに両端が通りに付かない大梁・基礎梁（取込が読んだ端の位置のまま置いた物）の数と、
  両端の一番近い通り芯からの離れ、同じ階に見張り「梁の芯と通り芯」の疑いがあるかも出す（2026-11-19・計画 §20。
  直交する梁が通り芯から外れて読まれた階では、壁の向きの梁の端も同じ量ずれる。部材の名前は出さない）。
  --framing を付けると、見張り「大梁・基礎梁の架かり方」（`watches/beam_framing`・2026-11-28・決定 14 の (a)）の数と、
  そのうち見張り「梁の芯と通り芯」にもつながりの見張り（両端とも乗らない・片端だけ）にも出ない本数（今まで印の付かなかった
  穴）を、階 × 種類 × 理由で出す（部材の名前は出さない。--rows と一緒なら名前と理由も出す）。
"""
from __future__ import annotations

import collections
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from wall_build_check import _unescape  # noqa: E402

TABLES = ("public.floors", "public.members", "public.grids")


def read_tables(path: Path, project: str) -> dict[str, list[dict]]:
    tables: dict[str, list[dict]] = {name: [] for name in TABLES}
    mode, cols = None, None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.startswith("COPY public."):
                name = line.split()[1]
                mode = name if name in TABLES else None
                cols = line[line.index("(") + 1:line.index(")")].split(", ")
                continue
            if line.startswith("\\."):
                mode = None
                continue
            if mode:
                tables[mode].append(dict(zip(cols, (_unescape(v) for v in line.rstrip("\n").split("\t")))))
    floors = [r for r in tables["public.floors"] if project == "*" or r["project_id"] == project]
    ids = {r["id"] for r in floors}
    return {"floors": floors, "members": [r for r in tables["public.members"] if r["floor_id"] in ids],
            "grids": [r for r in tables["public.grids"] if r.get("floor_id") in ids]}


def _num(value):
    return None if value in (None, "") else float(value)


def _dig(data, *keys):
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


DETAIL = False


def check(path: Path, project: str) -> list[dict]:
    """project が "*" なら、写しの中の案件ごとに（公開環境の退避で気づきすぎを見る）"""
    data = read_tables(path, project)
    projects = sorted({f["project_id"] for f in data["floors"]})
    out = []
    for pid in projects:
        floor_ids = {f["id"] for f in data["floors"] if f["project_id"] == pid}
        part = {key: [r for r in rows if (r["id"] if key == "floors" else r["floor_id"]) in floor_ids]
                for key, rows in data.items()}
        out.append(check_project(path, part))
    return out


def check_project(path: Path, data: dict) -> dict:
    from src.services.grid_positions import _finite, grids_from_placements, with_borrowed_lines
    from src.services.watches.off_grid_beams import TYPES, off_grid_beams, off_grid_rows

    floors = [dict(id=f["id"], name=f["name"], elevation=_num(f.get("elevation"))) for f in data["floors"]]
    placement_rows, members = [], []
    for m in data["members"]:
        extracted = json.loads(m["ai_extracted"]) if m.get("ai_extracted") else {}
        extracted = extracted if isinstance(extracted, dict) else {}   # 記録が JSON の null の部材（2026-11-28）
        deleted = m.get("is_deleted") == "t"
        placement = _dig(extracted, "input_evidence", "placement")
        if isinstance(placement, dict):
            placement_rows.append(dict(floor_id=m["floor_id"], type=m["type"], pos_x=_num(m["pos_x"]),
                                       pos_y=_num(m["pos_y"]), is_deleted=deleted, placement=placement))
        if deleted:
            continue
        reading = None
        if m["type"] in ("GIR", "BEM", "FGB") and m.get("source_drawing_id"):
            reading = dict(placement=placement if isinstance(placement, dict)
                           else _dig(extracted, "plan_read", "input_evidence", "placement"),
                           on_grid=bool(m.get("grid_id_x") or m.get("grid_id_y")))
        members.append(dict(id=m["id"], floor_id=m["floor_id"], type=m["type"], name=m.get("name"),
                            pos_x=_num(m["pos_x"]), pos_y=_num(m["pos_y"]), beam_reading=reading,
                            width=_num(m.get("width")), depth=_num(m.get("depth")),
                            height=_num(m.get("height")), pos_z=_num(m.get("pos_z")),
                            drawing=m.get("source_drawing_id"),
                            label=_dig(extracted, "input_evidence", "label") or _dig(extracted, "plan_read", "input_evidence", "label"),
                            bbox=extracted.get("bbox_2d") or _dig(extracted, "plan_read", "bbox_2d")))
    grids = grids_from_placements(placement_rows)
    for g in data["grids"]:
        coordinate = _finite(_num(g.get("coordinate")))
        axis = str(g.get("axis_type") or "").upper()
        if coordinate is not None and axis in ("X", "Y") and isinstance(g.get("label"), str):
            grids.setdefault(g["floor_id"], {}).setdefault(axis, {})[g["label"].strip()] = coordinate
    grids = with_borrowed_lines(grids)
    suspicions, checks = off_grid_beams(members, floors, grids)
    rows, counts = off_grid_rows(members, grids)
    names = {f["id"]: f["name"] for f in floors}
    per_floor = collections.Counter((names.get(r["floor_id"]), r["type"]) for r in rows)
    bands = collections.Counter(f"{int(r['distance_m'] * 10) / 10:.1f}" for r in rows)
    summary = dict(dump=path.name, beams=sum(1 for m in members if m["type"] in TYPES), counts=counts,
                suspicions=len(suspicions), check=checks[0],
                per_floor={f"{floor}:{kind}": n for (floor, kind), n in sorted(per_floor.items(), key=str)},
                distance_m=dict(sorted(bands.items())),
                range_mm=[round(min(r["distance_m"] for r in rows) * 1000), round(max(r["distance_m"] for r in rows) * 1000)]
                if rows else None)
    if DETAIL:
        summary["rows"] = [detail_row(r, members, grids, names) for r in rows]
    if LABEL_REACH:
        summary["label_reach"] = label_reach(members, grids, names)
    if ENDS:
        summary["loose_ends"] = loose_ends(members, grids, names, {r["floor_id"] for r in rows})
    if FRAMING:
        summary["framing"] = framing(members, floors, grids, names, {r["id"] for r in rows})
    return summary


def framing(members: list[dict], floors: list[dict], grids: dict, names: dict, off_grid_ids: set) -> dict:
    """見張り「大梁・基礎梁の架かり方」を製品と同じ関数で当て、今までの 2 つの見張りに出ない本数を数える（2026-11-28）"""
    from src.services.watches.beam_framing import beam_framing, framing_rows
    from src.services.watches.core import DEFAULT_THRESHOLDS
    from src.services.watches.floor_coverage import boxes_from

    min_span = DEFAULT_THRESHOLDS["connectivity_min_span_m"]
    boxes = boxes_from(members, floors)
    suspicions, checks = beam_framing(members, floors, boxes, grids, min_span)
    rows, counts = framing_rows(members, boxes, grids, min_span)
    flagged = {i for key in ("connectivity_floating", "connectivity_one_end")
               for i in _connectivity_ids(boxes, key, min_span)}
    def why(r):
        return "+".join(k for k, on in (("off_line", r["distance_m"] is not None), ("on_beam", r["beam_ends"]),
                                        ("short_free", r["none_ends"])) if on)
    new = [r for r in rows if r["id"] not in off_grid_ids and r["id"] not in flagged]
    out = dict(counts=counts, suspicions=len(suspicions), check=checks[0], rows=len(rows), new_rows=len(new),
               per_floor=dict(sorted(collections.Counter(f"{names.get(r['floor_id'])}:{r['type']}:{why(r)}"
                                                         for r in rows).items())),
               new_per_floor=dict(sorted(collections.Counter(f"{names.get(r['floor_id'])}:{r['type']}:{why(r)}"
                                                             for r in new).items())),
               off_line_m=dict(sorted(collections.Counter(f"{int(r['distance_m'] * 2) / 2:.1f}" for r in rows
                                                          if r["distance_m"] is not None).items())))
    if DETAIL:
        out["detail"] = [dict(floor=names.get(r["floor_id"]), name=r["name"], type=r["type"], why=why(r),
                              distance_m=r["distance_m"], nearest=r["nearest"], new=r in new) for r in rows]
    return out


def _connectivity_ids(boxes, key, min_span) -> list[str]:
    """つながりの見張りが key の疑いに入れた梁の id（見張りは名前しか出さないので、同じ判定をここで流す）"""
    from shapely import STRtree, box as shape_box

    from src.services.watches.connectivity import BEAM_TYPES, END_TOUCH_M, _ends, _supported

    beams = [b for b in boxes if b.type in BEAM_TYPES and max(b.x1 - b.x0, b.y1 - b.y0) >= min_span]
    tree = STRtree([shape_box(b.x0 - END_TOUCH_M, b.y0 - END_TOUCH_M, b.x1 + END_TOUCH_M, b.y1 + END_TOUCH_M)
                    for b in boxes])
    out = []
    for beam in beams:
        near = [boxes[i] for i in tree.query(shape_box(beam.x0, beam.y0, beam.x1, beam.y1)).tolist()]
        free = sum(1 for axis, end in _ends(beam) if not _supported(beam, axis, end, near))
        if (key == "connectivity_floating" and free == 2) or (key == "connectivity_one_end" and free == 1):
            out.append(beam.id)
    return out


def loose_ends(members: list[dict], grids: dict, names: dict, off_grid_floors: set) -> dict:
    """芯は通り芯に付く（placement の grid_x・grid_y）のに、両端が通りに付かない（from_grid・to_grid が無いか同じ）
    大梁・基礎梁。取込は読んだ端の位置のまま置く（place_line）。壁の向きの梁の端が、通り芯から外れて読まれた直交する梁と
    同じ量ずれる形（計画 §20）を数える。端の離れ: 部材の箱の両端（中心±長い辺の半分）から、その階の線の向きの通り芯の
    一番近い物まで。読むだけ（2026-11-19）"""
    from src.services.watches.off_grid_beams import TYPES, is_small_beam_symbol

    counts = collections.Counter()
    per_floor = collections.Counter()
    near_end = collections.Counter()
    far_end = collections.Counter()
    shift = collections.Counter()
    for m in members:
        if m["type"] not in TYPES or not m.get("beam_reading"):
            continue
        placement = m["beam_reading"].get("placement") or {}
        direction = placement.get("direction")
        if direction not in ("X", "Y"):
            continue
        core_key = "grid_y" if direction == "X" else "grid_x"
        if not placement.get(core_key):
            continue                                   # 芯が付かない物は見張り「梁の芯と通り芯」の側
        counts["core_on_line"] += 1
        a, b = placement.get("from_grid"), placement.get("to_grid")
        if a and b and a != b:
            continue
        counts["loose"] += 1
        if is_small_beam_symbol(m.get("name")):
            counts["small_beam"] += 1
            continue
        lines = sorted(((grids.get(str(m["floor_id"])) or {}).get(direction) or {}).values())
        center = m["pos_x"] if direction == "X" else m["pos_y"]
        length = max(m.get("width") or 0.0, m.get("depth") or 0.0)
        if not lines or center is None or not length:
            counts["no_lines"] += 1
            continue
        ends = (center - length / 2, center + length / 2)
        gaps = [min(abs(e - g) for g in lines) for e in ends]
        signed = [min((g - e for g in lines), key=abs) for e in ends]
        counts["measured"] += 1
        per_floor[f"{names.get(m['floor_id'])}:{m['type']}:{direction}"] += 1
        near_end[f"{int(min(gaps) * 10) / 10:.1f}"] += 1
        far_end[f"{int(max(gaps) * 10) / 10:.1f}"] += 1
        # 両端が同じ向きにずれる（端から一番近い通り芯への向きが同じ＝平行移動）か
        if min(gaps) > 0.01 and signed[0] * signed[1] > 0:
            counts["same_direction"] += 1
        if min(gaps) > 0.01 and m["floor_id"] in off_grid_floors:
            counts["on_floor_with_off_grid"] += 1
    return dict(counts=dict(counts), per_floor=dict(sorted(per_floor.items(), key=str)),
                nearer_end_m=dict(sorted(near_end.items())), farther_end_m=dict(sorted(far_end.items())))


LABEL_REACH = False
ENDS = False
FRAMING = False
REACHES_M = (0.5, 1.0, 1.5, 2.0, 3.0)


def _across(member: dict) -> tuple[str, str, str] | None:
    """(厚さの向きの軸, 芯の通りの鍵, 線の向き)。梁の読取の placement が無ければ None"""
    reading = member.get("beam_reading") or {}
    placement = reading.get("placement") if isinstance(reading.get("placement"), dict) else {}
    direction = placement.get("direction")
    if direction not in ("X", "Y"):
        return None
    return ("Y", "grid_y", direction) if direction == "X" else ("X", "grid_x", direction)


def label_reach(members: list[dict], grids: dict, names: dict) -> dict:
    """符号の文字の位置から一番近い通り芯までの距離（計画 §17・取込の吸着の直しの幅を決める材料）。

    頁の上の割合 → 実寸の写像は、同じ図面・同じ階・同じ軸で芯の通りが付かない梁（実寸の位置 = 読んだ線の位置）の
    bbox の厚さの向きの中央と位置から直線で当てはめる。分類: 両端が通りに付いた大梁・基礎梁のうち
    通り芯の上（取込が吸着した）・外れ（見張りの疑い）・符号が小文字の b。部材の名前は出さない"""
    from src.services.label_anchored_extraction_service import LABEL_GRID_REACH
    from src.services.watches.off_grid_beams import TYPES, is_small_beam_symbol

    points = collections.defaultdict(list)
    for m in members:
        across = _across(m)
        bbox = m.get("bbox")
        if across is None or not isinstance(bbox, list) or len(bbox) != 4:
            continue
        axis, key, _ = across
        if (m["beam_reading"]["placement"] or {}).get(key):
            continue
        here = m["pos_y" if axis == "Y" else "pos_x"]
        frac = (bbox[1] + bbox[3]) / 2 if axis == "Y" else (bbox[0] + bbox[2]) / 2
        if here is not None:
            points[(m["floor_id"], m.get("drawing"), axis)].append((frac, here))
    fits = {}
    for group, pts in points.items():
        n = len(pts)
        if n < 2:
            continue
        mx, my = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
        sxx = sum((p[0] - mx) ** 2 for p in pts)
        if sxx <= 0:
            continue
        slope = sum((p[0] - mx) * (p[1] - my) for p in pts) / sxx
        worst = max(abs(my + slope * (p[0] - mx) - p[1]) for p in pts)
        fits[group] = (mx, my, slope, worst, n)
    kinds = collections.defaultdict(list)
    for m in members:
        if m["type"] not in TYPES:
            continue
        across = _across(m)
        label = m.get("label")
        if across is None or not isinstance(label, dict):
            continue
        axis, key, _ = across
        placement = m["beam_reading"]["placement"]
        if not (placement.get("from_grid") and placement.get("to_grid")):
            continue
        fit = fits.get((m["floor_id"], m.get("drawing"), axis))
        lines = (grids.get(m["floor_id"]) or {}).get(axis) or {}
        if fit is None or not lines or label.get("x") is None:
            kinds["no_fit"].append(None)
            continue
        mx, my, slope, _, _ = fit
        # 製品の届く幅（頁の長辺の割合）を実寸に: 同じ図面・同じ階の 2 軸の頁あたりの実寸の大きい方が長辺
        long_m = max(abs(f[2]) for g, f in fits.items() if g[0] == m["floor_id"] and g[1] == m.get("drawing"))
        frac = float(label["y"] if axis == "Y" else label["x"])
        world = my + slope * (frac - mx)
        name, coordinate = min(lines.items(), key=lambda item: (abs(item[1] - world), item[0]))
        here = m["pos_y" if axis == "Y" else "pos_x"]
        current = placement.get(key)
        kind = ("small_beam" if is_small_beam_symbol(m.get("name"))
                else "on_line" if current else "off_line")
        kinds[kind].append(dict(floor=names.get(m["floor_id"]), label_m=round(abs(world - coordinate), 3),
                                label_frac=round(abs(world - coordinate) / abs(slope), 4),
                                same_as_current=(name == current) if current else None,
                                same_as_line_nearest=(name == min(lines.items(), key=lambda item: (
                                    abs(item[1] - here), item[0]))[0]) if here is not None else None,
                                move_m=round(abs(coordinate - here), 3) if here is not None else None,
                                reach_m=round(LABEL_GRID_REACH * long_m, 3),
                                same_side=((world - coordinate) * (here - coordinate) > 0) if here is not None else None))
    out = {"fits": {f"{names.get(g[0])}:{g[2]}": dict(points=f[4], m_per_page=round(abs(f[2]), 2),
                                                          worst_m=round(f[3], 3))
                    for g, f in sorted(fits.items(), key=str)}}
    for kind, items in sorted(kinds.items()):
        items = [i for i in items if i]
        if not items:
            out[kind] = {"count": len(kinds[kind])}
            continue
        bands = collections.Counter(f"{int(i['label_m'] * 4) / 4:.2f}" for i in items)
        entry = dict(count=len(items), label_m_bands=dict(sorted(bands.items(), key=lambda kv: float(kv[0]))),
                     label_frac_max=max(i["label_frac"] for i in items),
                     within_m={str(r): sum(1 for i in items if i["label_m"] <= r) for r in REACHES_M})
        if kind == "on_line":
            entry["label_nearest_differs"] = sum(1 for i in items if i["same_as_current"] is False)
            entry["differs_label_m"] = sorted(i["label_m"] for i in items if i["same_as_current"] is False)
        else:
            entry["move_m_bands"] = dict(sorted(collections.Counter(
                f"{int(i['move_m'] * 2) / 2:.1f}" for i in items if i["move_m"] is not None).items(),
                key=lambda kv: float(kv[0])))
            entry["label_and_line_same_side"] = sum(1 for i in items if i["same_side"])
            entry["label_nearest_differs_from_line_nearest"] = sum(1 for i in items if i["same_as_line_nearest"] is False)
            # 製品の取込の直し（計画 §17・_snap_by_label）が置く本数: 文字が届く幅の中で、文字と線の一番近い通り芯が同じ。
            # 符号が小文字の b の物は製品が渡さないので 0（ここでは同じ決めで当たるかだけを数える）
            entry["would_place"] = sum(1 for i in items if i["label_m"] <= i["reach_m"] and i["same_as_line_nearest"])
            entry["reach_m"] = sorted({i["reach_m"] for i in items})
            entry["per_floor"] = dict(collections.Counter(i["floor"] for i in items))
        out[kind] = entry
    return out


def detail_row(row: dict, members: list[dict], grids: dict, names: dict) -> dict:
    """疑いの 1 行の中身: 両隣の通り芯、同じ両端の通りで通り芯の上にある同じ種類の梁、符号の文字の位置"""
    by_id = {m["id"]: m for m in members}
    member = by_id[row["id"]]
    across = "Y" if row["direction"] == "X" else "X"
    along = "X" if across == "Y" else "Y"
    lines = (grids.get(row["floor_id"]) or {})
    here = member["pos_y" if across == "Y" else "pos_x"]
    ordered = sorted((lines.get(across) or {}).items(), key=lambda item: item[1])
    below = [item for item in ordered if item[1] <= here]
    above = [item for item in ordered if item[1] > here]
    along_lines = lines.get(along) or {}
    reading = member["beam_reading"]["placement"]
    siblings = []
    for other in members:
        other_reading = other.get("beam_reading") or {}
        other_placement = other_reading.get("placement") if isinstance(other_reading.get("placement"), dict) else {}
        if other["id"] == row["id"] or other["floor_id"] != row["floor_id"] or other["type"] != row["type"]:
            continue
        if other_placement.get("direction") != row["direction"]:
            continue
        if {other_placement.get("from_grid"), other_placement.get("to_grid")} != {row["from_grid"], row["to_grid"]}:
            continue
        position = other["pos_y" if across == "Y" else "pos_x"]
        siblings.append(dict(name=other.get("name"), across_m=round(position, 3) if position is not None else None,
                             line=other_placement.get("grid_y" if across == "Y" else "grid_x")))
    return dict(floor=names.get(row["floor_id"]), name=row["name"], type=row["type"], direction=row["direction"],
                span=f"{row['from_grid']}-{row['to_grid']}",
                span_m=round(abs(along_lines.get(row["from_grid"], 0) - along_lines.get(row["to_grid"], 0)), 3)
                if row["from_grid"] in along_lines and row["to_grid"] in along_lines else None,
                across_m=round(here, 3), nearest=row["nearest"], distance_m=row["distance_m"],
                below=[below[-1][0], round(below[-1][1], 3)] if below else None,
                above=[above[0][0], round(above[0][1], 3)] if above else None,
                same_span=siblings, label=member.get("label"), bbox=member.get("bbox"))


def main():
    global DETAIL, LABEL_REACH, ENDS, FRAMING
    out = []
    args = sys.argv[1:]
    while args and args[0] in ("--rows", "--label-reach", "--ends", "--framing"):
        if args[0] == "--rows":
            DETAIL = True
        elif args[0] == "--ends":
            ENDS = True
        elif args[0] == "--framing":
            FRAMING = True
        else:
            LABEL_REACH = True
        args = args[1:]
    for arg in args:
        path, project = arg.rsplit(":", 1)
        out.extend(check(Path(path), project))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
