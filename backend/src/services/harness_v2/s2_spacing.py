"""読取のハーネス v2 の S2 土台のうち、通り芯間の寸法（2-4）と後回しの縮尺の決め直し（2-4b）。設計書 v2.63 の steps.json。

| 手 | やること | 決まり | 通常でない時 | それも無い時 |
|---|---|---|---|---|
| 2-4 通り芯間の寸法 | 隣り合う通り芯（2-1 の X・Y の並び）の間の寸法線（両端が 2 本の通り芯の線に載る寸法の数字）と、線の間隔を照らす（20 mm 以内） | D2 | 寸法の文字が無い通り芯間は、縮尺が決まった図なら線の間隔を測った値で決める（測った値と記録に残す）。縮尺が決まっていなければ止める（土台・D9） | 止めて人に聞く（I1） |
| 2-4b 後回しの縮尺を決め直す | 0-6 で後回しにした図ごとに、図の中の通り芯の間の線の間隔（紙の上）と、2-4 で決まった通り芯間の寸法（ほかの図で決まった同じ名前の間・この図の寸法の数字）から縮尺を出す（D2 と同じく多数の対で一番多い比）。決まった図は後回しを外して実寸化（0-7）をやり直し、その図に頼る値だけ流し直す（D19） | D67・D2・D19 | 通り芯間の寸法が決まっていない図（通り芯の無い詳細図など）は、同じ頁の決まった図と線のつながりで比を出す（根拠がそろわなければ問いになる） | 0-6 の問い（頁ごと・同じ表記の組ごとに 1 問・I1） |

決め直した縮尺が表記（図の中の表記・棚の最初の読みの案）と 3% で合わない時は、表記を捨てずに問いに上げる（caution・D63）。
長さは S0 の測る契約（s0.measure_guard）を呼んでから測る。斜めの通り芯の間隔は 2-2（s2_grid._oblique_spacing）。
"""
from __future__ import annotations

import copy
import math
import re
from collections import defaultdict
from typing import Any, Iterable

from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s1_page_roles as roles
from src.services.harness_v2 import s2_grid as grid

VERSION = "harness-v2-s2-spacing-1"   # 1: 2-4 通り芯間の寸法・2-4b 後回しの縮尺を決め直す
STAGE = grid.STAGE
PT_MM = s0.PT_MM

SPACING_TOL_MM = 20.0          # 2-4 の確かめ: 寸法の数字と線の間隔（実寸）の差の上限
END_TOL_PT = s0.GRID_END_TOL_PT  # 寸法線の端と通り芯の線の位置の差の上限（pt・0-5 の ① と同じ）
MIN_PAIRS = s0.MIN_PAIRS       # 2-4b: 縮尺を決める、比のそろう通り芯間の数の下限（D2 の多数）
AXES = {"X": "h", "Y": "v"}    # X 通り（縦の線）の間は横の寸法線、Y 通り（横の線）の間は縦の寸法線
INPUT_OF = {"2-4": "I1", "2-4b": "I1"}   # inputs.json の steps
WAITING = "縮尺待ち（2-4b）"


def question(number: str, step: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "") -> dict[str, Any]:
    out = s0.question(number, "通り芯間の寸法" if step == "2-4" else "縮尺", target, ask, reason, candidates, stops)
    out.update({"段": STAGE, "手": step, "入力の型": INPUT_OF[step]})
    return out


# ---------------------------------------------------------------------------------------------
# 2-4 通り芯間の寸法
# ---------------------------------------------------------------------------------------------

def _ordered(grids_result: dict[str, Any], key: str) -> list[dict[str, Any]]:
    numbers = (grids_result.get("groups") or {}).get(key, {}).get("通り芯") or []
    by_number = {g.get("番号"): g for g in grids_result.get("grids") or []}
    return [by_number[n] for n in numbers if n in by_number]


def _ends(pair: dict[str, Any]) -> tuple[float, float]:
    line = pair["line"]
    a, b = (line[0], line[2]) if pair["axis"] == "h" else (line[1], line[3])
    return (a, b) if a <= b else (b, a)


def dimension_on(pairs: list[dict[str, Any]], key: str, at_a: float, at_b: float) -> list[dict[str, Any]]:
    """両端が 2 本の通り芯（位置 at_a・at_b・pt）に載る寸法線と数字の対"""
    lo, hi = sorted((at_a, at_b))
    return [p for p in pairs if p["axis"] == AXES[key]
            and abs(_ends(p)[0] - lo) <= END_TOL_PT and abs(_ends(p)[1] - hi) <= END_TOL_PT]


