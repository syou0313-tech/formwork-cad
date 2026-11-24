#!/usr/bin/env python3
"""段 0 の 3（同じ頁を何度か読んだ時の揺れ）。AI の生の答え（ai_extracted.plan_read）を、読みどうしで部材ごとに照合する。AI は使わない。

  score_variance.py boxes  <読み.json> <読み.json> …        文字の一覧を使わない読み（同じ種類・頁の上の枠の中心が近い物を 1 対 1 で当てる）
  score_variance.py labels <読み.json> … --floors 階 …       符号の一覧を使う読み（符号の文字の位置は PDF の文字なので、それで当てる）
読みのファイル: read_trial.py の保存（members）か、部材の一覧（DB の退避から出した物）。名前と値は出さない（件数だけ）。
--rotated <n>: n 番目の読み（1 から）は向きを直した頁なので、枠を元の頁へ戻してから当てる。
"""
import collections
import itertools
import json
import re
import statistics as st
import sys


def members(path):
    d = json.load(open(path))
    if isinstance(d, dict):
        return {k: v for k, v in d["members"].items()}
    return {"1F": d}


def raw(m):
    return ((m.get("ai_extracted") or {}).get("plan_read")) or {}


def near(a, b, tol=0.003):
    return (a is None) == (b is None) and (a is None or abs(float(a) - float(b)) <= tol)


def boxes(paths, rotated):
    reads = []
    for n, path in enumerate(paths, 1):
        rows = []
        for ms in members(path).values():
            for m in ms:
                r = raw(m)
                if not r:
                    continue
                box = r.get("bbox_2d")
                if box and n in rotated:   # 時計回り 270 度で見た頁 (x', y') → 元の頁 (x, y) = (1 - y', x')
                    x0, y0, x1, y1 = box
                    box = [1 - y1, x0, 1 - y0, x1]
                rows.append({"type": r.get("type"), "name": r.get("name"), "c": None if not box else ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2),
                             "dims": tuple(r.get(k) for k in ("width", "depth", "height")), "pair": tuple(sorted(round(float(v), 3) for v in (r.get("width"), r.get("depth")) if v is not None)),
                             "height": r.get("height"), "len": r.get("length_m"), "grid": tuple((((r.get("input_evidence") or {}).get("placement")) or {}).get(k) for k in ("from_grid", "to_grid", "grid_location")),
                             "level": ((r.get("input_evidence") or {}).get("level") or {}).get("value_m"),
                             "unresolved": len((r.get("input_evidence") or {}).get("unresolved_fields") or []),
                             "rel": (r.get("relative_x"), r.get("relative_y"))})
        reads.append(rows)
    out = {"members_by_type": [dict(collections.Counter(r["type"] for r in rows)) for rows in reads],
           "values_read": [{k: [sum(r[k] is not None for r in rows), len(rows)] for k in ("height", "level")} for rows in reads]}
    types = ["FGB", "FND", "SLB", "COL"]
    out["pairs"] = []
    for i, j in itertools.combinations(range(len(reads)), 2):
        row = {"reads": [i + 1, j + 1]}
        for t in types:
            a, b = [r for r in reads[i] if r["type"] == t and r["c"]], [r for r in reads[j] if r["type"] == t and r["c"]]
            if not a or not b:
                continue
            cand = sorted(((x["c"][0] - y["c"][0]) ** 2 + (x["c"][1] - y["c"][1]) ** 2, p, q) for p, x in enumerate(a) for q, y in enumerate(b))
            used_a, used_b, hit = set(), set(), []
            for d2, p, q in cand:
                if d2 <= 0.05 ** 2 and p not in used_a and q not in used_b:
                    used_a.add(p); used_b.add(q); hit.append((a[p], b[q], d2 ** .5))
            row[t] = {"a": len(a), "b": len(b), "matched": len(hit), "name_differs": sum(x["name"] != y["name"] for x, y, _ in hit),
                      "section_differs": sum(not all(near(u, v) for u, v in zip(sorted((z or 0) for z in x["dims"]), sorted((z or 0) for z in y["dims"]))) for x, y, _ in hit),
                      "grid_differs": sum(x["grid"] != y["grid"] for x, y, _ in hit),
                      "level_differs": sum(not near(x["level"], y["level"]) for x, y, _ in hit),
                      "length_differs": sum(not near(x["len"], y["len"], 0.02) for x, y, _ in hit),
                      "center_shift_median": round(st.median(d for *_, d in hit), 4) if hit else None}
        out["pairs"].append(row)
    out["total"] = {}
    for t in types:
        rows = [p[t] for p in out["pairs"] if t in p]
        if rows:
            out["total"][t] = {k: sum(r[k] for r in rows) for k in ("matched", "name_differs", "section_differs", "grid_differs", "level_differs", "length_differs")}
            out["total"][t]["unmatched"] = sum(r["a"] + r["b"] - 2 * r["matched"] for r in rows)
    return out


