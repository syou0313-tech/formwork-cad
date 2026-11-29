"""部材別の期待値との関門（2026-11-30 板 T-V0・決定 25）。

独立の拾い（図面と基準から作った区分ごとの行・棚の expectations/）と、答えの棚の 1 回の測定（member_keys・adopted）を、
区間（向き|通り|から|まで）で 1 本ずつ突き合わせ、合った部材の数を数える。合計の比では、誤りどうしの打ち消しで
正しい直しが「悪化」に見える（岐阜の元請比 0.82 は過大と不足の差し引き）ので、区分ごとに 1 本ずつ見る。

関門（区分ごと。数は期待の区間のうち、その関門を通った数）:
  1 本数  期待の区間に、製品の部材がちょうど 1 本ある（count_ok）。区間に当たらない同じ符号の部材は extra に数える
  2 符号  符号が同じ（symbol_ok）
  3 せい  せい（mm）が同じ（depth_ok）
  4 端    両端が通り芯（柱の芯）に ±20mm・芯のずれも ±20mm（ends_ok）
  5 面積  |製品 − 丸める前の期待値| ≤ 許す差（行の「許す差(㎡)」・無ければ 0.011㎡＝丸める順の違いだけを許す）（area_ok）
  6 合計  |製品の和 − 丸める前の期待値の和| ≤ 0.005㎡ × 本数（total_ok）
2〜5 は、1 の通った（ちょうど 1 本の）区間だけで数える。

置き場: 棚の expectations/<組>/<区分の名前>-v<版>/<区分>_rows.csv と stage1_grid.json（通り芯の名前と mm）。
<組> は案件の id の頭（structural-set → structural-set-*）。区分ごとに一番新しい版を使う。行の形が違う（key の列の無い）
区分と、製品の部材の種類の対応（CATEGORY_TYPES）が無い区分は数えない（何も書かない）。期待値は図面と基準から作った物で、
この道具は読むだけ（書き換えない）。

製品の座標の向き（案件ごとに違う）は、測定の記録の placement_grid（取込が部材に残した「どの通り芯の上か」から出した
通り芯の位置・shelf.py）と期待値の通り芯の mm を名前で突き合わせて決める（向き＝最小二乗の傾きの符号・原点＝差の中央値）。
placement_grid の無い古い記録は、手で --frame を渡す時だけ測る（黙って既定の向きを使わない）。

手で:  python3 -I member_expectations.py <棚の run の JSON> [--frame '{"x": [1, -100.8], "y": [-1, 52.4]}'] [--report <棚の詳細.csv>]
試験:  python3 -I test_member_expectations.py
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import statistics
import sys
import unicodedata
from pathlib import Path

SHELF = Path(os.environ.get("FW_SHELF") or Path.home() / "backups" / "formwork-cad" / "answer-shelf")
# 区分 → 製品の部材の種類
CATEGORY_TYPES = {"kisobari": ("FGB",)}
CATEGORY_LABELS = {"kisobari": "基礎梁"}
END_TOL_MM = 20.0
ON_LINE_MM = 1000.0        # 通り芯からこれより離れた部材は、通りの上の部材ではない（小梁など）
AREA_TOL_M2 = 0.011
TOTAL_TOL_PER_MEMBER_M2 = 0.005
GATES = ("count_ok", "symbol_ok", "depth_ok", "ends_ok", "area_ok")


def _name(s) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s)))


def _version(path: Path) -> int:
    m = re.search(r"-v(\d+)$", path.name)
    return int(m.group(1)) if m else -1


def find_sets(case_id: str, shelf: Path = SHELF) -> dict[str, dict]:
    """案件に当たる区分ごとの期待値 {区分: {"rows": path, "grid": path, "version": 名前}}（無ければ空）"""
    root = shelf / "expectations"
    if not root.is_dir():
        return {}
    groups = [g for g in root.iterdir() if g.is_dir() and (case_id == g.name or case_id.startswith(g.name + "-"))]
    found: dict[str, dict] = {}
    for group in sorted(groups, key=lambda g: len(g.name)):
        for d in sorted((d for d in group.iterdir() if d.is_dir()), key=_version):
            grid = d / "stage1_grid.json"
            for rows in sorted(d.glob("*_rows.csv")):
                cat = rows.name[: -len("_rows.csv")]
                if cat not in CATEGORY_TYPES or not grid.exists():
                    continue
                with open(rows, encoding="utf-8-sig") as f:
                    head = next(csv.reader(f), [])
                if "key" not in head:
                    continue
                found[cat] = {"rows": rows, "grid": grid, "version": f"{group.name}/{d.name}"}   # 新しい版が上書き
    return found


def load_rows(path: Path) -> dict[str, dict]:
    with open(path, encoding="utf-8-sig") as f:
        return {r["key"]: r for r in csv.DictReader(f)}


def load_grid(path: Path) -> dict[str, list[tuple[str, float]]]:
    g = json.loads(Path(path).read_text(encoding="utf-8"))["grid"]
    return {"X": [(_name(x["name"]), float(x["mm"])) for x in g["x"]],
            "Y": [(_name(y["name"]), float(y["mm"])) for y in g["y"]]}


def frame_from_placements(placement_grid: dict | None, grid: dict) -> dict[str, tuple[int, float]]:
    """製品の座標（m）＝ 原点 + 向き × 図面の mm / 1000 の、軸ごとの (向き, 原点)。名前の合う通り芯が 2 本未満・
    傾きが ±1 から 10% より外れる時は止める（向きが決まらないまま数えない）"""
    frame = {}
    for axis in ("X", "Y"):
        product = {_name(k): float(v) for k, v in ((placement_grid or {}).get(axis) or {}).items()}
        pairs = [(mm / 1000, product[n]) for n, mm in grid[axis] if n in product]
        if len({p[0] for p in pairs}) < 2:
            raise ValueError(f"{axis} の通り芯の名前が製品と 2 本以上合わない（合った {len(pairs)} 本）")
        mx = statistics.fmean(p[0] for p in pairs); my = statistics.fmean(p[1] for p in pairs)
        sxx = sum((p[0] - mx) ** 2 for p in pairs)
        slope = sum((p[0] - mx) * (p[1] - my) for p in pairs) / sxx
        if not 0.9 <= abs(slope) <= 1.1:
            raise ValueError(f"{axis} の通り芯の間隔が製品と合わない（傾き {slope:.3f}）")
        sign = 1 if slope > 0 else -1
        frame[axis] = (sign, statistics.median(p[1] - sign * p[0] for p in pairs))
    return frame


def parse_frame(text: str) -> dict[str, tuple[int, float]]:
    raw = json.loads(text)
    return {axis.upper(): (int(v[0]), float(v[1])) for axis, v in raw.items()}


def _nearest(lines, v):
    return min(lines, key=lambda t: abs(t[1] - v))


def measure_category(rows: dict[str, dict], grid: dict, member_keys: dict, adopted: dict, frame: dict,
                     types=("FGB",), end_tol=END_TOL_MM):
    """1 区分の 6 つの関門 → (要約, 1 本ずつの行)"""
    ends_on = collections.defaultdict(set)
    for r in rows.values():
        ends_on[(r["向き"], _name(r["通り"]))].update((_name(r["から"]), _name(r["まで"])))
    symbols = {r["符号"] for r in rows.values()}
    cand, extra = collections.defaultdict(list), []
    (sx_sign, x0), (sy_sign, y0) = frame["X"], frame["Y"]
    for mid, key in member_keys.items():
        parts = key.split("|")
        if len(parts) != 9 or parts[1] not in types:
            continue
        sym = parts[2]
        x, y, sx, sy, sz = (float(parts[i]) for i in (3, 4, 6, 7, 8))
        X = (x - x0) * sx_sign * 1000; Y = (y - y0) * sy_sign * 1000      # 図面の mm
        area = float(adopted.get(mid) or 0)
        if sx >= sy:
            dr, length, along, across, lines = "X", sx, X, Y, grid["X"]
            line, lmm = _nearest(grid["Y"], Y)
        else:
            dr, length, along, across, lines = "Y", sy, Y, X, grid["Y"]
            line, lmm = _nearest(grid["X"], X)
        off = across - lmm
        rec = {"id": mid, "symbol": sym, "D": int(round(sz * 1000)), "area": area, "length": length, "off": off}
        ends = sorted((mm, n) for n, mm in lines if n in ends_on[(dr, line)])
        left = [e for e in ends if e[0] < along]; right = [e for e in ends if e[0] > along]
        if left and right and abs(off) <= ON_LINE_MM:
            k = f"{dr}|{line}|{left[-1][1]}|{right[0][1]}"
            if k in rows:
                rec["end_ok"] = (abs(along - length * 500 - left[-1][0]) <= end_tol
                                 and abs(along + length * 500 - right[0][0]) <= end_tol and abs(off) <= end_tol)
                cand[k].append(rec)
                continue
        if abs(off) <= ON_LINE_MM and sym in symbols:
            extra.append(rec)            # 通りの上にあるのに、期待の区間に当たらない同じ符号の部材
    counts = collections.Counter(); detail = []
    tot_c = tot_e = abs_diff = 0.0
    for k, e in sorted(rows.items()):
        cs = cand.get(k, [])
        ex = float(e["丸める前の控除後"]); tot_e += ex
        area = sum(c["area"] for c in cs); tot_c += area; abs_diff += abs(area - ex)
        line = {"key": k, "expected_symbol": e["符号"], "expected_m2": ex, "product_m2": round(area, 3),
                "members": len(cs), "failed": []}
        if len(cs) != 1:
            line["failed"].append("本数"); detail.append(line); continue
        c = cs[0]; counts["count_ok"] += 1
        line["product_symbol"] = c["symbol"]
        tol = float(e.get("許す差(㎡)") or AREA_TOL_M2)
        for gate, ok, label in (("symbol_ok", c["symbol"] == e["符号"], "符号"),
                                ("depth_ok", c["D"] == int(e["せいD"]), "せい"),
                                ("ends_ok", bool(c["end_ok"]), "端"),
                                ("area_ok", abs(c["area"] - ex) <= tol, "面積")):
            if ok:
                counts[gate] += 1
            else:
                line["failed"].append(label)
        detail.append(line)
    n = len(rows)
    summary = {"expected": n, **{g: counts[g] for g in GATES}, "extra": len(extra),
               "total_ok": abs(tot_c - tot_e) <= TOTAL_TOL_PER_MEMBER_M2 * n,
               "product_m2": round(tot_c, 2), "expected_m2": round(tot_e, 2), "abs_diff_m2": round(abs_diff, 2)}
    summary["passed"] = (all(summary[g] == n for g in GATES) and not extra and summary["total_ok"])
    return summary, detail


def measure_record(record: dict, shelf: Path = SHELF, frame: dict | None = None):
    """1 回の測定（棚の run の JSON）→ ({区分: 要約}, {区分: 1 本ずつ})。期待値の無い案件は ({}, {})。
    向きが決まらない時は {区分: {"error": 理由}}（数は書かない＝門は数えない）"""
    sets = find_sets(record.get("case") or "", shelf)
    if not sets or not record.get("member_keys"):
        return {}, {}
    out, detail = {}, {}
    for cat, s in sorted(sets.items()):
        grid = load_grid(s["grid"])
        try:
            f = frame or frame_from_placements(record.get("placement_grid"), grid)
        except ValueError as exc:
            out[cat] = {"version": s["version"], "error": str(exc)}
            continue
        summary, rows = measure_category(load_rows(s["rows"]), grid, record["member_keys"], record.get("adopted") or {},
                                         f, CATEGORY_TYPES[cat])
        out[cat] = {"version": s["version"], **summary}
        detail[cat] = rows
    return out, detail


def print_summary(case, result):
    for cat, v in result.items():
        label = CATEGORY_LABELS.get(cat, cat)
        if "error" in v:
            print(f"{case} {label}（{v['version']}）: 測れない — {v['error']}")
            continue
        n = v["expected"]
        print(f"{case} {label}（{v['version']}）: {'合格' if v['passed'] else '不合格'}  本数 {v['count_ok']}／{n}・"
              f"符号 {v['symbol_ok']}・せい {v['depth_ok']}・端 {v['ends_ok']}・面積 {v['area_ok']}・"
              f"区間に当たらない同じ符号 {v['extra']}・合計 {'合' if v['total_ok'] else '不合'}"
              f"（製品 {v['product_m2']:,.2f}㎡・期待 {v['expected_m2']:,.2f}㎡・差の絶対値 {v['abs_diff_m2']:,.2f}㎡）")


def main(argv=None):
    ap = argparse.ArgumentParser(description="部材別の期待値との関門")
    ap.add_argument("run", help="棚の run の JSON（runs/<stamp>/<案件>.json）")
    ap.add_argument("--frame", help='製品の座標の向き {"x": [向き, 原点 m], "y": [...]}（placement_grid の無い古い記録だけ）')
    ap.add_argument("--report", help="1 本ずつの表（CSV・部材の名前を含むので棚に置く）")
    a = ap.parse_args(argv)
    record = json.loads(Path(a.run).read_text(encoding="utf-8"))
    result, detail = measure_record(record, frame=parse_frame(a.frame) if a.frame else None)
    if not result:
        print(f"{record.get('case')}: 期待値が棚に無い（何も測らない）")
        return 0
    print_summary(record.get("case"), result)
    if a.report:
        with open(a.report, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["区分", "key", "期待の符号", "製品の符号", "製品の部材の数", "期待値(丸める前)", "製品", "落ちた関門"])
            for cat, rows in detail.items():
                for r in rows:
                    w.writerow([cat, r["key"], r["expected_symbol"], r.get("product_symbol", ""), r["members"],
                                f"{r['expected_m2']:.3f}", f"{r['product_m2']:.3f}", "・".join(r["failed"])])
        os.chmod(a.report, 0o600)
    return 0 if all(v.get("passed") for v in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
