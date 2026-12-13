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
<組> は案件の id の頭（structural-set → structural-set-*・yellowhat → yellowhat-*）。区分ごとに一番新しい版を使う。
行の形は 2 つ（2026-11-30 板 T-V2 で 2 つ目を足した）:
  key の列がある形（岐阜）   区分はファイルの名前（kisobari_rows.csv → kisobari）
  key の列が無い形（イエローハット） 区分は「区分」の列（基礎梁・独立基礎・柱の台）。key は道具が作る
    梁  「通り」と「区間」（X1〜X2）→ 向き|通り|から|まで（から・までは通り芯の mm の小さい順）。「斜め」の行は区間で数えない
    点  「位置」（X1・Y1）→ P|X 通り|Y 通り。製品の部材は一番近い交点（両方の通りから ON_LINE_MM 以内）に当てる
    面積は「側面2面」「側面4面」（丸める前の列が無いので、丸めた値を期待値にする）
通り芯の mm は stage1_grid.json、無ければ同じ置き場の *_ref.py の GX・GY（名前 → mm の文字の辞書。読むだけで実行しない）。
名前の頭が X の通りを X の組、Y の通りを Y の組にする。製品の部材の種類の対応（CATEGORY_TYPES）が無い区分、
通り芯の無い区分は数えない（何も書かない）。期待値は図面と基準から作った物で、この道具は読むだけ（書き換えない）。

点の区分（独立基礎・柱の台）の関門: 1 本数（交点にちょうど 1 つ）・2 符号・3 せい＝厚さか高さ（mm）・
4 端の代わりに平面の寸法（幅＝Y の組の通りが並ぶ向き、奥行＝X の組の向き。±1mm。門が同じ名前で数えるので ends_ok に入れる）・
5 面積。「値の状態」が仮の行は、主の数に入れたまま、仮の行だけの数を provisional に別に書く
（主の数を確定の行だけに変えると、T-V0 からの岐阜の記録と比べられなくなるため）。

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
CATEGORY_TYPES = {"kisobari": ("FGB",), "kiso": ("FND",), "dai": ("COL",), "kisochu": ("COL",), "kisokobari": ("FGB",)}
CATEGORY_LABELS = {"kisobari": "基礎梁", "kiso": "独立基礎", "dai": "柱の台", "kisochu": "基礎柱", "kisokobari": "基礎小梁"}
# key の列も「区分」の列も無い形（岐阜の区分 2・2026-11-30 板 T-V1）: 区分はファイルの名前。数えるのは、その形の列がある時だけ
FILE_CATEGORIES = {"kisochu": "位置", "kisokobari": "区画"}
# 区画を通さない基礎小梁（短い梁・縦の梁・片持ち・放流施設）の行。この区切りでは数だけ比べ、旗の付いた物として残す
OUTSIDE_BAY_FILES = ("kisokobari_lines_rows.csv", "kisokobari_drawn_rows.csv")
POINT_CATEGORIES = {"kiso", "dai"}
# key の列の無い形の「区分」の列 → 区分
SECTION_CATEGORIES = {"基礎梁": "kisobari", "独立基礎": "kiso", "柱の台": "dai"}
SIZE_TOL_MM = 1.0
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
        dirs = sorted((d for d in group.iterdir() if d.is_dir()), key=_version)
        # 通り芯の無い置き場（岐阜の kiso2-v1）は、同じ組の一番新しい版の通り芯を使う（同じ図面の同じ通り芯）
        shared = next((g for g in map(_grid_file, reversed(dirs)) if g is not None), None)
        for d in dirs:
            grid = _grid_file(d) or shared
            if grid is None:
                continue
            for rows in sorted(d.glob("*_rows.csv")):
                with open(rows, encoding="utf-8-sig") as f:
                    reader = csv.reader(f)
                    head = next(reader, [])
                    first = next(reader, [])
                if "key" in head:
                    cat = rows.name[: -len("_rows.csv")]
                elif "区分" in head and first:
                    cat = SECTION_CATEGORIES.get(_name(first[head.index("区分")]), "")
                elif FILE_CATEGORIES.get(rows.name[: -len("_rows.csv")]) in head:
                    cat = rows.name[: -len("_rows.csv")]
                else:
                    continue
                if cat not in CATEGORY_TYPES:
                    continue
                found[cat] = {"rows": rows, "grid": grid, "dir": d, "version": f"{group.name}/{d.name}"}   # 新しい版が上書き
    return found


