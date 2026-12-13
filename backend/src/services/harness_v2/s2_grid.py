"""読取のハーネス v2 の S2 土台（通り芯 → 工区 → 階と高さの基準・注記・凡例）。設計書 v2.62 の steps.json の S2。

この版で入れた手（残りの手は次の回から足す）:

| 手 | やること | 決まり | 通常でない時 |
|---|---|---|---|
| 2-1 通り芯の線 | 図の中の長い一点鎖線（長い片と短い片が交互に並ぶ線・描き方で破線の指定の線）と、その端の丸を探し、丸の中の文字を名前にする。線の向きで X（縦の線）・Y（横の線）に分け、名前の並びが連続かを確かめる | D4・D9・D16 | 端の丸が無い線は、寸法線の端が載る時だけ通り芯の候補にし、名前は隣の並びから候補を出して人に確かめる（I3・土台なので仮にしない）。並びの抜け・重なりも人に聞く |
| 2-2 斜めの通り芯 | X にも Y にも平行でない通り芯は角度も持ち、載る部材は全部「注意」（審査役の見る項目）。平行な斜めの通り芯の間は、直角に測った間隔と寸法の文字を 20 mm で照らす | D28 | 照らせない・合わない時は止めて人に聞く（I1・測った間隔が候補） |
| 2-3 崩れた丸 | 丸の中の文字が無い・名前の形でない時は、読む役に Q3 で聞く（丸の切り出しと両隣の名前）。答えの後は after.json（① 形 → ② 問い直し 1 回 → ③ 並びの確かめ → ⑦ 読み直し Q11 を 1 回） | D14・D54 | 読む役も「不明」・確かめが通らない時は、並びから推した名前を候補にして人に聞く（I4） |

位置は図のデータの単位（縮尺が確定した図は実寸 mm、決まっていない図は紙の上の mm）で、原点は頁の左上（仮・0-8）。
建物の座標への重ね合わせは 2-5。長さを測る前に S0 の測る契約（s0.measure_guard）を呼ぶ。
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Callable, Iterable

from src.services.harness_v2 import ai_roles
from src.services.harness_v2 import s0_intake as s0

VERSION = "harness-v2-s2-2"   # 2: 2-1 の線の位置は芯の片だけで決める（脇の線の平均で芯からずれない）。1: 2-1 通り芯の線・2-2 斜めの通り芯・2-3 崩れた丸（Q3）
STAGE = "S2"

PT_MM = s0.PT_MM
# 2-1（長さは紙の上の mm。図の縮尺に左右されない）
CHAIN_POS_TOL_MM = 0.5       # 同じ線とみる位置の差
CHAIN_MIN_SHARE = 0.5        # 通り芯とみる線の長さの下限（図の線の広がりに対する割合）
CHAIN_RATIO = 3.0            # 一点鎖線の長い片と短い片の長さの比の下限
CHAIN_MIN_DOTS = 3           # 一点鎖線とみる「長い片・短い片・長い片」の並びの数の下限
TOUCH_MM = 0.05              # 片どうしが続いている（すき間でない）とみる差
CHAIN_EXTEND = 2.0           # 一点鎖線の並びの外へ端を伸ばす、片どうしのすき間の上限（並びの一番広いすき間の倍数）
ANGLE_TOL_DEG = 0.5          # 2-2: 平行とみる角度の差
MARK_END_GAP_MM = 10.0       # 線の端と丸の縁のすき間の上限
SPACING_TOL_MM = 20.0        # 2-2: 寸法の文字と直角に測った間隔の差の上限（実寸・D2 と同じ）

_NAME = re.compile(r"^(?P<head>[A-Z]{0,3})(?P<num>\d{1,3})(?P<sub>[a-z]|['’′]+)?$")
_LETTER = re.compile(r"^(?P<letter>[A-Z])(?P<sub>[a-z]|['’′]+)?$")
DIRECTIONS = ("X", "Y", "斜め")
GRID_KIND = "通り芯"
UNNAMED_AT_DIMENSION = "端の丸が無い（寸法線の端が載る）"
REJECT_GRID = "通り芯に使わない"
INPUT_OF = {"2-1": "I3", "2-2": "I1", "2-3": "I4"}   # inputs.json の steps


# ---------------------------------------------------------------------------------------------
# 記録と問い（record_schema.json・D16）
# ---------------------------------------------------------------------------------------------

def record(number: str, target: str, value: Any, state: str, source: str, rules: Iterable[str], reason: str,
           page: str | None, check: str = "未", depends: Iterable[str] = (), question: str | None = None,
           ai_answer: Any = None, bbox_pt: Iterable[float] | None = None, mm_per_pt: float | None = None) -> dict[str, Any]:
    out = s0.make_record(number, target, value, state, source, rules, reason, page=page, check=check,
                         depends=depends, question=question, bbox_pt=bbox_pt, mm_per_pt=mm_per_pt)
    out["段"] = STAGE
    out["AI の答え"] = ai_answer
    return s0.complete_record(out)[0]


def question(number: str, step: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "") -> dict[str, Any]:
    out = s0.question(number, GRID_KIND, target, ask, reason, candidates, stops)
    out.update({"段": STAGE, "手": step, "入力の型": INPUT_OF[step]})
    return out


# ---------------------------------------------------------------------------------------------
# 図のデータ（S0 の唯一の正の図）を pt に戻す
# ---------------------------------------------------------------------------------------------

def scale_record(figure):
    return figure.get("縮尺の記録") or f"{figure['number']}-scale"


def split_record(figure):
    """図の分け方の記録。S0 は頁ごとに 1 件（<頁>-split）で保存し、図ごと（<頁>-f<番>-split）には作らない。"""
    number = figure.get("number") or "図"
    page, mark, index = number.rpartition("-f")
    return f"{page}-split" if mark and index.isdigit() else f"{number}-split"


def data_scale(figure: dict[str, Any]) -> tuple[float, str, float | None]:
    """図のデータの 1pt あたりの mm・単位の名前・記録の実寸に使う縮尺（確定の図だけ）"""
    if figure.get("state") == "確定" and figure.get("mm_per_pt") and not figure.get("data_unit"):
        k = float(figure["mm_per_pt"])
        return k, "実寸 mm（原点は頁の左上・仮・0-8）", k
    return PT_MM, figure.get("data_unit") or "紙の上の mm（縮尺が決まるまで）", None


def figure_raw(figure: dict[str, Any]) -> s0.PageRaw:
    """図のデータ（mm）を S0 の頁の生のデータの形（pt）に戻す（寸法の対 s0.dimension_pairs をそのまま使うため）"""
    k, _, _ = data_scale(figure)
    data = figure.get("data") or {}
    raw = s0.PageRaw(page=0, size=(0.0, 0.0))
    for line in data.get("lines") or []:
        raw.segments.append((line[0] / k, line[1] / k, line[2] / k, line[3] / k, line[4] / PT_MM, bool(line[5]), line[6]))
    raw.line_dashes = {style["線の番号"]: tuple(style["模様_紙pt"]) for style in data.get("line_styles", [])}
    for fill in data.get("fills") or []:
        pts = [(x / k, y / k) for x, y in fill.get("points") or []]
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            raw.fills.append(((min(xs), min(ys), max(xs), max(ys)), fill.get("color") or "", pts))
    for curve in data.get("curves") or []:
        pts = [(x / k, y / k) for x, y in curve["points"]]
        raw.curves.append((pts[0], pts[1], pts[2], pts[3], curve.get("width_mm", 0.0) / PT_MM, bool(curve.get("dashed")),
                           curve.get("color") or ""))
    for text in data.get("texts") or []:
        raw.words.append({"text": text["text"], "bbox": [v / k for v in text["bbox_mm"]], "dir": text.get("dir") or "h",
                          "size": (text.get("size_mm") or 0.0) / PT_MM})
    return raw


def _norm(text: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


# ---------------------------------------------------------------------------------------------
# 2-1・2-2 一点鎖線
# ---------------------------------------------------------------------------------------------

def _angle(seg) -> float | None:
    """線分の向き（度・0〜180・頁の座標）。軸に平行（s0.AXIS_SLOPE）なら 0 か 90 にそろえる"""
    dx, dy = seg[2] - seg[0], seg[3] - seg[1]
    if dx == 0 and dy == 0:
        return None
    if abs(dx) <= s0.AXIS_SLOPE * abs(dy):
        return 90.0
    if abs(dy) <= s0.AXIS_SLOPE * abs(dx):
        return 0.0
    return math.degrees(math.atan2(dy, dx)) % 180.0


def _clusters(values: list[tuple[float, Any]], tol: float) -> list[list[Any]]:
    out: list[list[Any]] = []
    last = None
    for value, item in sorted(values, key=lambda v: v[0]):
        if last is None or value - last > tol:
            out.append([])
        out[-1].append(item)
        last = value
    return out


def chain_pattern(pieces: list[tuple[float, float]]) -> dict[str, Any]:
    """1 本の線の上の片（始まり・終わり・pt）から一点鎖線の並びを探す。片は重なり・続きをまとめてから、
    「長い片・すき間・短い片・すき間・長い片」（長い片が短い片の CHAIN_RATIO 倍以上・すき間は長い片より短い）を数える。
    戻り値 {dots: 並びの数, lo, hi: 並びの長い片の端から端}"""
    merged: list[list[float]] = []
    touch = TOUCH_MM / PT_MM
    for lo, hi in sorted(pieces):
        if merged and lo <= merged[-1][1] + touch:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    dots, lo, hi, first, last, widest = 0, None, None, None, None, 0.0
    for i in range(1, len(merged) - 1):
        a, b, c = merged[i - 1], merged[i], merged[i + 1]
        la, lb, lc = a[1] - a[0], b[1] - b[0], c[1] - c[0]
        g1, g2 = b[0] - a[1], c[0] - b[1]
        if lb <= 0 or g1 <= touch or g2 <= touch:
            continue
        if la >= CHAIN_RATIO * lb and lc >= CHAIN_RATIO * lb and g1 <= la and g2 <= lc:
            dots += 1
            lo = a[0] if lo is None else min(lo, a[0])
            hi = c[1] if hi is None else max(hi, c[1])
            first = i - 1 if first is None else first
            last = i + 1
            widest = max(widest, g1, g2)
    # 端は、並びの外へ続く片（すき間が一点鎖線のすき間の CHAIN_EXTEND 倍まで）まで伸ばす。一点鎖線の終わりにほかの線
    # （破線など）が重なると交互の形が切れ、線の端が丸の手前で止まる（岐阜の 1 階伏図の XA3・XA4）
    if dots:
        reach = widest * CHAIN_EXTEND
        j = last + 1
        while j < len(merged) and merged[j][0] - hi <= reach:
            hi = max(hi, merged[j][1])
            j += 1
        j = first - 1
        while j >= 0 and lo - merged[j][1] <= reach:
            lo = min(lo, merged[j][0])
            j -= 1
    return {"dots": dots, "lo": lo, "hi": hi, "pieces": len(merged)}


def chain_lines(raw: s0.PageRaw) -> list[dict[str, Any]]:
    """2-1・2-2: 図の中の長い一点鎖線（長い片と短い片が交互・CHAIN_MIN_DOTS 以上）と、描き方で破線の指定の長い線。
    長さは図の線の広がり（その向き）の CHAIN_MIN_SHARE 以上。戻り値は線ごとに {向き, 角度, 位置, lo, hi, 端, 見分け}（pt）。
    位置は X（縦の線）は x、Y（横の線）は y、斜めは線に直角な向きの座標"""
    segs = [s for s in raw.segments if _angle(s) is not None]
    if not segs:
        return []
    by_angle = _clusters([(_angle(s), s) for s in segs], ANGLE_TOL_DEG)
    pos_tol = CHAIN_POS_TOL_MM / PT_MM
    ends = [p for s in raw.segments for p in ((s[0], s[1]), (s[2], s[3]))]
    out: list[dict[str, Any]] = []
    styles = {id(seg): s0.stroke_kind(raw.line_dashes[i])
              for i, seg in enumerate(raw.segments) if i in raw.line_dashes}
    for group in by_angle:
        theta = sum(_angle(s) for s in group) / len(group)
        theta = 0.0 if group and _angle(group[0]) == 0.0 else 90.0 if _angle(group[0]) == 90.0 else theta
        rad = math.radians(theta)
        d = (math.cos(rad), math.sin(rad))
        n = (-d[1], d[0])
        along = [p[0] * d[0] + p[1] * d[1] for p in ends]
        extent = max(along) - min(along)
        lines = _clusters([(((s[0] + s[2]) / 2) * n[0] + ((s[1] + s[3]) / 2) * n[1], s) for s in group], pos_tol)
        for members in lines:
            offset = sum(((s[0] + s[2]) / 2) * n[0] + ((s[1] + s[3]) / 2) * n[1] for s in members) / len(members)
            pieces = [tuple(sorted((s[0] * d[0] + s[1] * d[1], s[2] * d[0] + s[3] * d[1]))) for s in members]
            pattern = chain_pattern(pieces)
            dashed = [p for s, p in zip(members, pieces) if s[5] and styles.get(id(s), "一点鎖線") == "一点鎖線"]
            how, lo, hi = None, None, None
            if pattern["dots"] >= CHAIN_MIN_DOTS:
                how, lo, hi = "一点鎖線（長い片と短い片が交互）", pattern["lo"], pattern["hi"]
            elif dashed and len(dashed) * 2 >= len(members):
                how, lo, hi = "描き方で破線の指定の線（一点鎖線か破線）", min(p[0] for p in dashed), max(p[1] for p in dashed)
            if how is None or extent <= 0 or (hi - lo) < CHAIN_MIN_SHARE * extent:
                continue
            direction = "X" if theta == 90.0 else "Y" if theta == 0.0 else "斜め"
            # 位置は線の芯（一点鎖線の片・破線の指定の片）だけで決める。0.5 mm の中で寄せた束には、脇の壁や柱の線も
            # 入るので、束の平均は芯からずれる（岐阜の 1 階伏図で寸法線の端と 1.5pt 離れた）
            core = _core(members, n, d, dashed_only=pattern["dots"] < CHAIN_MIN_DOTS)
            offset = sum(((s[0] + s[2]) / 2) * n[0] + ((s[1] + s[3]) / 2) * n[1] for s in core) / len(core)
            position = offset if direction == "斜め" else (
                sum((s[0] + s[2]) / 2 for s in core) / len(core) if direction == "X"
                else sum((s[1] + s[3]) / 2 for s in core) / len(core))
            p_lo = (offset * n[0] + lo * d[0], offset * n[1] + lo * d[1])
            p_hi = (offset * n[0] + hi * d[0], offset * n[1] + hi * d[1])
            out.append({"向き": direction, "theta": theta, "d": d, "n": n, "offset": offset, "位置": position,
                        "lo": lo, "hi": hi, "端": [p_lo, p_hi], "見分け": how, "一点の数": pattern["dots"]})
    return out


CORE_TOL_PT = 0.1              # 2-1: 線の芯とみる片どうしの位置の差（pt。同じ線の片は描画のデータで同じ位置）


def _core(members: list, n: tuple[float, float], d: tuple[float, float], dashed_only: bool) -> list:
    """束（CHAIN_POS_TOL_MM の中の片）のうち、線の芯の片。位置を CORE_TOL_PT で細かく分け、一点鎖線の並びの一番多い
    組（破線の指定で見分けた線は、破線の片の長さの一番長い組）を芯にする"""
    def at(s):
        return ((s[0] + s[2]) / 2) * n[0] + ((s[1] + s[3]) / 2) * n[1]

    fine = _clusters([(at(s), s) for s in members], CORE_TOL_PT)
    if len(fine) == 1:
        return members

    def score(group):
        pieces = [tuple(sorted((s[0] * d[0] + s[1] * d[1], s[2] * d[0] + s[3] * d[1]))) for s in group]
        length = sum(p[1] - p[0] for p, s in zip(pieces, group) if s[5] or not dashed_only)
        return (0 if dashed_only else chain_pattern(pieces)["dots"], length)

    return max(fine, key=score)


def building_angle(theta: float) -> float:
    """頁の座標（下向きの y）の向きを、建物の座標（上向きの y・x 軸から反時計回り・0〜180 度）にする"""
    return round((180.0 - theta) % 180.0, 3)


# ---------------------------------------------------------------------------------------------
# 2-1 端の丸と名前
# ---------------------------------------------------------------------------------------------

def grid_marks(raw: s0.PageRaw) -> list[dict[str, Any]]:
    return s0.grid_mark_candidates(raw.curves, raw.words)


def grid_evidence(figure: dict[str, Any], raw: s0.PageRaw | None = None) -> dict[str, Any]:
    """S0 の線種・曲線から通り芯に使う証拠を取り出す。位置は紙面 pt。"""
    data = figure.get("data") or {}
    marks = data.get("grid_marks")
    if marks is None:
        marks = s0.grid_mark_evidence(grid_marks(raw or figure_raw(figure)))
    return {"線種": data.get("line_styles", []), "丸の候補": marks}


def attach_marks(lines: list[dict[str, Any]], marks: list[dict[str, Any]]) -> None:
    """丸を、延長が丸の中心を通り（直角の向きのずれが丸の半分の幅の中）、端から丸の縁まで MARK_END_GAP_MM の中の線に付ける。
    1 つの丸は直角のずれが一番小さい線だけに付ける。線の「丸」に {mark, end（lo/hi）}"""
    gap = MARK_END_GAP_MM / PT_MM
    for line in lines:
        line["丸"] = []
    for mark in marks:
        best = None
        cx, cy = mark["center"]
        w, h = mark["box"][2] - mark["box"][0], mark["box"][3] - mark["box"][1]
        for line in lines:
            d, n = line["d"], line["n"]
            across = abs(w * n[0]) + abs(h * n[1])
            half_along = (abs(w * d[0]) + abs(h * d[1])) / 2
            off = abs(cx * n[0] + cy * n[1] - line["offset"])
            if off > across / 2:
                continue
            t = cx * d[0] + cy * d[1]
            if t < line["lo"]:
                end, dist = "lo", line["lo"] - t
            elif t > line["hi"]:
                end, dist = "hi", t - line["hi"]
            else:
                end, dist = ("lo", 0.0) if t - line["lo"] <= line["hi"] - t else ("hi", 0.0)
                if min(t - line["lo"], line["hi"] - t) > half_along:
                    continue
            if dist > half_along + gap:
                continue
            if best is None or off < best[0]:
                best = (off, line, end)
        if best:
            best[1]["丸"].append({"mark": mark, "end": best[2]})


def _short_named_lines(raw, marks, lines):
    """小径の丸の名前と端を共有する短い通り芯を、平行な描画線から分けて確かめる。"""
    for mark in marks:
        if not mark.get("小径") or not parse_name(mark["text"]):
            continue
        for axis, at, angle in (("X", mark["center"][0], 90.0), ("Y", mark["center"][1], 0.0)):
            peers = [line for line in lines if line["向き"] == axis and abs(line["位置"] - at) <= s0.GRID_END_TOL_PT]
            if any(mark["text"] == m["mark"]["text"] for line in peers for m in line["丸"]):
                continue
            i = int(axis == "Y")
            nearby = [
                ((s[i] + s[i + 2]) / 2, s) for s in raw.segments
                if abs((s[i] + s[i + 2]) / 2 - at) <= s0.GRID_END_TOL_PT and _angle(s) == angle
            ]
            candidates = []
            for core in _clusters(nearby, CORE_TOL_PT):
                candidates.extend(chain_lines(s0.PageRaw(raw.page, raw.size, segments=core)))
            attach_marks(candidates, [mark])
            supported = [c for c in candidates if c["丸"]]
            if supported:
                chosen = min(supported, key=lambda c: abs(c["位置"] - at))
                lines[:] = [line for line in lines if line not in peers or line["丸"]]
                lines.append(chosen)


def parse_name(text: Any) -> dict[str, Any] | None:
    """通り芯の名前の形（X1・XA7・Y12・X3a・X2'・A・B'）。並びの系（頭の文字）・番号・枝（a・'）"""
    t = _norm(text)
    m = _NAME.match(t)
    if m:
        return {"名前": t, "系": m.group("head"), "番号": int(m.group("num")), "枝": m.group("sub") or ""}
    m = _LETTER.match(t)
    if m:
        return {"名前": t, "系": "（英字）", "番号": ord(m.group("letter")) - 64, "枝": m.group("sub") or ""}
    return None


