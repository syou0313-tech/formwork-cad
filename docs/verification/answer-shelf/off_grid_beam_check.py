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
    return summary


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
    global DETAIL
    out = []
    args = sys.argv[1:]
    if args and args[0] == "--rows":
        DETAIL, args = True, args[1:]
    for arg in args:
        path, project = arg.rsplit(":", 1)
        out.extend(check(Path(path), project))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