def _grid_file(d: Path) -> Path | None:
    grid = d / "stage1_grid.json"
    if grid.exists():
        return grid
    return next((p for p in sorted(d.glob("*_ref.py")) if _ref_grid(p)), None)


def _bay_key(r: dict, grid: dict) -> str:
    """基礎小梁の行（向き・区画「YA4-YA5 / XA9-XA8」）→ 向き|区画の通り（小-大）|から|まで（mm の小さい順）"""
    dr = _name(r["向き"])
    pairs = [[_name(x) for x in part.split("-")] for part in unicodedata.normalize("NFKC", r["区画"]).split("/")]
    other = "Y" if dr == "X" else "X"
    mm, omm = dict(grid.get(dr, [])), dict(grid.get(other, []))
    span = next((p for p in pairs if len(p) == 2 and all(x in mm for x in p)), None)   # 組は通り芯の名前で決める
    bay = next((p for p in pairs if len(p) == 2 and p is not span), None)
    if not span or not bay or not all(x in mm for x in span) or not all(x in omm for x in bay):
        return f"区画|{r['区画']}"
    a, b = sorted(span, key=lambda e: mm[e]); lo, hi = sorted(bay, key=lambda e: omm[e])
    return f"{dr}|{lo}-{hi}|{a}|{b}"


def _span_key(r: dict, grid: dict) -> str:
    """key の列の無い梁の行 → 向き|通り|から|まで（から・までは通り芯の mm の小さい順）"""
    line = _name(r["通り"])
    ends = [_name(x) for x in re.split(r"[〜~]", unicodedata.normalize("NFKC", r["区間"]))]
    if len(ends) != 2 or line not in {n for n, _ in grid["X"] + grid["Y"]}:
        return f"斜め|{line}|{'|'.join(ends)}"
    fam = "X" if ends[0].startswith("X") else "Y"
    mm = dict(grid[fam])
    if not all(e in mm for e in ends):
        return f"斜め|{line}|{'|'.join(ends)}"
    a, b = sorted(ends, key=lambda e: mm[e])
    return f"{fam}|{line}|{a}|{b}"


def load_rows(path: Path, grid: dict | None = None) -> dict[str, dict]:
    """行 → {key: 行}。key の列の無い形は、key・せいD・丸める前の控除後を道具が足す（期待値の値は変えない）"""
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if rows and "key" in rows[0]:
        return {r["key"]: r for r in rows}
    out = {}
    for r in rows:
        r = dict(r)
        if "区画" in r:              # 基礎小梁（区画を通す 1 本）。面積は丸めた「控除後」（丸める前の列が無い）
            r["key"] = _bay_key(r, grid or {"X": [], "Y": []})
            r["丸める前の控除後"] = r.get("控除後") or "0"
        elif "位置" in r:
            xs = [_name(x) for x in re.split(r"[・,]", unicodedata.normalize("NFKC", r["位置"]))]
            gx = {n for n, _ in (grid or {}).get("X", [])}; gy = {n for n, _ in (grid or {}).get("Y", [])}
            # 組は通り芯の名前で決める（名前の頭が X・Y でない図面もある）。格子に無い名前だけ頭の字で決める
            xl = next((x for x in xs if x in gx), "") or next((x for x in xs if x.startswith("X") and x not in gy), "")
            yl = next((y for y in xs if y in gy), "") or next((y for y in xs if y.startswith("Y") and y not in gx), "")
            r["key"] = f"P|{xl}|{yl}"
            r["せいD"] = r.get("厚さ") or r.get("高さ") or "0"
            r["丸める前の控除後"] = r.get("側面4面") or r.get("控除後") or "0"   # 控除後＝基礎柱（丸めた値）
        else:
            r["key"] = _span_key(r, grid or {"X": [], "Y": []})
            r["向き"], _, r["から"], r["まで"] = (r["key"].split("|") + ["", "", "", ""])[:4]
            r["せいD"] = r.get("せいD") or "0"
            r["丸める前の控除後"] = r.get("側面2面") or "0"
        out[r["key"]] = r
    return out