def labels(paths, floors):
    reads, anchors = [], {}

    def key(floor, lab):   # 符号の文字の位置（頁の 0.6% 以内）と頭の文字で同じ符号とみなす（括弧を含む読み方の版の違いをまたぐ）
        head = re.sub(r"[^A-Za-z0-9].*$", "", lab["text"].lstrip("[<【(〔〈"))
        for x, y in anchors.setdefault((floor, head), []):
            if abs(x - lab["x"]) <= 0.006 and abs(y - lab["y"]) <= 0.006:
                return (floor, head, x, y)
        anchors[(floor, head)].append((lab["x"], lab["y"]))
        return (floor, head, lab["x"], lab["y"])
    for path in paths:
        got = {}
        for floor, ms in members(path).items():
            if floors and floor not in floors:
                continue
            for m in ms:
                r = raw(m)
                lab = (r.get("input_evidence") or {}).get("label")
                if lab:
                    got.setdefault(key(floor, lab), []).append((m, r))
        reads.append(got)
    out = {}
    for floor in sorted({k[0] for g in reads for k in g}):
        keys = {k for g in reads for k in g if k[0] == floor}
        in_all = [k for k in keys if all(k in g for g in reads)]
        types = sum(len({g[k][0][1].get("type") for g in reads}) > 1 for k in in_all)
        dirs = sum(len({(((g[k][0][1].get("input_evidence") or {}).get("placement")) or {}).get("direction") for g in reads}) > 1 for k in in_all)
        spans = sum(len({tuple((((g[k][0][1].get("input_evidence") or {}).get("placement")) or {}).get(f) for f in ("from_grid", "to_grid", "grid_x", "grid_y")) for g in reads}) > 1 for k in in_all)
        beams = [k for k in in_all if all(g[k][0][1].get("length_m") is not None for g in reads)]
        length = [max(float(g[k][0][1]["length_m"]) for g in reads) - min(float(g[k][0][1]["length_m"]) for g in reads) for k in beams]
        out[floor] = {"labels_seen": len(keys), "in_every_read": len(in_all), "per_read": [sum(k[0] == floor for k in g) for g in reads],
                      "type_differs": types, "direction_differs": dirs, "grid_span_differs": spans, "lengths": len(length),
                      "length_spread_m": {"median": round(st.median(length), 3) if length else None, "over_0.1": sum(v > 0.1 for v in length),
                                          "over_0.5": sum(v > 0.5 for v in length), "max": round(max(length), 2) if length else None},
                      "length_total_m": [round(sum(float(g[k][0][1]["length_m"]) for k in beams), 1) for g in reads]}
    out["all"] = {k: sum(v[k] for f, v in out.items()) for k in ("labels_seen", "in_every_read", "type_differs", "direction_differs", "grid_span_differs", "lengths")}
    return out


if __name__ == "__main__":
    args = sys.argv[2:]
    floors, rotated, paths = [], set(), []
    it = iter(args)
    for a in it:
        if a == "--floors":
            floors = list(it)
        elif a == "--rotated":
            rotated.add(int(next(it)))
        else:
            paths.append(a)
    print(json.dumps(boxes(paths, rotated) if sys.argv[1] == "boxes" else labels(paths, floors), ensure_ascii=False, indent=1))