def _name_of(key: dict[str, Any]) -> str:
    if key["系"] == "（英字）":
        return chr(64 + key["番号"]) + key["枝"]
    return f"{key['系']}{key['番号']}{key['枝']}"


def sequence_check(names: list[str | None]) -> dict[str, Any]:
    """名前の並び（位置の順）が連続か（2-1 の確かめ・Q3 の確かめ）。系ごとに、枝の無い名前の番号が 1 ずつ同じ向きに
    増えるか減るか。枝（X3a）は、もとの番号とその次の番号の間にあること。名前の無い所（None）は数えない。
    戻り値 {連続, 向き（系ごとに +1／-1）, 抜け, 抜けの位置（names の添字の間）, 重なり, 外れ, 並び}"""
    keys = [(i, parse_name(n)) for i, n in enumerate(names) if n]
    out: dict[str, Any] = {"連続": True, "向き": {}, "抜け": [], "抜けの位置": [], "重なり": [], "外れ": [],
                           "並び": [n for n in names if n]}
    unreadable = [names[i] for i, k in keys if k is None]
    if unreadable:
        out["外れ"].extend(f"{n}（名前の形でない）" for n in unreadable)
    by_series: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for i, k in keys:
        if k:
            by_series[k["系"]].append((i, k))
    for series, items in by_series.items():
        mains = [(i, k) for i, k in items if not k["枝"]]
        seen: dict[str, int] = {}
        for i, k in items:
            seen[k["名前"]] = seen.get(k["名前"], 0) + 1
        out["重なり"].extend(n for n, c in seen.items() if c > 1)
        numbers = [k["番号"] for _, k in mains]
        step = 0
        if len(numbers) >= 2:
            ups = sum(1 for a, b in zip(numbers, numbers[1:]) if b > a)
            downs = sum(1 for a, b in zip(numbers, numbers[1:]) if b < a)
            step = 1 if ups >= downs else -1
            out["向き"][series] = step
            for (ia, ka), (ib, kb) in zip(mains, mains[1:]):
                a, b = ka["番号"], kb["番号"]
                if (b - a) * step <= 0:
                    out["外れ"].append(f"{_name_of({'系': series, '番号': b, '枝': ''})}（並びの向きと逆）")
                elif abs(b - a) > 1:
                    missing = [_name_of({"系": series, "番号": a + step * j, "枝": ""}) for j in range(1, abs(b - a))]
                    out["抜け"].extend(missing)
                    out["抜けの位置"].append({"間": [ia, ib], "名前": missing})
        # 枝（X3a）は、もとの通り芯（X3）の隣（並びの順で、間に枝の無い通り芯が無い）。どちら側かは図によって違う
        # （岐阜の XA3a は XA3 と XA2 の間）ので向きは問わない
        position = {k["番号"]: i for i, k in mains}
        main_at = sorted(position.values())
        for i, k in items:
            if not k["枝"]:
                continue
            base = position.get(k["番号"])
            if base is None or any(min(i, base) < j < max(i, base) for j in main_at):
                out["外れ"].append(f"{k['名前']}（枝の名前がもとの通り芯の隣に無い）")
    out["連続"] = not (out["抜け"] or out["重なり"] or out["外れ"])
    return out