def confirmed_grid_axes(grids_result):
    """0-7 の再検算に、各方向の名前と位置が確定した通り芯だけを渡す。"""
    return {axis: [(g["位置_pt"], g["番号"]) for g in _ordered(grids_result, key)
                   if g["状態"] == "確定" and g["名前"]]
            for key, axis in AXES.items()}


def actual_record(figure, actual, page_label, *, why, depends):
    number = figure["number"]
    axes = sorted({axis for interval in actual["通り芯間の根拠"] for axis in interval})
    return grid.record(
        f"{number}-actual-2-4b", f"図 {number} の実寸化の再検算",
        {"線": len(figure["data"].get("lines") or []), "文字": len(figure["data"].get("texts") or []),
         "0-7": actual["result"], s0.ACTUAL_MARK_REASON: actual["marks"],
         "保留の寸法線": actual["保留"], "検算": actual},
        "確定", "線+文字", ["D1", "D19", "D23"], why, page_label,
        check="通った", depends=[*depends, *axes], bbox_pt=figure.get("bbox_pt"), mm_per_pt=figure["mm_per_pt"],
    )


def read_spacings(figure: dict[str, Any], grids_result: dict[str, Any], page_label: str, *, answers=None) -> dict[str, Any]:
    """図 1 つの 2-4。grids_result は s2_grid.read_grids の戻り値。戻り値 {spacings, records, questions, summary}。
    spacings は隣り合う通り芯の間ごとに {番号, 向き, 左, 右, 間隔_pt, 値, 状態, 出どころ, 寸法の数字, 問い}。
    値は mm（縮尺が決まった図だけ確定。決まっていない図の寸法の数字は「仮」で 2-4b に渡す）"""
    number = figure.get("number") or "図"
    label = f"{page_label} の図 {number}"
    k_real = grid.data_scale(figure)[2]
    records: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    spacings: list[dict[str, Any]] = []
    summary = {"通り芯間": 0, "確定": 0, "測った": 0, "仮": 0, "縮尺待ち": 0, "問い": 0}
    guard = s0.measure_guard(figure, "2-4", "通り芯間の寸法")
    if guard:
        # 2-1 が同じ図の測る契約で止めて聞いていれば、同じ事を 2 度聞かない（その問いを待つ）
        asked = [q["番号"] for q in grids_result.get("questions") or [] if q.get("種類") == s0.MEASURE_KIND]
        if not asked:
            questions.append(guard)
        summary["問い"] = len(questions)
        summary["待つ問い"] = asked or [guard["番号"]]
        return {"spacings": spacings, "records": records, "questions": questions, "summary": summary}
    pairs = s0.dimension_pairs(grid.figure_raw(figure))
    scale_depends = [grid.scale_record(figure)]
    for key in AXES:
        ordered = _ordered(grids_result, key)
        for i, (a, b) in enumerate(zip(ordered, ordered[1:])):
            gap_pt = abs(b["位置_pt"] - a["位置_pt"])
            on = dimension_on(pairs, key, a["位置_pt"], b["位置_pt"])
            values = sorted({p["value"] for p in on})
            s_number = f"{number}-span-{key}-{i + 1}"
            where = f"{label} の {key} 通り {a['名前'] or '?'}〜{b['名前'] or '?'} の間"
            depends = [a["番号"], b["番号"]] + scale_depends
            item = {"番号": s_number, "向き": key, "左": a["名前"], "右": b["名前"], "左の番号": a["番号"],
                    "右の番号": b["番号"], "間隔_pt": round(gap_pt, 3), "値": None, "状態": None, "出どころ": None,
                    "寸法の数字": values, "問い": None}
            box = [min(p["text_bbox"][0] for p in on), min(p["text_bbox"][1] for p in on),
                   max(p["text_bbox"][2] for p in on), max(p["text_bbox"][3] for p in on)] if on else None
            if k_real:
                gap_mm = gap_pt * k_real
                item["線の間隔_mm"] = round(gap_mm, 1)
                fit = [v for v in values if abs(v - gap_mm) <= SPACING_TOL_MM]
                if len(fit) == 1:
                    item.update({"値": fit[0], "状態": "確定", "出どころ": "線+文字"})
                    reason = (f"寸法の数字 {fit[0]} と線の間隔 {gap_mm:.1f} mm が {SPACING_TOL_MM:.0f} mm の中で合う"
                              + (f"（ほかの数字 {'・'.join(str(v) for v in values if v != fit[0])} は合わない）"
                                 if len(values) > 1 else ""))
                    check = "通った"
                elif not values:
                    # 通常でない時: 寸法の文字が無い → 縮尺が決まった図なので線の間隔を測った値で決める（測った値と記録に残す）
                    item.update({"値": round(gap_mm), "状態": "確定", "出どころ": "線（測った）", "測った": True})
                    reason = (f"寸法の文字が無い。縮尺が決まった図（D2）なので線の間隔を測った値 {gap_mm:.1f} mm で決めた"
                              "（測った値・2-4 の通常でない時）")
                    check = "通った"
                    summary["測った"] += 1
                else:
                    item["状態"] = "不明"
                    why = ("寸法の数字が線の間隔と 20 mm の中で合わない" if not fit
                           else "合う寸法の数字が 2 つ以上ある") + "（通り芯は土台なので仮にしない・D9）"
                    q = question(f"Q-{s_number}", "2-4", where,
                                 f"{where}の寸法を打ち込んでください（図の数字 {'・'.join(str(v) for v in values)}・"
                                 f"線の間隔 {gap_mm:.0f} mm）",
                                 f"2-4 の確かめ: {why}", values + [round(gap_mm)], stops=f"{where}に頼る値")
                    entered = (answers or {}).get(q["番号"])
                    mm = entered.get("寸法_mm") if isinstance(entered, dict) else None
                    item["問い"] = q["番号"]
                    if type(mm) in (float, int) and math.isfinite(mm) and mm > 0 and abs(mm - gap_mm) <= SPACING_TOL_MM:
                        item.update({"値": mm, "状態": "確定", "出どころ": "人"})
                        q.update({"状態": "閉じた", "答え": entered})
                        reason, check = "入力された寸法と線を照合した", "通った"
                    else:
                        questions.append(q)
                        reason, check = why, "通らない"
                records.append(grid.record(s_number, f"{where}の寸法", {
                    "値": item["値"], "単位": "mm", "寸法の数字": values, "線の間隔_mm": round(gap_mm, 1),
                    "測った": bool(item.get("測った"))}, item["状態"], item["出どころ"] or "線+文字", ["D2", "D9"],
                    reason, page_label, check=check, depends=depends, question=item["問い"], bbox_pt=box,
                    mm_per_pt=k_real))
            else:
                # 縮尺が決まっていない図: 寸法の数字は 2-4b で縮尺を決める手がかり（仮）。数字が無ければ止める（土台・D9）。
                # 問いは図の縮尺の問い（0-6 の組・S0 の問い）で聞く（同じ事を 2 度聞かない）
                waits_on = (figure.get("deferred") or {}).get("組") or figure.get("question")
                if values:
                    item.update({"値": values[0] if len(values) == 1 else None, "状態": "仮", "出どころ": "文字"})
                    reason = (f"縮尺が決まっていない図。寸法の数字 {'・'.join(str(v) for v in values)} を、線の間隔"
                              f" {gap_pt:.2f} pt と一緒に 2-4b の手がかりにする（{WAITING}）")
                    summary["仮"] += 1
                else:
                    item["状態"] = "不明"
                    reason = f"縮尺が決まっていない図で寸法の文字も無い。測らずに止める（土台・D9・{WAITING}）"
                    summary["縮尺待ち"] += 1
                item["待つ問い"] = waits_on
                records.append(grid.record(s_number, f"{where}の寸法", {
                    "値": item["値"], "単位": "mm（寸法の数字）", "寸法の数字": values, "線の間隔_pt": round(gap_pt, 3),
                    "待つ": WAITING}, item["状態"], item["出どころ"] or "線", ["D2", "D9", "D67"], reason, page_label,
                    check="未", depends=depends, question=waits_on, bbox_pt=box))
            summary["通り芯間"] += 1
            summary["確定"] += item["状態"] == "確定"
            spacings.append(item)
    summary["問い"] = len(questions)
    return {"spacings": spacings, "records": records, "questions": questions, "summary": summary}