def _ref_grid(path: Path) -> dict | None:
    """*_ref.py の GX・GY（名前 → mm の文字の辞書）を、実行せずに読む"""
    import ast
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    names: dict[str, float] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in ("GX", "GY") for t in node.targets):
            try:
                names.update({_name(k): float(v) for k, v in ast.literal_eval(node.value).items()})
            except (ValueError, TypeError, AttributeError):
                return None
    grid = {"X": sorted(((n, mm) for n, mm in names.items() if n.startswith("X")), key=lambda t: t[1]),
            "Y": sorted(((n, mm) for n, mm in names.items() if n.startswith("Y")), key=lambda t: t[1])}
    return grid if len(grid["X"]) >= 2 and len(grid["Y"]) >= 2 else None


def load_grid(path: Path) -> dict[str, list[tuple[str, float]]]:
    if Path(path).suffix == ".py":
        grid = _ref_grid(path)
        if grid is None:
            raise ValueError(f"{Path(path).name} に通り芯の GX・GY が無い")
        return grid
    g = json.loads(Path(path).read_text(encoding="utf-8"))["grid"]
    return {"X": [(_name(x["name"]), float(x["mm"])) for x in g["x"]],
            "Y": [(_name(y["name"]), float(y["mm"])) for y in g["y"]]}


def frame_from_placements(placement_grid: dict | None, grid: dict) -> dict:
    """製品の座標（m）＝ 原点 + 向き × 図面の mm / 1000 の、通りの組ごとの (向き, 原点)。製品の x の軸に Y の組の
    通りが並ぶ図面（イエローハット）は "swap": True を足す（組と製品の軸は、名前の合う通り芯の多い方で決める）。
    名前の合う通り芯が 2 本未満・傾きが ±1 から 10% より外れる時は止める（向きが決まらないまま数えない）"""
    pg = {axis: {_name(k): float(v) for k, v in ((placement_grid or {}).get(axis) or {}).items()} for axis in ("X", "Y")}
    hits = lambda fam, axis: len({n for n, _ in grid[fam]} & set(pg[axis]))   # noqa: E731
    swap = hits("X", "Y") + hits("Y", "X") > hits("X", "X") + hits("Y", "Y")
    frame: dict = {"swap": True} if swap else {}
    for axis in ("X", "Y"):
        product = pg[("Y" if axis == "X" else "X") if swap else axis]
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


def parse_frame(text: str) -> dict:
    raw = json.loads(text)
    frame: dict = {"swap": True} if raw.pop("swap", False) else {}
    frame.update({axis.upper(): (int(v[0]), float(v[1])) for axis, v in raw.items()})
    return frame


def _product_members(member_keys: dict, adopted: dict, frame: dict, types):
    """製品の部材 → (id, 符号, 図面の mm の X の組の座標, Y の組の座標, X の組の向きの長さ m, Y の組の向き m, せい m, 面積)"""
    (sx_sign, x0), (sy_sign, y0) = frame["X"], frame["Y"]
    for mid, key in member_keys.items():
        parts = key.split("|")
        if len(parts) != 9 or parts[1] not in types:
            continue
        x, y, sx, sy, sz = (float(parts[i]) for i in (3, 4, 6, 7, 8))
        if frame.get("swap"):
            x, y, sx, sy = y, x, sy, sx
        yield (mid, parts[2], (x - x0) * sx_sign * 1000, (y - y0) * sy_sign * 1000, sx, sy, sz,
               float(adopted.get(mid) or 0))


def _provisional(r: dict) -> bool:
    return str(r.get("値の状態") or "").startswith("仮")