def fits_between(left: str | None, name: str, right: str | None) -> bool:
    """Q3 の確かめ（{左}→?→{右} の間に入る名前か）。両隣の間に入れた並びが連続で、両隣と同じ系"""
    seq = [n for n in (left, name, right) if n]
    key = parse_name(name)
    if key is None or len(seq) < 2:
        return False
    for other in (left, right):
        ok = parse_name(other) if other else None
        if other and (ok is None or ok["系"] != key["系"]):
            return False
    check = sequence_check(seq)
    if check["重なり"] or check["外れ"]:
        return False
    if not (left and right) and check["抜け"]:      # 片方の隣だけなら番号が 1 つ隣（両隣なら間に抜けがあってよい）
        return False
    if left and right:
        a, b = parse_name(left), parse_name(right)
        lo, hi = sorted((a["番号"], b["番号"]))
        if not key["枝"] and not lo < key["番号"] < hi:
            return False
    return True


def neighbour_candidates(left: str | None, right: str | None, step: int | None) -> list[str]:
    """並びから推した名前（2-1 の名前の無い通り芯・2-3 の人への候補）。両隣の番号が 2 離れていれば間の 1 つ、
    片方だけなら並びの向きに 1 つ先"""
    a = parse_name(left) if left else None
    b = parse_name(right) if right else None
    if a and b and a["系"] == b["系"] and not a["枝"] and not b["枝"] and abs(a["番号"] - b["番号"]) == 2:
        return [_name_of({"系": a["系"], "番号": (a["番号"] + b["番号"]) // 2, "枝": ""})]
    if step and a and not b and not a["枝"]:
        return [_name_of({"系": a["系"], "番号": a["番号"] + step, "枝": ""})]
    if step and b and not a and not b["枝"]:
        return [_name_of({"系": b["系"], "番号": b["番号"] - step, "枝": ""})]
    return []


# ---------------------------------------------------------------------------------------------
# 2-3 崩れた丸（Q3）
# ---------------------------------------------------------------------------------------------

Q3_PROMPT = "この丸の中に書かれている通り芯の名前を答えてください。この丸の両隣は {左} と {右} です。"


def _ask_reader(reader: Callable[[dict[str, Any]], Any], request: dict[str, Any]) -> Any:
    try:
        return reader(request)
    except Exception as exc:  # noqa: BLE001
        return {"名前": "不明", "根拠": f"読む役を呼べない（{type(exc).__name__}: {exc}）"}


def ask_q3(reader: Callable[[dict[str, Any]], Any] | None, request: dict[str, Any], left: str | None,
           right: str | None, words=()) -> dict[str, Any]:
    """Q3 と答えの後（after.json・D54）: ① 形の検査 → 形が壊れたら ② 同じ問いを 1 回だけ投げ直す（それも壊れたら不明）→
    ③ 並びの確かめ（fits_between）→ 通らなければ ⑦ 読み直し Q11（切り出しを広げる・前の答えは見せない）を 1 回。
    戻り値 {名前（通った時）, 結果（通った／不明／通らない／呼んでいない）, 試行, 呼んだ回数, 出どころ}"""
    if reader is None:
        return {"名前": None, "結果": "呼んでいない", "試行": [], "呼んだ回数": 0, "出どころ": None, "答え": None,
                "読んだ名前": []}
    tries: list[dict[str, Any]] = []
    calls = 0

    def one(req: dict[str, Any], qid: str) -> tuple[Any, str | None]:
        nonlocal calls
        answer = _ask_reader(reader, req)
        calls += 1
        problem = ai_roles.shape_problem("Q3", answer)
        tries.append({"型": qid, "番号": req["番号"], "試行": req.get("試行", 1), "答え": answer, "形": problem or "通った"})
        if problem and not getattr(reader, "checks_shape", False):
            answer = _ask_reader(reader, {**req, "試行": 2})
            calls += 1
            problem = ai_roles.shape_problem("Q3", answer)
            tries.append({"型": qid, "番号": req["番号"], "試行": 2, "答え": answer, "形": problem or "通った"})
        return answer, problem

    said_names: list[str] = []

    def verdict(answer: Any, problem: str | None) -> tuple[str, str | None]:
        if problem:
            return "不明", None
        said = _norm(answer.get("名前"))
        if not said or said == "不明":
            return "不明", None
        if said not in said_names:
            said_names.append(said)
        return ("通った" if fits_between(left, said, right) else "通らない"), said

    answer, problem = one(request, "Q3")
    result, name = verdict(answer, problem)
    tries[-1]["検算"] = result
    verify = getattr(reader, "verify", None)
    if verify and not problem:
        verify(request, answer, result)
    source = "AI:Q3"
    if result == "通らない":
        crop = request.get("切り出し_pt")
        wider = None
        if crop:
            w, h = crop[2] - crop[0], crop[3] - crop[1]
            m = ai_roles.REREAD_CROP_MARGIN
            wider = [crop[0] - w * m, crop[1] - h * m, crop[2] + w * m, crop[3] + h * m]
        again_req = {**request, "型": "Q11", "元の型": "Q3", "番号": request["番号"].replace("Q3-", "Q11-", 1),
                     "読み直し": True, "切り出し_pt": wider, "試行": 1,
                     "見せる物": "丸の切り出しを広げた物と両隣の名前（前の答えは見せない）"}
        if wider:
            again_req["文字データ"] = [w["text"] for w in s0._words_in(list(words), wider)]
        before_reread = len(tries)
        again, problem2 = one(again_req, "Q11")
        for trial in tries[before_reread:]:
            trial["切り出し_pt"] = wider
        result2, name2 = verdict(again, problem2)
        tries[-1]["検算"] = result2
        accepted = verify(again_req, again, result2) if verify and not problem2 else result2
        if accepted == "通った":
            result, name, answer, source = "通った", name2, again, "AI:Q11"
    return {"名前": name if result == "通った" else None, "結果": result, "試行": tries, "呼んだ回数": calls,
            "出どころ": source if result == "通った" else None, "答え": answer, "読んだ名前": said_names}


# ---------------------------------------------------------------------------------------------
# 図 1 つの 2-1〜2-3
# ---------------------------------------------------------------------------------------------

def _sort_key(direction: str):
    if direction == "X":
        return lambda g: g["位置_pt"]
    if direction == "Y":
        return lambda g: -g["位置_pt"]          # 下から上へ（頁の y は下向き）
    return lambda g: g["offset_pt"]


def _dimension_ends(raw: s0.PageRaw) -> dict[str, list[float]]:
    """寸法線の端の位置（pt）。横の寸法線の端は縦の線（X）の位置、縦の寸法線の端は横の線（Y）の位置"""
    ends: dict[str, list[float]] = {"X": [], "Y": []}
    for pair in s0.dimension_pairs(raw):
        line = pair["line"]
        if pair["axis"] == "h":
            ends["X"].extend((line[0], line[2]))
        else:
            ends["Y"].extend((line[1], line[3]))
    return ends


_ANGLE_NOTE = re.compile(r"([A-Za-z]+\d+[a-z]?)(?:角度)?[:=]?([0-9]+(?:\.[0-9]+)?)°")


def _written_angles(words, name, line):
    found = []
    for word in words:
        match = _ANGLE_NOTE.fullmatch(_norm(word["text"]))
        if not match or _norm(match[1]) != name:
            continue
        value = float(match[2])
        if not 0 < value < 180:
            continue
        x0, y0, x1, y1 = word["bbox"]
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        nx, ny = line["n"]
        dx, dy = line["d"]
        reach = MARK_END_GAP_MM / PT_MM
        if (abs(x * nx + y * ny - line["offset"]) <= reach and
                line["lo"] - reach <= x * dx + y * dy <= line["hi"] + reach):
            found.append((value, word["bbox"]))
    return found


def _grid_jobs(grids):
    jobs = []
    for direction in DIRECTIONS:
        members = [g for g in grids if g["向き"] == direction]
        if direction == "斜め":
            by_angle = _clusters([(g["角度"], g) for g in members], ANGLE_TOL_DEG)
            parts = [(f"斜め{i + 1}", sorted(m, key=_sort_key(direction))) for i, m in enumerate(by_angle)]
        else:
            parts = [(direction, sorted(members, key=_sort_key(direction)))]
        jobs.extend((key, ordered) for key, ordered in parts if ordered)
    return jobs


def _assign_grid_names(number, key, ordered, answers):
    """追加線が並びに入る前に、元の線の番号で名前の回答を照合する。"""
    base = f"{number}-grid-{key}"
    first = sequence_check([g["名前"] for g in ordered])
    for i, g in enumerate(ordered, 1):
        g["番号"] = f"{base}-{i}"
        qid = f"Q-{g['番号']}"
        submitted = answers.get(qid)
        if isinstance(submitted, dict) and (g.get("崩れ") or not g["名前"] or g["名前"] in first["重なり"]):
            name = _norm(submitted.get("文字") or submitted.get("選んだ"))
            if parse_name(name):
                g.update({"名前": name, "出どころ": "人", "回答の問い": qid})


def read_grids(figure: dict[str, Any], page_label: str, reader: Callable[[dict[str, Any]], Any] | None = None, *, answers=None) -> dict[str, Any]:
    """図 1 つ（S0 の唯一の正の図・伏図）の 2-1〜2-3。戻り値 {grids, groups, records, questions, ai, summary}。
    grids は 1 本ずつ {名前, 向き, 位置, 角度, 状態, 出どころ, 丸, 注意, 問い}（位置は図のデータの単位）"""
    number = figure.get("number") or "図"
    label = f"{page_label} の図 {number}"
    k, unit, k_real = data_scale(figure)
    records: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    ai: list[dict[str, Any]] = []
    summary: dict[str, Any] = {"通り芯": 0, "名前の無い通り芯": 0, "通り芯にしない線": 0, "崩れた丸": 0,
                               "AI に聞いた回数": 0, "問い": 0, "連続": {}, "斜め": 0, "単位": unit}
    guard = s0.measure_guard(figure, "2-1", "通り芯の位置")
    if guard:
        questions.append(guard)
        summary["問い"] = 1
        return {"grids": [], "groups": {}, "records": records, "questions": questions, "ai": ai, "summary": summary}
    answers = answers or {}
    raw = figure_raw(figure)
    lines = chain_lines(raw)
    evidence = grid_evidence(figure, raw)
    marks = [{"box": m["範囲_紙pt"], "center": m["中心_紙pt"], "text": m["文字"], "words": m["語数"], "小径": m.get("小径")}
             for m in evidence["丸の候補"]]
    attach_marks(lines, [m for m in marks if not m["小径"]])
    _short_named_lines(raw, marks, lines)
    dim_ends = _dimension_ends(raw)
    end_tol = s0.GRID_END_TOL_PT
    grids: list[dict[str, Any]] = []
    named_candidates = []
    for line_index, line in enumerate(lines, 1):
        texts = [m["mark"]["text"] for m in line["丸"]]
        named = sorted({_norm(t) for t in texts if parse_name(t)})
        box = None
        if line["丸"]:
            bs = [m["mark"]["box"] for m in line["丸"]]
            box = [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]
        grid = {"名前": named[0] if len(named) == 1 else None, "向き": line["向き"],
                "位置": round(line["位置"] * k, 1), "位置_pt": line["位置"], "offset_pt": line["offset"],
                "角度": building_angle(line["theta"]), "端": [[round(v * k, 1) for v in p] for p in line["端"]],
                "見分け": line["見分け"], "丸": len(line["丸"]), "丸の文字": texts, "丸の範囲_pt": box,
                "名前の候補": named, "注意": line["向き"] == "斜め", "状態": None, "出どころ": None, "問い": None,
                "線": line}
        if line["向き"] == "斜め" and grid["名前"]:
            written = _written_angles(raw.words, grid["名前"], line)
            if written:
                number_angle = f"{number}-angle-{line_index}"
                original = grid["角度"]
                values = {angle for angle, _ in written}
                checked = len(values) == 1 and abs(next(iter(values)) - original) <= ANGLE_TOL_DEG
                q = None
                if checked:
                    grid.update({"角度": next(iter(values)), "角度の出どころ": "表記"})
                else:
                    q = question(f"Q-{number_angle}", "2-2", label, "この斜めの通り芯の角度を確かめてください",
                                 "表記と線の角度が食い違う", sorted(values), "この通り芯に沿う部材の位置")
                    questions.append(q)
                records.append(record(number_angle, "斜めの通り芯の角度", {"表記": sorted(values), "線": original},
                                      "確定" if checked else "不明", "線+文字", ["D16", "D28"],
                                      "角度の表記と線の両端を照合", page_label,
                                      check="通った" if checked else "通らない",
                                      bbox_pt=written[0][1], question=q["番号"] if q else None))
        if len(named) > 1:
            grid["崩れ"] = "両端の丸の名前が違う"
        elif line["丸"] and not named:
            grid["崩れ"] = "丸の中の文字が無い" if not any(_norm(t) for t in texts) else "丸の中の文字が名前の形でない"
        elif not line["丸"]:
            on_dim = line["向き"] in dim_ends and any(abs(e - line["位置"]) <= end_tol for e in dim_ends[line["向き"]])
            if not on_dim:
                summary["通り芯にしない線"] += 1
                unsupported = f"{number}-grid-unsupported-{line_index}"
                ends = line["端"]
                loc = [min(p[0] for p in ends), min(p[1] for p in ends),
                       max(p[0] for p in ends), max(p[1] for p in ends)]
                why = "長い一点鎖線の候補だが、端の丸も対応する寸法線も見つからない"
                q = question(f"Q-{unsupported}", "2-1", label, "この線を通り芯に使いますか",
                             why, ["使う（名前を入力する）", "使わない"], stops="この線に頼る位置")
                q.update({"図": [number], "頁": page_label, "範囲_紙pt": loc, "記録": unsupported})
                questions.append(q)
                submitted = answers.get(q["番号"])
                if isinstance(submitted, dict):
                    selected = submitted.get("選んだ")
                    if selected == "使わない":
                        q.update({"状態": "閉じた", "答え": submitted})
                        records.append(record(unsupported, "確認した線", {"扱い": selected, "端_紙pt": line["端"]},
                                              "確定", "人", ["D16", "D59"], "人が通り芯の対象外と確認",
                                              page_label, question=f"Q-{unsupported}"))
                        continue
                    name = _norm(submitted.get("文字"))
                    if selected == "使う（名前を入力する）" and parse_name(name):
                        grid.update({"名前": name, "出どころ": "人", "回答の問い": q["番号"]})
                        named_candidates.append((grid, q))
                        continue
                records.append(record(unsupported, "通り芯か確かめる線", {"端_紙pt": ends}, "不明",
                                      "線", ["D9", "D16"], why, page_label, depends=[scale_record(figure)],
                                      check="未", question=q["番号"], bbox_pt=loc, mm_per_pt=k_real))
                continue
            grid["崩れ"] = UNNAMED_AT_DIMENSION
        grids.append(grid)
    groups: dict[str, Any] = {}
    # 人が追加する線は元の候補番号で識別し、既存の問いの番号を位置の順で振り直さない。
    jobs = _grid_jobs(grids)
    for key, ordered in jobs:
        _assign_grid_names(number, key, ordered, answers)
    if named_candidates:
        names = Counter(g["名前"] for g in grids if g["名前"])
        names.update(g["名前"] for g, q in named_candidates)
        for grid, q in named_candidates:
            if names[grid["名前"]] > 1:
                q["受けなかった答え"] = "同じ図の別の通り芯と名前が重なります"
                records.append(record(q["記録"], "通り芯か確かめる線", {"端_紙pt": grid["線"]["端"]}, "不明",
                                      "線", ["D9", "D16"], q["理由"], page_label, depends=[scale_record(figure)],
                                      check="未", question=q["番号"], bbox_pt=q["範囲_紙pt"], mm_per_pt=k_real))
                continue
            grid["番号"] = q["記録"]
            grids.append(grid)
        jobs = _grid_jobs(grids)

    def read_group(job):
        key, ordered = job
        found, asked, tried = [], [], []
        counts = {field: 0 for field, value in summary.items() if type(value) is int}
        counts.update({"連続": {}, "単位": unit})
        group = _group(key, ordered, figure, label, page_label, k, k_real, reader,
                       found, asked, tried, counts, raw.words, answers)
        return key, group, found, asked, tried, counts

    limit = getattr(reader, "parallel_readers", 1)
    if limit > 1 and len(jobs) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(limit, len(jobs))) as executor:
            results = list(executor.map(read_group, jobs))
    else:
        results = map(read_group, jobs)
    for key, group, found, asked, tried, counts in results:
        if group["通り芯"]:
            groups[key] = group
        records.extend(found)
        questions.extend(asked)
        ai.extend(tried)
        summary["連続"].update(counts["連続"])
        for field, count in counts.items():
            if type(count) is int and count:
                summary[field] += count
    # 確定した入力だけを、再生に使う閉じた問いとして返す。
    for grid, q in named_candidates:
        if grid["状態"] == "確定":
            q.update({"状態": "閉じた", "答え": answers[q["番号"]]})
    order = {number_: i for i, number_ in enumerate(n for grp in groups.values() for n in grp["通り芯"])}
    grids = [g for g in grids if not g.get("対象外")]
    grids.sort(key=lambda g: order.get(g.get("番号"), len(order)))
    for g in grids:
        g.pop("線", None)
    summary["通り芯"] = sum(1 for g in grids if g["状態"] == "確定")
    summary["名前の無い通り芯"] = sum(1 for g in grids if g.get("崩れ") == UNNAMED_AT_DIMENSION)
    summary["斜め"] = sum(1 for g in grids if g["向き"] == "斜め")
    summary["問い"] = len(questions)
    return {"grids": grids, "groups": groups, "records": records, "questions": questions, "ai": ai, "summary": summary}


def _group(key: str, ordered: list[dict[str, Any]], figure: dict[str, Any], label: str, page_label: str, k: float,
           k_real: float | None, reader, records: list, questions: list, ai: list, summary: dict, words=(), answers=None) -> dict[str, Any]:
    number = figure.get("number") or "図"
    base = f"{number}-grid-{key}"
    depends = [scale_record(figure)] if k_real else [split_record(figure)]
    names = [g["名前"] for g in ordered]
    first = sequence_check(names)
    answers = answers or {}
    for g in ordered:
        qid = f"Q-{g['番号']}"
        submitted = answers.get(qid)
        if (g.get("崩れ") == UNNAMED_AT_DIMENSION and isinstance(submitted, dict)
                and submitted.get("選んだ") == REJECT_GRID):
            g["対象外"] = True
            summary["通り芯にしない線"] += 1
            why = "寸法線の端は載るが、通り芯に使わないと人が確認した"
            q = question(qid, "2-1", label, "この線は通り芯ですか", why, [REJECT_GRID])
            q.update({"状態": "閉じた", "答え": submitted, "図": [number], "頁": page_label})
            questions.append(q)
            records.append(record(g["番号"], "通り芯に使わない線", {"端_紙pt": g["線"]["端"]}, "確定", "人",
                                  ["D4", "D9"], why, page_label, check="通った", depends=depends, question=qid))
            continue
    ordered = [g for g in ordered if not g.get("対象外")]
    step = next(iter(first["向き"].values()), None) if len(first["向き"]) == 1 else None
    # 2-3 崩れた丸 → Q3（両隣は名前の読めた通り芯）
    for i, g in enumerate(ordered):
        if g["名前"] or g.get("崩れ") not in ("丸の中の文字が無い", "丸の中の文字が名前の形でない"):
            continue
        left = next((o["名前"] for o in reversed(ordered[:i]) if o["名前"]), None)
        right = next((o["名前"] for o in ordered[i + 1:] if o["名前"]), None)
        summary["崩れた丸"] += 1
        q3_number = f"Q3-{g['番号']}"
        request = {"型": "Q3", "番号": q3_number, "役": "読む役", "問い": Q3_PROMPT.format(左=left or "なし", 右=right or "なし"),
                   "頁": page_label, "図": number, "切り出し_pt": g["丸の範囲_pt"], "両隣": [left, right],
                   "文字データ": g["丸の文字"] or None, "見せる物": "丸 1 つの切り出しと、両隣の通り芯の名前"}
        got = ask_q3(reader, request, left, right, words)
        summary["AI に聞いた回数"] += got["呼んだ回数"]
        if got["試行"]:
            ai.append({"番号": q3_number, "型": "Q3", "依頼": {k_: v for k_, v in request.items() if k_ != "問い"},
                       "試行": got["試行"], "結果": got["結果"]})
        g["Q3"] = {"番号": q3_number, "結果": got["結果"], "読んだ名前": got.get("読んだ名前"),
                   "答え": got.get("答え"), "試行": got["試行"]}
        if got["結果"] == "通った":
            g.update({"名前": got["名前"], "出どころ": got["出どころ"]})
            g.pop("崩れ", None)
            g["Q3 の番号"] = q3_number
        else:
            candidates = neighbour_candidates(left, right, step)
            candidates += [n for n in got["読んだ名前"] if n not in candidates]   # 読む役が読んだ名前も候補に（確かめは人）
            g["候補"] = candidates
            g["崩れの問い"] = ("2-3", {"呼んでいない": "読む役を呼んでいない（AI なしの流し）",
                                    "不明": "読む役も名前を決められない",
                                    "通らない": "読む役の名前が両隣との並びに入らない（読み直し Q11 でも通らない）"}[got["結果"]])
    names = [g["名前"] for g in ordered]
    check = sequence_check(names)
    step = next(iter(check["向き"].values()), None) if len(check["向き"]) == 1 else step
    dup = set(check["重なり"])
    for i, g in enumerate(ordered):
        g_number = g["番号"]
        left = next((o["名前"] for o in reversed(ordered[:i]) if o["名前"]), None)
        right = next((o["名前"] for o in ordered[i + 1:] if o["名前"]), None)
        where = f"{label} の通り芯（{key}・位置 {g['位置']}）"
        if g["名前"] and g["名前"] not in dup:
            g["状態"] = "確定"
            if g.get("回答の問い") == f"Q-{g_number}" and g_number.startswith(f"{base}-"):
                step_no = "2-3" if g.get("崩れ") in ("丸の中の文字が無い", "丸の中の文字が名前の形でない") else "2-1"
                q = question(g["回答の問い"], step_no, where, "この通り芯の名前を確かめてください",
                             g.get("崩れ") or "同じ図の別の通り芯と名前が重なる", g["名前の候補"])
                q.update({"図": [number], "頁": page_label, "範囲_紙pt": g.get("丸の範囲_pt"),
                          "状態": "閉じた", "答え": answers[q["番号"]], "記録": g_number})
                questions.append(q)
            g["出どころ"] = g["出どころ"] or "線+文字"
            reason = (f"{g['見分け']}の端の丸の中の文字「{g['名前']}」" if g["出どころ"] == "線+文字"
                      else "人が名前を指定した" if g["出どころ"] == "人"
                      else f"丸の中の文字が読めず、読む役（{g['出どころ']}）の名前が両隣（{left}・{right}）との並びに入る")
        else:
            g["状態"] = "不明"
            if g["名前"] in dup:
                ask = f"{where}の名前「{g['名前']}」が同じ図の別の通り芯と重なります。どれが正しい名前ですか"
                why = "名前の並びに重なり（2-1 の確かめ・通り芯は土台なので仮にしない・D9）"
                step_no, candidates = "2-1", [g["名前"]] + neighbour_candidates(left, right, step)
            elif g.get("崩れ") == UNNAMED_AT_DIMENSION:
                ask = f"{where}は端の丸が無い一点鎖線で、寸法線の端が載っています。この通り芯の名前はどれですか"
                why = "2-1 の通常でない時: 位置は寸法線の端と一点鎖線の交わり、名前は隣の並びから候補（土台なので仮にしない・D9）"
                step_no, candidates = "2-1", [*neighbour_candidates(left, right, step), REJECT_GRID]
            elif g.get("崩れ") == "両端の丸の名前が違う":
                ask = f"{where}の両端の丸の名前が違います（{'・'.join(g['名前の候補'])}）。どちらが正しいですか"
                why = "2-1 の確かめ: 1 本の通り芯に名前は 1 つ（土台なので仮にしない・D9）"
                step_no, candidates = "2-1", list(g["名前の候補"])
            else:
                step_no, why = g.get("崩れの問い", ("2-3", "丸の中の文字が読めない"))
                ask = f"{where}の丸の中の名前を打ち込んでください（両隣は {left or 'なし'} と {right or 'なし'}）"
                why = f"2-3: {why}。並びから推した名前を候補にする（土台なので仮にしない・D9）"
                candidates = g.get("候補") or neighbour_candidates(left, right, step)
            q = question(f"Q-{g_number}", step_no, where, ask, why, candidates, stops=f"{label} のこの通り芯に頼る値")
            q.update({"図": [number], "頁": page_label, "範囲_紙pt": g.get("丸の範囲_pt")})
            if g.get("Q3"):
                q["前の問い"] = g["Q3"]["番号"]
                q["読む役の根拠"] = g["Q3"]["試行"]
            questions.append(q)
            g["問い"] = q["番号"]
        records.append(record(
            g_number, f"{where} の名前と位置",
            {"名前": g["名前"] or "不明", "向き": g["向き"], "位置": g["位置"], "単位": summary["単位"],
             "角度": g["角度"], "端の丸": g["丸"], "見分け": g["見分け"], "注意": g["注意"]},
            g["状態"], g["出どころ"] or "線", ["D4", "D9"] + (["D28"] if g["向き"] == "斜め" else [])
            + (["D14", "D54"] if g.get("Q3") else []),
            reason if g["状態"] == "確定" else why, page_label, check="通った" if g["状態"] == "確定" else "通らない",
            depends=depends, question=g["問い"] or g.get("回答の問い") or (g.get("Q3") or {}).get("番号"),
            ai_answer=(g.get("Q3") or {}).get("答え"),   # after.json ⑤: AI の答えの JSON をそのまま
            bbox_pt=g["丸の範囲_pt"], mm_per_pt=k_real))
    # 並びの抜け（間に線が無い名前）は図ごとに 1 問
    gap_q = None
    confirmed_absent = []
    if check["抜け"]:
        # 間に名前の決まらない通り芯（崩れた丸・丸の無い線）がある抜けは、その通り芯の問いで聞く（同じ事を 2 度聞かない）
        missing = [n for gap in check["抜けの位置"] for n in gap["名前"]
                   if n not in names and not any(ordered[j]["名前"] is None for j in range(gap["間"][0] + 1, gap["間"][1]))]
        if missing:
            gap_q = question(f"Q-{base}-gap", "2-1", f"{label} の {key} 通り",
                             f"{label} の {key} 通りの並びに {'・'.join(missing)} が見つかりません。この図に描かれていますか",
                             "2-1 の確かめ（名前の並びが連続）が通らない。通り芯は土台なので仮にしない（D9）",
                             ["この図には描かれていない", "描かれている（図の上で指す）"],
                             stops=f"{label} の {key} 通りの通り芯間の寸法")
            submitted = answers.get(gap_q["番号"])
            if isinstance(submitted, dict) and submitted.get("選んだ") == "この図には描かれていない":
                confirmed_absent = missing
                gap_q.update({"状態": "閉じた", "答え": submitted})
                check["連続"] = (set(missing) == set(check["抜け"]) and not check["重なり"] and not check["外れ"])
            questions.append(gap_q)
    # 2-2: 平行な斜めの通り芯の間を寸法の文字で照らす
    spacing = []
    if key.startswith("斜め"):
        spacing = _oblique_spacing(ordered, figure, label, page_label, base, k, k_real, records, questions, answers)
    seq_record = record(
        f"{base}-seq", f"{label} の {key} 通りの名前の並び",
        {"並び": check["並び"], "連続": check["連続"], "向き": {s: ("番号が増える" if v > 0 else "番号が減る")
                                                               for s, v in check["向き"].items()},
         "抜け": check["抜け"], "重なり": check["重なり"], "外れ": check["外れ"],
         "図にないと確認": confirmed_absent,
         "並べた向き": {"X": "左→右", "Y": "下→上"}.get(key, "線に直角な向き")},
        "確定" if check["連続"] else "不明", "人" if confirmed_absent else "線+文字", ["D4", "D9"],
        ("図に描かれていない通り芯を人が確認した" if confirmed_absent else "名前の並びが連続")
        if check["連続"] else "名前の並びが連続でない（抜け・重なり・外れは値の欄）",
        page_label, check="通った" if check["連続"] else "通らない", depends=[g["番号"] for g in ordered],
        question=gap_q["番号"] if gap_q else None)
    records.append(seq_record)
    summary["連続"][key] = check["連続"]
    return {"並び": check["並び"], "連続": check["連続"], "確かめ": check, "通り芯": [g["番号"] for g in ordered],
            "間隔": spacing}


def _normal_dimensions(raw, normal):
    """斜め通り芯に直交する向きへ回して、通常の寸法線の検査を使う。"""
    nx, ny = normal

    def point(x, y):
        return (x * nx + y * ny, x * -ny + y * nx)

    def box(b):
        corners = [point(x, y) for x in (b[0], b[2]) for y in (b[1], b[3])]
        return [min(p[0] for p in corners), min(p[1] for p in corners),
                max(p[0] for p in corners), max(p[1] for p in corners)]

    transformed = s0.PageRaw(raw.page, raw.size,
                            segments=[(*point(*v[:2]), *point(*v[2:4]), *v[4:]) for v in raw.segments],
                            fills=[(box(b), c, opacity) for b, c, opacity in raw.fills],
                            words=[{**w, "bbox": box(w["bbox"]), "dir": "h"} for w in raw.words])
    return s0.dimension_pairs(transformed)


def _oblique_spacing(ordered: list[dict[str, Any]], figure: dict[str, Any], label: str, page_label: str, base: str,
                     k: float, k_real: float | None, records: list, questions: list, answers=None) -> list[dict[str, Any]]:
    """2-2 の確かめ: 隣り合う平行な斜めの通り芯の、直角に測った間隔（実寸）と、間にある寸法の文字を 20 mm で照らす。
    縮尺が決まっていない図は照らさず「縮尺待ち（2-4b）」"""
    out = []
    raw = figure_raw(figure)
    normal = ordered[0]["線"]["n"] if ordered else None
    pairs = _normal_dimensions(raw, normal) if k_real and normal else []
    for i, (a, b) in enumerate(zip(ordered, ordered[1:])):
        gap_pt = abs(b["offset_pt"] - a["offset_pt"])
        number = f"{base}-spacing-{i + 1}"
        target = f"{label} の斜めの通り芯 {a['名前'] or '?'}〜{b['名前'] or '?'} の間隔"
        if not k_real:
            records.append(record(number, target, {"間隔": round(gap_pt * k, 1), "単位": "紙の上の mm"}, "仮", "線",
                                  ["D28", "D67"], "縮尺が決まっていない図（2-4b で縮尺を決め直してから照らす）",
                                  page_label, check="未", depends=[a["番号"], b["番号"]]))
            out.append({"番号": number, "結果": "縮尺待ち"})
            continue
        gap_mm = gap_pt * k_real
        lo, hi = sorted((a["offset_pt"], b["offset_pt"]))
        matches = {p["value"] for p in pairs if p["axis"] == "h"
                   and all(abs(x - y) <= s0.GRID_END_TOL_PT for x, y in zip(sorted(p["line"][::2]), (lo, hi)))
                   and abs(p["value"] - gap_mm) <= SPACING_TOL_MM}
        found = next(iter(matches)) if len(matches) == 1 else None
        submitted = (answers or {}).get(f"Q-{number}")
        manual = submitted.get("寸法_mm") if isinstance(submitted, dict) else None
        if found is None and type(manual) in (float, int) and math.isfinite(manual) and manual > 0 and abs(manual - gap_mm) <= SPACING_TOL_MM:
            records.append(record(number, target, {"間隔_mm": manual}, "確定", "人",
                                  ["D16", "D28", "D59"], "入力された間隔と線を照合した", page_label,
                                  check="通った", depends=[a["番号"], b["番号"]], question=f"Q-{number}"))
            out.append({"番号": number, "結果": "合う", "間隔": manual})
            continue
        if found is not None:
            records.append(record(number, target, {"間隔": round(gap_mm, 1), "寸法の文字": found}, "確定", "線+文字",
                                  ["D28", "D2"], f"直角に測った間隔 {gap_mm:.1f} mm と寸法の文字 {found} が {SPACING_TOL_MM:.0f} mm の中",
                                  page_label, check="通った", depends=[a["番号"], b["番号"]], mm_per_pt=k_real))
            out.append({"番号": number, "結果": "合う", "間隔": round(gap_mm, 1), "寸法の文字": found})
        else:
            q = question(f"Q-{number}", "2-2", target,
                         f"{target}を打ち込んでください（直角に測った間隔 {gap_mm:.0f} mm が候補）",
                         "2-2 の確かめ: 間にある寸法の文字と直角に測った間隔が 20 mm の中で合わない（照らせない）",
                         [round(gap_mm)], stops=f"{target}に頼る値")
            questions.append(q)
            records.append(record(number, target, {"間隔": round(gap_mm, 1), "寸法の文字": None}, "不明", "線",
                                  ["D28", "D9"], "間にある寸法の文字と照らせない（止めて人に聞く）", page_label,
                                  check="通らない", depends=[a["番号"], b["番号"]], question=q["番号"], mm_per_pt=k_real))
            out.append({"番号": number, "結果": "人に聞く", "間隔": round(gap_mm, 1)})
    return out
