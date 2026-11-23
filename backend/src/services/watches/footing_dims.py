"""見張り「独立基礎の縦横と伏図の寸法線」（2026-11-24・決定 16・反省の台帳 45・描き方の知識 52）。

独立基礎の縦横は、伏図の絵の脇の寸法線に通り芯からの 2 つの数（「580+220」「620+980」「800+800」）で書き、符号の脇の
注記（「F2 -900 450」）には書かない。取込の AI は縦長の独立基礎を正方形（1.6×1.6）と読み、読取確認でも見張りでも印が
付かなかった（照合用の小さな案件で 13 個・独立基礎 +9.36㎡）。

読み（図面の文字だけ・AI を使わない）: 伏図の頁の数の語のうち、同じ線の上に隣り合う 2 つの数 a・b の組を寸法線の
区間とみる。2 つの語の中心の間隔は、縮尺 s で (a + b) / 2 × s になる。頁の組の s の最頻値を頁の縮尺とし、合う組だけを
残す（寸法線でない数の並び・別の縮尺の断面の図の数を外す）。向き（文字の縦横）は使わない（線の上の並びで決める）。
見張り: 取込の頁の箱（source_bbox）の中心を寸法線の区間が挟み、線が基礎の近くにある横と縦の組から、線が四角の外に
ある組合せの一番大きい四角を選ぶ（_found）。組の和を寸法線の縦横とし、読んだ縦横と違う独立基礎を階ごとに 1 つの問いにする（量は側面の周長の差 ×
高さ。読みが大きい時は数えすぎの側）。
答え「直す」（推奨・両方の向きが読め、頁の向きと部材の向きの対応が分かる時だけ）: 見張りの直す口（api/watch.py・
部材の更新の決まった道・取り消せる）で、幅・奥行を寸法線の値にする。位置（中心）は動かさない（片寄りは読取確認で直す）。
寸法線が 1 つの向きしか読めない基礎は比べない（確かめた項目に数を出す）。
見張りは数量の列を書き換えない。顧客・案件の符号や座標に合わせた閾値は持たない（決定 2）。
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from typing import Any

from .core import Option, Suspicion, fingerprint_of

KIND = "footing_dims"
LABEL = "独立基礎の縦横と伏図の寸法線"
KEY_PREFIX = f"{KIND}:"
MAX_LISTED = 8

# ---- 読み（図面の文字の記録・drawing_words の伏図の頁） ----
# 読んだ印（記録の dim_pairs_reader。無い記録は、図面の文字を読み直すと組が入る。版は上げない）
DIM_PAIRS_READER = 1
_NUMBER = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d{2,5})$")
MIN_PART_MM = 50          # 寸法の数とみる下限（これより小さい数は記号の番号などと区別できない）
MAX_PART_MM = 30000       # 縮尺を決める組に使う上限（通り芯の間の寸法も縮尺の票にする）
MAX_PAIR_MM = 6000        # 残す組の和の上限（独立基礎の大きさの範囲。通り芯の間の寸法は残さない）
LINE_TOLERANCE = 0.35     # 同じ線とみる、線に直交する向きのずれ（語の太さの倍数）
SCALE_BIN = 0.025         # 縮尺の票の箱の幅（log10。約 6%）
SCALE_TOLERANCE = 0.06    # 頁の縮尺と組の縮尺の違いの許し（6%）
MIN_SCALE_VOTES = 3       # 頁の縮尺を決めるのに要る組の数
MAX_DIM_PAIRS = 600       # 頁ごとに残す組の数の上限（超えた数は dim_pairs_omitted に残す）

# ---- 見張り ----
MIN_FOOTING_MM = 500      # 独立基礎の縦横とみる組の和の下限（梁の幅の寸法と取り違えない）
REACH_MM = 1500           # 寸法線が基礎の縁から離れてよい距離
SPLIT_MARGIN_MM = 300     # 2 つの数の境目（通り芯）と頁の箱の中心の離れの許し（箱の中心は通り芯の交点か基礎の中心で、
                          # 片寄った基礎の中心と通り芯の差はこの程度。遠い寸法の組と取り違えない）
MAX_ASPECT = 3.0          # 独立基礎の縦横の比の上限（これより細長い四角は、床・ピットなど別の物の寸法との組合せ）
SAME_MM = 50              # 読んだ縦横と寸法線が同じとみる差（これ以下の違いは、読みの違いとして聞かない）


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _tokens(words: list[dict[str, Any]]) -> list[tuple[float, float, float, float, float]]:
    """数の語 → (値 mm, 中心 x, 中心 y, 幅, 高さ)（頁に対する割合）"""
    out = []
    for word in words or []:
        box = word.get("bbox_2d")
        text = _norm(word.get("text"))
        if not (isinstance(box, (list, tuple)) and len(box) == 4) or not _NUMBER.match(text):
            continue
        value = float(text.replace(",", ""))
        if not MIN_PART_MM <= value <= MAX_PART_MM:
            continue
        x0, y0, x1, y1 = (float(v) for v in box)
        if x1 <= x0 or y1 <= y0:
            continue
        out.append((value, (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0))
    return out


def _lines(tokens, axis: str) -> list[list[tuple]]:
    """同じ線の上の語の並び（axis "x": 横の線・中心 y がそろう語を x の順に。"y": 縦の線）"""
    along, across, thick = (1, 2, 4) if axis == "x" else (2, 1, 3)
    ordered = sorted(tokens, key=lambda t: t[across])
    groups: list[list[tuple]] = []
    for token in ordered:
        if groups:
            last = groups[-1][-1]
            if token[across] - last[across] <= LINE_TOLERANCE * min(token[thick], last[thick]):
                groups[-1].append(token)
                continue
        groups.append([token])
    return [sorted(group, key=lambda t: t[along]) for group in groups if len(group) > 1]


def _scale(pairs: list[tuple[float, tuple, tuple]]) -> float | None:
    """組の縮尺（頁の割合 / mm）の最頻値。票が足りなければ None"""
    votes = defaultdict(list)
    for s, _a, _b in pairs:
        if s > 0:
            votes[round(math.log10(s) / SCALE_BIN)].append(s)
    if not votes:
        return None
    best = max(votes, key=lambda k: (len(votes[k]) + len(votes.get(k - 1, ())) / 2 + len(votes.get(k + 1, ())) / 2,
                                     -k))
    near = sorted(s for k in (best - 1, best, best + 1) for s in votes.get(k, ()))
    center = 10 ** (best * SCALE_BIN)
    near = [s for s in near if abs(s / center - 1) <= SCALE_TOLERANCE]
    if len(near) < MIN_SCALE_VOTES:
        return None
    return near[len(near) // 2]


def dimension_pairs(words: list[dict[str, Any]]) -> dict[str, Any]:
    """伏図の頁の寸法線の 2 つの数の組（記録に残す形）。

    {"dim_scale": {"x": s, "y": s}, "dim_pairs": [[向き, a, b, 区間の始め, 区間の終わり, 線の位置], ...]}。
    向き "x" は横の寸法線（区間は x・線の位置は y）。値は mm、位置は頁に対する割合。読めない頁は {}"""
    tokens = _tokens(words)
    out: dict[str, Any] = {}
    scales: dict[str, float] = {}
    kept: list[list[Any]] = []
    for axis in ("x", "y"):
        along = 1 if axis == "x" else 2
        across = 2 if axis == "x" else 1
        candidates = []
        for line in _lines(tokens, axis):
            for a, b in zip(line, line[1:]):
                spacing = b[along] - a[along]
                if spacing > 0:
                    candidates.append((spacing / ((a[0] + b[0]) / 2), a, b))
        scale = _scale(candidates)
        if scale is None:
            continue
        scales[axis] = round(scale, 9)
        for s, a, b in candidates:
            if abs(s / scale - 1) > SCALE_TOLERANCE or a[0] + b[0] > MAX_PAIR_MM:
                continue
            start = a[along] - a[0] / 2 * scale
            end = b[along] + b[0] / 2 * scale
            kept.append([axis, int(a[0]), int(b[0]), round(start, 5), round(end, 5),
                         round((a[across] + b[across]) / 2, 5)])
    if scales:
        out["dim_scale"] = scales
    if kept:
        out["dim_pairs"] = kept[:MAX_DIM_PAIRS]
        if len(kept) > MAX_DIM_PAIRS:
            out["dim_pairs_omitted"] = len(kept) - MAX_DIM_PAIRS   # 黙って捨てない（見張りが確かめた項目に出す）
    return out


def dim_pairs_stale(record: dict[str, Any]) -> bool:
    """記録が寸法線の組を読む前の物か（2026-11-24 決定 16）。読み直しの合図と全部を読む仕事が読み直す（AI を使わない）"""
    return record.get("dim_pairs_reader") != DIM_PAIRS_READER


# ---- 見張り ----

def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _center(box) -> tuple[float, float] | None:
    if not (isinstance(box, (list, tuple)) and len(box) == 4):
        return None
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    return (x0 + x1) / 2, (y0 + y1) / 2


def _candidates(pairs: list, scale: dict, center: tuple[float, float], size_mm: float, axis: str) -> list[list]:
    """2 つの数の境目（通り芯）が頁の箱の中心の近くにあり、線が基礎の近くにある組（向き axis）"""
    other = "y" if axis == "x" else "x"
    s, t = scale.get(axis), scale.get(other)
    if not s or not t:
        return []
    c_along, c_across = (center[0], center[1]) if axis == "x" else (center[1], center[0])
    reach = (size_mm / 2 + REACH_MM) * t
    out = []
    for pair in pairs:
        if not (isinstance(pair, (list, tuple)) and len(pair) == 6) or pair[0] != axis:
            continue
        a, b, start, end, line = pair[1:]
        if a + b < MIN_FOOTING_MM:
            continue
        if abs(float(start) + float(a) * s - c_along) > SPLIT_MARGIN_MM * s:
            continue
        if abs(float(line) - c_across) > reach:
            continue
        out.append(pair)
    return out


def _found(pairs: list, scale: dict, center: tuple[float, float], size_mm: float) -> dict[str, tuple[int, list]]:
    """独立基礎の横と縦の寸法線の組 → {"x": (和 mm, 組), "y": (和 mm, 組)}。2 つの向きがそろわなければ {}。

    寸法線は測る物の外に引く。横の組の区間と縦の組の区間で四角を作り、横の線が四角の縦の外・縦の線が四角の横の外に
    ある組合せだけを残す（独立基礎の上の柱の台の寸法線は、独立基礎の四角の内側に線が来るので外れる）。縦横の比が
    MAX_ASPECT を超える四角（床・ピットの寸法との組合せ）も外す。残った中で
    一番大きい四角を独立基礎とする（台や梁の幅の寸法は基礎より小さい）。同じ大きさなら線が中心に近い方"""
    xs = _candidates(pairs, scale, center, size_mm, "x")
    ys = _candidates(pairs, scale, center, size_mm, "y")
    best = None
    for px in xs:
        for py in ys:
            x0, x1, line_x = float(px[3]), float(px[4]), float(px[5])   # 横の区間・横の線の y
            y0, y1, line_y = float(py[3]), float(py[4]), float(py[5])   # 縦の区間・縦の線の x
            if y0 <= line_x <= y1 or x0 <= line_y <= x1:
                continue
            sx_mm, sy_mm = int(px[1]) + int(px[2]), int(py[1]) + int(py[2])
            if max(sx_mm, sy_mm) > MAX_ASPECT * min(sx_mm, sy_mm):
                continue
            area = sx_mm * sy_mm
            gap = abs(line_x - center[1]) / scale["y"] + abs(line_y - center[0]) / scale["x"]
            key = (area, -gap)
            if best is None or key > best[0]:
                best = (key, px, py)
    if best is None:
        return {}
    _key, px, py = best
    return {"x": (int(px[1]) + int(px[2]), px), "y": (int(py[1]) + int(py[2]), py)}


def _orientation(items: list[tuple[dict, tuple[float, float]]], scale: dict) -> str | None:
    """頁の横が部材の幅（X）の向きか。"same"（横 = X）・"swapped"（横 = Y）・None（決まらない）。

    基礎どうしの位置の差の大きさ（m）を、頁の差（寸法線の縮尺で m に直す）と、向きをそのまま・入れ替えての 2 通りで
    比べ、食い違いの小さい方にする（片方が他方の 1/4 未満の時だけ決める）"""
    sx, sy = scale.get("x"), scale.get("y")
    if not sx or not sy or len(items) < 2:
        return None
    same = swapped = 0.0
    for i, (m1, c1) in enumerate(items):
        for m2, c2 in items[i + 1:]:
            dx = abs(float(m2["pos_x"]) - float(m1["pos_x"]))
            dy = abs(float(m2["pos_y"]) - float(m1["pos_y"]))
            px, py = abs(c2[0] - c1[0]) / sx / 1000, abs(c2[1] - c1[1]) / sy / 1000
            same += (dx - px) ** 2 + (dy - py) ** 2
            swapped += (dx - py) ** 2 + (dy - px) ** 2
    if same < swapped / 4:
        return "same"
    if swapped < same / 4:
        return "swapped"
    return None


def _mm(value: float) -> str:
    return f"{value:,.0f}"


def footing_dims(members: list[dict], floors: list[dict], drawings: list[dict], records: dict[str, dict]
                 ) -> tuple[list[Suspicion], list[dict]]:
    """読んだ縦横が伏図の寸法線と違う独立基礎を、階ごとに 1 つの問いにする。→ (疑い, 確かめた項目)"""
    names = {str(f["id"]): str(f.get("name") or "階") for f in floors}
    elevation = {str(f["id"]): float(_number(f.get("elevation")) or 0.0) for f in floors}
    filenames = {str(d.get("id")): str(d.get("filename") or "図面") for d in drawings}
    footings = [m for m in members if m.get("type") == "FND"
                and str(m.get("location_type") or "") != "EQUIPMENT_FOUNDATION"
                and str(m.get("floor_id")) in names]
    if not footings:
        return [], [dict(watch=KIND, label=LABEL, target="案件", result="ok", detail="独立基礎はありません")]
    old_drawings: set[str] = set()
    no_source = no_lines = 0
    by_page: dict[tuple[str, int], list[tuple[dict, tuple[float, float]]]] = defaultdict(list)
    for member in footings:
        drawing_id, page = str(member.get("source_drawing_id") or ""), member.get("source_page")
        center = _center(member.get("source_bbox"))
        record = records.get(drawing_id)
        if not drawing_id or page is None or center is None or record is None:
            no_source += 1
            continue
        if dim_pairs_stale(record):
            old_drawings.add(drawing_id)
            continue
        by_page[(drawing_id, int(page))].append((member, center))

    rows_by_floor: dict[str, list[dict]] = defaultdict(list)
    omitted_pages: list[str] = []
    for (drawing_id, page), items in sorted(by_page.items()):
        entry = ((records.get(drawing_id) or {}).get("pages") or {}).get(str(page)) or {}
        pairs, scale = entry.get("dim_pairs") or [], entry.get("dim_scale") or {}
        if entry.get("dim_pairs_omitted"):
            omitted_pages.append(f"{filenames.get(drawing_id, '図面')} の {page} 頁（{entry['dim_pairs_omitted']} 組）")
        if not pairs or not scale:
            no_lines += len(items)
            continue
        turn = _orientation(items, scale)
        for member, center in items:
            w, d, h = (_number(member.get(k)) for k in ("width", "depth", "height"))
            if not w or not d or w <= 0 or d <= 0:
                no_lines += 1        # 寸法の無い基礎は読取確認の「入力不足」が聞く
                continue
            wmm, dmm = w * 1000, d * 1000
            found = _found(pairs, scale, center, max(wmm, dmm))
            if not found:
                no_lines += 1
                continue
            values = sorted(v for v, _p in found.values())
            if all(abs(v - r) <= SAME_MM for v, r in zip(values, sorted((wmm, dmm)))):
                continue
            row = {"member": member, "found": found, "height": h or 0.0, "turn": turn,
                   "drawing": filenames.get(drawing_id, "図面"), "page": page}
            rows_by_floor[str(member.get("floor_id"))].append(row)

    skipped = []
    if old_drawings:
        skipped.append(f"寸法線の組を読む前の図面の記録 {len(old_drawings)} 件の独立基礎は比べていません（図面の文字を読み直すと比べます）")
    if no_source:
        skipped.append(f"取込の頁の位置が無い独立基礎 {no_source} 個は比べていません（人が足した基礎など）")
    if no_lines:
        skipped.append(f"脇に寸法線の 2 つの数の組が読めない独立基礎 {no_lines} 個は比べていません")
    if omitted_pages:
        skipped.append("寸法線の組が多く、一部を残していない頁: " + "・".join(omitted_pages[:4]))
    suspicions, checks = [], []
    for floor_id in sorted(rows_by_floor, key=lambda fid: (elevation[fid], names[fid], fid)):
        rows = rows_by_floor[floor_id]
        floor_name = names[floor_id]
        under = over = 0.0
        plan, by_text = [], defaultdict(int)
        fixable = True
        for row in sorted(rows, key=lambda r: str(r["member"].get("id"))):
            member, found, h = row["member"], row["found"], row["height"]
            w, d = float(member["width"]) * 1000, float(member["depth"]) * 1000
            shown = "・".join(f"「{p[1]}+{p[2]}」" for _v, p in found.values())
            name = str(member.get("name") or "独立基礎")
            if row["turn"] is not None:
                ex, ey = found["x"][0], found["y"][0]
                to_w, to_d = (ex, ey) if row["turn"] == "same" else (ey, ex)
                delta = 2 * ((to_w + to_d) - (w + d)) / 1000 * h
                plan.append({"id": str(member.get("id")), "name": name, "floor_id": floor_id, "change": "size",
                             "from_w_m": round(w / 1000, 4), "from_d_m": round(d / 1000, 4),
                             "to_w_m": round(to_w / 1000, 4), "to_d_m": round(to_d / 1000, 4),
                             "because": f"伏図の寸法線{shown}（{row['drawing']} の {row['page']} 頁）"})
                text = f"{name} 読み {_mm(w)}×{_mm(d)} → 寸法線 {_mm(to_w)}×{_mm(to_d)}"
                under += max(delta, 0.0)
                over += max(-delta, 0.0)
            else:
                # 頁の向きと部材の向きの対応が決まらない。側面の周長は向きによらないので、量は出せる（直さない）
                fixable = False
                delta = 2 * (sum(v for v, _p in found.values()) - (w + d)) / 1000 * h
                under += max(delta, 0.0)
                over += max(-delta, 0.0)
                text = (f"{name} 読み {_mm(w)}×{_mm(d)} → 寸法線 {'・'.join(_mm(v) for v, _p in found.values())}"
                        "（頁の向きと部材の向きの対応が決まらない）")
            by_text[f"{text}（{shown}）"] += 1
        details = tuple(f"{text} {count} 個" for text, count in sorted(by_text.items(), key=lambda kv: (-kv[1], kv[0]))
                        [:MAX_LISTED])
        if len(by_text) > MAX_LISTED:
            details += (f"ほか {len(by_text) - MAX_LISTED} 種類",)
        details += tuple(skipped)
        under, over = round(under, 2), round(over, 2)
        evidence = "\n".join((
            f"独立基礎 {len(rows)} 個の読んだ縦横が、伏図の絵の脇の寸法線（通り芯からの 2 つの数）と違います。",
            "独立基礎の縦横は寸法線に書き、符号の脇の注記（下端と厚さ）には書きません。縦長・横長は基礎ごとに向きが違います。"
            f"寸法線どおりなら、側面の型枠は 計 {under:,.2f}㎡ 増え、{over:,.2f}㎡ 減ります。",
            ("「直す」で、幅と奥行を寸法線の値にします（中心は動かしません。片寄りは読取確認で直してください）。"
             "直すと要再計算になり、読取確認で確かめ直す印が付きます。直した記録から取り消せます")
            if fixable and plan else
            "頁の向きと部材の向きの対応が決まらない基礎があるので、読取確認で縦横を直してください"))
        options = []
        if fixable and plan:
            options.append(Option("fix", "直す（寸法線の縦横にする）", resolves=False))
        options += [Option("review", "読取確認で縦横を直す", resolves=False),
                    Option("keep", "読みのままでよい（寸法線は別の物を示す）", resolves=True,
                           condition="独立基礎の縦横は読みのまま（伏図の寸法線と違う）")]
        suspicions.append(Suspicion(
            key=f"{KEY_PREFIX}{floor_id}", kind=KIND,
            title=f"独立基礎 {len(rows)} 個の縦横が伏図の寸法線と違います（{floor_name}）",
            location={"floors": [floor_name]}, evidence=evidence,
            low_m2=0.0, high_m2=under, handling="ask",
            question="独立基礎の縦横は、伏図の寸法線のとおりですか",
            options=tuple(options), recommended="fix" if fixable and plan else "review",
            convention=52, details=details,
            fix={"count": len(plan), "members": plan} if fixable and plan else None,
            over_low_m2=0.0 if over else None, over_high_m2=over if over else None,
            over_note="独立基礎の側面" if over else None,
            fingerprint=fingerprint_of([KIND, floor_id, [
                (str(r["member"].get("id")), r["member"].get("width"), r["member"].get("depth"),
                 sorted((k, v) for k, (v, _p) in r["found"].items())) for r in rows]]),
        ))
        checks.append(dict(watch=KIND, label=LABEL, target=floor_name, result="suspect",
                           detail=f"寸法線と違う独立基礎 {len(rows)} 個（増 {under:,.2f}㎡・減 {over:,.2f}㎡）"))
    if not suspicions:
        checks.append(dict(watch=KIND, label=LABEL, target="案件", result="ok",
                           detail="読んだ縦横が寸法線と違う独立基礎はありません。" + "・".join(skipped)))
    return suspicions, checks