def _finish(rows, detail, counts, extra, tot_c, tot_e, abs_diff, skip=()):
    """skip の関門は期待値に比べる列が無い物（None を書く＝門は数えない・合否にも使わない）"""
    n = len(rows)
    summary = {"expected": n, **{g: (None if g in skip else counts[g]) for g in GATES}, "extra": len(extra),
               "total_ok": abs(tot_c - tot_e) <= TOTAL_TOL_PER_MEMBER_M2 * n,
               "product_m2": round(tot_c, 2), "expected_m2": round(tot_e, 2), "abs_diff_m2": round(abs_diff, 2)}
    summary["passed"] = (all(summary[g] == n for g in GATES if g not in skip) and not extra and summary["total_ok"])
    prov = [d for d in detail if _provisional(rows[d["key"]])]
    if prov:   # 仮の行だけの数（主の数に入れたまま、別にも書く）
        labels = {"本数": "count_ok", "符号": "symbol_ok", "せい": "depth_ok", "端": "ends_ok", "寸法": "ends_ok",
                  "面積": "area_ok", "高さ": "depth_ok", "上端": "depth_ok"}
        failed = [{labels[f] for f in d["failed"]} for d in prov]
        summary["provisional"] = {"expected": len(prov), **{
            g: (None if g in skip else sum(1 for f in failed if "count_ok" not in f and g not in f)) for g in GATES}}
    return summary, detail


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
    for mid, sym, X, Y, sx, sy, sz, area in _product_members(member_keys, adopted, frame, types):   # X・Y は図面の mm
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
                offsets = {"start": along - length * 500 - left[-1][0],
                           "end": along + length * 500 - right[0][0], "across": off}
                rec["end_ok"] = all(abs(delta) <= end_tol for delta in offsets.values())
                rec["offset_mm"] = {name: round(delta, 3) for name, delta in offsets.items()}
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
        line["offset_mm"] = c["offset_mm"]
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
    return _finish(rows, detail, counts, extra, tot_c, tot_e, abs_diff)


def measure_points(rows: dict[str, dict], grid: dict, member_keys: dict, adopted: dict, frame: dict,
                   types=("FND",), size_tol=SIZE_TOL_MM):
    """点の区分（独立基礎・柱の台）の関門 → (要約, 1 か所ずつの行)。部材は一番近い交点に当てる"""
    symbols = {r["符号"] for r in rows.values()}
    cand, extra = collections.defaultdict(list), []
    for mid, sym, X, Y, sx, sy, sz, area in _product_members(member_keys, adopted, frame, types):
        (xl, xmm), (yl, ymm) = _nearest(grid["X"], X), _nearest(grid["Y"], Y)
        rec = {"id": mid, "symbol": sym, "D": int(round(sz * 1000)), "area": area,
               "along_x": sx * 1000, "along_y": sy * 1000}
        k = f"P|{xl}|{yl}"
        if abs(X - xmm) <= ON_LINE_MM and abs(Y - ymm) <= ON_LINE_MM and k in rows:
            cand[k].append(rec)
        elif sym in symbols:
            extra.append(rec)            # 期待の交点に当たらない同じ符号の部材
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
        # 幅＝Y の組の通りが並ぶ向き（図の横）、奥行＝X の組の向き（図の縦）
        size_ok = (abs(c["along_y"] - float(e["幅"])) <= size_tol and abs(c["along_x"] - float(e["奥行"])) <= size_tol)
        for gate, ok, label in (("symbol_ok", c["symbol"] == e["符号"], "符号"),
                                ("depth_ok", c["D"] == int(float(e["せいD"])), "せい"),
                                ("ends_ok", size_ok, "寸法"),
                                ("area_ok", abs(c["area"] - ex) <= tol, "面積")):
            if ok:
                counts[gate] += 1
            else:
                line["failed"].append(label)
        detail.append(line)
    return _finish(rows, detail, counts, extra, tot_c, tot_e, abs_diff)


