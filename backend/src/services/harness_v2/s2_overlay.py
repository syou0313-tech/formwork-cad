"""読取のハーネス v2 の S2 土台のうち、図どうしの重ね合わせ（2-5）。設計書 v2.63 の steps.json。

| 手 | やること | 決まり | 通常でない時 | それも無い時 |
|---|---|---|---|---|
| 2-5 図どうしの重ね合わせ | どの図でも一番小さい番号の X 通りと Y 通りの交点を 0,0 にして、同じ名前の通り芯の交点で全部の図を建物の座標に重ねる。確かめは、同じ通り芯の交点の位置が図ごとに 20 mm 以内 | D23・D9・D16 | 同じ名前の通り芯が 2 本以上重ならない図（詳細図など）は、図の中の符号で結ぶ（符号を仮置きの棚に置き、4-2 符号を線に結ぶ で使う・D67） | 止めて人に聞く（I3・候補は建物の通り芯の名前） |

作りの決め（設計書に書いていない所・decided.md に残す）:
- 建物の座標の軸: 通り芯の並び（系＝名前の頭の文字）ごとに X か Y かを、伏図の形の図（縦と横の両方に名前の付いた通り芯がある図）の
  線の向き（縦の線＝X・D4）で決める。軸組図・断面図のように片方の向きしか無い図は、この表で名前から軸を引く（軸組図の縦の線の
  YA 通りは Y 軸）。伏図の形の図が無い並びだけ、名前の頭の文字（X・Y）で決める。どちらでも決まらない並びは重ねない（数える）。
- 建物の座標の向き: 原点（一番小さい番号の通り芯）から番号の増える方を正にする。
- 建物の座標の通り芯の位置: 2-4 で確定した通り芯間の寸法（文字を先・測った値は後）を原点からつないで出す（決定 14 の (e)・
  長さは通り芯の寸法から）。原点とつながらない通り芯は位置を推さずに「不明」にし、並びごとに 1 問（I3）にする（土台・D9）。
  2 つの道で 20 mm を超えて食い違う通り芯も「不明」にして聞く。
- 図ごとの重ね方: 図の座標（実寸 mm・頁の左上が仮の原点 0-8）から建物の座標へ、軸ごとに「向き（±1）× 図の座標 ＋ ずらし」。
  向きとずらしは、建物の位置が分かった通り芯 2 本以上から決める（ずらしは中央値）。1 本だけの軸は向きが決まらないので重ねない。
- 縮尺の決まっていない図は測らない（2-4b の問いを待つ・同じ事を 2 度聞かない）。表・注記・凡例の図と、数量に使わない図は
  重ねない（数える）。
長さは S0 の測る契約（s0.measure_guard）を呼んでから測る。
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from typing import Any, Iterable

from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s2_grid as grid

VERSION = "harness-v2-s2-overlay-1"   # 1: 2-5 図どうしの重ね合わせ（建物の座標・原点・向き・20 mm の確かめ・符号で結ぶ棚・I3）
STAGE = grid.STAGE
OVERLAY_TOL_MM = 20.0          # 2-5 の確かめ: 同じ通り芯（交点）の位置の図ごとの差の上限（実寸）
NO_PLACE_KINDS = ("schedule", "notes", "legend", "column_key")   # 位置を持たない図（表・注記・凡例・柱の符号の一覧）
INPUT_OF = {"2-5": "I3"}       # inputs.json の steps
KIND = "図の位置"
CODE_STEP = "4-2 符号を線に結ぶ"   # 符号で結ぶ図の符号を使う手（棚の「使う段の手」）
CODE = re.compile(r"^\(?(?P<head>[A-Z]{1,3})(?P<num>\d{1,3})(?P<sub>[a-z])?\)?$")
AXES = ("X", "Y")
PAGE_AXIS = {"X": "x", "Y": "y"}   # 線の向き X（縦の線）の位置は頁の x、Y（横の線）の位置は頁の y


def question(number: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "") -> dict[str, Any]:
    out = s0.question(number, KIND, target, ask, reason, candidates, stops)
    out.update({"段": STAGE, "手": "2-5", "入力の型": INPUT_OF["2-5"]})
    return out


def _key(name: str) -> dict[str, Any] | None:
    return grid.parse_name(name)


def _series(name: str) -> str:
    k = _key(name)
    return k["系"] if k else ""


def _branch(name: str) -> str:
    k = _key(name)
    return k["枝"] if k else ""


def _rank(name: str) -> tuple[int, int, str]:
    k = _key(name) or {"番号": 10 ** 6, "枝": name}
    return (k["番号"], 1 if k["枝"] else 0, k["枝"])


def _named(item: dict[str, Any]) -> list[dict[str, Any]]:
    """名前の決まった X・Y の通り芯（斜めは 2-2 で角度つきに持つので重ね合わせには使わない）"""
    return [g for g in (item.get("grids") or {}).get("grids") or []
            if g.get("名前") and g.get("状態") == "確定" and g.get("向き") in AXES and _key(g["名前"])]


def _number(item: dict[str, Any]) -> str:
    return item["figure"].get("number") or "図"


# ---------------------------------------------------------------------------------------------
# 並びごとの軸（X・Y）
# ---------------------------------------------------------------------------------------------

def series_axes(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """通り芯の並び（系）ごとの建物の軸 {系: {軸, 出どころ, 票}}"""
    votes: dict[str, Counter] = defaultdict(Counter)
    seen: set[str] = set()
    for it in items:
        named = _named(it)
        seen.update(_series(g["名前"]) for g in named)
        is_plan = it.get("role") in (None, "床伏図・梁伏図", "基礎伏図")
        if is_plan and {g["向き"] for g in named} >= set(AXES):
            for g in named:
                votes[_series(g["名前"])][g["向き"]] += 1
    out: dict[str, dict[str, Any]] = {}
    for series in sorted(seen):
        c = votes.get(series)
        if c and len(c) == 1:
            out[series] = {"軸": next(iter(c)), "出どころ": "伏図の線の向き", "票": dict(c)}
        elif c:
            out[series] = {"軸": None, "出どころ": "伏図どうしで線の向きが割れる", "票": dict(c)}
        elif series[:1] in AXES:
            out[series] = {"軸": series[0], "出どころ": "名前の頭の文字", "票": {}}
        else:
            out[series] = {"軸": None, "出どころ": "伏図の形の図が無く名前の頭の文字でも決まらない", "票": {}}
    return out


def _sense(named: list[dict[str, Any]]) -> int | None:
    """図の中の並び（同じ系・同じ線の向き）で、番号の増える方が図の座標の増える方か（+1）逆か（-1）"""
    mains = sorted((g for g in named if not _branch(g["名前"])), key=lambda g: _rank(g["名前"]))
    if len(mains) < 2 or _rank(mains[0]["名前"]) == _rank(mains[-1]["名前"]):
        return None
    diff = mains[-1]["位置"] - mains[0]["位置"]
    return (1 if diff > 0 else -1) if diff else None


# ---------------------------------------------------------------------------------------------
# 建物の座標の通り芯の位置（2-4 の確定の寸法を原点からつなぐ）
# ---------------------------------------------------------------------------------------------

def building_positions(items: list[dict[str, Any]], axes: dict[str, dict[str, Any]]) -> dict[tuple[str, str], Any]:
    """{(軸, 系): {原点, 位置: {名前: {位置, 状態, 出どころ, 寸法の番号}}, 食い違い, 問い}}（位置は mm・原点から番号の増える方が正）"""
    edges: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    names: dict[tuple[str, str], set[str]] = defaultdict(set)
    for it in items:
        if not grid.data_scale(it["figure"])[2]:
            continue
        named = _named(it)
        by_number = {g["番号"]: g for g in named}
        for g in named:
            axis = axes.get(_series(g["名前"]), {}).get("軸")
            if axis:
                names[(axis, _series(g["名前"]))].add(g["名前"])
        senses = {}
        for direction in AXES:
            for series in {_series(g["名前"]) for g in named if g["向き"] == direction}:
                senses[(direction, series)] = _sense([g for g in named if g["向き"] == direction
                                                      and _series(g["名前"]) == series])
        for s in (it.get("spacings") or {}).get("spacings") or []:
            a, b = by_number.get(s.get("左の番号")), by_number.get(s.get("右の番号"))
            if s.get("状態") != "確定" or not a or not b or s.get("値") is None:
                continue
            series = _series(a["名前"])
            axis = axes.get(series, {}).get("軸")
            sense = senses.get((a["向き"], series))
            if not axis or _series(b["名前"]) != series or not sense or a["位置"] == b["位置"]:
                continue
            sign = sense * (1 if b["位置"] > a["位置"] else -1)
            edges[(axis, series)].append({"左": a["名前"], "右": b["名前"], "差": sign * float(s["値"]),
                                          "番号": s["番号"], "測った": s.get("出どころ") == "線（測った）"})
    out: dict[tuple[str, str], Any] = {}
    for key in sorted(set(names) | set(edges)):
        axis, series = key
        all_names = sorted(names[key] | {e[n] for e in edges[key] for n in ("左", "右")}, key=_rank)
        origin = all_names[0]
        pos: dict[str, dict[str, Any]] = {origin: {"位置": 0.0, "状態": "確定", "出どころ": "原点", "寸法の番号": []}}
        conflicts = []
        ordered = sorted(edges[key], key=lambda e: e["測った"])     # 文字の寸法を先に、測った値を後に
        changed = True
        while changed:
            changed = False
            for e in ordered:
                for here, there, d in ((e["左"], e["右"], e["差"]), (e["右"], e["左"], -e["差"])):
                    if here not in pos or pos[here]["状態"] != "確定":
                        continue
                    value = round(pos[here]["位置"] + d, 1)
                    src = "測った" if e["測った"] or pos[here]["出どころ"] == "測った" else "寸法"
                    if there not in pos:
                        pos[there] = {"位置": value, "状態": "確定", "出どころ": src,
                                      "寸法の番号": pos[here]["寸法の番号"] + [e["番号"]]}
                        changed = True
                    elif pos[there]["状態"] == "確定" and abs(pos[there]["位置"] - value) > OVERLAY_TOL_MM:
                        conflicts.append({"通り芯": there, "値": [pos[there]["位置"], value], "寸法の番号": e["番号"]})
                        disputed = set(pos[there]["寸法の番号"]) - set(pos[here]["寸法の番号"])
                        for name, candidate in pos.items():
                            if name == there or disputed.intersection(candidate["寸法の番号"]):
                                candidate.update({"状態": "不明", "食い違い": [pos[there]["位置"], value]})
        missing = [n for n in all_names if n not in pos]
        for n in missing:
            pos[n] = {"位置": None, "状態": "不明", "出どころ": None, "寸法の番号": []}
        bad = missing + [c["通り芯"] for c in conflicts]
        q = None
        if bad:
            where = f"建物の {axis} 軸の通り芯（{series or '名前'} の並び）"
            why = []
            if missing:
                why.append(f"{'・'.join(missing)} は原点 {origin} から確定した通り芯間の寸法でつながらない")
            if conflicts:
                why.append("・".join(f"{c['通り芯']} は寸法のつなぎ方で {c['値'][0]:g} と {c['値'][1]:g} mm に割れる"
                                     for c in conflicts))
            q = question(f"Q-2-5-{axis}-{series or 'name'}", where,
                         f"{where}のうち {'・'.join(dict.fromkeys(bad))} の、原点 {origin} からの位置（mm）を決められません。"
                         f"{origin} からの寸法の分かる図を選ぶか、寸法を打ち込んでください",
                         "2-5: " + "。".join(why) + "（通り芯は土台なので位置を推さない・D9）",
                         candidates=[c["値"] for c in conflicts] or list(dict.fromkeys(bad)),
                         stops=f"{'・'.join(dict.fromkeys(bad))} に頼る図の位置")
        out[key] = {"原点": origin, "位置": pos, "食い違い": conflicts, "問い": q["番号"] if q else None,
                    "問いの中身": q}
    return out


# ---------------------------------------------------------------------------------------------
# 図ごとの重ね合わせ
# ---------------------------------------------------------------------------------------------

def to_building(placement: dict[str, Any], x: float | None, y: float | None) -> tuple[float | None, float | None]:
    """図の座標（実寸 mm・頁の左上が仮の原点）の点を建物の座標（mm）にする。重ねていない軸は None"""
    out: dict[str, float | None] = {"X": None, "Y": None}
    for axis, m in ((placement.get("建物の座標") or {}).get("軸") or {}).items():
        v = x if m["図の向き"] == "x" else y
        if v is not None:
            out[axis] = round(m["向き"] * v + m["ずらし_mm"], 1)
    return out["X"], out["Y"]


def _codes(figure: dict[str, Any], grid_series: set[str]) -> list[str]:
    found = set()
    for t in (figure.get("data") or {}).get("texts") or []:
        m = CODE.match(grid._norm(t.get("text")))
        if m and m.group("head") not in grid_series:
            found.add(m.group(0).strip("()"))
    return sorted(found)


def _place_axis(named: list[dict[str, Any]], positions: dict[str, Any]) -> dict[str, Any]:
    known = [(g, positions["位置"][g["名前"]]["位置"]) for g in named
             if positions["位置"].get(g["名前"], {}).get("状態") == "確定"]
    out: dict[str, Any] = {"使った通り芯": [g["名前"] for g, _ in known], "向き": None, "ずらし_mm": None, "ずれ": {}}
    if len(known) < 2:
        out["理由"] = (f"建物の位置が分かった通り芯が {len(known)} 本だけ（向きが決まらない）")
        return out
    signs = {1 if (ub - ua) * (gb["位置"] - ga["位置"]) > 0 else -1
             for (ga, ua), (gb, ub) in zip(known, known[1:]) if ub != ua and gb["位置"] != ga["位置"]}
    if len(signs) != 1:
        out["理由"] = "通り芯の並びの向きが建物の並びと合わない（入れ替わり）"
        out["ずれ"] = {g["名前"]: None for g, _ in known}
        return out
    sense = signs.pop()
    shift = statistics.median(u - sense * g["位置"] for g, u in known)
    out.update({"向き": sense, "ずらし_mm": round(shift, 1),
                "ずれ": {g["名前"]: round(sense * g["位置"] + shift - u, 1) for g, u in known}})
    return out


def place_figure(item: dict[str, Any], building: dict[tuple[str, str], Any], axes: dict[str, dict[str, Any]],
                 grid_series: set[str], all_names: list[str]) -> dict[str, Any]:
    """図 1 つの 2-5。戻り値 {結果, 状態, 建物の座標, ずれ, 問い, 問いの中身, 棚, 棚の中身, 待つ問い, 理由}"""
    fig = item["figure"]
    number = _number(item)
    page = item.get("page") or "頁"
    label = f"{page} の図 {number}" + (f"「{fig['title']}」" if fig.get("title") else "")
    out: dict[str, Any] = {"番号": number, "結果": None, "状態": "不明", "建物の座標": None, "ずれ": {}, "問い": None,
                           "問いの中身": None, "棚": None, "棚の中身": None, "待つ問い": None, "理由": "", "頼った値": []}
    if fig.get("kind") in NO_PLACE_KINDS or fig.get("数量に使う") is False:
        out.update({"結果": "重ねない", "状態": "確定",
                    "理由": "位置を持たない図（表・注記・凡例）" if fig.get("kind") in NO_PLACE_KINDS else "数量に使わない図"})
        return out
    guard = s0.measure_guard(fig, "2-5", "通り芯の交点の位置")
    if guard:
        asked = [q["番号"] for q in (item.get("grids") or {}).get("questions") or [] if q.get("種類") == s0.MEASURE_KIND]
        out.update({"結果": "止めて聞く", "理由": "縮尺の要らない図から位置を測らない（D66）"})
        if asked:
            out["待つ問い"] = asked[0]
        else:
            out.update({"問い": guard["番号"], "問いの中身": guard})
        return out
    if not grid.data_scale(fig)[2]:
        waits = (fig.get("deferred") or {}).get("組") or fig.get("question")
        out.update({"結果": "縮尺待ち", "待つ問い": waits,
                    "理由": "縮尺が決まっていない図は測らない（土台・D9）。2-4b の縮尺の問いを待つ"})
        return out
    named = _named(item)
    per_axis: dict[str, dict[str, Any]] = {}
    for axis in AXES:
        by_series: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for g in named:
            series = _series(g["名前"])
            if axes.get(series, {}).get("軸") == axis:
                by_series[series].append(g)
        if not by_series:
            continue
        series = max(by_series, key=lambda s: (len(by_series[s]), s))
        gs = by_series[series]
        directions = {g["向き"] for g in gs}
        if len(directions) != 1:
            per_axis[axis] = {"系": series, "理由": "同じ並びの通り芯が縦と横の両方にある", "向き": None, "ずれ": {},
                              "使った通り芯": []}
            continue
        placed = _place_axis(gs, building[(axis, series)])
        placed.update({"系": series, "図の向き": PAGE_AXIS[directions.pop()],
                       "通り芯の番号": [g["番号"] for g in gs]})
        per_axis[axis] = placed
    out["頼った値"] = [n for p in per_axis.values() for n in p.get("通り芯の番号", [])] + [grid.scale_record(fig)]
    off = {n: d for p in per_axis.values() for n, d in p["ずれ"].items() if d is None or abs(d) > OVERLAY_TOL_MM}
    good = {a: p for a, p in per_axis.items() if p["向き"] is not None}
    if off:
        out.update({"結果": "止めて聞く", "ずれ": {n: d for p in per_axis.values() for n, d in p["ずれ"].items()},
                    "理由": "建物の通り芯の位置と " + "・".join(
                        f"{n} が {d:g} mm" if d is not None else f"{n} の並びが" for n, d in off.items())
                    + f" ずれる（{OVERLAY_TOL_MM:.0f} mm を超える・土台なので仮にしない・D9）"})
        q = question(f"Q-{number}-place", label,
                     f"{label}の通り芯が、ほかの図から決めた建物の通り芯の位置と合いません（"
                     + "・".join(f"{n} {d:g} mm" if d is not None else n for n, d in off.items())
                     + "）。どちらが正しいか選んでください",
                     "2-5 の確かめ: 同じ通り芯の位置が図ごとに 20 mm 以内（D23）",
                     candidates=["この図の通り芯の位置が正しい（ほかの図の寸法を見直す）",
                                 "ほかの図が正しい（この図の通り芯の名前か位置を見直す）"],
                     stops=f"{label}の位置に頼る値")
        out.update({"問い": q["番号"], "問いの中身": q})
        return out
    if per_axis and len(good) == len(per_axis):
        mapping = {a: {"系": p["系"], "図の向き": p["図の向き"], "向き": p["向き"], "ずらし_mm": p["ずらし_mm"],
                       "使った通り芯": p["使った通り芯"]} for a, p in good.items()}
        origin = {a: building[(a, p["系"])]["原点"] for a, p in good.items()}
        out.update({"結果": "重ねた", "状態": "確定", "ずれ": {n: d for p in good.values() for n, d in p["ずれ"].items()},
                    "建物の座標": {"原点": origin, "軸": mapping,
                               "単位": "mm（建物の座標・原点は "
                                       + " と ".join(f"{a} 通り {o}" for a, o in origin.items())
                                       + " の交点・番号の増える方が正）"},
                    "理由": "・".join(f"{a} 軸は {'・'.join(p['使った通り芯'])} で重ねた（ずれ最大 "
                                      f"{max(abs(d) for d in p['ずれ'].values()):g} mm）" for a, p in good.items())
                    + ("。高さの向きは 2-10" if len(good) == 1 else "")})
        return out
    # 通常でない時（同じ名前の通り芯が 2 本以上重ならない図）: 図の中の符号で、どの部材の図かを結ぶ（D23）
    reasons = "・".join(f"{a} 軸: {p.get('理由', '')}" for a, p in per_axis.items() if p["向き"] is None) \
        or "名前の付いた通り芯が無い"
    partial = {a: {"系": p["系"], "図の向き": p["図の向き"], "向き": p["向き"], "ずらし_mm": p["ずらし_mm"],
                   "使った通り芯": p["使った通り芯"]} for a, p in good.items()}
    if partial:
        out["建物の座標"] = {"原点": {a: building[(a, p["系"])]["原点"] for a, p in good.items()}, "軸": partial,
                         "単位": "mm（重ねた軸だけ）"}
    codes = _codes(fig, grid_series)
    if codes:
        shelf = s0.shelf_record(f"{number}-place-codes", f"{label}をどの部材の図かで結ぶ符号",
                                {"符号": codes, "重ねた軸": sorted(partial), "図": number,
                                 "棟": item.get("棟"), "床の階": next(iter(item.get("階の対応", [])), {}).get("床の階")
                                 if len(item.get("階の対応", [])) == 1 else None}, "S2 の 2-5", CODE_STEP,
                                "通り芯で重ならない図は、図の中の符号で、どの部材の図かを結ぶ（D23・符号の位置は S4）",
                                f"2-5 の通常でない時: {reasons}。図の中の符号 {'・'.join(codes)} を棚に置き、"
                                f"{CODE_STEP} で同じ符号の部材に結ぶ", page, fig.get("bbox_pt"),
                                out["頼った値"], source="文字", rules=("D23", "D67", "D16"))
        shelf["段"] = STAGE
        out.update({"結果": "符号で結ぶ", "状態": "仮", "棚": shelf["番号"], "棚の中身": shelf,
                    "理由": f"{reasons}。図の中の符号 {'・'.join(codes)} で結ぶ（{CODE_STEP}）"})
        return out
    q = question(f"Q-{number}-place", label,
                 f"{label}の位置を決められません（{reasons}・図の中に部材の符号も無い）。この図はどの通り芯の図か選んでください",
                 "2-5 の それも無い時: 通り芯でも符号でも建物の座標に結べない（D23・土台なので推さない・D9）",
                 candidates=all_names, stops=f"{label}の位置に頼る値")
    out.update({"結果": "止めて聞く", "問い": q["番号"], "問いの中身": q, "理由": f"{reasons}・符号も無い"})
    return out


# ---------------------------------------------------------------------------------------------
# 全部の図（2-5 の入口）
# ---------------------------------------------------------------------------------------------

def overlay(items: list[dict[str, Any]], shelves: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """2-5。items は図ごとの {figure, grids（2-1〜2-3）, spacings（2-4）, page}（2-4b の後・縮尺を決め直した図は読み直した物）。
    戻り値 {axes, building, figures: {図の番号: 重ね方}, intersections: {(X 名, Y 名): {位置, 状態, 図}}, records,
    questions, summary}"""
    shelf_for_step = [r for r in shelves if str((r.get("仮置き") or {}).get("使う段の手") or "").startswith("2-5")]
    axes = series_axes(items)
    building = building_positions(items, axes)
    grid_series = set(axes)
    all_names = sorted({n for b in building.values() for n in b["位置"]}, key=lambda n: (_series(n), _rank(n)))
    records: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    for (axis, series), b in building.items():
        if b["問いの中身"]:
            questions.append(b["問いの中身"])
        state = "確定" if all(v["状態"] == "確定" for v in b["位置"].values()) else "不明"
        records.append(grid.record(f"S2-building-{axis}-{series or 'name'}",
                                   f"建物の {axis} 軸の通り芯の位置（{series or '名前'} の並び）",
                                   {"原点": b["原点"], "軸の出どころ": axes[series]["出どころ"],
                                    "位置_mm": {n: v["位置"] for n, v in b["位置"].items()}, "食い違い": b["食い違い"]},
                                   state, "線+文字", ["D23", "D9", "D16"],
                                   f"原点 {b['原点']}（一番小さい番号）から 2-4 の確定の通り芯間の寸法をつないだ"
                                   + ("" if state == "確定" else "。つながらない・割れる通り芯は不明で聞く"),
                                   "建物", check="通った" if state == "確定" else "通らない",
                                   depends=sorted({d for v in b["位置"].values() for d in v["寸法の番号"]}),
                                   question=b["問い"]))
    figures: dict[str, dict[str, Any]] = {}
    for it in items:
        p = place_figure(it, building, axes, grid_series, all_names)
        figures[p["番号"]] = p
    # 同じ通り芯の交点の位置を図どうしで照らす（20 mm）
    crossing: dict[tuple[str, str], list[tuple[str, float, float]]] = defaultdict(list)
    by_number = {_number(it): it for it in items}
    for number, p in figures.items():
        if p["結果"] != "重ねた" or set((p["建物の座標"] or {}).get("軸") or {}) != set(AXES):
            continue
        named = {g["名前"]: g for g in _named(by_number[number])}
        m = p["建物の座標"]["軸"]
        xs = [n for n in m["X"]["使った通り芯"]]
        ys = [n for n in m["Y"]["使った通り芯"]]
        for xn in xs:
            for yn in ys:
                coords = {m["X"]["図の向き"]: named[xn]["位置"], m["Y"]["図の向き"]: named[yn]["位置"]}
                bx, by = to_building(p, coords.get("x"), coords.get("y"))
                crossing[(xn, yn)].append((number, bx, by))
    intersections: dict[tuple[str, str], dict[str, Any]] = {}
    off_figures: dict[str, list[str]] = defaultdict(list)
    for key, seen in sorted(crossing.items()):
        mx = statistics.median(v[1] for v in seen)
        my = statistics.median(v[2] for v in seen)
        spread = max(max(v[1] for v in seen) - min(v[1] for v in seen), max(v[2] for v in seen) - min(v[2] for v in seen))
        ok = spread <= OVERLAY_TOL_MM
        intersections[key] = {"位置": [round(mx, 1), round(my, 1)], "状態": "確定" if ok else "不明",
                              "差_mm": round(spread, 1), "図": [v[0] for v in seen]}
        if not ok:
            for number, x, y in seen:
                if any(max(abs(x - xx), abs(y - yy)) > OVERLAY_TOL_MM for _, xx, yy in seen):
                    off_figures[number].append(f"{key[0]}×{key[1]}")
    for number, keys in off_figures.items():
        p = figures[number]
        label = f"{by_number[number].get('page') or '頁'} の図 {number}"
        q = question(f"Q-{number}-place", label,
                     f"{label}の交点 {'・'.join(keys)} が、ほかの図の同じ交点と {OVERLAY_TOL_MM:.0f} mm を超えて離れます。"
                     "どちらが正しいか選んでください", "2-5 の確かめ: 同じ通り芯の交点の位置が図ごとに 20 mm 以内（D23）",
                     candidates=["この図が正しい", "ほかの図が正しい"], stops=f"{label}の位置に頼る値")
        p.update({"結果": "止めて聞く", "状態": "不明", "問い": q["番号"], "問いの中身": q,
                  "理由": f"交点 {'・'.join(keys)} がほかの図と {OVERLAY_TOL_MM:.0f} mm を超えて離れる（D9）"})
    summary: dict[str, Any] = {"図": len(figures), "重ねた": 0, "1 軸で重ねた": 0, "符号で結ぶ": 0, "縮尺待ち": 0,
                               "重ねない": 0, "止めて聞く": 0, "交点": len(intersections),
                               "交点の食い違い": sum(1 for v in intersections.values() if v["状態"] != "確定"),
                               "建物の軸": {s: a["軸"] for s, a in axes.items()},
                               "原点": {f"{a}:{s}": b["原点"] for (a, s), b in building.items()},
                               "原点とつながらない通り芯": sum(1 for b in building.values() for v in b["位置"].values()
                                                       if v["状態"] != "確定"),
                               "棚の 2-5 の物": len(shelf_for_step)}
    for number, p in figures.items():
        summary[p["結果"]] = summary.get(p["結果"], 0) + 1
        if p["結果"] == "重ねた" and len(p["建物の座標"]["軸"]) == 1:
            summary["1 軸で重ねた"] += 1
        if p["問いの中身"]:
            questions.append(p["問いの中身"])
        if p["棚の中身"]:
            records.append(p["棚の中身"])
        if p["結果"] in ("重ねない",):
            continue
        it = by_number[number]
        origin = ({"状態": "確定", "置き場": (p["建物の座標"] or {}).get("単位"), "手": "2-5", "決める手": "2-5",
                   "理由": "どの図でも一番小さい番号の X 通りと Y 通りの交点を 0,0 にして重ねた（D23）"}
                  if p["状態"] == "確定" else {**(it["figure"].get("原点") or dict(s0.PROVISIONAL_ORIGIN)),
                                              "2-5 の結果": p["結果"]})
        records.append(grid.record(f"{number}-place", f"{it.get('page') or '頁'} の図 {number} の建物の座標",
                                   {"結果": p["結果"], "建物の座標": p["建物の座標"], "ずれ_mm": p["ずれ"], "原点": origin,
                                    "待つ問い": p["待つ問い"], "棚": p["棚"]},
                                   p["状態"], "線+文字" if p["結果"] != "符号で結ぶ" else "文字", ["D23", "D9", "D16"],
                                   p["理由"], it.get("page"), check={"重ねた": "通った", "止めて聞く": "通らない"}.get(p["結果"], "未"),
                                   depends=p["頼った値"], question=p["問い"] or p["待つ問い"],
                                   bbox_pt=it["figure"].get("bbox_pt")))
    summary["問い"] = len(questions)
    return {"axes": axes, "building": building, "figures": figures, "intersections": intersections,
            "records": records, "questions": questions, "summary": summary}