def table_key(direction: str, a: str, b: str) -> tuple[str, str, str]:
    """建物の通り芯間の表の鍵（名前の順によらない）"""
    lo, hi = sorted((a, b))
    return (direction, lo, hi)


def spacing_table(results: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """2-4 で確定した通り芯間（名前の両方が確定した物）を建物の表にする {(向き, 左, 右): mm}。図どうしで 20 mm を
    超えて食い違う間は表に入れず「食い違い」に残す（どちらかに決めない）"""
    seen: dict[tuple[str, str, str], list[tuple[float, str]]] = defaultdict(list)
    for result in results:
        for item in result.get("spacings") or []:
            if item["状態"] == "確定" and item["左"] and item["右"]:
                key = table_key(item["向き"], item["左"], item["右"])
                seen[key].append((float(item["値"]), item["番号"]))
    table: dict[tuple[str, str, str], float] = {}
    conflicts = []
    for key, values in seen.items():
        numbers = [v for v, _ in values]
        if max(numbers) - min(numbers) <= SPACING_TOL_MM:
            table[key] = values[0][0]
        else:
            conflicts.append({"間": key, "値": [{"値": v, "番号": n} for v, n in values]})
    return {"表": table, "食い違い": conflicts}


# ---------------------------------------------------------------------------------------------
# 2-4b 後回しの縮尺を決め直す
# ---------------------------------------------------------------------------------------------

def scale_pairs(grids_result: dict[str, Any], own: dict[str, Any],
                table: dict[tuple[str, str, str], float]) -> list[dict[str, Any]]:
    """後回しの図の縮尺の手がかり: 隣り合う通り芯の線の間隔（pt）と、その間の寸法（建物の表＝ほかの図で 2-4 が決めた
    同じ名前の間・無ければこの図の寸法の数字）の対。s0.scale_clusters にそのまま渡せる形（value・span_pt・mm_per_pt）"""
    out = []
    own_by = {(item["左の番号"], item["右の番号"]): item for item in own.get("spacings") or []}
    for key in AXES:
        ordered = _ordered(grids_result, key)
        for a, b in zip(ordered, ordered[1:]):
            gap_pt = abs(b["位置_pt"] - a["位置_pt"])
            if gap_pt <= 0:
                continue
            values: list[tuple[float, str]] = []
            if a["名前"] and b["名前"] and a["状態"] == "確定" and b["状態"] == "確定":
                hit = table.get(table_key(key, a["名前"], b["名前"]))
                if hit is not None:
                    values.append((hit, "2-4 で決まった通り芯間（ほかの図）"))
            if not values:
                item = own_by.get((a["番号"], b["番号"])) or {}
                values = [(v, "この図の寸法の数字") for v in item.get("寸法の数字") or []]
            for value, source in values:
                ratio = value / gap_pt
                if value < s0.MIN_DIMENSION_MM or not (s0.MM_PER_PT_RANGE[0] <= ratio <= s0.MM_PER_PT_RANGE[1]):
                    continue
                out.append({"value": value, "span_pt": round(gap_pt, 3), "mm_per_pt": ratio, "向き": key,
                            "間": [a["名前"], b["名前"]], "出どころ": source})
    return out


def rescale_data(data: dict[str, Any], factor: float) -> dict[str, Any]:
    """紙の上の mm のデータを実寸 mm にする（位置だけ。線の太さ・字の高さは紙の上のまま＝to_actual と同じ）"""
    def pts(points):
        return [[round(x * factor, 1), round(y * factor, 1)] for x, y in points]
    out = copy.deepcopy(data)
    out["lines"] = [[round(v * factor, 1) if i < 4 else v for i, v in enumerate(line)] for line in data.get("lines") or []]
    out["fills"] = [{**f, "points": pts(f.get("points") or [])} for f in data.get("fills") or []]
    out["curves"] = [{**c, "points": pts(c.get("points") or [])} for c in data.get("curves") or []]
    out["masks"] = [{**m, "points": pts(m.get("points") or [])} for m in data.get("masks") or []]
    out["texts"] = [{**t, "bbox_mm": [round(v * factor, 1) for v in t["bbox_mm"]]} for t in data.get("texts") or []]
    return out


def _references(figure: dict[str, Any], shelf: dict[str, Any] | None) -> list[dict[str, Any]]:
    """決め直した縮尺と照らす物: 図の中の表記と、棚の最初の読みの案（0-6 の後回しの案）"""
    refs = [{"mm_per_pt": n["mm_per_pt"], "what": f"図の中の表記「{n.get('text')}」"}
            for n in figure.get("own_notes") or [] if n.get("mm_per_pt")]
    initial = ((shelf or {}).get("仮置き") or {}).get("最初の読み")
    text = str(initial.get("案") or "") if isinstance(initial, dict) else ""
    named = re.fullmatch(r"1/(\d+)", text)
    proposal = int(named[1]) if named else (figure.get("deferred") or {}).get("案")
    if proposal:
        refs.append({"mm_per_pt": proposal * PT_MM, "what": f"棚の最初の読みの案 1/{proposal}"
                     + (f"（{shelf['番号']}）" if shelf else "")})
    return refs


def with_member_edges(figure):
    """図名に階、交点、符号が明記された部材の外形辺を記録する。"""
    if figure.get("部材の線の照合"):
        return figure
    title = roles.norm(figure.get("title"))
    marks = re.search(r"(X[A-Z]*\d+[a-z]?)×(Y[A-Z]*\d+[a-z]?)", title)
    floor = roles.floors_of(title, roles.load_synonyms()) if marks else []
    if len(floor) != 1:
        return figure
    symbol = re.search(r"(?<![0-9A-Z])((?:FG|FB|G|B|C|F)[0-9]+[A-Z]?)", title)
    if not symbol:
        # The symbol can follow the explicit intersection with no separator.
        symbol = re.match(r"((?:FG|FB|G|B|C|F)[0-9]+[A-Z]?)", title[marks.end():])
    if not symbol:
        return figure
    code = symbol[1]
    data = figure.get("data") or {}
    printed = [word for word in data.get("texts", []) if roles.norm(word["text"]) == code]
    if len(printed) != 1:
        return figure
    x0, y0, x1, y1 = printed[0]["bbox_mm"]
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    sides = defaultdict(list)
    for index, (a, b, c, d, *style) in enumerate(data.get("lines", [])):
        if style[1]:
            continue
        if b == d and min(a, c) < x < max(a, c) and y != b:
            sides["上" if b < y else "下"].append((min(a, c), b, max(a, c), d, index))
        if a == c and min(b, d) < y < max(b, d) and x != a:
            sides["左" if a < x else "右"].append((a, min(b, d), c, max(b, d), index))
    if set(sides) != {"上", "下", "左", "右"} or any(len(lines) != 1 for lines in sides.values()):
        return figure
    top, bottom, left, right = (sides[k][0] for k in ("上", "下", "左", "右"))
    if not (top[::2][:2] == bottom[::2][:2] == (left[0], right[0])
            and left[1:4:2] == right[1:4:2] == (top[1], bottom[1])):
        return figure
    member = f"{floor[0]} {marks[0]} {code}"
    return {**figure, "部材の線の照合": [{"部材の参照": member, "辺": side, "線の番号": lines[0][-1]}
                                      for side, lines in sides.items()]}


def _member_spans(figure: dict[str, Any]) -> dict[tuple[str, str], float]:
    """同じ部材のどの辺かを根拠つきで結べた線だけを使う。裸の断面符号は部材の参照にしない。"""
    lines = (figure.get("data") or {}).get("lines") or []
    spans: dict[tuple[str, str], list[float]] = defaultdict(list)
    for link in figure.get("部材の線の照合") or []:
        member, edge, index = link.get("部材の参照"), link.get("辺"), link.get("線の番号")
        if not member or not edge or type(index) is not int or not 0 <= index < len(lines):
            continue
        x0, y0, x1, y1 = lines[index][:4]
        if length := math.hypot(x1 - x0, y1 - y0):
            spans[member, edge].append(length)
    return {key: lengths[0] for key, lengths in spans.items() if len(lengths) == 1}


def linked_scale_pairs(figure: dict[str, Any], peers: Iterable[dict[str, Any]], *, conflicts=None) -> list[dict[str, Any]]:
    """2-4b の代替。呼び元と同じ頁の図から、同一部材・同一辺の証拠を実寸と紙面長で照合する。"""
    target = _member_spans(figure)
    observations = defaultdict(list)
    for peer in peers:
        if (peer["number"] == figure["number"] or not grid.data_scale(peer)[2]
                or (peer.get("check") or {}).get("result") in ("保留", "戻す")
                or s0.measure_guard(peer, "2-4b", "同じ部材の辺")):
            continue
        for key, length in _member_spans(peer).items():
            if key in target:
                observations[key].append((length, peer["number"]))
    out = []
    for key, evidence in observations.items():
        numbers = [mm for mm, _ in evidence]
        if max(numbers) - min(numbers) > SPACING_TOL_MM:
            if conflicts is not None:
                conflicts.append({"部材の参照": key[0], "辺": key[1],
                                  "読み": [{"図": n, "寸法_mm": length} for length, n in evidence]})
            continue
        span = target[key] / PT_MM
        value, _ = evidence[0]
        out.append({"span_pt": span, "value": value, "mm_per_pt": value / span,
                    "部材の参照": key[0], "辺": key[1], "頼った図": sorted({n for _, n in evidence})})
    return out


def redecide_figure(figure: dict[str, Any], grids_result: dict[str, Any], own: dict[str, Any],
                    table: dict[tuple[str, str, str], float], page_label: str,
                    raw: s0.PageRaw | None = None, page_truth: dict[str, Any] | None = None,
                    shelf: dict[str, Any] | None = None,
                    peers: Iterable[dict[str, Any]] = (), *, require_raw: bool = False) -> dict[str, Any]:
    """後回しの図 1 つの 2-4b。戻り値 {結果: 決まった／人に聞く／対象外, 縮尺, figure（決まった時の新しい図）, 理由,
    候補, records, 棚}。figure（元）は変えない。raw（その頁の生のデータ）と page_truth があれば実寸化を S0 と同じ持ち主で
    やり直し、無ければ紙の上の mm を縮尺で直す（丸めの誤差を記録に残す）"""
    number = figure.get("number") or "図"
    label = f"{page_label} の図 {number}"
    if figure.get("state") == "確定" or not figure.get("deferred"):
        return {"結果": "対象外", "records": [], "棚": None}
    pairs = scale_pairs(grids_result, own, table)
    road = "通り芯間の寸法"
    conflicts = []
    if not pairs:
        pairs = linked_scale_pairs(figure, peers, conflicts=conflicts)
        road = "同じ部材の線のつながり"
    clusters = s0.scale_clusters(pairs)
    top = clusters[0] if clusters else None
    candidates = [f"1/{round(c['mm_per_pt'] / PT_MM)}（{road} {c['pairs']} か所）" for c in clusters[:3]]
    records: list[dict[str, Any]] = []
    depends = [item["番号"] for item in own.get("spacings") or []] + [f"{number}-scale"]
    depends += sorted({f"{p}-actual" for pair in pairs for p in pair.get("頼った図", [])}
                      | {f"{r['図']}-actual" for c in conflicts for r in c["読み"]})

    def ask(reason: str, actual=None) -> dict[str, Any]:
        value = {"比の候補": candidates, "対": len(pairs), "図による競合": conflicts}
        if actual is not None:
            value["検算"] = actual
        records.append(grid.record(f"{number}-scale-2-4b", f"{label} の縮尺（後回しの決め直し）",
                                   value, "不明", "線+文字", ["D67", "D2"],
                                   reason, page_label, check="通らない", depends=depends,
                                   question=(figure.get("deferred") or {}).get("組")))
        return {"結果": "人に聞く", "理由": reason, "候補": candidates, "records": records,
                "検討した縮尺の分母": sorted({round(c["mm_per_pt"] / PT_MM) for c in clusters[:3]}),
                "棚": _shelf_after(shelf, None, reason)}

    if conflicts:
        return ask("同じ部材・同じ辺の実寸が図によって違うため、比較した図を確かめる")
    if not pairs:
        return ask("図の中に、寸法の決まった通り芯間が無い（通り芯の描かれていない図・寸法の数字も無い）。同じ頁の"
                   "決まった図と同じ部材・同じ辺を結べる証拠も無い")
    if top is None or top["pairs"] < MIN_PAIRS:
        return ask(f"比のそろう{road}が {top['pairs'] if top else 0} か所（多数とみる {MIN_PAIRS} か所に足りない・D2）")
    if len(clusters) > 1 and clusters[1]["pairs"] >= top["pairs"]:
        return ask(f"比のそろう{road}の群が 2 つ以上同じ数で並び、一番多い比が 1 つに決まらない（D2）")
    k = top["mm_per_pt"]
    refs = _references(figure, shelf)
    agree = [r for r in refs if abs(r["mm_per_pt"] - k) <= s0.SCALE_AGREEMENT * r["mm_per_pt"]]
    if len(agree) != len(refs):
        return ask(f"{road}から出した 1/{round(k / PT_MM)} が、" + "・".join(r["what"] for r in refs if r not in agree)
                   + " と 3% で合わない（表記を捨てずに聞く・D63）")
    if (figure.get("分け方") or {}).get("保留") or figure.get("所属の保留"):
        return ask("図の分け方と所属が確定していないため、先に図の範囲を確かめる")
    source = grid.figure_raw(figure)
    if raw is not None and page_truth is not None:
        evidence = s0.dimension_pairs(raw)
        owners = s0.page_owners(raw, page_truth, s0.dimension_points(evidence))
        by_owner, held = s0.owned_dimensions(evidence, owners)
        if held[number]:
            return ask(f"寸法の数字と線の両端の所属がそろわない対が {held[number]} 本あり、図の境目を先に確かめる")
        pairs_for_check = by_owner[number]
    else:
        if require_raw:
            return ask("この図の元の紙面座標と所属が未取得なので実寸化を保留")
        pairs_for_check = figure.get("pairs") or s0.dimension_pairs(source)
    actual = s0.check_actual(pairs_for_check, k, grid_axes=confirmed_grid_axes(grids_result))
    if actual["result"] in ("戻す", "保留"):
        return ask(f"1/{round(k / PT_MM)} で実寸化を確かめると（0-7）、寸法線 {actual['checked']} 本のうち"
                   f" {actual['mismatched']} 本が数字と 20 mm より離れるため {actual['result']}", actual)
    # 決まった: 後回しを外して実寸化（0-7）をやり直す
    new = copy.deepcopy(figure)
    if raw is not None and page_truth is not None:
        data = s0.to_actual(raw, tuple(figure["bbox_pt"]), k, owners=owners, owner=number)
        how = "頁の生のデータから S0 と同じ持ち主で実寸にした"
    else:
        data = rescale_data(figure.get("data") or {}, k / PT_MM)
        how = f"紙の上の mm を縮尺で直した（紙の上の 0.05 mm の丸め＝実寸 ±{0.05 * k / PT_MM:.0f} mm）"
    before = {"state": figure.get("state"), "deferred": figure.get("deferred")}
    new.update({"縮尺の記録": f"{number}-scale-2-4b", "実寸化の記録": f"{number}-actual-2-4b",
                "mm_per_pt": round(k, 5), "scale_on_page": round(k / PT_MM), "state": "確定",
                "basis": f"2-4b {road}", "route": "2-4b", "data": data, "check": actual, "deferred": None,
                "決め直し": {"手": "2-4b", "前の状態": before["state"], "前の後回し": before["deferred"],
                           "対": len(pairs), "合った表記": [r["what"] for r in agree], "0-7": actual["result"],
                           "分け方の保留": figure.get("分け方", {}).get("保留") if isinstance(figure.get("分け方"), dict) else None}})
    new.pop("data_unit", None)
    new["測る契約"] = s0.measure_contract(new)
    reason = (f"{road} {top['pairs']} か所（数字 {top['values']} 種）で比がそろう 1/{round(k / PT_MM)}（D2）"
              + (f"・{'・'.join(r['what'] for r in agree)} と合う" if agree else "・照らす表記は無い")
              + f"。0-7: 寸法線 {actual['checked']} 本の {actual['result']}。{how}")
    records.append(grid.record(f"{number}-scale-2-4b", f"{label} の縮尺（後回しの決め直し）",
                               {"mm_per_pt": round(k, 5), "頁の上の縮尺": f"1/{round(k / PT_MM)}", "決めた道": "2-4b",
                                "対": len(pairs), "比の候補": candidates, "根拠の種類": road}, "確定", "線+文字", ["D67", "D2", "D19"],
                               reason, page_label, check="通った", depends=depends, mm_per_pt=k))
    records.append(actual_record(new, actual, page_label, why=how, depends=[f"{number}-scale-2-4b"]))
    return {"結果": "決まった", "縮尺": f"1/{round(k / PT_MM)}", "mm_per_pt": round(k, 5), "figure": new,
            "理由": reason, "候補": candidates, "records": records, "棚": _shelf_after(shelf, f"1/{round(k / PT_MM)}", reason)}


def _shelf_after(shelf: dict[str, Any] | None, later: str | None, reason: str) -> dict[str, Any] | None:
    """D67: 番が来た手は、棚の最初の読みと自分の読みを比べる（合えば根拠が 2 つ・違えば両方残して問い）"""
    if not shelf:
        return None
    first = (shelf.get("仮置き") or {}).get("最初の読み") or {}
    proposal = first.get("案") if isinstance(first, dict) else None
    if later is None:
        compare = "決まらない（問い）"
    elif proposal is None:
        compare = "最初の読みに案が無い"
    else:
        compare = "合う（根拠が 2 つ）" if proposal == later else "違う（両方残して問い）"
    return {"棚": shelf.get("番号"), "使う段の手": "2-4b", "最初の読み": proposal, "後の読み": later, "比べ": compare,
            "理由": reason}


def redecide_page(page_label: str, items: list[dict[str, Any]], table: dict[tuple[str, str, str], float],
                  raw: s0.PageRaw | None = None, page_truth: dict[str, Any] | None = None,
                  plans: Iterable[dict[str, Any]] = (), shelves: dict[str, dict[str, Any]] | None = None, *,
                  require_raw: bool = False) -> dict[str, Any]:
    """頁 1 つの 2-4b。items は {figure, grids, spacings}（spacings は read_spacings の戻り値）。決まらない図は
    0-6 の組（plans・S0 の deferred_groups）ごとに 1 問（頁ごと・同じ表記の組）。戻り値 {figures: {番号: 結果},
    questions, records, summary}。summary の 残り は 決まった にも 人に聞く にも入らない後回し（0 でないといけない）"""
    results: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    plan_of = {p["組"]: p for p in plans}
    linked = {i["figure"]["number"]: with_member_edges(i["figure"]) for i in items}
    peers = [f for f in linked.values() if f.get("部材の線の照合")]
    figures = {i["figure"]["number"]: i["figure"] for i in items}
    rechecks = set()
    owned = None
    for item in items:
        figure = linked[item["figure"]["number"]]
        number = figure["number"]
        actual = figure.get("check") or {}
        if figure.get("state") == "確定" and actual.get("result") in ("保留", "戻す"):
            if (raw is not None and page_truth is not None and grid.data_scale(figure)[2]
                    and not (figure.get("分け方") or {}).get("保留") and not figure.get("所属の保留")):
                if owned is None:
                    evidence = s0.dimension_pairs(raw)
                    owners = s0.page_owners(raw, page_truth, s0.dimension_points(evidence))
                    owned = s0.owned_dimensions(evidence, owners)
                pairs, held = owned
                if pairs[number] and not held[number]:
                    actual = s0.check_actual(pairs[number], figure["mm_per_pt"],
                                             grid_axes=confirmed_grid_axes(item["grids"]))
                    if actual["result"] in ("印", "合う"):
                        prior = figure.get("実寸化の記録") or f"{number}-actual"
                        new = {**figures[number], "check": actual, "実寸化の記録": f"{number}-actual-2-4b"}
                        record = actual_record(new, actual, page_label, why="元の寸法線と確定した通り芯を照合した（0-7）",
                                               depends=[prior, grid.scale_record(figure)])
                        results[number] = {"結果": "決まった", "figure": new, "records": [record]}
                        records.append(record)
                        continue
            reason = (f"0-7 の寸法の検算で {actual.get('checked', '不明')} 本のうち "
                      f"{actual.get('mismatched', '不明')} 本が合わない。縮尺と寸法線を原図で確かめる")
            results[number] = {"結果": "人に聞く", "理由": reason, "候補": [f"1/{figure['scale_on_page']}"]
                               if figure.get("scale_on_page") else [], "records": [], "棚": None, "検算": actual}
            rechecks.add(number)
            continue
        if figure.get("state") == "確定" or not figure.get("deferred"):
            continue
        shelf = (shelves or {}).get(figure.get("棚")) if figure.get("棚") else None
        got = redecide_figure(figure, item["grids"], item["spacings"], table, page_label, raw, page_truth, shelf, peers, require_raw=require_raw)
        results[figure["number"]] = got
        records.extend(got["records"])
    open_groups: dict[str, list[str]] = defaultdict(list)
    for number, got in results.items():
        if got["結果"] == "人に聞く":
            figure = figures[number]
            group = f"Q-{number}-actual-recheck" if number in rechecks else (
                (figure.get("deferred") or {}).get("組") or f"Q-{number}-scale")
            open_groups[group].append(number)
    checked_groups = []
    for group, numbers in open_groups.items():
        plan = plan_of.get(group) or {}
        by_recommendation = defaultdict(list)
        for number in numbers:
            ratios = tuple(results[number].get("検討した縮尺の分母", ()))
            conflict = ratios if ratios != (plan.get("案"),) else ()
            previous = (figures[number].get("切り直す前の縮尺") or {}).get("問い")
            by_recommendation[conflict, previous].append(number)
        for i, group_numbers in enumerate(by_recommendation.values(), 1):
            checked_groups.append((f"{group}-reread{i}" if i > 1 else group, group_numbers, plan,
                                   len(by_recommendation) == 1))
    for group, numbers, plan, one_group in checked_groups:
        reasons = "／".join(f"図 {n}: {results[n]['理由']}" for n in numbers)
        candidates = list(dict.fromkeys(list(plan.get("候補") or []) + [c for n in numbers for c in results[n]["候補"]]))
        ask = plan.get("問いの案") if one_group and plan.get("図", numbers) == numbers else None
        if not ask:
            ask = f"{page_label} の図 {'・'.join(numbers)} の縮尺を教えてください（この頁の上で 1/いくつか）"
        why = reasons if numbers[0] in rechecks else f"0-6 で後回しにした図が 2-4b でも決まらない（{reasons}）"
        q = question(group, "2-4b", f"{page_label} の図 {'・'.join(numbers)} の縮尺", ask, why, candidates,
                     stops=f"{page_label} の図 {'・'.join(numbers)} に頼る値")
        q["図"] = numbers
        q["頁"] = raw.page if raw is not None else int(page_label[1:]) if page_label[1:].isdigit() else None
        q["ほかの答え"] = list(plan.get("ほかの答え") or [])
        if numbers[0] in rechecks:
            number = numbers[0]
            figure = figures[number]
            q["実寸の再確認"] = True
            failed = grid.record(
                f"{number}-scale-2-4b", "実寸化で合わなかった寸法線の問い",
                {"0-7": results[number]["検算"]}, "不明", "線+文字", ["D1", "D9", "D19"],
                why, page_label, check="通らない",
                depends=[figure.get("実寸化の記録") or f"{number}-actual"], bbox_pt=figure.get("bbox_pt"))
            results[number]["records"].append(failed)
            records.append(failed)
        questions.append(q)
        for n in numbers:
            results[n]["問い"] = group
            for rec in results[n]["records"]:
                rec["問いの番号"] = group
    summary = {"後回し": len(results), "決まった": sum(r["結果"] == "決まった" for r in results.values()),
               "人に聞く": sum(r["結果"] == "人に聞く" for r in results.values()), "問い": len(questions)}
    summary["残り"] = summary["後回し"] - summary["決まった"] - summary["人に聞く"]
    return {"figures": results, "questions": questions, "records": records, "summary": summary}