def measure_kisochu(rows: dict[str, dict], grid: dict, member_keys: dict, foundation: dict, frame: dict,
                    size_tol=SIZE_TOL_MM):
    """基礎柱の関門（板 T-V1）→ (要約, 1 か所ずつの行)。

    製品は基礎柱を部材にせず、最下階の柱の根拠に「基礎柱の区間」として持つ（shelf.py の foundation_columns）。
    区間のある柱を一番近い交点に当て、1 本数・3 高さ（区間の高さが期待の「高さ」に ±1mm、かつ上端が期待の「上端」に
    ±1mm。製品の高さの原点は図面の SGL と違うので、上端の差の中央値を原点の差とする）・4 寸法（柱の 2 辺。期待値は
    幅B・幅D の向きを書かないので、向きを問わず 2 辺の組で ±1mm）・5 面積（区間の側面の型枠＝4 面 − 1.0㎡ 超の梁の断面）。
    2 符号は期待値に符号の列が無いので数えない（None）。最下階の柱の延びた分（1 階の柱の下端から基礎梁の天端まで）は
    1 階の柱の内で、基礎柱に入れない（ER-COL-05「上端は 1 階の柱の下端」）"""
    cand, extra = collections.defaultdict(list), []
    for mid, sym, X, Y, sx, sy, sz, _area in _product_members(member_keys, {}, frame, CATEGORY_TYPES["kisochu"]):
        z = foundation.get(mid)
        if not isinstance(z, dict) or z.get("z_from") is None or z.get("z_to") is None:
            continue
        (xl, xmm), (yl, ymm) = _nearest(grid["X"], X), _nearest(grid["Y"], Y)
        rec = {"id": mid, "symbol": sym, "area": float(z.get("area_m2") or 0),
               "top": float(z["z_to"]) * 1000, "height": (float(z["z_to"]) - float(z["z_from"])) * 1000,
               "size": sorted((sx * 1000, sy * 1000))}
        k = f"P|{xl}|{yl}"
        if abs(X - xmm) <= ON_LINE_MM and abs(Y - ymm) <= ON_LINE_MM and k in rows:
            cand[k].append(rec)
        else:
            extra.append(rec)            # 期待の交点に当たらない基礎柱の区間
    tops = [cs[0]["top"] - float(rows[k]["上端(mm)"]) for k, cs in cand.items() if len(cs) == 1]
    datum = statistics.median(tops) if tops else 0.0
    counts = collections.Counter(); detail = []
    tot_c = tot_e = abs_diff = 0.0
    for k, e in sorted(rows.items()):
        cs = cand.get(k, [])
        ex = float(e["丸める前の控除後"]); tot_e += ex
        area = sum(c["area"] for c in cs); tot_c += area; abs_diff += abs(area - ex)
        line = {"key": k, "expected_symbol": "", "expected_m2": ex, "product_m2": round(area, 3),
                "members": len(cs), "failed": []}
        if len(cs) != 1:
            line["failed"].append("本数"); detail.append(line); continue
        c = cs[0]; counts["count_ok"] += 1
        line["product_symbol"] = c["symbol"]
        tol = float(e.get("許す差(㎡)") or AREA_TOL_M2)
        want = sorted((float(e["幅B"]), float(e["幅D"])))
        height_ok = abs(c["height"] - float(e["高さ"])) <= SIZE_TOL_MM
        top_ok = abs(c["top"] - datum - float(e["上端(mm)"])) <= SIZE_TOL_MM
        for gate, ok, label in (("depth_ok", height_ok and top_ok, "高さ" if not height_ok else "上端"),
                                ("ends_ok", all(abs(a - b) <= size_tol for a, b in zip(c["size"], want)), "寸法"),
                                ("area_ok", abs(c["area"] - ex) <= tol, "面積")):
            if ok:
                counts[gate] += 1
            else:
                line["failed"].append(label)
        detail.append(line)
    summary, detail = _finish(rows, detail, counts, extra, tot_c, tot_e, abs_diff, skip=("symbol_ok",))
    summary["datum_mm"] = round(datum, 1)
    return summary, detail


def _outside_rows(d: Path | None) -> list[dict]:
    rows = []
    for name in OUTSIDE_BAY_FILES:
        p = Path(d) / name if d else None
        if p and p.exists():
            with open(p, encoding="utf-8-sig") as f:
                rows += list(csv.DictReader(f))
    return rows


