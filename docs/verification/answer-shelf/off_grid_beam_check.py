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
                            pos_x=_num(m["pos_x"]), pos_y=_num(m["pos_y"]), beam_reading=reading))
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
    return dict(dump=path.name, beams=sum(1 for m in members if m["type"] in TYPES), counts=counts,
                suspicions=len(suspicions), check=checks[0],
                per_floor={f"{floor}:{kind}": n for (floor, kind), n in sorted(per_floor.items(), key=str)},
                distance_m=dict(sorted(bands.items())),
                range_mm=[round(min(r["distance_m"] for r in rows) * 1000), round(max(r["distance_m"] for r in rows) * 1000)]
                if rows else None)


def main():
    out = []
    for arg in sys.argv[1:]:
        path, project = arg.rsplit(":", 1)
        out.extend(check(Path(path), project))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
