"""意匠の平面図の壁の帯を、構造の部材の壁・人の答えの壁と図の座標で重ね、階ごとに
「構造で読めている／構造図にあるが部材になっていない／構造の壁に無い（意匠図にしか無い候補）」の長さを出す
（答えの棚の道具・2026-11-22・意匠図の段 A の 3 まとまり目。読むだけ・網なし・AI を使わない）。

入力:
- 意匠の帯: `arch_wall_pages.py` の出力（帯ごとの近くの文字の分け `near` つき・頁の通り芯の記号の位置 `grid`〈pt〉）
- 構造の部材の壁: 計算後の DB の写し（外していない WAL の足元の形 geometry・図の座標 m）
- 人の答えの壁: 軸組図を人が読んだ walls-*-elevations.json（通りと区間の名前）
- 図の座標の通り芯: 製品の取込の対応（`page_frames` の model_x・model_y・階ごと）。意匠図の頁の通り芯の記号の位置（pt）と
  名前で対にして、頁の pt → 図の座標 m を軸ごとの 1 次式で当てる（通り芯は構造と同じ名前・描き方の知識 43）。

数え方（物差しは引数で変えられる。岐阜の数字に合わせた値を入れない）:
- 帯は向き（v＝頁の縦＝図の y 方向に延びる）・位置 c（m）・区間 [a, b]（m）にする。同じ階の頁の重なり（詳細図の (1)(2)(3) の継ぎ目・
  一般図と詳細図）で 2 度数えないよう、長さを --cell-m の升に刻み、位置が --merge-m の中の升は 1 つにまとめる。
- 升ごとに: 同じ向きで、位置の差が --reach-m（既定 0.9m。外壁は柱の外面に合わせて通り芯から外に描かれるため）の中・区間の中（±--end-m）に外していない構造の部材の壁があれば「部材」、
  無くて人の答えの壁の区間があれば「答えだけ」、どちらも無ければ「構造に無い」。
- 近くの文字の分け（LGS の記号の近く・RC の注記の近く・種類不明）ごとに数える（`arch_wall_pages.py` の粗い分けのまま）。
- 面積は目安の上限: 長さ × 階高（次の階の高さとの差）× 2 面（開口・梁の下・腰壁の高さを引いていない）。最上階より上は面積を出さない。
- 逆向きの確かめ: 構造の部材の壁・人の答えの壁の長さのうち、意匠の帯が重なる割合（重ね方〈通り芯の当てはめ〉が合っているかの物差し）。

使い方（ホストの置き場を読むだけで置く・製品の page_frames を呼ぶので backend を /app に）:
  docker run --rm --network none --memory 3g --entrypoint python -v <作業ツリー>/backend:/app:ro \\
    -v <作業ツリー>/docs/verification/answer-shelf:/tool:ro -v ~/backups/formwork-cad/answer-shelf:/shelf:ro -v <出力>:/out \\
    <backend の image> /tool/arch_wall_overlap.py --arch /out/arch-pages.json --dump /shelf/snapshots/<案件>/<写し>.sql.gz \\
    --project <案件の id> --answers /shelf/answers/<案件> --pages 50-63 [--also 32-36] --out /out/overlap.json
出力: 要約（数だけ）を標準出力に、升の分けと頁の当てはめの全部を --out に（部材の位置を含むので repo の外へ）。
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parent))

FLOOR_OF_TITLE = re.compile(r"^(?:(\d+)階|(R)階|(屋根))")
NEAR_KINDS = ("lgs_label", "rc_note", "unknown")
CATEGORIES = ("member", "answer_only", "none")
# 壁種別記号（意匠図の凡例「L※ LGS壁（壁種別による）」）。語の後ろに付く書き方（「垂れ壁L5a」）も取る。
LGS_LABEL = re.compile(r"(?:^|[^A-Za-z0-9])L\d{1,2}[a-z]?$")
# 設備の基礎・架台・配管の立上り（元請の拾い方 ⑪ の設備基礎の群）。高さは「600x600xH600」「H=300」の H の数字
EQUIP_WORD = re.compile(r"設備基礎|機器基礎|架台|配管\s*立上")
EQUIP_HEAD = re.compile(r"基礎|架台|配管")       # 塊の頭になり得る語（「配管」「立上り」と 2 行に分けて書く）
HEIGHT_WORD = re.compile(r"[HＨ]\s*[=＝]?\s*(\d{2,4})(?!\d)")
# 「構造に無い」帯の仕分け。重なった升は前の物を先に取る（LGS を先に・RC の候補を短い切れ端より先に＝RC の側へ多めに倒す）
SORTS = ("lgs_label", "lgs_chain", "equipment", "rc_candidate", "short")


def floor_of_title(title: str | None) -> str | None:
    """図名の頭（「1階平面詳細図(1)」「R階平面詳細図(2)」「屋根平面図」）から構造の階の名前（1F・RF）"""
    m = FLOOR_OF_TITLE.match(str(title or "").strip())
    if not m:
        return None
    return f"{m.group(1)}F" if m.group(1) else "RF"


def fit_line(pairs):
    """[(頁の pt, 図の座標 m)] の最小二乗の 1 次式。2 点未満・同じ pt だけなら None。残差の最大（m）も返す"""
    if len(pairs) < 2:
        return None
    n = len(pairs)
    mx = sum(p for p, _ in pairs) / n
    my = sum(q for _, q in pairs) / n
    sxx = sum((p - mx) ** 2 for p, _ in pairs)
    if sxx <= 0:
        return None
    slope = sum((p - mx) * (q - my) for p, q in pairs) / sxx
    icpt = my - slope * mx
    resid = max(abs(slope * p + icpt - q) for p, q in pairs)
    return {"slope": slope, "intercept": icpt, "max_residual_m": round(resid, 3), "labels": n}


def page_fit(page_grid: dict, model_x: dict, model_y: dict) -> dict:
    """頁の通り芯の記号の位置（pt）と図の座標（m）を名前で対にして軸ごとに当てる。外れた名前も残す"""
    out = {}
    for axis, model in (("x", model_x), ("y", model_y)):
        names = sorted(set((page_grid or {}).get(axis) or {}) & set(model))
        out[axis] = fit_line([(page_grid[axis][n], model[n]) for n in names])
        out[f"{axis}_missing"] = sorted(set((page_grid or {}).get(axis) or {}) - set(model))
    return out


def band_segment(band: dict, size_pt, fit: dict) -> dict | None:
    """帯（頁の割合の箱）を図の座標の線分 {orient, c, a, b} に。v＝頁の縦＝図の y に延びる"""
    if not fit.get("x") or not fit.get("y") or not size_pt:
        return None
    x0, y0, x1, y1 = band["box"]
    fx, fy = fit["x"], fit["y"]
    mx0, mx1 = sorted((fx["slope"] * x0 * size_pt[0] + fx["intercept"], fx["slope"] * x1 * size_pt[0] + fx["intercept"]))
    my0, my1 = sorted((fy["slope"] * y0 * size_pt[1] + fy["intercept"], fy["slope"] * y1 * size_pt[1] + fy["intercept"]))
    if band.get("orient") == "v":
        return {"orient": "v", "c": (mx0 + mx1) / 2, "a": my0, "b": my1}
    return {"orient": "h", "c": (my0 + my1) / 2, "a": mx0, "b": mx1}


def wkb_polygon(hexstr: str | None):
    """PostGIS の WKB（16 進）の多角形の外周の点 [(x, y)]。読めなければ None"""
    if not hexstr or hexstr == "\\N":
        return None
    try:
        raw = bytes.fromhex(hexstr)
        end = "<" if raw[0] == 1 else ">"
        gtype = struct.unpack(end + "I", raw[1:5])[0]
        off = 5
        if gtype & 0x20000000:
            off += 4
        if gtype & 0xFF != 3:
            return None
        nrings = struct.unpack(end + "I", raw[off:off + 4])[0]
        off += 4
        if nrings < 1:
            return None
        npts = struct.unpack(end + "I", raw[off:off + 4])[0]
        off += 4
        dims = 3 if gtype & 0x80000000 else 2
        pts = []
        for _ in range(npts):
            vals = struct.unpack(end + "d" * dims, raw[off:off + 8 * dims])
            off += 8 * dims
            pts.append((vals[0], vals[1]))
        return pts
    except (ValueError, struct.error, IndexError):
        return None


def member_segment(points) -> dict | None:
    """壁の足元の形（軸に沿った長方形）を線分に。長い辺の向きを壁の向きにする（斜めの壁は外す）"""
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    dx, dy = max(xs) - min(xs), max(ys) - min(ys)
    if max(dx, dy) <= 0:
        return None
    if dy >= dx:
        return {"orient": "v", "c": (min(xs) + max(xs)) / 2, "a": min(ys), "b": max(ys), "thick": dx}
    return {"orient": "h", "c": (min(ys) + max(ys)) / 2, "a": min(xs), "b": max(xs), "thick": dy}


LINE_OFFSET = re.compile(r"^([A-Za-z]+\d+[a-z]?)([+-]\d+)?$")


def answer_segments(answer: dict, model_x: dict, model_y: dict):
    """人の答えの壁（通り・区間の名前）を線分に。名前が図の座標に無い区間は unmatched に残す"""
    segs, unmatched = [], []
    for wall in answer.get("walls") or []:
        m = LINE_OFFSET.match(str(wall.get("line") or ""))
        name, shift = (m.group(1), float(m.group(2) or 0) / 1000.0) if m else (None, 0.0)
        if name in model_y:
            orient, c, along = "h", model_y[name] + shift, model_x
        elif name in model_x:
            orient, c, along = "v", model_x[name] + shift, model_y
        else:
            unmatched.append({"line": wall.get("line"), "bays": wall.get("bays"), "why": "line"})
            continue
        for bay in wall.get("bays") or []:
            ends = str(bay).split("-")
            if len(ends) != 2 or ends[0] not in along or ends[1] not in along:
                unmatched.append({"line": wall.get("line"), "bays": [bay], "why": "bay"})
                continue
            a, b = sorted((along[ends[0]], along[ends[1]]))
            segs.append({"orient": orient, "c": c, "a": a, "b": b, "kind": wall.get("kind"),
                         "partial": bool(wall.get("partial_mm")), "doubtful": wall.get("confidence") == "要確認",
                         "line": wall.get("line"), "bay": bay})
    return segs, unmatched


def covers(segs, orient: str, c: float, s: float, reach: float, end: float) -> bool:
    return any(g["orient"] == orient and abs(g["c"] - c) <= reach and g["a"] - end <= s <= g["b"] + end for g in segs)


def equip_label_blocks(words, lines: float = 2.5) -> list:
    """設備の語の頭（EQUIP_HEAD）ごとに、その語と、下 lines 行の中で横に重なる語（仕様の行「600x600xH600」・2 行目の「立上り」）を
    1 つの塊の文にし、塊が設備の語（EQUIP_WORD）になる物だけを返す。
    words は頁の割合の箱つきの語（製品の document_words の形）。[(文, 語の中心)] を返す"""
    boxes = []
    for word in words or []:
        text, box = str(word.get("text") or "").strip(), word.get("bbox_2d")
        if text and isinstance(box, (list, tuple)) and len(box) == 4:
            boxes.append((text, [float(v) for v in box]))
    out = []
    order = sorted(range(len(boxes)), key=lambda k: (boxes[k][1][1], boxes[k][1][0]))
    for i, (text, (x0, y0, x1, y1)) in enumerate(boxes):
        if not EQUIP_HEAD.search(text):
            continue
        h, w = max(y1 - y0, 1e-9), x1 - x0
        parts = [text]
        for k in order:
            other, (u0, v0, u1, v1) = boxes[k]
            cy = (v0 + v1) / 2
            if k != i and y1 <= cy <= y1 + lines * h and u0 <= x1 + w / 2 and u1 >= x0 - w / 2:
                parts.append(other)
        block = " ".join(parts)
        if EQUIP_WORD.search(block):
            out.append((block, ((x0 + x1) / 2, (y0 + y1) / 2)))
    return out


def _groups(n: int, linked) -> list[int]:
    """i と j がつながる（linked(i, j)）物を 1 つの組にした、帯ごとの組の頭"""
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            if linked(i, j):
                parent[find(i)] = find(j)
    return [find(i) for i in range(n)]


def _rect(band: dict):
    """帯の図の座標の長方形（x0, y0, x1, y1）。厚さが無ければ 0.2m"""
    half = float(band.get("thickness_mm") or 200.0) / 2000.0
    if band["orient"] == "v":
        return band["c"] - half, band["a"], band["c"] + half, band["b"]
    return band["a"], band["c"] - half, band["b"], band["c"] + half


def _touch(r, q, touch: float) -> bool:
    return r[0] - touch <= q[2] and q[0] - touch <= r[2] and r[1] - touch <= q[3] and q[1] - touch <= r[3]


def sort_bands(bands: list, align: float, gap: float, touch: float, short: float) -> list:
    """帯ごとに仕分けを書く（band["sort"]・設備の時は band["equip_h_mm"]）。読むのは帯の向き・位置・区間・厚さ・近くの語だけ:
    - lgs_label: LGS の記号の近く（arch_wall_pages.py の分けのまま）
    - lgs_chain: 同じ線（位置の差 align の中）の上で、記号の付いた帯と、間 gap 以下（戸の幅）でつながる帯（記号の無い LGS の続き）
    - equipment: 残りの帯が触れ合う組（touch の中）のどれかの近くに設備の基礎・架台・配管の立上りの語がある。高さは組の設備の
      注記の塊（equip_label_blocks）の H の数字の大きい方（脇の建具・パネルの H は使わない）
    - short: 残りで長さ short 未満（戸の枠・袖・便所の間仕切など。RC の短い袖壁も入り得る）
    - rc_candidate: 残り全部（意匠図にしか無い RC の壁の候補。種類は言い切らない）"""
    n = len(bands)
    chain = _groups(n, lambda i, j: bands[i]["orient"] == bands[j]["orient"]
                    and abs(bands[i]["c"] - bands[j]["c"]) <= align
                    and max(bands[i]["a"], bands[j]["a"]) - min(bands[i]["b"], bands[j]["b"]) <= gap)
    labelled = {chain[i] for i in range(n) if bands[i].get("near") == "lgs_label"}
    for i, band in enumerate(bands):
        band.pop("equip_h_mm", None)
        band["sort"] = ("lgs_label" if band.get("near") == "lgs_label"
                        else "lgs_chain" if chain[i] in labelled else None)
    rest = [i for i in range(n) if bands[i]["sort"] is None]
    rects = {i: _rect(bands[i]) for i in rest}
    heads = _groups(len(rest), lambda p, q: _touch(rects[rest[p]], rects[rest[q]], touch))
    words = collections.defaultdict(list)
    for p, i in enumerate(rest):
        words[heads[p]].extend(str(w) for w in bands[i].get("words") or [])
    for p, i in enumerate(rest):
        group = words[heads[p]]
        if any(EQUIP_WORD.search(w) for w in group):
            heights = [float(m.group(1)) for w in group if EQUIP_WORD.search(w) for m in HEIGHT_WORD.finditer(w)]
            bands[i]["sort"] = "equipment"
            bands[i]["equip_h_mm"] = max(heights) if heights else None
        else:
            bands[i]["sort"] = "short" if bands[i]["b"] - bands[i]["a"] < short else "rc_candidate"
    return bands


def cells_of(bands, cell: float, merge: float) -> dict:
    """帯の線分を升に刻み、位置が merge の中の升を 1 つにまとめる。升 → {near の集合, 頁の集合, 厚さ}"""
    cells: dict = {}
    index: dict = collections.defaultdict(list)          # (orient, 区間の升) → [位置]
    for band in bands:
        k0, k1 = int(band["a"] // cell), int(band["b"] // cell)
        for k in range(k0, k1 + 1):
            mid = (k + 0.5) * cell
            if not band["a"] <= mid <= band["b"]:
                continue
            found = next((c for c in index[(band["orient"], k)] if abs(c - band["c"]) <= merge), None)
            if found is None:
                found = band["c"]
                index[(band["orient"], k)].append(found)
                cells[(band["orient"], found, k)] = {"near": set(), "pages": set(), "thickness": set(), "sort": set(),
                                                     "equip_h_mm": set()}
            entry = cells[(band["orient"], found, k)]
            entry["near"].add(band.get("near") or "unknown")
            if band.get("sort"):
                entry["sort"].add(band["sort"])
            if band.get("equip_h_mm"):
                entry["equip_h_mm"].add(band["equip_h_mm"])
            entry["pages"].add(band.get("page"))
            if band.get("thickness_mm") is not None:
                entry["thickness"].add(band["thickness_mm"])
    return cells


def near_of(nears: set) -> str:
    """重なった頁で分けが違う升は、LGS の記号 → RC の注記 → 種類不明の順に取る（arch_wall_pages.py と同じ順）"""
    return next((k for k in NEAR_KINDS if k in nears), "unknown")


def classify(cells: dict, members, answers, cell: float, reach: float, end: float) -> dict:
    """升を「部材／答えだけ／構造に無い」×近くの文字の分けで数える（長さ m）"""
    out = {f"{n}:{c}": 0.0 for n in NEAR_KINDS for c in CATEGORIES}
    rows = []
    for (orient, c, k), entry in cells.items():
        s = (k + 0.5) * cell
        cat = ("member" if covers(members, orient, c, s, reach, end)
               else "answer_only" if covers(answers, orient, c, s, reach, end) else "none")
        near = near_of(entry["near"])
        out[f"{near}:{cat}"] += cell
        sort = next((k for k in SORTS if k in entry.get("sort", ())), None)
        rows.append({"orient": orient, "c": round(c, 3), "s": round(s, 3), "near": near, "cat": cat, "sort": sort,
                     "equip_h_mm": max(entry.get("equip_h_mm") or [0]) or None,
                     "pages": sorted(p for p in entry["pages"] if p is not None),
                     "thickness": sorted(entry["thickness"])})
    return {"lengths_m": {k: round(v, 1) for k, v in out.items()}, "cells": rows}


def sorted_none(rows: list, cell: float, story_h) -> tuple[dict, dict]:
    """「構造に無い」で LGS の記号の近くでない升を仕分けごとの長さ（m）に。面積は RC の候補が上限（長さ × 階高 × 2 面）、
    設備は語の高さ × 2 面（高さの無い分は長さで残す）。LGS の続きと短い切れ端は面積を出さない（RC と言えない）"""
    lengths = {k: 0.0 for k in SORTS if k != "lgs_label"}
    equip_area = equip_no_h = 0.0
    for row in rows:
        if row["cat"] != "none" or row["near"] == "lgs_label":
            continue
        sort = row.get("sort") if row.get("sort") in lengths else "rc_candidate"
        lengths[sort] += cell
        if sort == "equipment":
            if row.get("equip_h_mm"):
                equip_area += cell * row["equip_h_mm"] / 1000.0 * 2
            else:
                equip_no_h += cell
    area = {"rc_candidate_upper": round(lengths["rc_candidate"] * story_h * 2, 1) if story_h else None,
            "equipment": round(equip_area, 1), "equipment_no_height_m": round(equip_no_h, 1)}
    return {k: round(v, 1) for k, v in lengths.items()}, area


def reverse_cover(segs, cells: dict, cell: float, reach: float) -> dict:
    """構造の壁（部材・答え）の長さのうち、意匠の帯の升が重なる長さ（重ね方の物差し）"""
    by_orient = collections.defaultdict(list)
    for (orient, c, k) in cells:
        by_orient[orient].append((c, k))
    total = covered = 0.0
    for g in segs:
        length = g["b"] - g["a"]
        if length <= 0:
            continue
        total += length
        ks = {k for c, k in by_orient[g["orient"]] if abs(c - g["c"]) <= reach and g["a"] <= (k + 0.5) * cell <= g["b"]}
        covered += min(length, len(ks) * cell)
    return {"length_m": round(total, 1), "covered_m": round(covered, 1),
            "share": round(covered / total, 3) if total else None}


def pages_of(text: str):
    out = []
    for part in (text or "").split(","):
        if part:
            lo, _, hi = part.partition("-")
            out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def model_grid(frames: list, floor_id: str):
    """階の取込の対応（import_grid）の通り芯の図の座標を名前ごとに集め、中央値を取る"""
    xs, ys = collections.defaultdict(list), collections.defaultdict(list)
    for frame in frames:
        if frame.get("source") != "import_grid" or frame.get("floor_id") != floor_id:
            continue
        for name, value in (frame.get("model_x") or {}).items():
            xs[name].append(value)
        for name, value in (frame.get("model_y") or {}).items():
            ys[name].append(value)
    med = lambda v: sorted(v)[len(v) // 2]  # noqa: E731
    return {n: med(v) for n, v in xs.items()}, {n: med(v) for n, v in ys.items()}


def floor_table(name, arch_pages, story_h, members, answers, args) -> dict:
    bands = []
    for page_no, page in arch_pages:
        for band in page["result"].get("bands") or []:
            seg = band_segment(band, page["result"].get("size_pt"), page["fit"])
            if seg:
                seg.update(near=band.get("near"), page=page_no, thickness_mm=band.get("thickness_mm"),
                           words=band.get("words") or [])
                bands.append(seg)
    sort_bands(bands, args.merge_m, args.gap_m, args.touch_m, args.short_m)
    cells = cells_of(bands, args.cell_m, args.merge_m)
    res = classify(cells, members, answers, args.cell_m, args.reach_m, args.end_m)
    none_sorted_m, none_sorted_area = sorted_none(res["cells"], args.cell_m, story_h)
    lengths = res["lengths_m"]
    total = {c: round(sum(lengths[f"{n}:{c}"] for n in NEAR_KINDS), 1) for c in CATEGORIES}
    not_lgs = {c: round(lengths[f"rc_note:{c}"] + lengths[f"unknown:{c}"], 1) for c in CATEGORIES}
    area = (lambda m: round(m * story_h * 2, 1)) if story_h else (lambda m: None)
    sensitivity = {}
    for reach in [float(v) for v in str(getattr(args, "reach_list", "") or "").split(",") if v]:
        part = classify(cells, members, answers, args.cell_m, reach, args.end_m)["lengths_m"]
        sensitivity[str(reach)] = {c: round(part[f"rc_note:{c}"] + part[f"unknown:{c}"], 1) for c in CATEGORIES}
    return {"floor": name, "story_height_m": story_h, "reach_m": args.reach_m, "sensitivity_not_lgs_m": sensitivity, "pages": [p for p, _ in arch_pages],
            "band_length_m": round(sum(b["b"] - b["a"] for b in bands), 1), "cell_length_m": round(len(cells) * args.cell_m, 1),
            "lengths_m": lengths, "total_m": total, "not_lgs_m": not_lgs,
            "none_sorted_m": none_sorted_m, "none_sorted_area_m2": none_sorted_area,
            "not_lgs_area_upper_m2": {c: area(v) for c, v in not_lgs.items()},
            "members": {"count": len(members), "length_m": round(sum(g["b"] - g["a"] for g in members), 1)},
            "answers": {"count": len(answers), "length_m": round(sum(g["b"] - g["a"] for g in answers), 1),
                        "partial": sum(1 for g in answers if g["partial"]), "doubtful": sum(1 for g in answers if g["doubtful"])},
            "reverse": {"members": reverse_cover(members, cells, args.cell_m, args.reach_m),
                        "answers": reverse_cover(answers, cells, args.cell_m, args.reach_m)},
            "cells": res["cells"], "member_segments": members, "answer_segments": answers,
            "band_segments": bands}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arch", required=True)
    parser.add_argument("--dump", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--answers", required=True, help="walls-<n>f-elevations.json の置き場")
    parser.add_argument("--pages", default="50-63", help="主に数える意匠の頁")
    parser.add_argument("--also", default="", help="別に数えて並べる頁（一般の平面図など）")
    parser.add_argument("--cell-m", type=float, default=0.1)
    parser.add_argument("--merge-m", type=float, default=0.3)
    parser.add_argument("--reach-m", type=float, default=0.9,
                        help="帯と構造の壁の位置の差の許し。外壁は柱の外面に合わせて通り芯から 0.5m 前後外に描かれる（描き方の知識 45）")
    parser.add_argument("--reach-list", default="0.3,0.6,0.9,1.2", help="許しを変えた時の感度（長さだけ）")
    parser.add_argument("--end-m", type=float, default=0.3)
    parser.add_argument("--gap-m", type=float, default=2.0,
                        help="同じ線の上で LGS の記号の付いた帯の続きとみなす間（戸・両開きの戸の幅まで）")
    parser.add_argument("--touch-m", type=float, default=0.3, help="設備の基礎の組を作る時に触れ合うとみなす隙間")
    parser.add_argument("--short-m", type=float, default=1.0, help="これより短い帯は短い切れ端（戸の枠・袖・間仕切）")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    from src.services.page_frames import page_frames
    from wall_build_check import frame_rows, read_dump

    data = read_dump(Path(args.dump), args.project)
    floors = {f["name"]: f for f in data["floors"]}
    elev = sorted((float(f["elevation"]), f["name"]) for f in data["floors"])
    story = {name: (elev[i + 1][0] - e if i + 1 < len(elev) else None) for i, (e, name) in enumerate(elev)}
    frames = [fr for pages in page_frames(frame_rows(data["members"])).values() for fr in pages.values()]
    walls_by_floor = collections.defaultdict(list)
    for m in data["members"]:
        if m["type"] == "WAL" and m.get("is_deleted") != "t":
            seg = member_segment(wkb_polygon(m.get("geometry")))
            if seg:
                walls_by_floor[m["floor_id"]].append(seg)
    arch = json.loads(Path(args.arch).read_text(encoding="utf-8"))["pages"]
    out = {"args": vars(args), "sets": {}}
    for set_name, spec in (("main", args.pages), ("also", args.also)):
        groups = collections.defaultdict(list)
        skipped = []
        for page_no in pages_of(spec):
            page = arch.get(str(page_no))
            name = floor_of_title((page or {}).get("title"))
            if not page or page.get("status") != "ok" or name not in floors:
                skipped.append({"page": page_no, "status": (page or {}).get("status"), "floor": name})
                continue
            groups[name].append((page_no, page))
        tables = []
        for name in sorted(groups, key=lambda n: float(floors[n]["elevation"])):
            floor = floors[name]
            mx, my = model_grid(frames, floor["id"])
            for page_no, page in groups[name]:
                page["fit"] = page_fit(page["result"].get("grid") or {}, mx, my)
            answer_path = Path(args.answers) / f"walls-{name.lower()}-elevations.json"
            answer = json.loads(answer_path.read_text(encoding="utf-8")) if answer_path.exists() else {}
            answers, unmatched = answer_segments(answer, mx, my)
            table = floor_table(name, groups[name], story.get(name), walls_by_floor[floor["id"]], answers, args)
            table["answers"]["unmatched"] = unmatched
            table["fits"] = {p: {k: v for k, v in page["fit"].items()} for p, page in groups[name]}
            tables.append(table)
            fit_resid = max((f[a]["max_residual_m"] for f in table["fits"].values() for a in ("x", "y") if f.get(a)), default=None)
            print(set_name, name, "pages", table["pages"], "fit_resid_m", fit_resid,
                  "not_lgs_m", table["not_lgs_m"], "lgs_m", {c: table["lengths_m"][f"lgs_label:{c}"] for c in CATEGORIES},
                  "area_upper", table["not_lgs_area_upper_m2"], "none_sorted_m", table["none_sorted_m"],
                  "none_sorted_area", table["none_sorted_area_m2"], "members", table["members"], "answers",
                  {k: v for k, v in table["answers"].items() if k != "unmatched"}, "unmatched", len(unmatched),
                  "reverse", {k: v["share"] for k, v in table["reverse"].items()}, flush=True)
        out["sets"][set_name] = {"tables": tables, "skipped": skipped}
        print(set_name, "skipped", skipped, flush=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, default=lambda o: sorted(o) if isinstance(o, set) else str(o)),
                              encoding="utf-8")


if __name__ == "__main__":
    main()