def measure_kisokobari(rows: dict[str, dict], grid: dict, member_keys: dict, adopted: dict, frame: dict,
                       outside=(), end_tol=END_TOL_MM):
    """基礎小梁（区画を通す 1 本）の関門（板 T-V1）→ (要約, 1 本ずつの行)。

    製品の基礎梁の部材のうち、通り芯から ON_LINE_MM より離れた物（区画の中の梁）を、向き|区画|から|まで で当てる。
    両端は芯の長さの両端に一番近い通り芯（支えの無い通り芯は期待値の側で越えている）。1 本数・2 符号・3 せい・
    4 端（両端が通り芯に ±20mm）・5 面積（丸めた「控除後」に ±0.011㎡）。区画を通さない基礎小梁（outside の行・
    期待値はまだ仮か無い）は合否に入れず、期待の行の数と、どの区画にも当たらない区画の中の製品の部材の数を符号ごとに
    outside_bays に書く。extra は、期待の区画と向きにあって、期待の区間と重なるのに区間の合わない部材"""
    symbols = {r["符号"] for r in rows.values()}
    spans = collections.defaultdict(list)         # (向き, 区画) → [(から mm, まで mm)]
    for r in rows.values():
        dr, bay, a, b = (r["key"].split("|") + ["", "", "", ""])[:4]
        mm = dict(grid.get(dr, []))
        if a in mm and b in mm:
            spans[(dr, bay)].append((mm[a], mm[b]))
    cand, extra, loose = collections.defaultdict(list), [], collections.Counter()
    for mid, sym, X, Y, sx, sy, sz, area in _product_members(member_keys, adopted, frame, CATEGORY_TYPES["kisokobari"]):
        if sx >= sy:
            dr, length, along, across, lines, others = "X", sx, X, Y, grid["X"], grid["Y"]
        else:
            dr, length, along, across, lines, others = "Y", sy, Y, X, grid["Y"], grid["X"]
        if abs(across - _nearest(others, across)[1]) <= ON_LINE_MM:
            continue                     # 通りの上の梁（基礎梁の区分）
        below = [o for o in others if o[1] < across]; above = [o for o in others if o[1] > across]
        if not below or not above:
            loose[sym] += 1              # 外周の外（放流施設など）
            continue
        bay = f"{below[-1][0]}-{above[0][0]}"
        s0, s1 = along - length * 500, along + length * 500
        (a, amm), (b, bmm) = _nearest(lines, s0), _nearest(lines, s1)
        rec = {"id": mid, "symbol": sym, "D": int(round(sz * 1000)), "area": area,
               "end_ok": abs(s0 - amm) <= end_tol and abs(s1 - bmm) <= end_tol}
        k = f"{dr}|{bay}|{a}|{b}"
        if k in rows:
            cand[k].append(rec)
        elif any(min(s1, e1) - max(s0, e0) > 0 for e0, e1 in spans.get((dr, bay), [])) and sym in symbols:
            extra.append(rec)
        else:
            loose[sym] += 1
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
                                ("depth_ok", c["D"] == int(float(e["せいD"])), "せい"),
                                ("ends_ok", bool(c["end_ok"]), "端"),
                                ("area_ok", abs(c["area"] - ex) <= tol, "面積")):
            if ok:
                counts[gate] += 1
            else:
                line["failed"].append(label)
        detail.append(line)
    summary, detail = _finish(rows, detail, counts, extra, tot_c, tot_e, abs_diff)
    want = collections.Counter(_name(r.get("符号") or "") for r in outside)
    summary["outside_bays"] = {"expected": sum(want.values()), "product": sum(loose.values()),
                               "by_symbol": {s: [want.get(s, 0), loose.get(s, 0)] for s in sorted(set(want) | set(loose))}}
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
        expected = load_rows(s["rows"], grid)
        if cat == "kisochu":
            if "foundation_columns" not in record:   # 古い記録（区間を書く前）は数えない（0 を書かない）
                out[cat] = {"version": s["version"], "error": "記録に基礎柱の区間（foundation_columns）が無い"}
                continue
            summary, rows = measure_kisochu(expected, grid, record["member_keys"], record["foundation_columns"] or {}, f)
        elif cat == "kisokobari":
            summary, rows = measure_kisokobari(expected, grid, record["member_keys"], record.get("adopted") or {}, f,
                                               _outside_rows(s.get("dir")))
        else:
            measure = measure_points if cat in POINT_CATEGORIES else measure_category
            summary, rows = measure(expected, grid, record["member_keys"], record.get("adopted") or {},
                                    f, CATEGORY_TYPES[cat])
        # 床下の増打ちも基礎梁と同じ型で保存される。元の合否・明細はそのまま、作成元が分かる時だけ併記。
        if cat in ("kisobari", "kisokobari") and record.get("upstand_ids"):
            fills = set(record["upstand_ids"])
            beams = {mid: key for mid, key in record["member_keys"].items() if mid not in fills}
            args = (expected, grid, beams, record.get("adopted") or {}, f)
            if cat == "kisokobari":
                separate, beam_rows = measure_kisokobari(*args, _outside_rows(s.get("dir")))
            else:
                separate, beam_rows = measure_category(*args, CATEGORY_TYPES[cat])
            by_key = {r["key"]: r for r in beam_rows}
            for row in rows:
                beam = by_key[row["key"]]
                row["beam_only"] = {k: beam[k] for k in ("members", "product_m2", "failed", "offset_mm") if k in beam}
            summary["beam_only"] = {k: separate[k] for k in ("count_ok", "ends_ok", "area_ok", "product_m2")}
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
        point = cat in POINT_CATEGORIES or cat == "kisochu"
        p = v.get("provisional")
        prov = (f"・うち仮の行 {p['expected']}（本数 {p['count_ok']}・面積 {p['area_ok']}）" if p else "")
        o = v.get("outside_bays")
        if o:
            prov += f"・区画を通さない小梁 期待の行 {o['expected']}（仮・旗）／製品 {o['product']}"
        sym = "—" if v["symbol_ok"] is None else v["symbol_ok"]
        print(f"{case} {label}（{v['version']}）: {'合格' if v['passed'] else '不合格'}  {'か所' if point else '本数'} "
              f"{v['count_ok']}／{n}・符号 {sym}・{'厚さか高さ' if point else 'せい'} {v['depth_ok']}・"
              f"{'寸法' if point else '端'} {v['ends_ok']}・面積 {v['area_ok']}・"
              f"{'交点' if point else '区間'}に当たらない同じ符号 {v['extra']}・合計 {'合' if v['total_ok'] else '不合'}"
              f"（製品 {v['product_m2']:,.2f}㎡・期待 {v['expected_m2']:,.2f}㎡・差の絶対値 {v['abs_diff_m2']:,.2f}㎡）{prov}")

        if beam := v.get("beam_only"):
            print(f"  増打ちを分けた参考値（合否は変更なし） 本数 {beam['count_ok']}／{n}・"
                  f"端 {beam['ends_ok']}・面積 {beam['area_ok']}・計上 {beam['product_m2']:,.2f}㎡")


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
            has_beams = any("beam_only" in v for v in result.values())
            columns = ["増打ちを分けた本数", "梁のみの面積(㎡)", "梁のみの不一致項目"] if has_beams else []
            positions = ["基礎梁の始端差(mm)", "終端差(mm)", "通り直交差(mm)"] if "kisobari" in result else []
            w.writerow(["区分", "key", "期待の符号", "製品の符号", "製品の部材の数", "期待値(丸める前)", "製品", "落ちた関門", *columns, *positions])
            for cat, rows in detail.items():
                for r in rows:
                    beam = r.get("beam_only")
                    values = ([beam["members"], f"{beam['product_m2']:.3f}", "・".join(beam["failed"])]
                              if beam else [""] * len(columns))
                    if positions:
                        offsets = (beam or r).get("offset_mm", {})
                        values.extend(offsets.get(k, "") for k in ("start", "end", "across"))
                    w.writerow([cat, r["key"], r["expected_symbol"], r.get("product_symbol", ""), r["members"],
                                f"{r['expected_m2']:.3f}", f"{r['product_m2']:.3f}", "・".join(r["failed"]), *values])
        os.chmod(a.report, 0o600)
    return 0 if all(v.get("passed") for v in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
