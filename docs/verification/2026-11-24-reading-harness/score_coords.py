#!/usr/bin/env python3
"""段 0 の 3（位置の答え方）の採点。正解は通り芯の記号の文字の位置（PDF の文字の層）。AI も製品のコードも使わない。

  score_coords.py <coords の作業場所> → 件数だけの表（JSON）
誤差の単位: API に届く大きさの絵（fit）での画素。割合の答えも同じ画素に直して比べる。
"""
import collections
import json
from pathlib import Path
import re
import statistics as st
import sys
import unicodedata

WORK = Path(sys.argv[1])
norm = lambda t: re.sub(r"\s", "", unicodedata.normalize("NFKC", str(t or "")))  # noqa: E731
groups = collections.defaultdict(list)
for path in sorted((WORK / "out").glob("*.json")):
    if ".failed." not in path.name:
        d = json.loads(path.read_text())
        groups[(d["arm"], d["model"])].append(d)


def q(values, p):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(len(values) * p))], 1) if values else None


def layout(meta, style, d):
    got = {}
    for key, at in (("grid_x", "px"), ("grid_y", "py")):
        for row in d["result"].get(key) or []:
            value = float(row[at])
            size = meta["fit"][0 if at == "px" else 1]
            got[norm(row["label"])] = ("x" if at == "px" else "y", value if style == "pixel" else value * size)
    return got


out = []
for (arm, model), runs in sorted(groups.items()):
    name, task, style = arm.split("@")
    meta = json.loads((WORK / "in" / f"{name}.json").read_text())
    row = {"arm": arm, "model": model, "runs": len(runs), "usd": [d["usd"] for d in runs], "seconds": [d["wall_s"] for d in runs],
           "output_tokens": [sum(u.get("output_tokens", 0) for u in d["usage"]) for d in runs]}
    if task == "layout":
        # 位置の誤差は、同じ向きの一番近い正解の線との差（名前の当たりとは分けて数える。横倒しの頁では名前を作ることがあるため）
        per, errors = [], []
        series = collections.defaultdict(list)
        for d in runs:
            got = layout(meta, style, d)
            row_errors, right, invented, out_of_range, covered = [], 0, 0, 0, set()
            for t, (axis, value) in got.items():
                size = meta["fit"][0 if axis == "x" else 1]
                if not -0.05 * size <= value <= 1.05 * size:   # 割合で聞いたのに画素で答えた物など（製品は捨てる）
                    out_of_range += 1
                    continue
                best, e = min(((name, abs(value - g["at"] * size)) for name, g in meta["grid"].items() if g["axis"] == axis), key=lambda v: v[1])
                row_errors.append(e)
                series[(axis, best)].append(value)
                if e <= 25:
                    covered.add(best)
                    right += best == t
                    invented += best != t
            errors += row_errors
            per.append({"answered": len(got), "lines_found": len(covered), "name_right": right, "name_wrong": invented,
                        "out_of_range": out_of_range, "median": q(row_errors, .5), "max": q(row_errors, 1)})
        row.update(truth=len(meta["grid"]), per_run=per, error_px={"median": q(errors, .5), "p95": q(errors, .95), "max": q(errors, 1),
                   "over_10px": sum(e > 10 for e in errors), "n": len(errors)},
                   spread_px={"median": q([max(v) - min(v) for v in series.values() if len(v) > 1], .5),
                              "max": q([max(v) - min(v) for v in series.values() if len(v) > 1], 1)},
                   columns=[len(d["result"].get("columns") or []) for d in runs])
    else:
        answers = []
        for d in runs:
            a = {}
            for m in d["result"].get("members") or []:
                a.setdefault(m["i"], m)
            answers.append(a)
        w, h = meta["fit"]

        def pt(p):
            if not isinstance(p, list) or len(p) != 2:
                return None
            return (float(p[0]), float(p[1])) if style == "pixel" else (float(p[0]) * w, float(p[1]) * h)
        kinds = {lab["i"]: [a.get(lab["i"], {}).get("t") for a in answers] for lab in meta["labels"]}
        dirs = {i: [a.get(i, {}).get("d") for a in answers] for i in kinds}
        spreads, far, n_beam = [], 0, 0
        for lab in meta["labels"]:
            i = lab["i"]
            lx, ly = lab["x"] * w, lab["y"] * h
            ends = []
            for a in answers:
                m = a.get(i) or {}
                p, r = pt(m.get("a")), pt(m.get("b"))
                if p and r and m.get("t") in ("GIR", "BEM", "CAN", "WAL"):
                    ends.append(sorted([p, r]))
                    n_beam += 1
                    dx, dy = r[0] - p[0], r[1] - p[1]
                    length = max((dx * dx + dy * dy) ** .5, 1e-6)
                    far += abs((lx - p[0]) * dy - (ly - p[1]) * dx) / length > 0.02 * max(w, h)
            if len(ends) > 1:
                for e in (0, 1):
                    for k in (0, 1):
                        spreads.append(max(v[e][k] for v in ends) - min(v[e][k] for v in ends))
        row.update(labels=len(kinds), answered=[sum(1 for lab in meta["labels"] if lab["i"] in a) for a in answers],
                   kind_same=sum(len(set(v)) == 1 for v in kinds.values()), dir_same=sum(len(set(v)) == 1 for v in dirs.values()),
                   kinds=[dict(collections.Counter(a.get(i, {}).get("t") for i in kinds)) for a in answers],
                   end_spread_px={"median": q(spreads, .5), "p90": q(spreads, .9), "max": q(spreads, 1), "over_20px": sum(s > 20 for s in spreads), "n": len(spreads)},
                   line_far_from_label={"over_2pct": far, "n": n_beam})
    out.append(row)
print(json.dumps(out, ensure_ascii=False, indent=1))
