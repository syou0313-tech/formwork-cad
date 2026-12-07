"""読取のハーネス v2 の S2 土台のうち、高さの基準（2-10・2-10b）。設計書 v2.65 の steps.json。

| 手 | やること | 決まり | 通常でない時 | それも無い時 |
|---|---|---|---|---|
| 2-10 高さの基準（通常） | 全部の高さを「1 階 FL＝0 の mm」に直して 1 つの高さの台帳に持つ。階高と各階の FL は軸組図か断面図の ▽FL の記号と階高の寸法を正、設計 GL は特記か断面図の「設計 GL＝{高さ}」、梁天端の既定は注記の文。図どうしで食い違ったら軸組図を正にして質問に上げる | D30 | 2-10b の道 | 起きない（2-10b に必ず回る） |
| 2-10b 高さの基準（通常でない時） | ① 軸組図・断面図が無い → 特記の階高表・柱リストの階高の欄 ② FL の記号が無く階高の寸法だけ → 1 階 FL＝0 から積み上げる ③ 設計 GL の書き込みが無い → 「1FL＝GL＋{高さ}」から逆に出す ④ 別の基準（KBM・SL など）→ 図の中の換算の書き込みで直す ⑤ 梁天端の既定の注記が無い → 「梁天端＝スラブ天端」を仮 ⑥ 階の中で床の高さが違う → 区画ごとに FL を持つ（7-4） ⑦ どれでも決まらない → その高さに頼る値を止めて人に聞く | D30・D9 | ①〜⑥ の順 | 止めて人に聞く（I1） |

確かめ: 階高の和＝建物の高さ（階の線の間をまたぐ寸法があれば）／各階の FL の差＝階高／どの道で決めたかを記録に残す（⑤ は仮）。

作りの決め（設計書に書いていない所・decided.md に残す）:
- 階の線の位置: ▽ の記号（名前の下の短い横線と、その両端から下へ集まる 2 本の斜めの線）の頂点。▽ が無ければ名前のすぐ下の
  長い横線。どちらも無い名前は位置を持たない（文字だけの道）。
- 階高の値: 隣り合う階の線の間を覆う縦の寸法の数字のうち、縮尺が決まった図では線の間隔と 20 mm の中で合う物（2-4 と同じ）。
  数字が無ければ測った値を「仮」にする（高さは寸法の数字が正・D30）。縮尺の決まらない図は両端が 2 本の階の線に載る数字だけ「仮」。
- 図の重み: 軸組図 → 断面図 → ほか。同じ重みの図どうしの食い違いは使わずに I1 で聞き、軽い図の食い違いは軸組図を正にして聞く。
- 棟: 呼ぶ側が図ごとに渡す（既定「全体」）。別棟の階を混ぜない。通り芯の名前の系から作る口は building_of。
- 「2FL-100」「RFL+280」のような FL に差の付いた名前は、区画の FL の候補（⑥・仮・7-4 で決める）にする。
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Iterable

from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s2_grid as grid

VERSION = "harness-v2-s2-levels-1"   # 1: 2-10 高さの基準（通常）・2-10b 高さの基準（通常でない時）
STAGE = grid.STAGE
KIND = "高さの基準"
INPUT_OF = {"2-10": "I1", "2-10b": "I1"}   # inputs.json の steps（2-10 の問いは 2-10b の道で出す）
BASE = "1FL"                  # 高さの台帳の原点（1 階 FL＝0）
GL = "GL"                     # 設計 GL（SGL・設計GL・GL）
KBM = "KBM"                   # 別の基準（KBM・BM）
WHOLE = "全体"                # 棟が 1 つの時の名前
HEIGHT_TOL_MM = 20.0          # 階高の数字と線の間隔（実寸）の差の上限（2-4 と同じ）
END_TOL_PT = s0.GRID_END_TOL_PT
SAME_LEVEL_PT = 1.0           # 同じ名前の階の線が図の中で割れているとみる差（pt）
ROLE_RANK = {"軸組図": 0, "断面図": 1}   # 図の重み（小さいほど正）
OTHER_RANK = 2
BEAM_TOP_DEFAULT = "スラブ天端"   # ⑤ 梁天端の既定（注記が無い時の仮）
SPLIT_STEP = "7-4"            # ⑥ 区画ごとの FL を決める手

_FLOOR = r"(?P<floor>B\d+|\d+|R|PH\d*)"
_LEVEL = re.compile(rf"^{_FLOOR}FL(?P<off>[+-][\d,]+)?$")
_GL = re.compile(r"^(?:S|設計)?GL$")
_TABLE_FLOOR = re.compile(rf"^{_FLOOR}(?:F|階|FL)$")
_POINT = r"(?:B\d+|\d+|R|PH\d*)?(?:FL|SL)|(?:S|設計)?GL|K?BM"
_EQUATION = re.compile(rf"(?P<a>{_POINT})=(?P<b>{_POINT})(?:(?P<s>[+-])(?P<n>[\d,]+))?")
_DESIGN_GL = re.compile(r"(?:設計GL|SGL)=([+-]?[\d,]+)(?:MM)?(?![\d,.])")
_BEAM_TOP = re.compile(r"梁(?:天端|上端)")
_DEFAULT_WORDS = ("特記なき", "特記無き", "特記のない", "特記の無い", "とする")


def norm(text: Any) -> str:
    t = unicodedata.normalize("NFKC", str(text or ""))
    for a, b in (("−", "-"), ("－", "-"), ("‐", "-"), ("▽", ""), ("▼", ""), (" ", ""), ("　", "")):
        t = t.replace(a, b)
    return t.upper()


def point_name(text: str) -> str:
    """式や名前の点を台帳の名前にする（SGL・設計GL → GL、BM → KBM）"""
    if _GL.match(text):
        return GL
    if text in ("BM", "KBM"):
        return KBM
    return text


def floor_key(name: str) -> float | None:
    """階の並び（B2 < B1 < 1 < 2 … < R < PH）。FL の名前でなければ None"""
    m = _LEVEL.match(name) or _TABLE_FLOOR.match(name)
    if not m:
        return None
    f = m.group("floor")
    if f.startswith("B"):
        return -float(f[1:])
    if f == "R":
        return 1000.0
    if f.startswith("PH"):
        return 1001.0 + float(f[2:] or 0)
    return float(f)


def floor_identifier(name: str) -> str | None:
    text = norm(name)
    match = _LEVEL.fullmatch(text) or _TABLE_FLOOR.fullmatch(text)
    return f"{match['floor']}FL" if match else None


def relative_height(book: dict[str, Any], floor: str, height_mm: int | None) -> dict[str, Any] | None:
    """S7 に渡す高さ。値と階の床高が決まった時だけ、床からの差を返す。"""
    key = floor_identifier(floor)
    entry = book["階"].get(key)
    if height_mm is None or entry is None or entry["状態"] != "確定":
        return None
    return {"階識別子": key, "床からの高さ_mm": height_mm - entry["高さ_1階基準_mm"]}


def building_of(grid_names: Iterable[str]) -> str:
    """通り芯の名前の系（頭の X・Y を除いた文字）から棟の名前を作る（XA・YA → 「A」）。名前が無ければ全体"""
    heads = set()
    for name in grid_names:
        k = grid.parse_name(name)
        if k and k["系"] not in ("", "（英字）"):
            heads.add(k["系"][1:] if k["系"][:1] in "XY" and len(k["系"]) > 1 else k["系"])
    return "・".join(sorted(heads)) or WHOLE


def question(number: str, step: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "") -> dict[str, Any]:
    out = s0.question(number, KIND, target, ask, reason, candidates, stops)
    out.update({"段": STAGE, "手": step, "入力の型": INPUT_OF[step]})
    return out


# ---------------------------------------------------------------------------------------------
# 図 1 つの階の線と階高（2-10）
# ---------------------------------------------------------------------------------------------

def _horizontal(seg) -> bool:
    return abs(seg[3] - seg[1]) <= 0.05 and abs(seg[2] - seg[0]) > 0.05


def level_apex(raw: s0.PageRaw, box: list[float]) -> tuple[float, float] | None:
    """文字に隣接する▽の頂点を紙の座標で返す。"""
    x0, y0, x1, y1 = box
    h = max(y1 - y0, 0.5)
    best: tuple[float, tuple[float, float]] | None = None
    for s in raw.segments:
        if not _horizontal(s):
            continue
        a, b = sorted((s[0], s[2]))
        if not (0.3 * h <= b - a <= 2.5 * h and y1 - 0.6 * h <= s[1] <= y1 + 0.8 * h and x0 - h <= (a + b) / 2 <= x1 + h):
            continue
        lows = []
        for t in raw.segments:
            if _horizontal(t) or abs(t[2] - t[0]) <= 0.05:
                continue
            for (px, py), (qx, qy) in (((t[0], t[1]), (t[2], t[3])), ((t[2], t[3]), (t[0], t[1]))):
                if abs(py - s[1]) <= 0.3 and min(abs(px - a), abs(px - b)) <= 0.3 and qy > py and a - 0.3 <= qx <= b + 0.3:
                    lows.append((qx, qy))
        if len(lows) >= 2 and all(max(axis) - min(axis) <= 0.5 for axis in zip(*lows)):
            apex = tuple(round(sum(axis) / len(axis), 3) for axis in zip(*lows))
            if best is None or abs(s[1] - y1) < best[0]:
                best = (abs(s[1] - y1), apex)
    return best[1] if best else None


def level_y(raw: s0.PageRaw, box: list[float]) -> tuple[float | None, str | None]:
    """階の線の高さ（pt）と根拠を返す。"""
    apex = level_apex(raw, box)
    if apex:
        return apex[1], "▽の頂点"
    x0, y0, x1, y1 = box
    h = max(y1 - y0, 0.5)
    under = [s[1] for s in raw.segments if _horizontal(s) and abs(s[2] - s[0]) >= 3 * h
             and y1 - 0.3 * h <= s[1] <= y1 + 2 * h and min(s[0], s[2]) <= x1 + 3 * h and max(s[0], s[2]) >= x0 - 3 * h]
    if under:
        return round(min(under), 3), "名前の下の線"
    return None, None


def read_levels(figure: dict[str, Any], page_label: str, role: str | None = None) -> dict[str, Any]:
    """図 1 つの 2-10。戻り値 {levels, offsets, edges, totals, questions, summary}。
    levels は {名前: {高さ_紙pt, 見つけ方}}、edges は隣り合う階の差 {下, 上, 値, 状態, 出どころ, 図, 頁, 役目, 重み}、
    totals は階の線をまたぐ寸法（建物の高さの確かめ・{下, 上, 値}）"""
    number = figure.get("number") or "図"
    raw = grid.figure_raw(figure)
    k_real = grid.data_scale(figure)[2]
    if (figure.get("check") or {}).get("result") == "保留" or (figure.get("決め直し") or {}).get("0-7") == "保留":
        k_real = None
    guard = s0.measure_guard(figure, "2-10", "階高") if k_real else None
    if guard:
        k_real = None                       # 縮尺の要らない図は測らない（書いてある数字だけ）
    rank = ROLE_RANK.get(role or "", OTHER_RANK)
    found: dict[str, list[tuple[float | None, str | None]]] = defaultdict(list)
    offsets: list[dict[str, Any]] = []
    for word in raw.words:
        t = norm(word["text"])
        m = _LEVEL.match(t)
        if m and m.group("off"):
            offsets.append({"名前": t, "基準": f"{m.group('floor')}FL", "差": int(m.group("off").replace(",", "")),
                            "図": number, "頁": page_label, "範囲_紙pt": word["bbox"]})
            continue
        name = floor_identifier(t) if not _GL.match(t) else GL
        if name:
            position = level_y(raw, word["bbox"])
            if m or name == GL or position[0] is not None:
                found[name].append(position)
    levels: dict[str, dict[str, Any]] = {}
    split: list[str] = []
    for name, ys in found.items():
        placed = [y for y in ys if y[0] is not None]
        if placed and max(y[0] for y in placed) - min(y[0] for y in placed) > SAME_LEVEL_PT:
            split.append(name)
            continue
        levels[name] = {"高さ_紙pt": placed[0][0] if placed else None, "見つけ方": placed[0][1] if placed else None}
    questions: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    totals: list[dict[str, Any]] = []
    placed = sorted(((v["高さ_紙pt"], n) for n, v in levels.items() if v["高さ_紙pt"] is not None), reverse=True)
    floors = [(y, n) for y, n in placed if n != GL]
    order_ok = [n for _, n in floors] == sorted((n for _, n in floors), key=lambda n: floor_key(n) or 0)
    summary = {"階の名前": len(levels), "位置": len(placed), "階高": 0, "確定": 0, "仮": 0, "問い": 0,
               "割れた名前": len(split), "区画の FL": len(offsets)}
    if not order_ok:
        q = question(f"Q-{number}-levels-order", "2-10b", f"{page_label} の図 {number}",
                     f"{page_label} の図 {number} の階の名前の上下の並び（{'・'.join(n for _, n in floors)}）が階の順と合いません。"
                     "各階の FL（1 階 FL＝0 の mm）を打ち込んでください",
                     "2-10: 階の線の上下と名前の順が食い違う（読み違いの恐れ・高さは土台なので仮にしない・D30 の ⑦）",
                     [n for _, n in floors], stops=f"図 {number} の高さ")
        questions.append(q)
        summary["問い"] = 1
        return {"levels": levels, "offsets": offsets, "edges": [], "totals": [], "questions": questions,
                "summary": summary, "図": number, "頁": page_label, "役目": role}
    pairs = [p for p in s0.dimension_pairs(raw) if p["axis"] == "v"]

    def covering(lo: float, hi: float) -> list[int]:
        return sorted({p["value"] for p in pairs if min(p["line"][1], p["line"][3]) <= lo + END_TOL_PT
                       and max(p["line"][1], p["line"][3]) >= hi - END_TOL_PT})

    def exact(lo: float, hi: float) -> list[int]:
        return sorted({p["value"] for p in pairs if abs(min(p["line"][1], p["line"][3]) - lo) <= END_TOL_PT
                       and abs(max(p["line"][1], p["line"][3]) - hi) <= END_TOL_PT})

    for (y_low, low), (y_up, up) in zip(placed, placed[1:]):
        gap_pt = y_low - y_up
        edge = {"下": low, "上": up, "値": None, "状態": "不明", "出どころ": None, "図": number, "頁": page_label,
                "役目": role, "重み": rank, "間隔_紙pt": round(gap_pt, 3), "寸法の数字": []}
        if k_real:
            gap_mm = gap_pt * k_real
            values = covering(y_up, y_low)
            fit = sorted({v for v in values if abs(v - gap_mm) <= HEIGHT_TOL_MM})
            edge["線の間隔_mm"] = round(gap_mm, 1)
            edge["寸法の数字"] = fit or values
            if len(fit) == 1:
                edge.update({"値": fit[0], "状態": "確定", "出どころ": "線+文字"})
                if not any(obs[1] == "▽の頂点" for obs in found[low] + found[up]):
                    edge["道"] = "②"
            elif not values:
                edge.update({"出どころ": "階高の寸法の数字なし"})
            elif not fit:
                edge.update({"出どころ": "寸法の数字と線の間隔が食い違う"})
            else:
                edge.update({"状態": "不明", "出どころ": "合う数字が 2 つ以上"})
        else:
            values = exact(y_up, y_low)
            edge["寸法の数字"] = values
            if len(values) == 1:
                edge.update({"値": values[0], "状態": "仮", "出どころ": "文字（縮尺の決まらない図）"})
        if edge["値"] is None:
            q = question(f"Q-{number}-height-{low}-{up}", "2-10b", f"{low}〜{up} の階高",
                         "この二つの階の高さの差を mm で教えてください",
                         edge["出どころ"] or "この二つの階に結び付く寸法が決まらない",
                         edge["寸法の数字"], stops=f"{up} の高さに頼る値")
            questions.append(q)
        else:
            edges.append(edge)
            summary["階高"] += 1
            summary[edge["状態"]] += 1
    summary["問い"] = len(questions)
    if len(floors) >= 3:
        (y_low, low), (y_up, up) = floors[0], floors[-1]
        printed = exact(y_up, y_low)
        if len(printed) == 1:
            totals.append({"下": low, "上": up, "値": printed[0], "図": number, "頁": page_label})
    return {"levels": levels, "offsets": offsets, "edges": edges, "totals": totals, "questions": questions,
            "summary": summary, "図": number, "頁": page_label, "役目": role, "割れた名前": split}


# ---------------------------------------------------------------------------------------------
# 文字の道（③ ④ ⑤ ①）
# ---------------------------------------------------------------------------------------------

def equations(texts: Iterable[tuple[str, str, str]]) -> list[dict[str, Any]]:
    """「1FL＝GL＋300」「設計GL＝KBM＋1500」の形の文字（③ ④）。texts は (文字, 頁, 図)。戻り値は差の辺の一覧"""
    out = []
    for text, page, number in texts:
        text_norm = norm(text)
        for m in _DESIGN_GL.finditer(text_norm):
            out.append({"下": BASE, "上": GL, "値": int(m[1].replace(",", "")), "状態": "確定",
                        "出どころ": f"文字（{text.strip()}）", "図": number, "頁": page,
                        "役目": None, "重み": OTHER_RANK, "道": "通常"})
        for m in _EQUATION.finditer(text_norm):
            a, b = point_name(m.group("a")), point_name(m.group("b"))
            if a == b:
                continue
            n = int((m.group("n") or "0").replace(",", ""))
            value = n if m.group("s") != "-" else -n
            road = "④" if KBM in (a, b) or a.endswith("SL") or b.endswith("SL") else "③"
            out.append({"下": b, "上": a, "値": value, "状態": "確定", "出どころ": f"文字（{text.strip()}）",
                        "図": number, "頁": page, "役目": None, "重み": OTHER_RANK, "道": road})
    return out


def beam_top_rules(texts: Iterable[tuple[str, str, str]]) -> list[dict[str, Any]]:
    """梁天端の既定の注記（「特記なき梁天端はスラブ天端とする」など）。D13 と同じ決まりの台帳の行の候補"""
    out = []
    for text, page, number in texts:
        t = norm(text)
        if not _BEAM_TOP.search(t) or not any(w in t for w in _DEFAULT_WORDS):
            continue
        m = re.search(r"FL([+-][\d,]+)", t)
        if "スラブ天端" in t:
            value, state = {"既定": BEAM_TOP_DEFAULT}, "確定"
        elif m or re.search(r"天端(は|=)?FL", t):
            value, state = {"既定": "FL", "床からの高さ_mm": int(m.group(1).replace(",", "")) if m else 0}, "確定"
        else:
            value, state = {"既定": None, "原文": text.strip()}, "仮"     # 形に直せない文は 2-11b（Q13）へ
        out.append({**value, "原文": text, "状態": state, "出どころ": f"注記（{text.strip()}）", "頁": page, "図": number})
    return out


def table_heights(figure: dict[str, Any], page_label: str, role: str | None = None) -> list[dict[str, Any]]:
    """① 特記の階高表・柱リストの階高の欄。「階高」の見出しの列（または行）と、階の名前の行（または列）の交わる数字。
    戻り値は階の差の辺（n 階の FL → 次の階の FL）"""
    raw = grid.figure_raw(figure)
    words = [(norm(w["text"]), w["bbox"]) for w in raw.words]
    heads = [b for t, b in words if "階高" in t]
    floors = [(t, b) for t, b in words if _TABLE_FLOOR.match(t)]
    numbers = [(s0.dimension_value(t), b) for t, b in words if s0.dimension_value(t)]
    if not heads or not floors or not numbers:
        return []
    got: dict[str, set[int]] = defaultdict(set)
    for t, fb in floors:
        fh, fw = fb[3] - fb[1], fb[2] - fb[0]
        for value, nb in numbers:
            cx, cy = (nb[0] + nb[2]) / 2, (nb[1] + nb[3]) / 2
            for hb in heads:
                row = fb[1] - 0.5 * fh <= cy <= fb[3] + 0.5 * fh and hb[0] - (hb[2] - hb[0]) <= cx <= hb[2] + (hb[2] - hb[0])
                col = fb[0] - 0.5 * fw <= cx <= fb[2] + 0.5 * fw and hb[1] - (hb[3] - hb[1]) <= cy <= hb[3] + (hb[3] - hb[1])
                if row or col:
                    got[f"{_TABLE_FLOOR.match(t).group('floor')}FL"].add(value)
    order = sorted({floor_identifier(t) for t, _ in floors}, key=lambda n: floor_key(n) or 0)
    out = []
    for i, low in enumerate(order):
        if len(got[low]) != 1 or i + 1 == len(order):
            continue
        up = order[i + 1]
        low_rank, up_rank = floor_key(low), floor_key(up)
        if up_rank not in (low_rank + 1, 1 if low_rank == -1 else low_rank + 1) and up != "RFL":
            continue
        state = "確定"
        out.append({"下": low, "上": up, "値": next(iter(got[low])), "状態": state, "出どころ": "文字（階高表）",
                    "図": figure.get("number"), "頁": page_label, "役目": role, "重み": OTHER_RANK, "道": "①"})
    return out


# ---------------------------------------------------------------------------------------------
# 高さの台帳（2-10・2-10b）
# ---------------------------------------------------------------------------------------------

def _record(number: str, target: str, value: Any, state: str, source: str, rules: list[str], reason: str,
            page: str | None, check: str = "未", depends: Iterable[str] = (), q: str | None = None) -> dict[str, Any]:
    return grid.record(number, target, value, state, source, rules, reason, page, check=check, depends=depends,
                       question=q)


def _solve(edges: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """1FL＝0 から辺をたどって点の高さを出す。重みの小さい（正の）辺から先に使う。戻り値 (点, 食い違い)"""
    by_pair: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        by_pair[(e["下"], e["上"])].append(e)
    chosen: list[dict[str, Any]] = []
    clashes: list[dict[str, Any]] = []
    for (low, up), group in by_pair.items():
        best = min(e["重み"] for e in group)
        top = [e for e in group if e["重み"] == best]
        sure = [e for e in top if e["状態"] == "確定"] or top
        values = sorted({e["値"] for e in sure})
        if len(values) > 1:
            clashes.append({"下": low, "上": up, "値": values, "図": sorted({e["図"] for e in sure}), "使う": False})
            continue
        pick = next(e for e in sure if e["値"] == values[0])
        chosen.append(pick)
        lighter = sorted({e["値"] for e in group if e["重み"] > best and e["値"] != values[0]})
        if lighter:
            clashes.append({"下": low, "上": up, "値": [values[0]] + lighter, "図": sorted({e["図"] for e in group}),
                            "使う": True, "正": pick["図"]})
    points: dict[str, dict[str, Any]] = {}
    has_base = any(BASE in (e["下"], e["上"]) for e in chosen)
    if not has_base:
        return points, clashes
    points[BASE] = {"値": 0, "状態": "確定", "辺": [], "道": set()}
    chosen.sort(key=lambda e: (e["重み"], e["状態"] != "確定"))
    while True:
        for e in chosen:
            low, up = e["下"], e["上"]
            if (low in points) == (up in points):
                continue
            frm, to, sign = (low, up, 1) if low in points else (up, low, -1)
            p = points[frm]
            state = "確定" if p["状態"] == e["状態"] == "確定" else "仮"
            points[to] = {"値": p["値"] + sign * e["値"], "状態": state, "辺": p["辺"] + [e],
                          "道": p["道"] | {e.get("道") or "通常"}}
            break
        else:
            break
    ambiguous = set()
    for e in chosen:
        low, up = e["下"], e["上"]
        if low not in points or up not in points:
            continue
        observed = points[up]["値"] - points[low]["値"]
        if observed == e["値"]:
            continue
        low_path, up_path = points[low]["辺"], points[up]["辺"]
        shared = [p for p in low_path if p in up_path]
        edges_only_here = [p for p in low_path + up_path if p not in shared]
        strong_path = max((p["重み"] for p in edges_only_here), default=e["重み"])
        prefer_path = strong_path < e["重み"]
        if not prefer_path:
            ambiguous.update(id(p) for p in edges_only_here)
        clashes.append({"下": low, "上": up, "値": sorted({observed, e["値"]}), "図": [e["図"]],
                        "使う": prefer_path, "正": "軸組図からの経路" if prefer_path else None})
    points = {name: p for name, p in points.items() if not any(id(e) in ambiguous for e in p["辺"])}
    return points, clashes


def _path(edges: list[dict[str, Any]]) -> str:
    return "・".join(f"{e['下']}→{e['上']} {e['値']}" for e in edges)


def height_ledger(items: Iterable[dict[str, Any]], notes: Iterable[tuple] = (),
                  floors: Iterable[str] = ()) -> dict[str, Any]:
    """2-10・2-10b。items は {figure, page, role, 棟} の一覧（棟の既定は全体）。notes は図の外の文字 (文字, 頁, 図)。
    戻り値 {棟: {名前: 台帳}, records, questions, summary}。台帳は {階, 階高, GL, 梁天端の既定, 区画の FL, 確かめ}"""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        groups[item.get("棟") or WHOLE].append(item)
    notes = list(notes)
    building_by_figure = {item["figure"]["number"]: key for key, items in groups.items() for item in items}
    distinct_floors = floors if isinstance(floors, dict) else {building: floors for building in groups or [WHOLE]}
    if not groups:
        groups[WHOLE] = []
    out: dict[str, Any] = {}
    records: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    roads: Counter = Counter()
    for building, members in sorted(groups.items()):
        expected = {name for floor in distinct_floors.get(building, []) if (name := floor_identifier(floor))}
        reads = [read_levels(i["figure"], i["page"], i.get("role")) for i in members if i.get("role") in ROLE_RANK]
        texts = [(t["text"], i["page"], i["figure"].get("number")) for i in members
                 for t in (i["figure"].get("data") or {}).get("texts") or []] + [
                     row[:3] for row in notes if (row[3] if len(row) > 3 else building_by_figure.get(row[2], WHOLE)) == building]
        for r in reads:
            questions.extend(r["questions"])
        edges = [e for r in reads for e in r["edges"]]
        road_story = "通常"
        if not reads:
            table = [e for i in members for e in table_heights(i["figure"], i["page"], i.get("role"))]
            if table:
                edges += table
                road_story = "①+②"
        edges += equations(texts)
        points, clashes = _solve(edges)
        observed = {name for r in reads for name in r["levels"] if floor_identifier(name)}
        missing = (expected | observed) - {name for name, p in points.items() if p["状態"] == "確定"}
        tag = re.sub(r"[^0-9A-Za-z]+", "", building) or "all"
        book: dict[str, Any] = {"階": {}, "階高": {}, "GL": None, "梁天端の既定": None, "区画の FL": [], "確かめ": {}}
        first_page = next((r["頁"] for r in reads if r["edges"]), members[0]["page"] if members else None)
        if not points or missing:
            # ⑦ どれでも決まらない: 1 階 FL につながる高さが無い → 高さに頼る値を止めて人に聞く（土台扱い・D9）
            names = sorted(missing, key=lambda n: floor_key(n) or -999)
            q = question(f"Q-S2-height-{tag}-floors", "2-10b", f"棟 {building} の各階の FL",
                         f"棟 {building} の各階の FL（1 階 FL＝0 の mm）と階高が図面から決まりません。各階の FL を打ち込んでください"
                         + (f"（図にある階の名前: {'・'.join(names)}）" if names else ""),
                         "2-10b の ①〜④ のどれでも 1 階 FL につながる高さが無い（軸組図・断面図・階高表・換算の書き込み）。"
                         "高さは土台なので仮にしない（D30 の ⑦・D9）", names, stops=f"棟 {building} の高さに頼る値（S7）")
            q["高さの入力"] = names or [BASE]
            # 画面の階ごとの欄が answer_floors と同じ確かめ（上の階ほど高い）をするための、ほかの階の高さ。
            q["ほかの階の高さ_mm"] = {name: p["値"] for name, p in points.items()
                                   if name not in q["高さの入力"] and name != GL and floor_key(name) is not None
                                   and type(p["値"]) is int}
            questions.append(q)
            records.append(_record(f"S2-height-{tag}-floors", f"棟 {building} の各階の FL", {"値": None, "道": "⑦"}, "不明",
                                   "読めない", ["D30", "D9"], q["理由"], first_page, check="通らない", q=q["番号"]))
            roads["⑦"] += 1
        for name, p in sorted(points.items(), key=lambda kv: (floor_key(kv[0]) is None, floor_key(kv[0]) or 0, kv[0])):
            road = "通常" if p["道"] <= {"通常"} else "+".join(sorted(p["道"] - {"通常"}))
            if name != BASE and floor_key(name) is not None and road == "①":
                road = road_story
            figs = sorted({e["図"] for e in p["辺"] if e.get("図")})
            entry = {"高さ_1階基準_mm": p["値"], "状態": p["状態"],
                     "道": road if name != BASE else "原点（1 階 FL＝0）", "頼った図": figs,
                     "高さの基準": BASE, "記録番号": f"S2-height-{tag}-{name}"}
            if floor_identifier(name):
                entry.update({"階識別子": name, "床からの高さ_mm": 0})
            if name == GL:
                book["GL"] = entry
            elif floor_key(name) is not None:
                book["階"][name] = entry
            else:
                book.setdefault("別の基準", {})[name] = entry
            roads[entry["道"]] += 1
            reason = ("1 階 FL＝0（高さの台帳の原点・D30）" if name == BASE else
                      f"{name} は 1 階 FL から {_path(p['辺'])} をたどった"
                      f"（{'・'.join(sorted({e['出どころ'] for e in p['辺']}))}・道 {entry['道']}）")
            records.append(_record(f"S2-height-{tag}-{name}", f"棟 {building} の {name} の高さ（1 階 FL＝0 の mm）",
                                   entry, p["状態"],
                                   "原点" if name == BASE else "図の階の線と寸法", ["D30"] + (["D9"] if p["状態"] != "確定" else []),
                                   reason, (p["辺"][0]["頁"] if p["辺"] else first_page), check="通った",
                                   depends=[f"{e['図']}-scale" for e in p["辺"] if e.get("図")]))
        floors = sorted(book["階"], key=lambda n: floor_key(n) or 0)
        for low, up in zip(floors, floors[1:]):
            book["階高"][f"{low}→{up}"] = book["階"][up]["高さ_1階基準_mm"] - book["階"][low]["高さ_1階基準_mm"]
        # 確かめ: 各階の FL の差＝階高（図ごとの辺と台帳の差）
        diff_ok = diff_ng = 0
        for e in edges:
            if e["下"] in points and e["上"] in points and e.get("道") in (None, "①", "②"):
                if points[e["上"]]["値"] - points[e["下"]]["値"] == e["値"]:
                    diff_ok += 1
                else:
                    diff_ng += 1
        # 確かめ: 階高の和＝建物の高さ（階の線をまたぐ寸法）
        total_ok = total_ng = 0
        for r in reads:
            for t in r["totals"]:
                if t["下"] in points and t["上"] in points:
                    if points[t["上"]]["値"] - points[t["下"]]["値"] == t["値"]:
                        total_ok += 1
                    else:
                        total_ng += 1
                        clashes.append({"下": t["下"], "上": t["上"], "値": sorted({t["値"], points[t["上"]]["値"] - points[t["下"]]["値"]}),
                                        "図": [t["図"]], "使う": True, "正": "階高の和"})
        book["確かめ"] = {"FL の差＝階高": {"通った": diff_ok, "通らない": diff_ng},
                         "階高の和＝建物の高さ": {"通った": total_ok, "通らない": total_ng,
                                                "寸法なし": int(not any(r["totals"] for r in reads))}}
        for i, c in enumerate(clashes):
            q = question(f"Q-S2-height-{tag}-clash-{i + 1}", "2-10b", f"棟 {building} の {c['下']}〜{c['上']} の高さ",
                         f"棟 {building} の {c['下']}〜{c['上']} の高さが図どうしで食い違います（{'・'.join(str(v) for v in c['値'])}）。"
                         "正しい値を打ち込んでください", "2-10: 図どうしで食い違ったら軸組図を正にして質問に上げる（D30）"
                         + ("。同じ重みの図どうしなので使っていない" if not c["使う"] else f"。今は {c.get('正')} の値で進めている"),
                         c["値"], stops=f"棟 {building} の {c['上']} に頼る値")
            q["図"] = c["図"]
            questions.append(q)
        # 設計 GL（③）: 書き込みも式も無ければ聞く（基礎の高さが GL から書かれるため）
        if book["GL"] is None:
            q = question(f"Q-S2-height-{tag}-GL", "2-10b", f"棟 {building} の設計 GL",
                         f"棟 {building} の設計 GL は 1 階 FL から何 mm ですか（下なら －）",
                         "2-10b の ③: 設計 GL の書き込みも「1FL＝GL＋{高さ}」の文字も無い（D30 の ⑦）", [], stops="GL から書かれた高さ")
            q["高さの入力"] = [GL]
            questions.append(q)
            records.append(_record(f"S2-height-{tag}-GL", f"棟 {building} の設計 GL", {"値": None, "道": "⑦"}, "不明",
                                   "読めない", ["D30", "D9"], q["理由"], first_page, check="通らない", q=q["番号"]))
        # 梁天端の既定（注記・⑤）
        rules = beam_top_rules(texts)
        note_number = f"S2-height-{tag}-beam-top"
        possible = {(r["既定"], r.get("床からの高さ_mm")) for r in rules if r["状態"] == "確定"}
        review_number = None
        if len(possible) > 1:
            review_number = f"Q-{note_number}"
            options = [f"{kind} {offset:+d} mm" if offset is not None else kind for kind, offset in sorted(possible, key=str)]
            q = question(review_number, "2-10b", f"棟 {building} の梁天端", "この棟ではどの梁天端の既定を使いますか",
                         "梁天端について同じ範囲の注記が食い違う", options, "この棟の梁天端")
            q.update({"入力の型": "I3", "棟": building, "根拠": rules,
                      "高さの既定候補": dict(zip(options, sorted(possible, key=str)))})
            questions.append(q)
            book["梁天端の既定"] = {"状態": "不明", "道": "通常", "出どころ": "注記", "候補": rules, "問い": review_number}
        elif rules:
            picked = next((r for r in rules if r["状態"] == "確定"), rules[0])
            book["梁天端の既定"] = {**picked, "道": "通常", "候補": rules}
        else:
            book["梁天端の既定"] = {"既定": BEAM_TOP_DEFAULT, "状態": "仮", "出どころ": "既定から（注記が無い）", "道": "⑤"}
        top_rule = book["梁天端の既定"]
        roads[f"梁天端 {top_rule['道']}"] += 1
        records.append(_record(note_number, f"棟 {building} の梁天端の既定", top_rule, top_rule["状態"],
                               top_rule["出どころ"], ["D30", "D13"], "梁天端の注記を照合した",
                               top_rule.get("頁") or first_page, q=review_number))
        for r in reads:
            for index, o in enumerate(r["offsets"], 1):
                name, floor = o["名前"], o["基準"]
                base = book["階"].get(floor)
                number = f"S2-height-{tag}-split-{o['図']}-{index}"
                entry = {"名前": name, "階識別子": floor, "床からの高さ_mm": o["差"],
                         "高さ_1階基準_mm": base["高さ_1階基準_mm"] + o["差"] if base else None,
                         "状態": "仮", "道": "⑥", "渡す": SPLIT_STEP, "図": [o["図"]],
                         "頁": o["頁"], "範囲_紙pt": o.get("範囲_紙pt"), "記録番号": number}
                book["区画の FL"].append(entry)
                roads["⑥"] += 1
                records.append(_record(number, f"棟 {building} の {name}（区画の FL の候補）", entry, "仮",
                                       "図の階の名前（差つき）", ["D30", "D9"],
                                       f"床の段差か梁天端かは {SPLIT_STEP} で区画ごとに決める",
                                       o["頁"], depends=[f"S2-height-{tag}-{floor}"]))
        out[building] = book
    summary = {"棟": len(out), "階": sum(len(b["階"]) for b in out.values()),
               "確定": sum(1 for b in out.values() for v in b["階"].values() if v["状態"] == "確定"),
               "仮": sum(1 for b in out.values() for v in b["階"].values() if v["状態"] == "仮"),
               "GL": sum(1 for b in out.values() if b["GL"]), "区画の FL": sum(len(b["区画の FL"]) for b in out.values()),
               "問い": len(questions), "道": dict(roads),
               "FL の差＝階高 通らない": sum(b["確かめ"]["FL の差＝階高"]["通らない"] for b in out.values()),
               "階高の和 通った": sum(b["確かめ"]["階高の和＝建物の高さ"]["通った"] for b in out.values()),
               "階高の和 通らない": sum(b["確かめ"]["階高の和＝建物の高さ"]["通らない"] for b in out.values())}
    for q in questions:
        q.setdefault("棟", next((b for b in out if f"棟 {b} " in q["対象"]), WHOLE))
    return {"棟": out, "records": records, "questions": questions, "summary": summary}


def answer_floors(ledger: dict[str, Any], building: str, answer: dict[str, int], *, question_number=None) -> dict[str, Any]:
    """I1 の回答を検査してから台帳に入れ、以前の読みとその出どころを残す。"""
    book = ledger["棟"].get(building)
    values = {point_name(norm(name)): value for name, value in answer.items()}
    if not book or not values or any(type(v) is not int for v in values.values()) or values.get(BASE, 0) != 0:
        return {"結果": "打ち直し", "理由": "1 階の床を 0 とした mm の整数を入力してください"}
    if any(name != GL and floor_identifier(name) != name for name in values):
        return {"結果": "打ち直し", "理由": "階の識別子か設計 GL を指定してください"}
    existing = {name: entry["高さ_1階基準_mm"] for name, entry in book["階"].items()}
    existing.update({name: value for name, value in values.items() if name != GL})
    floors = sorted(existing, key=floor_key)
    pairs = list(zip(floors, floors[1:]))
    if wrong := next(((a, b) for a, b in pairs if existing[b] <= existing[a]), None):
        a, b = wrong
        return {"結果": "打ち直し", "理由": "上の階の床の高さは下の階より大きくしてください"
                f"（{a} {existing[a]} mm・{b} {existing[b]} mm が食い違う）"}
    for name, value in values.items():
        old = book["GL"] if name == GL else book["階"].get(name)
        number = f"S2-height-{building}-{name}-answer"
        entry = {"高さ_1階基準_mm": value, "高さの基準": BASE, "状態": "確定", "道": "人の答え",
                 "頼った図": [], "記録番号": number}
        if name == GL:
            book["GL"] = entry
        else:
            entry.update({"階識別子": name, "床からの高さ_mm": 0})
            book["階"][name] = entry
        rec = _record(number, f"{name} の高さ", entry, "確定", "人の答え",
                      ["D19", "D30"], "人が入力した高さ", None, check="通った")
        rec["差し替え"] = {"前の値": old}
        ledger["records"].append(rec)
    book["階高"] = {f"{a}→{b}": existing[b] - existing[a] for a, b in pairs}
    for entry in book["区画の FL"]:
        base = existing.get(entry["階識別子"])
        entry["高さ_1階基準_mm"] = base + entry["床からの高さ_mm"] if base is not None else None
    unblocked = [q for q in ledger["questions"] if q.get("高さの入力") and set(q["高さの入力"]) <= values.keys()
                 and q.get("棟", building) == building and (question_number is None or q["番号"] == question_number)]
    for q in unblocked:
        q.update({"状態": "閉じた", "答え": {n: values[n] for n in q["高さの入力"]}})
    ledger["summary"]["問い"] = sum(q.get("状態", "開いている") == "開いている" for q in ledger["questions"])
    return book
