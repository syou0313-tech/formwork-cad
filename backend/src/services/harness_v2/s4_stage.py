"""S4。伏図の符号と線を結び、階ごとの仕事と出口を記録する。"""
from __future__ import annotations

import hashlib
import math
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import ai_roles, gates, manual_quantity, plan_strokes, s0_intake as s0, s1_page_roles as s1
from . import s2_foundation as foundation, s2_levels as levels
from . import s3_lists as lists, s3_stage as schedules, s4_geometry as geometry, s4_leaders, q7_view

EXIT = "符号ごとに通り芯の区間が1つ"
CATEGORIES = ("柱", "梁", "床", "壁", "階段", "その他")
BEAMS = {"梁", "大梁", "小梁"}
READY = {"済", "仮"}
JOIN_RAIL_TOL_MM = 1.0
JOIN_GAP_MM = 700.0
Q7_MIN_LENGTH_MM = 400.0
Q7_WIDTH_RATIO = (0.5, 1.5)
WORKERS = 8
PICK_RADIUS_MM = 600.0
NEAR_TIE_MM = 20.0
WIDTH_TOL_MM = lists._SETTINGS["plan_tolerance_mm"]
LEADER_START_FRACTION = 0.25
LEADER_DIAGNOSTIC_EM = 2.0
DISTANT_WIDTH_EVIDENCE_LIMIT = 3
SECTION_LABEL_GAP_EM = 2.0
_PARENS = re.compile(r"\(([^()]*)\)")
_HUMAN_OTHER = "どれでもない（入力する）"
_NON_MEMBER = "部材の線ではない"
_MANUAL = "手拾いにする"


def record(number, target, value, state, source, reason, page, *, box=None, real_box=None,
           depends=(), question=None, rules=("D16", "D73"), check=None):
    row = s0.make_record(number, target, value, state, source, rules, reason,
                         page=page, bbox_pt=box, bbox_mm=real_box, depends=depends,
                         question=question, check=check or ("通った" if state == "確定" else "未"))
    row["段"] = "S4"
    row, filled = s0.complete_record(row)
    if filled:
        row.update({"状態": "不明", "確かめ": "未", "不足した欄": filled})
    return row


def question(number, step, job, ask, reason, *, options=(), form="I3", box=None):
    q = s0.question(f"Q-{number}", "確認", number, ask, reason, options, number)
    return {**q, "段": "S4", "手": step, "入力の型": form, "頁": job.get("頁番号"),
            "範囲_紙pt": box, "見せる図": {"頁": job.get("頁番号"), "bbox_紙pt": box},
            "受ける形": {"選んだ": list(options), "文字": "候補に無い符号を入力（I4）"}}


def run_floors(jobs, read, *, continuation=None, category_review=None, workers=WORKERS,
               observations_only=False):
    """4-0。S5〜S7 の継続関数を受け、区分の完了を待ってから 7-5 に渡す。"""
    def run(job, categories):
        out = {**job, "区分別": []}
        for part in categories:
            result = read(job, part)
            if continuation is not None and result["状態"] in READY:
                result["続き"] = continuation(job, part, result)
                next_state = result["続き"]["状態"]
                if result["状態"] != "仮" or next_state not in READY:
                    result["状態"] = next_state
                if category_review is not None and result["状態"] in READY:
                    review = result["区分の審査"] = category_review(job, part, result)
                    if review.get("門") == gates.STOP:
                        result["状態"] = "待ち"
                    elif (review.get("門") == gates.PROVISIONAL or review.get("状態") in ("待ち", "仮", "不明")
                          or gates.count_pending_reviews(review.get("questions", ()))):
                        result["状態"] = "仮"
            if result["状態"] in READY and (continuation is None or category_review is None):
                result["区分の確定待ち"] = "配置・形・高さまたは区分の審査"
                if not observations_only:
                    result["状態"] = "待ち"
            out["区分別"].append({"区分": part, **result})
            if result["状態"] not in READY:
                break
        return out

    bases = [j for j in jobs if j["床の階"] == "基礎"]
    floors = [j for j in jobs if j["床の階"] != "基礎"]
    base_results = [run(job, ("基礎",)) for job in bases]
    held_buildings = {r.get("棟") for r in base_results if r["区分別"][-1]["状態"] not in READY}
    floors.sort(key=lambda job: (str(job.get("棟") or ""), s1.floor_rank(job["床の階"] or "") or 0))
    def run_floor(job):
        depends_on_base = job.get("基礎に頼る", job["床の階"] == "1階")
        if job.get("棟") in held_buildings and depends_on_base:
            return {**job, "区分別": [], "待ち": "基礎の確認待ち"}
        return run(job, CATEGORIES)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(run_floor, floors))
    return base_results + results


def read_word(word, known):
    """4-1。符号・括弧・紙面の文字の向きを別々に保持する。"""
    text = s1.norm(word["text"]).replace("−", "-")
    body = _PARENS.sub("", text).strip()
    return [{"符号": code, "原文の符号": token, "種類": known.get(code) or schedules.symbol_kind(code), "原文": word["text"],
             "括弧の文字": _PARENS.findall(text), "bbox_紙pt": list(word["bbox"]),
             "紙面の文字の向き": word.get("dir")}
            for token in lists._symbol_tokens(body) if (code := token.upper())]


def _width_matches(span, widths, tolerance):
    return any(abs(span["幅_mm"] - width) <= tolerance for width in widths)


def _span_distance(mark, span):
    v = span["向き"]
    at, side = geometry.dot(mark, v), geometry.dot(mark, geometry.normal(v))
    a, b = span["範囲"]
    lo, hi = span["両側"]
    return math.hypot(max(a - at, 0, at - b), max(lo - side, 0, side - hi))


def _nearby(mark, spans, widths, width_tolerance, radius, counts, trace):
    """探索半径・引出線で拾った原線と、その外にある幅の根拠を記録する。"""
    centre = mark["位置_mm"]
    distances = {s["番号"]: _span_distance(centre, s) for s in spans}
    nearby = [s for s in spans if mark["番号"] in s["引出線"] or distances[s["番号"]] <= radius]
    if trace is not None:
        near_ids = {s["番号"] for s in nearby}
        distant = sorted(
            (s for s in spans if s["番号"] not in near_ids and _width_matches(s, widths, width_tolerance)),
            key=lambda s: (distances[s["番号"]], s["番号"]),
        )[:DISTANT_WIDTH_EVIDENCE_LIMIT]
        recorded = [s for s in spans if s["番号"] in near_ids or mark["番号"] in s.get("引出線の根拠", {})]
        recorded_ids = {s["番号"] for s in recorded}
        recorded.extend(s for s in distant if s["番号"] not in recorded_ids)
        trace.update({s["番号"]: {"候補": s["番号"], "幅_mm": s["幅_mm"],
                                  "近さ_mm": round(distances[s["番号"]], 2),
                                  "向き_deg": geometry.angle(s["向き"]),
                                  "通り芯の区間": s["通り芯の区間"],
                                  "探索範囲内": s["番号"] in near_ids,
                                  "引出線": s.get("引出線の根拠", {}).get(mark["番号"], [])}
                      for s in recorded})
        for number in trace.keys() - near_ids:
            trace[number]["理由"] = ("近さと引出線の条件から外れた" if number in recorded_ids
                                     else "幅は合うが探索半径の外にある")
    if counts is not None:
        counts["近傍"] = len(nearby)
    return nearby, distances


def _match_wall(mark, spans, widths, *, width_tolerance, radius, tie_mm, counts, trace):
    centre = mark["位置_mm"]
    nearby, distances = _nearby(mark, spans, widths, width_tolerance, radius, counts, trace)
    rules = (
        ("引出線", lambda s: mark["番号"] in s["引出線"]),
        ("リストの幅", lambda s: _width_matches(s, widths, width_tolerance)),
        ("符号の入る柱間", lambda s: len(set(s.get("支えの記録", ()))) >= 2 and
         s["範囲"][0] < geometry.dot(centre, s["向き"]) < s["範囲"][1]),
        ("文字の向き", lambda s: mark.get("文字の向き_deg") is not None and
         geometry.difference(mark["文字の向き_deg"], geometry.angle(s["向き"])) <= geometry.ANGLE_TOLERANCE_DEG),
    )
    for why, test in rules:
        surviving = [s for s in nearby if test(s)]
        if trace is not None and surviving:
            for number in {s["番号"] for s in nearby} - {s["番号"] for s in surviving}:
                trace[number]["理由"] = f"{why}の条件から外れた"
        nearby = surviving or nearby
        if counts is not None:
            counts[why] = {"合った": len(surviving), "残った": len(nearby)}
        if len(surviving) == 1:
            return surviving, why
    if nearby:
        min_distance = min(distances[s["番号"]] for s in nearby)
        previous = nearby
        nearby = [s for s in nearby if distances[s["番号"]] <= min_distance + tie_mm]
        if trace is not None:
            for number in {s["番号"] for s in previous} - {s["番号"] for s in nearby}:
                trace[number]["理由"] = "最も近い候補との差が許容差を超える"
    if counts is not None:
        counts["近さ"] = len(nearby)
    return nearby, "近さ" if len(nearby) == 1 else "線の対が一組に決まらない"


def join_pairs(spans):
    """照会だけに使う線の対。元の支え間のスパンと原線の番号は保存する。"""
    buckets = defaultdict(list)
    groups = []
    for span in sorted(spans, key=lambda s: (s["向き"], s["両側"], s["範囲"], s["番号"])):
        lo, hi = span["両側"]
        key = (math.floor(lo / JOIN_RAIL_TOL_MM), math.floor(hi / JOIN_RAIL_TOL_MM))
        found = next((group for x in range(key[0]-1, key[0]+2) for y in range(key[1]-1, key[1]+2)
                      for group in buckets.get((span["向き"], x, y), ())
                      if all(abs(a-b) <= JOIN_RAIL_TOL_MM for a, b in zip(group[0]["両側"], (lo, hi)))), None)
        if found is None:
            found = []
            groups.append(found)
            buckets[(span["向き"], *key)].append(found)
        found.append(span)
    result = []
    for group in groups:
        ordered = sorted(group, key=lambda s: s["範囲"])
        run = []
        for span in ordered:
            low, high = span["範囲"]
            if run and low > stop + JOIN_GAP_MM:
                result.append(_joined(run, stop))
                run = []
            stop = max(stop, high) if run else high
            run.append(span)
        result.append(_joined(run, stop))
    return result


def _joined(parts, stop):
    first = parts[0]
    if len(parts) == 1:
        return first
    extent = (first["範囲"][0], stop)
    path = tuple(tuple(geometry.point_at(first["向き"], at, side) for at in extent) for side in first["両側"])
    return {**first, "範囲": extent, "線の端_mm": path, "つないだ対": [s["番号"] for s in parts],
            "元のスパン": parts}


def match_symbol(mark, spans, widths, *, width_tolerance=WIDTH_TOL_MM, radius=PICK_RADIUS_MM,
                 tie_mm=NEAR_TIE_MM, counts=None, trace=None, joined=None):
    if mark.get("位置_mm") is None:
        return [], "土台の座標待ち"
    if mark.get("種類") == "壁":
        return _match_wall(mark, spans, widths, width_tolerance=width_tolerance, radius=radius,
                           tie_mm=tie_mm, counts=counts, trace=trace)
    counts = {} if counts is None else counts
    trace = {} if trace is None else trace
    raw, distances = _nearby(mark, spans, widths, width_tolerance, radius, counts, trace)
    arrows = [s for s in raw if mark["番号"] in s["引出線"]]
    counts["引出線"] = {"合った": len(arrows), "残った": len(arrows or raw)}
    if len(arrows) == 1:
        for s in raw:
            if s is not arrows[0]:
                trace[s["番号"]]["理由"] = "引出線の条件から外れた"
        return arrows, "引出線"
    centre, angle = mark["位置_mm"], mark.get("文字の向き_deg")

    def same_direction(span):
        return angle is not None and geometry.difference(angle, geometry.angle(span["向き"])) <= geometry.ANGLE_TOLERANCE_DEG

    # 唯一の斜めの対をリスト寸法で同定する従来経路も残す。縦横だけの文字方向で斜梁は識別できない。
    exact_raw = [s for s in raw if _width_matches(s, widths, width_tolerance)]
    only_oblique = len(raw) == 1 and all(geometry.difference(geometry.angle(raw[0]["向き"]), axis)
                                         > geometry.ANGLE_TOLERANCE_DEG for axis in (0, 90))
    if len(exact_raw) == 1 and not arrows and (same_direction(exact_raw[0]) or only_oblique):
        counts["リストの幅"] = {"合った": 1, "残った": 1}
        for s in raw:
            if s is not exact_raw[0]:
                trace[s["番号"]]["理由"] = "リストの幅の許容差を超える"
        return exact_raw, "リストの幅"
    pool = joined if joined is not None else join_pairs(spans)
    if arrows:
        pool = join_pairs(arrows)
    near = []
    for pair in pool:
        distance = _span_distance(centre, pair)
        if distance > radius and not arrows:
            continue
        parts = pair.get("元のスパン")
        if parts:
            # 符号を結ぶのは元の支え間。表示用に延ばした線で梁長を置き換えない。
            original = min(parts, key=lambda s: (distances[s["番号"]], s["番号"]))
            low, high = pair["範囲"]
            # 長く見せた対の一部しかなく、支えによる区切りでもない時は、元切片の長さを採用しない。
            equal = [s for s in parts if distances[s["番号"]] == distances[original["番号"]]]
            covers = next((s for s in equal if s["範囲"][0] <= low and high <= s["範囲"][1]), None)
            if covers is not None:
                original = covers
            supported = bool(original.get("支えの記録")) and len(equal) == 1
            pair = {**pair, "番号": original["番号"], "支え間の対": original,
                    "内法の確認待ち": not (covers or supported)}
            for part in parts:
                if part["番号"] in trace:
                    trace[part["番号"]]["理由"] = "同じ二本の線上の対をつないだ"
        detail = trace.setdefault(pair["番号"], {"候補": pair["番号"], "幅_mm": pair["幅_mm"],
                                                "探索範囲内": True, "通り芯の区間": pair["通り芯の区間"]})
        if parts:
            detail["つないだ対"] = pair["つないだ対"]
        near.append((distance, pair))
    def narrow(rows, name, test):
        kept = []
        for dist, pair in rows:
            if test(pair):
                kept.append((dist, pair))
            else:
                trace[pair["番号"]]["理由"] = f"{name}の条件から外れた"
        counts[name] = {"合った": len(kept), "残った": len(kept)}
        return kept
    near = narrow(near, "文字の向き", same_direction)
    if widths:
        near = narrow(near, "リスト幅の倍率", lambda s: any(
            w * Q7_WIDTH_RATIO[0] <= s["幅_mm"] <= w * Q7_WIDTH_RATIO[1] for w in widths))
    exact = [s for _, s in near if _width_matches(s, widths, width_tolerance)]
    if len(exact) != 1:
        near = narrow(near, "つないだ後の長さ", lambda s: s["範囲"][1] - s["範囲"][0] >= Q7_MIN_LENGTH_MM)
        exact = [s for _, s in near if _width_matches(s, widths, width_tolerance)]
    counts["リストの幅"] = {"合った": len(exact), "残った": len(near)}
    if len(exact) == 1:
        for _, pair in near:
            if pair is not exact[0]:
                trace[pair["番号"]]["理由"] = "リストの幅の許容差を超える"
        return [exact[0] if exact[0].get("内法の確認待ち") else exact[0].get("支え間の対", exact[0])], "リストの幅"
    ordered = sorted(near, key=lambda item: (item[0], item[1]["幅_mm"], item[1]["番号"]))
    limit = len(q7_view.LABELS)
    for _, pair in ordered[limit:]:
        trace[pair["番号"]]["理由"] = "近い順の表示上限を超えた"
    counts["近さ"] = min(len(ordered), limit)
    return [s for _, s in ordered[:limit]], "判断役に見せる対" if ordered else "候補なし"


def _shared_line(a, b):
    if geometry.difference(geometry.angle(a["向き"]), geometry.angle(b["向き"])) > geometry.ANGLE_TOLERANCE_DEG:
        return False
    if min(a["範囲"][1], b["範囲"][1]) <= max(a["範囲"][0], b["範囲"][0]):
        return False
    return any(abs(u-v) <= JOIN_RAIL_TOL_MM for u in a["両側"] for v in b["両側"])


def _q7_layers(spans, to_paper):
    layers = []
    for letter, colour, span in zip(q7_view.LABELS, q7_view.COLOURS, spans):
        lines = [[to_paper(p) for p in ends] for ends in span["線の端_mm"]]
        first, last = lines[0]
        width = span["幅_mm"]
        length = span["範囲"][1] - span["範囲"][0]
        layers.append({"答え": letter, "色": colour, "線_紙pt": lines, "対": span["番号"],
                       "向き": "横" if abs(last[0]-first[0]) >= abs(last[1]-first[1]) else "縦",
                       "幅_mm": width, "長さ_mm": length, "長さは幅の何倍": round(length/width, 1),
                       "つないだ切れ端の数": len(span.get("つないだ対", [span["番号"]]))})
    return layers


def ask_q7(judge, mark, spans, widths, tolerance, to_paper, *, bounds=None):
    if judge is None or not 1 <= len(spans) <= len(q7_view.LABELS):
        return None, []
    spec = ai_roles.spec("Q7")
    options = dict(zip(q7_view.LABELS, spans))
    overlays = _q7_layers(spans, to_paper)
    shared = [k for k, s in options.items() if any(_shared_line(s, t) for t in spans if s is not t)]
    crop = q7_view.square(mark["bbox_紙pt"], bounds)
    choices = [*options, *q7_view.OTHER]
    request = {"型": "Q7", "番号": f"Q7-{mark['番号']}", "頁": mark["頁番号"], "符号": mark["符号"],
               "役": spec["role"], "問い": spec["prompt"].format(符号=mark["符号"]),
               "選択肢": choices, "答えの型": spec["answer"], "重ねる線": overlays,
               "対象_紙pt": mark["bbox_紙pt"], "切り出し_紙pt": crop, "線を共有する候補": shared,
               "符号の文字の向き": {"h": "横", "v": "縦"}.get(mark.get("紙面の文字の向き")),
               "リストの幅_mm": widths[0] if len(widths) == 1 else widths or None,
               "候補": {r["答え"]: {k: r[k] for k in ("色", "向き", "幅_mm", "長さ_mm", "長さは幅の何倍")}
                      for r in overlays}}
    def validate(answer):
        return ai_roles.shape_problem("Q7", answer, {"選択肢": choices}), None
    answer, attempts = schedules._ask(judge, "Q7", request, validate, {})
    if answer and answer["答え"] in shared:
        attempts[-1]["人の確認理由"] = "選んだ候補がほかの候補と線を共有する"
        return None, attempts
    return options.get(answer["答え"]) if answer else None, attempts


def span_value(span):
    return {"線の対": sorted(span["線の番号"]), "線の端_mm": span["線の端_mm"],
            "内法の長さ_mm": span["範囲"][1] - span["範囲"][0],
            "幅_mm": span["幅_mm"], "向き_deg": geometry.angle(span["向き"]),
            "通り芯の区間": span["通り芯の区間"], "支えの記録": span.get("支えの記録", [])}


def inferred_span(span, labelled, sections, defaults, *, width_tolerance=WIDTH_TOL_MM, continuous=None):
    """4-4。連続する線、幅と向き、注記の順。同じ線の別の側にあっても競合を残す。"""
    adjacent = [(other, code, number) for other, code, number in labelled if code and
                span["線の番号"] & other["線の番号"] and
                set(span.get("支えの記録", ())) & set(other.get("支えの記録", ())) and
                (span["範囲"][1] <= other["範囲"][0] or other["範囲"][1] <= span["範囲"][0])
                and (continuous is None or continuous(span, other))]
    changed = any(abs(span["幅_mm"] - other["幅_mm"]) > width_tolerance
                  for other, _, _ in adjacent)
    for method, candidates in (
        ("隣から", [{"符号": code, "番号": number} for other, code, number in adjacent
                 if span["線の番号"] == other["線の番号"]]),
        ("幅から", [r for r in sections if _width_matches(span, [r["幅_mm"]], width_tolerance)
                 and (r["向き"] is None or geometry.difference(geometry.angle(span["向き"]), geometry.angle(r["向き"]))
                      <= geometry.ANGLE_TOLERANCE_DEG)]),
        ("注記から", [r for r in defaults if _width_matches(span, [r["幅_mm"]], width_tolerance)]),
    ):
        codes = list(dict.fromkeys(r["符号"] for r in candidates))
        if method == "注記から" and len(codes) == 1 and any(
                r.get("断面") != candidates[0].get("断面") for r in candidates):
            return {"符号": None, "出どころ": None, "候補": [c for c in codes if c],
                    "断面の候補": [{"番号": r["番号"], "断面": r.get("断面")} for r in candidates],
                    "頼った値": [r["番号"] for r in candidates], "理由": "注記に異なる断面がある"}
        if method == "幅から" and len(codes) == 1 and not any(r["向き"] is not None for r in candidates):
            return {"符号": None, "出どころ": None, "候補": codes,
                    "理由": "幅が合う符号の向きが決まらない"}
        if len(codes) == 1 and not changed:
            return {"符号": codes[0], "出どころ": method, "頼った値": [r["番号"] for r in candidates],
                    "候補": [], "既定の断面": candidates[0].get("断面"),
                    "状態": "仮" if any(r.get("状態") == "仮" for r in candidates) else "確定"}
        if changed or len(codes) > 1:
            return {"符号": None, "出どころ": None, "候補": [c for c in codes if c],
                    "理由": "途中で幅が変わる" if changed else "符号の候補が二つ以上ある"}
    return {"符号": None, "出どころ": None, "候補": [],
            "理由": "同じ線・幅と向き・注記から符号を決められない"}


def _span_facts(records):
    """図面の二本線から実寸を再計算し、審査に渡す検算を作る。"""
    findings = []
    for row in records:
        if row.get("対象") != "梁のスパン" or row["状態"] != "確定":
            continue
        value = row["値"]
        if value.get("対象外"):
            continue
        rails = value.get("線の端_mm") or ()
        if len(rails) != 2 or any(len(rail) != 2 for rail in rails):
            findings.append({"行": row["番号"], "数字": str(len(rails)),
                             "合わない相手": "確定したスパンに二本の線が揃わない",
                             "計算値": len(rails), "照合値": 2, "許容差": 0, "原因の段": "S4"})
            continue
        first, second = rails
        direction = tuple(stop - start for start, stop in zip(*first))
        length = math.hypot(*direction)
        cross = geometry.normal(tuple(n / length for n in direction)) if length else (0, 0)
        gap = tuple(right - left for left, right in zip(first[0], second[0]))
        width = abs(geometry.dot(gap, cross))
        for key, measured in (("内法の長さ_mm", length), ("幅_mm", width)):
            saved = value.get(key)
            if not lists._positive_number(saved) or abs(saved - measured) > WIDTH_TOL_MM:
                findings.append({"行": row["番号"], "数字": str(saved),
                                 "合わない相手": f"{key} が線から測った {measured:g} mm と合わない",
                                 "計算値": saved, "照合値": measured, "許容差": WIDTH_TOL_MM,
                                 "原因の段": "S4", "頼った値": row["頼った値"]})
    return findings


def exit_gate(observations, questions, records, upstream, *, pending=None,
              ai_count=0, min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    """4-門。未確定と、確定した引き継ぎの矛盾を区別して数える。"""
    decisions = []
    facts = _span_facts(records)
    for row in observations:
        value = row["値"]
        interval = value.get("通り芯の区間")
        valid = isinstance(interval, dict) and set(interval) == set(geometry.AXES) and all(
            isinstance(names, list) and 1 <= len(names) <= 2 and all(isinstance(n, str) and n for n in names)
            and len(set(names)) == len(names) for names in interval.values())
        if row["状態"] == "確定" and not valid:
            facts.append({"行": row["番号"], "数字": "0", "合わない相手": "確定した符号に一つの通り芯区間が無い",
                          "確かめ済み": True, "原因の段": "S4"})
        decisions.append(row["状態"] == "確定" and valid)
    hand = [r for r in records if r["状態"] == "手拾い"]
    for row in hand:
        proof = row.get("手拾いの証明") or {}
        if not all(proof.get(k) for k in s0.HAND_PICK_PROOF) or len(proof.get("試した道", ())) < 3:
            facts.append({"行": row.get("番号", "手拾い"), "数字": str(len(proof)),
                          "合わない相手": "証明の不足した手拾い", "確かめ済み": True, "原因の段": "S4"})
    decided, count = sum(decisions), len(decisions)
    ratio = decided / count if count else 0
    pending = Counter(pending or {})
    if not count:
        pending["測れる伏図の符号なし"] += 1
    elif ratio < min_ratio:
        pending["通り芯の区間が決まらない符号"] += count - decided
    open_items = {item["番号"] for q in questions for item in q.get("項目", (q,))
                  if item.get("状態") in ("開いている", "直す待ち")}
    open_count = len(open_items)
    assumptions = sum(r["状態"] == "仮" and not r.get("仮置き") for r in records)
    if open_count + assumptions + len(hand) > max_open:
        pending["仮・確認待ち・手拾い"] += open_count + assumptions + len(hand)
    bad = Counter(upstream)
    bad.update(f["合わない相手"] for f in facts)
    out = {**gates.outcome(bad, pending), EXIT: [decided, count], "決まった割合": ratio,
           "AI に聞いた回数": ai_count, "手拾い": len(hand), "仮": assumptions, "開いた問い": open_count}
    out["管理の問い"] = gates.management_question("Q-S4-gate", "S4", "符号と通り芯の区間", out)
    return out, facts


def _building_coordinates(handoff):
    def to_mm(point):
        value = foundation.building_point(handoff, *point)
        return (value["X_mm"], value["Y_mm"]) if value else None

    def to_paper(point):
        output = {}
        for i, axis in enumerate(geometry.AXES):
            mapping = handoff["建物の座標"]["軸"][axis]
            output[mapping["図の向き"]] = ((point[i] - mapping["ずらし_mm"]) / mapping["向き"]
                                          / handoff["縮尺_mm_per_紙pt"])
        return output["x"], output["y"]

    return to_mm, to_paper


def _owned(owners, store, index, figure, center):
    claimed = owners[store][index]
    if claimed == figure["number"]:
        return True
    return claimed is None and not re.search(r"-[fb]\d+$", figure["number"]) and lists._inside(figure["bbox_pt"], *center)


def _plans(truth, role_result, base_result, raw_pages, known, *, evidence=None):
    role_info = base_result.get("図の役目") or s1.foundation_inputs(role_result["pages"])["figures"]
    page_roles = {p["page"]: p for p in role_result["pages"]}
    base = base_result.get("図の土台") or {}
    ready = base.get("渡す図", {})
    batches = defaultdict(list)
    pending, bad, questions = Counter(), Counter(), []
    pages = base_result.get("頁の図") or truth["pages"]
    tag = truth["source_sha256"][:12]
    for page in pages:
        p = page["page"]
        raw_number = s0.page_record_number(truth, page, "raw")
        parent_role = page_roles.get(p, {})
        if parent_role.get("版の保留"):
            continue
        raw = raw_pages.get(p)
        owners = s0.page_owners(raw, page) if raw and not raw.error else None
        fragments = None
        circles = None
        ambiguous = set()
        plan_count = 0
        for figure in page.get("figures", []):
            name = figure["number"]
            info = role_info.get(name, {})
            base_state = base.get("図", {}).get(name, {})
            if info.get("対象外") or base_state.get("状態") in ("範囲外", "対象外"):
                continue
            if info.get("役目") not in s1.PLAN_ROLES:
                continue
            plan_count += 1
            role = info.get("役目")
            floors = info.get("階の対応") or []
            placement = ready.get(name)
            if not info.get("読む") or not floors or owners is None:
                pending["伏図の役目・階・原文の確かめ待ち"] += 1
                if owners is None:
                    pending["原文がなく符号数を測れない伏図"] += 1
                if not (info.get("答え待ち") or base_state.get("問い")):
                    questions.append(question(f"S4-{name}-plan", "4-1", {"頁番号": p},
                                              "この図の役目と階を確かめてください", "伏図と階の対応が確認できない",
                                              options=(_HUMAN_OTHER,), box=figure.get("bbox_pt")))
                if owners is None:
                    continue
                placement = None
                floors = [{"床の階": None, "支える柱": None}]
            if placement:
                if (placement.get("役目") != role or placement.get("階の対応") != floors
                        or not lists._positive_number(placement.get("縮尺_mm_per_紙pt"))
                        or not geometry.valid_grids(placement.get("通り芯_mm") or {})
                        or set(placement.get("建物の座標", {}).get("軸", {})) != set(geometry.AXES)
                        or any(m.get("向き") not in (-1, 1) or m.get("図の向き") not in ("x", "y")
                               or type(m.get("ずらし_mm")) not in (int, float) or not math.isfinite(m["ずらし_mm"])
                               for m in placement["建物の座標"]["軸"].values())
                        or len({m["図の向き"] for m in placement["建物の座標"]["軸"].values()}) != 2):
                    bad["確定した図の土台と役目・階・通り芯・座標が一致しない"] += 1
                    placement = None
            if not placement:
                pending["図の縮尺・通り芯・工区の確かめ待ち"] += 1
            to_mm, to_paper = _building_coordinates(placement) if placement else (None, None)
            word_rows = []
            if circles is None:
                circles = schedules.page_grid_circles(raw)
            grid_words = schedules.grid_label_sources(figure, placement, raw.words, members=known, circles=circles)
            joined, unclear, tails = lists.split_tag_tails(raw.words)
            for i, word in enumerate(raw.words):
                center = lists._centre(word)
                if not _owned(owners, "words", i, figure, center):
                    continue
                tied = owners["tied"]["words"][i]
                # 通り芯の丸にある文字は部材の札として重ねて数えない。
                if i in grid_words:
                    continue
                if i in tails:
                    continue  # 斜めの札の続きの切れ端（前半の語につなぐ）
                slant = None
                if i in joined:
                    slant = joined[i]["角度"]
                    word = {**word, "text": joined[i]["原文"], "bbox": joined[i]["bbox"], "dir": slant}
                    center = lists._centre(word)
                readings = read_word(word, known)
                repeated = Counter(r["符号"] for r in readings)
                for index, row in enumerate(readings, 1):
                    point = to_mm(center) if to_mm and not tied else None
                    vector = None
                    direction = row["紙面の文字の向き"]
                    if point and slant is not None:
                        rad = math.radians(slant)
                        shifted = to_mm((center[0] + math.cos(rad), center[1] + math.sin(rad)))
                        vector = geometry.angle((shifted[0] - point[0], shifted[1] - point[1]))
                    elif point and direction in ("h", "v"):
                        shifted = to_mm((center[0] + (direction == "h"), center[1] + (direction == "v")))
                        vector = geometry.angle((shifted[0] - point[0], shifted[1] - point[1]))
                    word_rows.append({**row, "番号": i, "札の番号": index if repeated[row["符号"]] > 1 else None,
                                      "位置_mm": point, "文字の向き_deg": None if i in unclear else vector,
                                      "文字の大きさ_mm": max(word["bbox"][3] - word["bbox"][1],
                                                            word["bbox"][2] - word["bbox"][0])
                                      * placement["縮尺_mm_per_紙pt"] if placement else None,
                                      "bbox_mm": geometry.box_of([to_mm(v) for v in geometry.corners(word["bbox"])])
                                      if point else None, "所属の保留": tied,
                                      **({"割れた文字をつないだ": {"つないだ文字の番号": [f"word-{k + 1}" for k in joined[i]["番号"]],
                                                          "並びの角度_紙面deg": slant}} if slant is not None else {}),
                                      **({"切れ端の疑い": unclear[i]} if i in unclear else {})})
            owned_segments = set()
            for i, line in enumerate(raw.segments):
                mid = ((line[0] + line[2]) / 2, (line[1] + line[3]) / 2)
                if owners["tied"]["segments"][i] and i not in ambiguous and lists._inside(figure["bbox_pt"], *mid):
                    ambiguous.add(i)
                    pending["線が複数の図に掛かる"] += 1
                    if evidence is not None:
                        owner = owners["segments"][i]
                        regions = [*page.get("figures", ()), *page.get("blocks", ())]
                        owner_box = next(r["bbox_pt"] for r in regions if r["number"] == owner)
                        candidates = [
                            r["number"] for r in regions
                            if lists._inside(r["bbox_pt"], *mid)
                            and abs(s0._area(r["bbox_pt"]) - s0._area(owner_box)) <= 1e-6
                        ]
                        number = f"S4-{tag}-p{p}-ambiguous-line-{i}"
                        evidence.append(record(
                            number, "図の所属が決まらない原線",
                            {"原線": i, "両端_紙pt": [line[:2], line[2:4]], "図の候補": sorted(candidates)},
                            "不明", "線", "等しい範囲の複数の図に原線が掛かる",
                            parent_role.get("図番") or f"p{p}", box=geometry.box_of([line[:2], line[2:4]]),
                            depends=[raw_number],
                        ))
                if not to_mm or not _owned(owners, "segments", i, figure, mid) or owners["tied"]["segments"][i]:
                    continue
                owned_segments.add(i)
            if owned_segments:
                if fragments is None:
                    fragments = plan_strokes.fragment_groups(raw)
                segments, hidden = plan_strokes.join_plan_strokes(raw, owned_segments, fragments, to_mm, include_pieces=True)
            else:
                segments, hidden = [], {}
            for link in floors:
                floor = link["床の階"]
                label = f"S4-{name}-{floor}"
                batches[info.get("棟"), floor].append({
                    "番号": label, "図": name, "棟": info.get("棟"), "床の階": floor,
                    "柱の階": link["支える柱"], "頁": parent_role.get("図番") or f"p{p}", "頁番号": p,
                    "字": [{**r, "番号": f"{label}-word-{r['番号'] + 1}-{r['符号']}"
                             + (f"-{r['札の番号']}" if r["札の番号"] else ""),
                             "頁番号": p} for r in word_rows],
                    "土台": placement, "土台の問い": base_state.get("問い"), "線": segments,
                    "破線の根拠": hidden,
                    "原文": [w for i, w in enumerate(raw.words)
                            if _owned(owners, "words", i, figure, lists._centre(w))
                            and not owners["tied"]["words"][i]],
                    "頁の範囲_紙pt": (0, 0, *raw.size), "図の範囲_紙pt": figure["bbox_pt"], "紙面に戻す": to_paper,
                    "頼った値": [raw_number, f"{info['記録番号']}-floor",
                                 *([f"{name}-foundation"] if placement or base_state else [])],
                })
        if not plan_count and parent_role.get("役目") in s1.PLAN_ROLES:
            pending["役目が決まった伏図の範囲待ち"] += 1
    jobs = [{"棟": building, "床の階": floor, "図別": figures,
             "基礎に頼る": any(figure["柱の階"] == "基礎" for figure in figures)}
            for (building, floor), figures in batches.items()]
    return jobs, pending, bad, questions


def _section_widths(section):
    if not section:
        return []
    values = section["値"]
    dims = [values.get(key) or {} for key in ("断面", "端部", "中央")]
    return list(dict.fromkeys(w for d in dims if lists._positive_number(
        w := d.get("幅_mm", d.get("幅", d.get("厚さ_mm", d.get("厚さ")))))))


def _scope(job, mark):
    return {**mark, **{k: job[k] for k in ("棟", "図", "床の階", "柱の階")}}


def _section(job, mark, sections, defaults):
    scope = _scope(job, mark)
    section, note = schedules._link_symbol(scope, sections, defaults)
    return section if section and section["状態"] in ("確定", "仮") else None, note


def _rail_record_number(job, source):
    return f"{job['番号']}-hidden-{source}"


def _span_evidence(job, span):
    value = span_value(span)
    value["線の対"] = [job["線"][i][0] for i in value["線の対"]]
    hidden = job.get("破線の根拠", {})
    # 両側とも同じ線種を組ませるので、原線の束も線の両側の順に保存する。
    sources = [job["線"][i][0] for i in span.get("両側の線番号", sorted(span["線の番号"]))]
    if any(source in hidden for source in sources):
        value["線ごとの原線"] = [{**hidden[source], "記録": _rail_record_number(job, source)}
                               for source in sources]
    return value


def _category(kind):
    if kind in BEAMS:
        return "梁"
    return {"スラブ": "床", "柱": "柱", "壁": "壁", "階段": "階段"}.get(kind, "その他")


def _record_mark(job, mark, span, state, source, reason, question_no, section, note, attempts, additional=()):
    box = mark["bbox_mm"]
    references = [*job["頼った値"], *additional]
    references.extend(r["番号"] for r in (section, note) if r)
    value = _scope(job, mark)
    value.pop("番号")
    floor = job["柱の階"] if mark["種類"] == "柱" else job["床の階"]
    value["階識別子"] = levels.floor_identifier(floor) or floor
    value["通り芯の区間"] = None
    if span:
        dimensions = _span_evidence(job, span)
        value.update(dimensions)
        value["引出線の原線"] = [job["線"][i][0] for i in span.get("引出線の原線", {}).get(mark["番号"], [])]
        references.extend(span.get("支えの記録", []))
        references.extend(r["記録"] for r in dimensions.get("線ごとの原線", ()))
    elif state == "確定" and mark.get("区間"):
        value["通り芯の区間"] = mark["区間"]
    if section:
        value["断面の記録"] = section["番号"]
    row = record(mark["番号"], "伏図の符号と位置", value, state, source, reason, job["頁"],
                 box=mark["bbox_紙pt"], real_box=box, depends=list(dict.fromkeys(references)),
                 question=question_no, rules=("D8", "D11", "D13", "D16", "D73"))
    if attempts:
        row["AI の試行"] = attempts
        row["AI の答え"] = attempts[-1]["答え"]
        row["AI の問い"] = {"番号": attempts[0]["番号"], "状態": "閉じた" if state == "確定" else "人の確認待ち"}
        if not row["問いの番号"]:
            row["問いの番号"] = attempts[0]["番号"]
    return row


def _human_symbol(q, answers, accepted):
    submitted = answers.get(q["番号"])
    if not isinstance(submitted, dict):
        return None
    chosen = submitted.get("選んだ")
    if chosen == _HUMAN_OTHER:
        typed = lists._norm(submitted.get("文字"))
        chosen = typed if len(lists._symbol_tokens(typed)) == 1 else None
    if not isinstance(chosen, str) or chosen not in accepted:
        q["受けなかった答え"] = "台帳にある符号か、図の線の候補を選んでください"
        return None
    q.update({"状態": "閉じた", "答え": {**submitted, "答えた人": submitted.get("答えた人", "人")}})
    return chosen


def _submitted_section(job, mark, code, submitted):
    """伏図の符号と、同じ図面上に実在する新しい断面の原文を照合する。"""
    section = submitted.get("断面")
    if not isinstance(section, dict) or code != mark["符号"] or mark["種類"] not in BEAMS | {"柱", "独立基礎", "壁", "スラブ"}:
        return None
    raw = section.get("原文")
    bounds = section.get("位置_紙pt")
    fields = ("厚さ_mm",) if mark["種類"] in {"壁", "スラブ"} else ("幅_mm", "せい_mm")
    dimensions = [section.get(field) for field in fields]
    if not all(lists._positive_number(n) for n in dimensions) or not isinstance(raw, str):
        return None
    number = r"(\d+(?:\.\d+)?)"
    pattern = rf"{number}\s*(?:mm)?" if len(fields) == 1 else rf"{number}\s*[xX×]\s*{number}"
    written = re.fullmatch(pattern, s1.norm(raw))
    if not written or list(map(float, written.groups())) != dimensions:
        return None
    if not any(w["text"] == raw and list(w["bbox"]) == bounds for w in job["原文"]):
        return None
    label_box = mark["bbox_紙pt"]
    short_side = min(label_box[2] - label_box[0], label_box[3] - label_box[1])
    gap = s0._box_distance(label_box, bounds)
    scale = job["土台"]["縮尺_mm_per_紙pt"]
    if gap > SECTION_LABEL_GAP_EM * short_side + WIDTH_TOL_MM / scale or any(
        other["番号"] != mark["番号"] and s0._box_distance(other["bbox_紙pt"], bounds) <= gap
        for other in job["字"]
    ):
        return None
    return record(
        f"{mark['番号']}-human-section", "人が確かめた断面",
        {**_scope(job, mark), "部材の種類": mark["種類"],
         "階": job["柱の階"] if mark["種類"] == "柱" else job["床の階"],
         "断面": dict(zip(fields, dimensions)), "原文": raw},
        "確定", "人", "新しい符号と断面の原文を図面と照合した", job["頁"], box=bounds,
        depends=job["頼った値"], rules=("D8", "D16", "D59", "D73"),
    )


def _span_record_number(job, span):
    return f"{job['番号']}-span-{span['番号']}"


def _ruled_out(job, span, answers):
    answer = answers.get(f"Q-{_span_record_number(job, span)}")
    return isinstance(answer, dict) and answer.get("選んだ") == _NON_MEMBER


def _pointed_pair(job, mark, submitted, spans, joined, widths):
    point = submitted.get("点_紙pt") if isinstance(submitted, dict) else None
    if not (isinstance(point, (list, tuple)) and len(point) == 2 and
            all(type(v) in (int, float) and math.isfinite(v) for v in point) and
            lists._inside(job["図の範囲_紙pt"], *point)):
        return None
    to_mm, _ = _building_coordinates(job["土台"])
    aimed = {**mark, "位置_mm": to_mm(point)}
    choices, _ = match_symbol(aimed, spans, widths, radius=0, joined=joined)
    if len(choices) != 1 or choices[0].get("内法の確認待ち"):
        return None
    chosen = choices[0].get("支え間の対", choices[0])
    return chosen if chosen["通り芯の区間"] and _span_distance(aimed["位置_mm"], chosen) == 0 else None


def _mark_results(job, part, sections, defaults, judge, answers, shared, workers, list_questions, links, matching):
    marks = [m for m in job["字"] if part == "基礎" or _category(m["種類"]) == part]
    placement = job["土台"]
    grids = placement["通り芯_mm"] if placement else {}
    segments = shared["線"]
    pool_spans = shared["対"] if part in ("基礎", "梁", "壁") else []
    pool_spans = [span for span in pool_spans if not _ruled_out(job, span, answers)]
    tasks, records, questions, labelled, pending = [], [], [], [], Counter()
    leaders = s4_leaders.LeaderStrokes(job["線"], pool_spans) if marks and pool_spans else None
    joined = join_pairs(pool_spans) if any(m["種類"] in BEAMS for m in marks) else []
    for mark in marks:
        scope = _scope(job, mark)
        section, note = schedules._link_symbol(scope, sections, defaults)
        usable = section if section and section["状態"] in ("確定", "仮") else None
        widths = _section_widths(usable)
        link = links.get((job["図"], job["床の階"], mark["符号"], tuple(mark["bbox_紙pt"])))
        waiting = schedules._section_wait(section, note, list_questions)
        if not waiting and link:
            waiting = list_questions.get(link.get("問いの番号"))
        counts, trace, rejected_leaders = {}, {}, []
        if leaders and mark["種類"] in (BEAMS | {"壁"}):
            rejected_leaders = list(leaders.trace(mark, job["字"], start_fraction=matching["leader_start_fraction"],
                                                  diagnostic_em=matching["leader_diagnostic_em"],
                                                  tip_tolerance=matching["tie_mm"]))
            choices, why = match_symbol(mark, pool_spans, widths, counts=counts, trace=trace,
                                        radius=matching["radius"], tie_mm=matching["tie_mm"], joined=joined)
        else:
            choices, why = [], "通り芯で区切られた位置を確認した"
        condition = None
        if mark["種類"] in BEAMS and placement and mark["位置_mm"]:
            condition = ("一組" if why in ("引出線", "リストの幅") else "照会" if choices else "候補なし")
        tasks.append((mark, section, note, widths, choices, why, waiting, link, counts, trace, condition, rejected_leaders))

    def choose(task):
        mark, _, _, widths, choices, why, _, _, _, _, condition, _ = task
        selected = choices[0] if len(choices) == 1 and condition != "照会" else None
        attempts = []
        if condition == "照会" and judge is not None:
            verified, attempts = ask_q7(judge, mark, choices, widths, WIDTH_TOL_MM,
                                       job["紙面に戻す"], bounds=job["頁の範囲_紙pt"])
            if verified:
                selected, why = verified, "判断役が線を共有しない候補を選んだ"
            else:
                why = "幅と符号を人に確かめる"
        if selected and selected.get("内法の確認待ち"):
            return None, why, attempts, selected
        return selected.get("支え間の対", selected) if selected else None, why, attempts, None

    if judge is not None and len(tasks) > 1:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            chosen = list(pool.map(choose, tasks))
    else:
        chosen = [choose(task) for task in tasks]
    for task, (selected, reason, attempts, identified) in zip(tasks, chosen):
        mark, section, note, widths, choices, route, waiting, link, counts, trace, condition, rejected_leaders = task
        shown_pairs = _q7_layers(choices, job["紙面に戻す"]) if attempts else []
        original_code = code = mark["符号"]
        choices_before_query = len(choices)
        widths_before_query = widths
        beam_or_wall = mark["種類"] in (BEAMS | {"壁"})
        state, source, q, locate = "仮", "文字", None, None
        column_face = next((r for r in shared["柱面"] if r["番号"] == f"{mark['番号']}-face"), None)
        anchor = (geometry.corners(column_face["bbox_mm"]) if column_face else
                  [mark["位置_mm"]] if mark["位置_mm"] and mark["種類"] != "柱" else [])
        location = selected["通り芯の区間"] if selected else geometry.grid_interval(anchor, grids)
        additional = [column_face["番号"]] if column_face else []
        length_pending = identified is not None
        ai_selected = bool(selected and attempts)
        if ai_selected or length_pending and attempts:
            source = "AI:Q7"
        width_ok = bool(selected and _width_matches(selected, widths, WIDTH_TOL_MM))
        if not placement or mark["所属の保留"]:
            reason = "図の土台の確認待ち" if not placement else "文字が複数の図に掛かる"
            q = job["土台の問い"]
        elif (not (beam_or_wall and f"Q-{mark['番号']}" in answers) and section and section["状態"] == "確定"
              and (not note or note["状態"] == "確定") and location) and (
                not beam_or_wall or (width_ok or ai_selected) and reason != "幅と符号を人に確かめる"):
            state = "確定"
            source = "AI:Q7" if attempts else "線" if selected else "文字"
        elif waiting and f"Q-{mark['番号']}" not in answers:
            reason = "リストか注記の断面を確認してから符号の位置を確かめる"
            q = waiting["番号"]
            if link:
                additional.append(link["番号"])
        else:
            if section and section["状態"] not in ("仮", "確定"):
                additional.append(section["番号"])
                section = None
            if length_pending:
                reason = "同定した線の対の内法を、梁の支えの位置で確認してください"
            elif not section:
                reason = "符号をリストか注記の既定の部材に照合できない"
            elif widths and choices and not any(_width_matches(s, widths, WIDTH_TOL_MM) for s in choices):
                reason = "伏図で測った幅とリストの幅が食い違う。断面はリストを参照する"
            elif selected and width_ok and not location:
                reason = "幅が合う対の区間が未確定"
            elif not location or not selected and beam_or_wall:
                reason = "符号が付く線と通り芯の区間を一つに決められない"
            else:
                reason = "断面か符号の位置に確かめ待ちがある"
            candidates = {s["番号"]: s for s in choices}
            if beam_or_wall and (not width_ok or f"Q-{mark['番号']}" in answers):
                candidates.update((s["番号"], s) for s in pool_spans if s["番号"] not in candidates and s["番号"] in trace
                                  and trace[s["番号"]].get("探索範囲内")
                                  and s["通り芯の区間"] and _width_matches(s, widths, WIDTH_TOL_MM))
            options = [*candidates] + ([_HUMAN_OTHER] if not section else [])
            ask = question(mark["番号"], "4-1" if not section else "4-4", job,
                           "この符号の部材と位置を確かめてください", reason, options=options,
                           box=mark["bbox_紙pt"])
            if not candidates and pool_spans and section and condition == "候補なし":
                ask = question(mark["番号"], "4-2", job, "原図で、この符号が指す梁の二本線の間を指定してください",
                               "符号の近くに向きと幅の合う候補がありません", form="I2", box=mark["bbox_紙pt"])
                ask["受ける形"] = {"点_紙pt": "梁の二本線の間の点"}
                if ask["番号"] in answers:
                    picked = _pointed_pair(job, mark, answers[ask["番号"]], pool_spans, joined, widths)
                    if picked:
                        choices = [picked]
                        selected, location, state, source = picked, picked["通り芯の区間"], section["状態"], "人"
                        reason = "人が示した点を含む線の対と通り芯の区間を確かめた"
                        ask.update({"状態": "閉じた", "答え": answers[ask["番号"]]})
                    else:
                        ask["受けなかった答え"] = "指定位置の線の対か、通り芯の区間が一つに決まりません"
            if attempts:
                ask["判断役の回答"] = attempts[-1]["答え"]
                ask["判断役に見せた候補"] = shown_pairs
                if why_shared := attempts[-1].get("人の確認理由"):
                    ask["理由"] = reason = why_shared
            if candidates:
                ask["線の候補"] = [{"候補": s["番号"], "記録": _span_record_number(job, s),
                                  **_span_evidence(job, s.get("支え間の対", s))} for s in candidates.values()]
                width_checked = [s["番号"] for s in choices if _width_matches(s, widths, WIDTH_TOL_MM)]
                if attempts and len(width_checked) == 1:
                    ask["推奨"] = width_checked[0]
            if not section:
                ask["受ける形"]["断面"] = {"幅_mm": "数", "せい_mm": "数", "原文": "図面の寸法の文字",
                                           "位置_紙pt": "その文字の範囲"}
            accepted = _human_symbol(ask, answers, set(candidates)) if section and candidates else None
            if accepted:
                picked = candidates[accepted].get("支え間の対", candidates[accepted])
                shown_choice = condition == "照会" and accepted in {s["番号"] for s in choices}
                if (picked["通り芯の区間"] and not candidates[accepted].get("内法の確認待ち") and
                        (shown_choice or _width_matches(picked, widths, WIDTH_TOL_MM))):
                    if accepted not in {s["番号"] for s in choices}:
                        choices = [*choices, picked]
                    selected, location, state, source = picked, picked["通り芯の区間"], section["状態"], "人"
                    reason = ("人が原図で線の対を選び、通り芯の区間を確かめた" if state == "確定"
                              else "人が線の対を選んだ。リストの断面の確かめ待ちは残る")
                else:
                    ask.update({"状態": "開いている", "受けなかった答え": "通り芯の区間か線の幅を確かめてください"})
            else:
                supplied = answers.get(ask["番号"], {})
                typed = supplied.get("文字") if isinstance(supplied, dict) else None
                code_typed = lists._norm(typed) if typed else None
                if not section and code_typed:
                    revised = {**mark, "符号": code_typed,
                               "原文の符号": typed,
                               "種類": dict(schedules._known_symbols(sections)).get(code_typed)
                               or schedules.symbol_kind(code_typed) or mark["種類"]}
                    replacement, new_note = _section(job, revised, sections, defaults)
                    entered = None if replacement else _submitted_section(job, revised, code_typed, supplied)
                    replacement = replacement or entered
                    if replacement and _human_symbol(ask, answers, {code_typed}):
                        if entered:
                            records.append(entered)
                        mark, section, note = revised, replacement, new_note
                        reason = "人が選んだ符号をリストから照合した。位置は確認待ち"
                        source = "人"
                        if revised["種類"] in BEAMS:
                            widths = _section_widths(replacement)
                            options = [span for span in shared["対"] if not _ruled_out(job, span, answers)]
                            choices, route = match_symbol(revised, options, widths, radius=matching["radius"],
                                                          tie_mm=matching["tie_mm"])
                            selected, identified = None, None
                            if len(choices) == 1 and choices[0].get("内法の確認待ち") and route == "リストの幅":
                                identified, length_pending = choices[0], True
                                reason = "同定した線の対の内法を、梁の支えの位置で確認してください"
                            elif len(choices) == 1 and route in ("引出線", "リストの幅") and _width_matches(
                                    choices[0], widths, WIDTH_TOL_MM):
                                selected = choices[0]
                                location = selected["通り芯の区間"]
                                if location and replacement["状態"] == "確定":
                                    state = "確定"
                                    reason = f"人が入力した符号と線の対を{route}で確かめた"
                                    code = code_typed
                        if state != "確定":
                            locate = question(f"{mark['番号']}-position", "4-2", job,
                                              "直した符号が付く場所を図面で確かめてください", reason,
                                              form="I2", box=mark["bbox_紙pt"])
                            locate["受ける形"] = {"点_紙pt": "図面で選択した点"}
                            response = answers.get(locate["番号"])
                            point = response.get("点_紙pt") if isinstance(response, dict) else None
                            if (isinstance(point, (tuple, list)) and len(point) == 2
                                    and all(type(v) in (int, float) and math.isfinite(v) for v in point)
                                    and lists._inside(job["図の範囲_紙pt"], *point)):
                                convert, _ = _building_coordinates(placement)
                                measured = convert(point)
                                interval = geometry.grid_interval([measured], grids)
                                part_kind = revised["種類"]
                                if part_kind == "柱":
                                    expected = _section_widths(replacement)
                                    column = [{"番号": f"{mark['番号']}-corrected-face", "位置_mm": measured,
                                               "断面": schedules._dimension_mm(replacement["値"].get("断面") or {})}]
                                    physical = bool(expected and geometry.column_faces(segments, column))
                                else:
                                    physical = part_kind not in (BEAMS | {"壁"})
                                if physical and interval and replacement["状態"] == "確定":
                                    mark = {**mark, "位置_mm": measured}
                                    location, state = interval, "確定"
                                    locate.update({"状態": "閉じた", "答え": response})
                                    reason = "人が選んだ位置を図面と照合した"
                            questions.append(locate)
            q = locate["番号"] if locate else ask["番号"]
            questions.append(ask)
        if state != "確定":
            pending[reason] += 1
            if not q and mark["所属の保留"]:
                locator = question(mark["番号"], "4-1", job, "符号の位置を確かめてください", reason,
                                   options=(_HUMAN_OTHER,), box=mark["bbox_紙pt"])
                questions.append(locator)
                q = locator["番号"]
        if state == "確定" and selected:
            labelled.append((selected, code, mark["番号"]))
        provisional = None
        if not selected and not length_pending and attempts and attempts[-1]["答え"] and attempts[-1]["答え"].get("答え") == "不明":
            fitting = [span for span in choices if _width_matches(span, widths, WIDTH_TOL_MM)]
            if len(fitting) == 1:
                provisional = _span_evidence(job, fitting[0])
                provisional["記録"] = _span_record_number(job, fitting[0])
        row = _record_mark(job, {**mark, "区間": location}, selected, state, source, reason, q,
                           section, note, attempts, additional)
        if identified and not selected and placement and not mark["所属の保留"]:
            row["値"]["同定した線の対"] = {
                "元の対の記録": [_span_record_number(job, part) for part in identified["元のスパン"]],
                "観測した線の端_mm": identified["線の端_mm"], "幅_mm": identified["幅_mm"],
                "同定の根拠": "AI:Q7" if source == "AI:Q7" else route,
            }
        if mark["種類"] in (BEAMS | {"壁"}) and placement:
            for span in choices:
                detail = trace.setdefault(span["番号"], {"候補": span["番号"]})
                detail["理由"] = ("線と符号を照合した" if state == "確定" and span is selected else reason)
            for candidate, detail in trace.items():
                detail["記録"] = f"{job['番号']}-span-{candidate}"
                detail["幅を照合"] = (any(abs(detail["幅_mm"] - width) <= WIDTH_TOL_MM for width in widths)
                                   if widths and "幅_mm" in detail else None)
            row["値"]["線の絞り込み"] = {"条件別の件数": counts, "候補": [s["番号"] for s in choices],
                                          "候補別の根拠": list(trace.values()), "選んだ条件": route,
                                          "照会前の幅_mm": widths_before_query,
                                          "判断役を呼ぶ条件を評価": condition is not None,
                                          "判断役を呼ぶ条件に該当": condition == "照会",
                                          "判断役の照会条件": condition,
                                          "照会前の対の数": choices_before_query,
                                          "探索条件": {**matching, "リスト幅の許容差_mm": WIDTH_TOL_MM},
                                          "対に届かなかった引出線": rejected_leaders}
        if attempts:
            row["値"]["判断役に見せた候補"] = shown_pairs
        if provisional:
            row["値"]["位置の仮候補"] = provisional
        if source == "人":
            row["差し替え"] = {"前の値": {"符号": original_code,
                                                       "候補": [s["番号"] for s in choices]},
                               "時刻": schedules._now()}
        records.append(row)
    return records, questions, labelled, pending


def _default_candidates(job, sections, defaults):
    scope = _scope(job, {})
    out = []
    for note in defaults:
        value = note["値"]
        if value.get("部材") not in BEAMS or not schedules._applies(value, scope):
            continue
        code = value.get("符号")
        matching = schedules._section_hits(scope, sections, code, value["部材"]) if code else [note]
        for section in matching:
            if section["状態"] not in ("確定", "仮"):
                continue
            for width in _section_widths(section):
                out.append({"符号": code, "幅_mm": width, "番号": note["番号"],
                            "状態": "確定" if section["状態"] == note["状態"] == "確定" else "仮",
                            "断面": schedules._dimension_mm(section["値"].get("断面"))})
    return out


def _share_face(a, b):
    if not a["線の番号"] & b["線の番号"]:
        return False
    if geometry.difference(geometry.angle(a["向き"]), geometry.angle(b["向き"])) > geometry.ANGLE_TOLERANCE_DEG:
        return False
    start = max(a["範囲"][0], b["範囲"][0])
    stop = min(a["範囲"][1], b["範囲"][1])
    return a["番号"] != b["番号"] and stop > start


def _bundle_questions(job, records, questions):
    """同じ確認の案内をまとめ、回答は各行の既存の番号・入力型で受ける。"""
    spans = {r["番号"].removeprefix(f"{job['番号']}-span-"): r for r in records
             if r["対象"] in ("梁のスパン", "線の対の照合保留")}
    groups = {}
    for number in sorted(spans):
        if number in groups:
            continue
        stack = [number]
        while stack:
            item = stack.pop()
            if item not in spans or item in groups:
                continue
            groups[item] = number
            stack.extend(spans[item]["値"].get("競合するスパン", ()))
    by_record = {r["番号"]: r for r in records}
    by_reason = defaultdict(list)
    by_location = defaultdict(dict)
    for q in questions:
        if q.get("入力の型") not in ("I2", "I3") or q.get("手") not in ("4-1", "4-2", "4-4"):
            by_reason[(q["番号"],)].append(q)
            continue
        row = by_record.get(q["番号"].removeprefix("Q-"))
        span = row["番号"].removeprefix(f"{job['番号']}-span-") if row else None
        component = groups.get(span) if row and row["値"].get("競合するスパン") else None
        key = (q["手"], q["入力の型"], q["問い"], q["理由"])
        by_reason[key].append(q)
        if component is not None:
            by_location[key].setdefault(component, []).append(q)

    bundled = []
    refs = {}
    for key, items in by_reason.items():
        if len(items) == 1:
            bundled.extend(items)
            continue
        fingerprint = hashlib.sha256(repr(key).encode()).hexdigest()[:16]
        first = items[0]
        box = s1.union_box([q["範囲_紙pt"] for q in items if q.get("範囲_紙pt")])
        group = question(f"{job['番号']}-review-{fingerprint}", first["手"], job,
                         first["問い"], first["理由"], form=first["入力の型"], box=box)
        group["項目"] = items
        if key in by_location:
            group["比較箇所"] = [
                {"範囲_紙pt": s1.union_box([q["範囲_紙pt"] for q in place]),
                 "項目の番号": [q["番号"] for q in place]}
                for place in by_location[key].values()
            ]
        group["受ける形"] = {"項目の番号": "各項目の番号と入力型で個別に回答する"}
        group["反映先"] = [q["番号"].removeprefix("Q-") for q in items]
        group["状態"] = "閉じた" if all(q["状態"] == "閉じた" for q in items) else "開いている"
        refs.update({q["番号"]: group["番号"] for q in items})
        bundled.append(group)
    for row in records:
        number = row.get("問いの番号")
        if number in refs:
            row["項目の問いの番号"] = number
            row["問いの番号"] = refs[number]
        value = row["値"]
        if isinstance(value, dict) and "先に確かめる問い" in value:
            value["先に確かめる問い"] = list(dict.fromkeys(refs.get(n, n) for n in value["先に確かめる問い"]))
    return bundled


def _merge_figure_questions(questions):
    """同じ図と理由の問いに、梁や壁など各区分の回答先を集める。"""
    bundles, merged = {}, []
    for q in questions:
        number = q["番号"]
        if "項目" not in q or number not in bundles:
            merged.append(q)
            if "項目" in q:
                bundles[number] = q
            continue
        group = bundles[number]
        items = {item["番号"]: item for item in [*group["項目"], *q["項目"]]}
        group["項目"] = list(items.values())
        group["反映先"] = list(dict.fromkeys([*group["反映先"], *q["反映先"]]))
        if "比較箇所" in q:
            group.setdefault("比較箇所", []).extend(q["比較箇所"])
        box = s1.union_box([p for p in (group["範囲_紙pt"], q["範囲_紙pt"]) if p])
        group["範囲_紙pt"] = group["見せる図"]["bbox_紙pt"] = box
        group["状態"] = "閉じた" if all(item["状態"] == "閉じた" for item in items.values()) else "開いている"
    return merged


def _continuous_rails(job, left, right):
    """連結した破線では、共有する線の原線片が柱の両側に実在するか照合する。"""
    runs = job.get("破線の根拠")
    if not runs:
        return True
    vector = left["向き"]
    for index in left["線の番号"] & right["線の番号"]:
        source = job["線"][index][0]
        rail = runs.get(source, {})
        if rail.get("出どころ") != "等間隔の線片":
            continue
        pieces = [sorted(geometry.dot(p, vector) for p in ends) for ends in rail.get("線片ごとの端_mm", ())]
        for span in (left, right):
            low, high = span["範囲"]
            if not any(min(high, stop) - max(low, start) > geometry.COORDINATE_EPSILON_MM for start, stop in pieces):
                return False
    return True


def _adjacent_matches(job, spans, chosen):
    """共有する柱面を一つずつたどり、同じ段の候補を同時に進める。"""
    known = list(chosen)
    labelled = {span["番号"] for span, _, _ in known}
    unplaced = {span["番号"]: span for span in spans if span["番号"] not in labelled}
    adopted = {}

    def continuous(left, right):
        return _continuous_rails(job, left, right)

    while known and unplaced:
        potentials = [(number, span, inferred_span(span, known, (), (), continuous=continuous)) for number, span in unplaced.items()]
        next_wave = [(number, span, found) for number, span, found in potentials if found["出どころ"] == "隣から"]
        if not next_wave:
            break
        for number, span, found in next_wave:
            adopted[number] = found
            unplaced.pop(number)
            known.append((span, found["符号"], f"{job['番号']}-span-{number}"))
    return adopted, known


def _pending_lengths(job, observations, pieces, wall_candidates):
    """線が同定できた梁を支えの段に渡す。複数の切片や札で同じ対を二重計上しない。"""
    occupied = {row["番号"] for row in pieces if row["対象"] in ("梁のスパン", "部材の線ではない対", "手拾いの範囲")}
    occupied.update(f"{job['番号']}-span-{number}" for number in wall_candidates)
    groups = defaultdict(list)
    for row in observations:
        pair = row["値"].get("同定した線の対")
        if pair and row["値"]["種類"] in BEAMS:
            groups[tuple(sorted(pair["元の対の記録"]))].append(row)
    result = []
    for sources, marks in groups.items():
        if occupied.intersection(sources) or len({r["値"]["符号"] for r in marks}) != 1:
            continue
        first = marks[0]
        pair = first["値"]["同定した線の対"]
        refs = [r["番号"] for r in marks]
        pending = list(dict.fromkeys(r["問いの番号"] for r in marks if r["問いの番号"]))
        bounds = geometry.box_of([p for rail in pair["観測した線の端_mm"] for p in rail])
        paper = geometry.box_of([job["紙面に戻す"](p) for p in geometry.corners(bounds)])
        value = {k: first["値"][k] for k in ("符号", "棟", "図", "床の階", "階識別子")}
        value.update({"符号の札": refs[0], "候補の札": refs, "決めた道": "符号の札",
                      "同定した線の対": pair, "内法の長さ_mm": None, "線の照合済み": False,
                      "通り芯の区間": None, "先に確かめる問い": pending})
        result.append(record(f"{sources[0]}-joined", "梁のスパン", value, "仮", "符号の札",
                             "符号と線の対を同定した。支え間の端と内法は確認待ち", job["頁"],
                             box=paper, real_box=bounds, depends=[*refs, *sources],
                             question=pending[0] if pending else None, rules=("D8", "D13", "D16", "D43")))
    return result


def _pieces(job, spans, chosen, observations, sections, defaults, answers, *, wall_candidates=()):
    records, questions = [], []
    claims = defaultdict(list)
    for s, code, number in chosen:
        claims[s["番号"]].append((code, number))
    valid_codes = {r["値"]["符号"] for r in sections if r["状態"] in ("仮", "確定")}
    scope = _scope(job, {})
    orientations = defaultdict(set)
    for span, code, _ in chosen:
        orientations[code].add(span["向き"])
    by_width = []
    for code in sorted(valid_codes):
        for found in schedules._section_hits(scope, sections, code, "梁"):
            by_width.extend({"符号": code, "幅_mm": w, "番号": found["番号"], "状態": found["状態"], "向き": direction}
                            for w in _section_widths(found)
                            for direction in sorted(orientations[code]) or [None])
    notes = _default_candidates(job, sections, defaults)
    documented_widths = sorted(by_width, key=lambda row: row["幅_mm"])
    dimensions = [row["幅_mm"] for row in documented_widths]
    by_candidate, finalists = defaultdict(list), defaultdict(list)
    for row in observations:
        trace = row["値"].get("線の絞り込み", {})
        for candidate in trace.get("候補別の根拠", ()):
            if candidate.get("探索範囲内", True):
                by_candidate[candidate["候補"]].append(row)
        if row["状態"] != "確定":
            for number in trace.get("候補", ()):
                finalists[number].append(row)
    conflicts = defaultdict(list)
    by_line = defaultdict(list)
    excluded = {span["番号"] for span in spans if _ruled_out(job, span, answers)}
    supported = {s["番号"] for s in spans if len(set(s["支えの記録"])) >= 2}
    chosen_rails = {frozenset(s["線の番号"]) for s, _, _ in chosen}
    beam_marks = any(row["値"]["種類"] in BEAMS for row in observations if row["対象"] == "伏図の符号と位置")
    widths = {r["幅_mm"] for r in [*by_width, *notes] if r["状態"] == "確定"}
    eligible = [s for s in spans if s["番号"] not in excluded and s["番号"] not in wall_candidates
                and (s["番号"] in claims or s["番号"] in supported or
                     f"Q-{_span_record_number(job, s)}" in answers or
                     chosen_rails and frozenset(s["線の番号"]) in chosen_rails or
                     not beam_marks and _width_matches(s, widths, WIDTH_TOL_MM))]
    for candidate in eligible:
        for line in candidate["線の番号"]:
            by_line[line].append(candidate)
    for candidate in eligible:
        if candidate["番号"] in claims:
            continue
        conflicts[candidate["番号"]] = sorted({
            other["番号"] for line in candidate["線の番号"] for other in by_line[line]
            if _share_face(candidate, other)
        })
    adjacent = [s for s in eligible if not conflicts.get(s["番号"]) and s["番号"] not in finalists]
    adopted, _ = _adjacent_matches(job, adjacent, chosen)
    section_by_number = {r["番号"]: r for r in sections}
    for span in spans:
        candidate = span["番号"]
        number = _span_record_number(job, span)
        value = _span_evidence(job, span)
        real_box = geometry.box_of([p for line in value["線の端_mm"] for p in line])
        box = geometry.box_of([job["紙面に戻す"](p) for p in geometry.corners(real_box)])
        tied = claims.get(candidate, [])
        linked = by_candidate.get(candidate, [])
        waiting = finalists.get(candidate, [])
        carried_questions = list(dict.fromkeys(r["問いの番号"] for r in waiting if r.get("問いの番号")))
        if tied:
            code, sign = tied[0]
            match = {"符号": code, "候補": [code], "出どころ": "符号の札", "頼った値": [sign]}
            value["符号の札"] = sign
        elif candidate in wall_candidates:
            match = {"符号": None, "候補": [code for code, _ in tied], "出どころ": None,
                     "理由": "梁と壁の候補が同じ線を使う", "頼った値": [n for _, n in tied]}
        elif conflicts.get(candidate):
            match = {"符号": None, "候補": list(dict.fromkeys(code for code, _ in tied)), "出どころ": None,
                     "理由": "同じ線を使う別の対が同じスパンにある",
                     "競合するスパン": conflicts[candidate]}
        elif waiting:
            match = {"符号": None, "候補": list(dict.fromkeys(r["値"]["符号"] for r in waiting)), "出どころ": None,
                     "理由": "伏図の符号に確認が残る"}
        elif candidate in supported or candidate in adopted:
            match = adopted.get(candidate) or inferred_span(span, (), by_width, notes)
        else:
            match = {"符号": None, "候補": [], "出どころ": None,
                     "理由": "符号の札・両端の柱面・隣のスパンの根拠がない"}

        q = None
        method = match["出どころ"]
        # 幅が似るだけの線を梁として確定しない。壁の札と関係する対はこの手に渡さない。
        if method in ("幅から", "注記から") and len(span["支えの記録"]) < 2:
            match = {**match, "候補": [match["符号"]] if match["符号"] else [],
                     "符号": None, "理由": "幅の合う断面はあるが梁の支えが決まらない"}
            method = None
        state = ("確定" if value["通り芯の区間"] and
                 (method == "符号の札" or match.get("状態") == "確定") else "仮")
        shared_question = (carried_questions[0] if carried_questions and f"Q-{number}" not in answers else None)
        if candidate in excluded or not shared_question and (method is None or not value["通り芯の区間"]):
            q = question(number, "4-4", job, "この線に付く符号を確かめてください",
                         match.get("理由") or "通り芯の区間が決まらない",
                         options=[*match["候補"], _NON_MEMBER, _HUMAN_OTHER, _MANUAL], box=box)
            if match.get("断面の候補"):
                q["断面の候補"] = match["断面の候補"]
            answered = None
            if q["番号"] in answers:
                on_floor = {code for code in valid_codes
                            if schedules._section_hits(scope, sections, code, "梁")}
                answered = _human_symbol(q, answers, on_floor | {_NON_MEMBER, _MANUAL})
            if answered == _MANUAL:
                crop = {"bbox_紙pt": box, "線_紙pt": [[job["紙面に戻す"](p) for p in ends]
                                                      for ends in value["線の端_mm"]]}
                render = job.get("切り出しの画像")
                if render:
                    crop["画像_png"] = render(job["頁番号"], box)
                hand, quantity = hand_pick(number, job, {"bbox_紙pt": box, "bbox_mm": real_box,
                                                        "切り出し": crop, "通り": value["通り芯の区間"]}, "4-4",
                                           [{"道": "通常", "線の対": value["線の対"], "符号の札": tied,
                                             "理由": match.get("理由")},
                                            {"道": "代替", "幅_mm": span["幅_mm"], "符号の候補": match["候補"],
                                             "注記と断面の記録": [r["番号"] for r in by_width + notes
                                                                  if _width_matches(span, [r["幅_mm"]], WIDTH_TOL_MM)],
                                             "理由": "照合できる符号と根拠が一つに決まらない"},
                                            {"道": "最後", "理由": "人がこの線を手拾いに指定"}], q["番号"], q["答え"])
                submitted = answers.get(quantity["番号"])
                if isinstance(submitted, dict):
                    amount, unit, proof = (submitted.get(k) for k in ("数量", "単位", "根拠"))
                    if (lists._positive_number(amount) and unit in ("本", "mm", "㎡", "m³")
                            and isinstance(proof, dict) and proof.get("図番") == job["頁"]
                            and manual_quantity.png_crop(crop.get("画像_png"))
                            and value["通り芯の区間"]
                            and manual_quantity.matches(proof.get("計算式"), amount)):
                        hand["値"] = {"数量": amount, "単位": unit, "根拠": proof}
                        quantity.update({"状態": "閉じた", "答え": submitted})
                    else:
                        quantity["受けなかった答え"] = "数量・単位・図番と計算式を入力してください"
                questions.extend([q, quantity])
                records.append(hand)
                continue
            if answered == _NON_MEMBER:
                state, method = "確定", "人"
                match["符号"] = None
                value["対象外"] = True
            elif answered:
                part, _ = _section(job, {"符号": answered, "種類": "梁"}, sections, defaults)
                if (candidate not in wall_candidates and not conflicts.get(candidate) and not waiting
                        and value["通り芯の区間"] and part and _width_matches(span, _section_widths(part), WIDTH_TOL_MM)):
                    match["符号"], method, state = answered, "人", part["状態"]
                    match.setdefault("頼った値", []).append(part["番号"])
                else:
                    q.update({"状態": "開いている", "受けなかった答え": "通り芯の区間とリスト幅を確かめてください"})
            questions.append(q)

        value.update({"符号": match["符号"], "決めた道": method, "棟": job["棟"], "図": job["図"],
                      "床の階": job["床の階"], "階識別子": levels.floor_identifier(job["床の階"]) or job["床の階"]})
        value["候補の札"] = [r["番号"] for r in linked]
        if any(r["値"].get("回答が競合") for r in waiting):
            value["回答が競合"] = True
        value["先に確かめる問い"] = carried_questions
        if match.get("競合するスパン"):
            value["競合するスパン"] = sorted(set(match["競合するスパン"]))
        if match.get("既定の断面"):
            value["既定の断面"] = match["既定の断面"]
        compatible = [n for n in notes if _width_matches(span, [n["幅_mm"]], WIDTH_TOL_MM)]
        if not method and not value.get("対象外"):
            low = bisect_left(dimensions, span["幅_mm"] - WIDTH_TOL_MM)
            high = bisect_right(dimensions, span["幅_mm"] + WIDTH_TOL_MM)
            angle = geometry.angle(span["向き"])
            nearby_widths = [r for r in documented_widths[low:high] if r["向き"] is None
                             or geometry.difference(angle, geometry.angle(r["向き"])) <= geometry.ANGLE_TOLERANCE_DEG]
            if nearby_widths:
                value["幅と向きの照合候補"] = {"件数": len(nearby_widths),
                                            "候補": nearby_widths[:DISTANT_WIDTH_EVIDENCE_LIMIT]}
                match.setdefault("頼った値", []).extend(r["番号"] for r in nearby_widths[:DISTANT_WIDTH_EVIDENCE_LIMIT])
        if compatible and not method:
            value["照合した注記"] = compatible
            match.setdefault("頼った値", []).extend(n["番号"] for n in compatible)
        possible_sections = {r["値"].get("断面の記録") for r in waiting}
        provisional_section = section_by_number.get(next(iter(possible_sections))) if len(possible_sections) == 1 else None
        if match["符号"] or provisional_section:
            section = provisional_section
            if match["符号"]:
                section, _ = _section(job, {"符号": match["符号"], "種類": "梁"}, sections, defaults)
            if provisional_section and section is provisional_section:
                match.setdefault("頼った値", []).append(section["番号"])
                value["内法を照合した断面の候補"] = section["番号"]
            detail = section["値"] if section else {}
            if detail.get("端部") and detail.get("中央"):
                layout = lists.beam_parts(detail["端部"], detail["中央"], clear_span_mm=value["内法の長さ_mm"],
                                          end_mm=detail.get("端部の長さ_mm"),
                                          middle_mm=detail.get("明記された中央の長さ_mm"),
                                          detail_conflicts=detail.get("端部長さの候補_mm", ()))
                value["端部・中央の長さ"] = schedules._dimension_mm(layout)
                if layout["確かめ"] != "通った":
                    state = "仮"
                    length_question = question(f"{number}-length", "4-4", job,
                                               "端部・中央の長さを図面と照合してください",
                                               "端部・中央の長さを内法と確かめられない",
                                               options=(match["符号"],), box=box)
                    questions.append(length_question)
                    q = q or length_question
        independent = (not waiting and candidate not in wall_candidates and not conflicts.get(candidate)
                       and (candidate in supported or method in ("隣から", "人")))
        if value.get("対象外"):
            target = "部材の線ではない対"
        elif tied or independent:
            target = "梁のスパン"
            value["線の照合済み"] = bool(method and value["通り芯の区間"])
        else:
            target = "線の対の照合保留"
            if not waiting and not conflicts.get(candidate) and candidate not in wall_candidates:
                state = "不明"
        refs = [*job["頼った値"], *value["支えの記録"], *match.get("頼った値", []),
                *(r["記録"] for r in value.get("線ごとの原線", ()))]
        row = record(number, target, value, state, method or "線",
                     f"{method}で符号を照合した" if method else match["理由"], job["頁"],
                     box=box, real_box=real_box, depends=list(dict.fromkeys(refs)),
                     question=q["番号"] if q else shared_question, rules=("D8", "D13", "D16", "D43", "D73"))
        if method == "人":
            row["差し替え"] = {"前の値": match["候補"], "時刻": schedules._now()}
        records.append(row)
    return records, questions


def _shown_spans(records):
    """見直しに使っている対と確定したスパンを、同じ画面から参照できるようにする。"""
    return [r for r in records if r.get("段") == "S4" and (
        r["対象"] in ("梁のスパン", "手拾いの範囲", "部材の線ではない対") or
        r["対象"] == "線の対の照合保留" and r["状態"] == "仮" and not r["値"].get("回答が競合"))]


def hand_pick(number, job, location, step, routes, question_no, answer=None):
    """D50。三経路の理由を添え、数量を別途入力する問いにする。"""
    row = record(number, "手拾いの範囲", {"数量": None}, "手拾い", "人",
                 "図面と機械の照合で確定できない", job["頁"], box=location.get("bbox_紙pt"),
                 real_box=location.get("bbox_mm"), depends=job.get("頼った値", ()), question=f"Q-{number}-manual",
                 rules=("D16", "D50", "D59"))
    row["手拾いの証明"] = {"場所": {"図番": job["頁"], **location}, "手": step,
                           "試した道": list(routes),
                           "問いと答え": {"問いの番号": question_no, "答え": answer or "答え待ち"}}
    q = question(f"{number}-manual", step, job, "手で拾った数量と計算の根拠を入力してください",
                 row["理由"], form="I7", box=location.get("bbox_紙pt"))
    q["受ける形"] = {"数量": "数", "単位": "単位", "根拠": {"図番": "図番", "計算式": "計算の式"}}
    q["手拾いの証明"] = row["手拾いの証明"]
    return row, q


def _compare_shelves(shelves, observations, answers=None):
    """棚の最初の読みと、確かめた伏図の符号を独立の記録で結ぶ。"""
    by_symbol = defaultdict(list)
    for row in observations:
        by_symbol[row["値"]["符号"]].append(row)
    amended, records, questions = [], [], []
    for row in shelves:
        shelf = row.get("仮置き") or {}
        if not re.match(r"^4-[12](?:\D|$)", str(shelf.get("使う段の手") or "")):
            amended.append(row)
            continue
        first = shelf.get("最初の読み")
        reads = first.get("符号") if isinstance(first, dict) else None
        codes = [reads] if isinstance(reads, str) else reads or []
        if not codes:
            amended.append(row)
            continue
        location = row["根拠の位置"]
        page = location["頁"]
        zone = (location.get("紙の上の位置") or {}).get("bbox_pt")
        same_place = [r for r in observations
                      if isinstance(first, dict) and first.get("図") and r["値"].get("図") == first["図"]
                      and zone and r["値"].get("bbox_紙pt")
                      and lists._inside(zone, *lists._centre({"bbox": r["値"]["bbox_紙pt"]}))]
        def in_scope(candidate):
            value = candidate["値"]
            return (candidate in same_place
                    or bool(first.get("適用図") and first["適用図"] == value.get("図"))
                    or bool(first.get("棟") and first.get("床の階") and
                            first["棟"] == value.get("棟") and first["床の階"] == value.get("床の階")))
        matched = {code: [r for r in by_symbol[code] if r["状態"] == "確定" and in_scope(r)] for code in codes}
        named = [r for hits in matched.values() if len(hits) == 1 for r in hits]
        local = {r["値"]["符号"] for r in same_place}
        conflicts = sorted(local - set(codes)) if same_place else []
        independent = bool(named) and all(r["根拠の位置"]["頁"] != page for r in named)
        why = "棚と後の符号が一致した" if named and not conflicts else "棚の符号を一つの部材に結べない"
        number = f"{row['番号']}-check-S4"
        after = {"一致した符号": [r["値"]["符号"] for r in named], "食い違う符号": conflicts,
                 "異なる符号の位置": [{"符号": r["値"]["符号"], "bbox_紙pt": r["値"]["bbox_紙pt"], "記録": r["番号"]}
                                      for r in same_place if r["値"]["符号"] in conflicts],
                 "出どころが別か": independent}
        new_shelf = {**shelf, "後の読み": after, "出どころが別か": independent,
                     "行き先": "決まりに使った（D23）" if len(named) == len(codes) and not conflicts
                     else "後回し（符号と詳細図の結びを確認）"}
        refs = [row["番号"], *[r["番号"] for r in named], *[r["番号"] for r in same_place]]
        if conflicts or len(named) != len(codes):
            q = question(number, "4-4", {"頁番号": location.get("頁番号")},
                         "棚の符号が指す部材を確かめてください", why,
                         options=[*codes, *conflicts, _HUMAN_OTHER], box=zone)
            chosen = _human_symbol(q, answers or {}, set(codes) | set(conflicts))
            if chosen:
                after["人の確認"] = chosen
                new_shelf["行き先"] = "決まりに使った（D67・人の確認）"
            questions.append(q)
        else:
            q = None
        amended.append({**row, "仮置き": new_shelf})
        proof = record(number, "棚の符号と伏図の照合", {"最初の読み": first, "後の読み": after},
                       "仮" if q and q["状態"] != "閉じた" else "確定",
                       "人" if q and q["状態"] == "閉じた" else "文字", why, page, box=zone,
                       depends=list(dict.fromkeys(refs)), question=q["番号"] if q else None,
                       rules=("D16", "D23", "D67"))
        proof["手"] = "4-2"
        if proof["状態"] == "確定":
            new_shelf["使用先の記録"] = [number]
        records.append(proof)
    return amended, records, questions


def _review_grids(item, rows, original, placements):
    row = rows.get(item["行"])
    prior = original.get(item["合わない相手"])
    if not row or not prior or prior.get("状態") != "確定" or prior["番号"] not in row["頼った値"]:
        return None
    saved = (prior.get("値") or {}).get("通り芯_mm") if isinstance(prior.get("値"), dict) else None
    placement = placements.get(row["値"].get("図"))
    handed = placement.get("通り芯_mm") if placement else None
    if not (geometry.valid_grids(saved or {}) and geometry.valid_grids(handed or {})):
        return None
    try:
        cited = float(item["数字"])
    except (TypeError, ValueError):
        return None
    mismatches = [(axis, name, value, saved[axis][name])
                  for axis, positions in handed.items() for name, value in positions.items()
                  if name in saved[axis] and value == cited
                  and abs(value - saved[axis][name]) > geometry.FACE_TOLERANCE_MM]
    if len(mismatches) != 1:
        return None
    axis, name, value, reference = mismatches[0]
    return {"行": row["番号"], "数字": item["数字"], "合わない相手": prior["番号"],
            "軸": axis, "通り芯": name, "計算値": value, "照合値": reference,
            "原因の段": prior["段"], "頼った値": [prior["番号"]]}


def _review(reviewer, rows, gate, facts, answers, *, original=None, placements=None):
    if reviewer is None:
        return None, [], 0
    spec = ai_roles.spec("Q12")
    request = {"番号": "Q12-S4", "型": "Q12", "役": spec["role"],
               "問い": spec["prompt"].replace("{段の名前}", "符号"), "門の数": gate,
               "表": [{"行": r["番号"], "状態": r["状態"], "幅_mm": r["値"].get("幅_mm") if isinstance(r["値"], dict) else None,
                       "内法の長さ_mm": r["値"].get("内法の長さ_mm"),
                       "通り芯の区間": r["値"].get("通り芯の区間")} for r in rows], "検算": facts}
    answer, attempts = gates.review_attempts(reviewer, request)
    questions, results = [], []
    findings = getattr(answer, "findings", None)
    if findings is None:
        findings = [{"指摘": item, "確かめ": "通った" if any(
            all(f.get(k) == item[k] for k in ("行", "数字", "合わない相手")) for f in facts
        ) else "未"} for item in answer["ありえない"]]
    row_index = {row["番号"]: row for row in rows}
    for index, finding in enumerate(findings, 1):
        item, verdict = finding["指摘"], finding["確かめ"]
        verification = finding.get("検算")
        if verdict == "未":
            verification = _review_grids(item, row_index, original or {}, placements or {})
            if verification:
                verdict = "通った"
                facts.append(verification)
        if verdict != "未":
            results.append({**item, "確かめ": verdict, "検算": verification})
            continue
        ask = question(f"S4-review-{index}", "4-門", {}, "審査の指摘を確かめてください",
                       item["理由"], options=gates.I6_CHOICES, form="I6")
        ask["受ける形"] = {"選んだ": list(gates.I6_CHOICES), "理由": "空は受けない"}
        questions.append(ask)
        results.append({**item, "確かめ": "未", "問いの番号": ask["番号"]})
    failure = answer.get("失敗")
    failure_question = None
    if failure:
        failure_question = gates.review_failure_question(request["番号"], "S4", "4-門", "符号", failure)
        questions.append(failure_question)
    for ask in questions:
        gates.take_review_answer(ask, answers)
    state = "不明" if failure else "仮" if gates.count_pending_reviews(questions) else "確定"
    row = record("S4-review", "符号の審査", results, state, "AI:Q12",
                 failure or "指摘を数の検算と照らした", "建物",
                 depends=[r["番号"] for r in rows], question=failure_question["番号"] if failure_question else request["番号"],
                 rules=("D6", "D16", "D38", "D54"))
    row.update({"AI の答え": attempts[-1], "AI の試行": attempts})
    return row, questions, len(attempts)


def _figure_lines(job, sections, defaults, supplied_supports, *, pair_max_width, pair_min_overlap, pick_radius):
    """柱面を先に確かめ、同じ図の梁が根拠を参照できるようにする。"""
    strokes = [s for _, s in job["線"]]
    state = {"線": strokes, "対": [], "柱面": [], "壁との競合": set()}
    basis = job["土台"]
    if not basis:
        return state, []
    columns = []
    for mark in job["字"]:
        if mark["種類"] != "柱" or not mark["位置_mm"]:
            continue
        section, _ = _section(job, mark, sections, defaults)
        if section and section["状態"] == "確定" and section["値"].get("断面"):
            columns.append({"番号": f"{mark['番号']}-face", "位置_mm": mark["位置_mm"],
                            "断面": schedules._dimension_mm(section["値"]["断面"]),
                            "符号": mark["符号"], "断面の記録": section["番号"],
                            "根拠": [section["番号"], *job["頼った値"]]})
    derived = geometry.column_faces(strokes, columns, source_numbers=[n for n, _ in job["線"]])
    known = [r for r in supplied_supports if r.get("状態") == "確定" and
             r["値"].get("図") == job["図"] and r["値"].get("床の階") == job["床の階"]]
    columns_by_id = {r["番号"]: r for r in columns}
    proofs = [record(r["番号"], "柱の輪郭の根拠",
                     {**r, "図": job["図"], "床の階": job["床の階"], "柱の階": job["柱の階"],
                      "棟": job["棟"], "符号": columns_by_id[r["番号"]]["符号"],
                      "断面の記録": columns_by_id[r["番号"]]["断面の記録"]}, "確定", "線",
                     "閉じた四角と柱の札とリストの断面寸法を照合した", job["頁"],
                     real_box=r["bbox_mm"], depends=columns_by_id[r["番号"]]["根拠"])
              for r in derived]
    hidden = job["破線の根拠"]
    for source, line in hidden.items():
        ends = line["線の端_mm"]
        held = line.get("保留の理由")
        proofs.append(record(
            _rail_record_number(job, source), "伏図の破線",
            {**line, "図": job["図"], "頁番号": job["頁番号"]}, "仮" if held else "確定", "線",
            held or line["出どころ"], job["頁"],
            box=geometry.box_of(job["紙面に戻す"](p) for p in ends), real_box=geometry.box_of(ends),
            depends=job["頼った値"], rules=("D16", "D33"),
        ))
    supports = derived + [{"番号": r["番号"], "bbox_mm": r["値"]["bbox_mm"]} for r in known]
    state["柱面"] = supports
    filtered = {}
    usable_hidden = {i for i, (source, _) in enumerate(job["線"]) if source in hidden}
    state["対"] = geometry.find_spans(strokes, basis["通り芯_mm"], supports,
                                      max_width=pair_max_width, min_overlap=pair_min_overlap, rejected=filtered,
                                      hidden=usable_hidden)
    paired = {i for span in state["対"] for i in span["線の番号"]}
    unmatched = set(range(len(strokes))) - paired - filtered.keys()
    marks = [mark for mark in job["字"] if mark["種類"] in BEAMS | {"壁"} and mark["位置_mm"]]
    if unmatched and marks:
        from shapely import LineString, Point, STRtree, box

        indices = sorted(unmatched)
        lines = [LineString([strokes[i][:2], strokes[i][2:4]]) for i in indices]
        tree = STRtree(lines)
        for mark in marks:
            x, y = mark["位置_mm"]
            p = Point(x, y)
            nearby = tree.query(box(x - pick_radius, y - pick_radius, x + pick_radius, y + pick_radius))
            recent = sorted((lines[j].distance(p), indices[j]) for j in nearby)
            for distance, index in recent[:DISTANT_WIDTH_EVIDENCE_LIMIT]:
                if distance <= pick_radius:
                    filtered[index] = {"件数": 0, "候補": [], "理由": "近くに片側の原線だけがある"}
    for index, rejected in filtered.items():
        stroke = strokes[index]
        source_number = job["線"][index][0]
        points = [stroke[:2], stroke[2:4]]
        paper = geometry.box_of([job["紙面に戻す"](p) for p in points])
        rejected["候補"] = [{**candidate, "相手": job["線"][candidate["相手"]][0]}
                          for candidate in rejected["候補"]]
        hidden_refs = [_rail_record_number(job, source) for source in
                       {source_number, *(c["相手"] for c in rejected["候補"])} if source in hidden]
        proofs.append(record(f"{job['番号']}-excluded-line-{source_number}", "線の対の探索保留",
                             {**{key: job.get(key) for key in ("棟", "図", "床の階")},
                              "原線": source_number, "候補": rejected}, "不明", "線",
                             "探索条件を満たさない平行線がある", job["頁"], box=paper,
                             real_box=geometry.box_of(points), depends=[*job["頼った値"], *sorted(hidden_refs)]))
    for mark in job["字"]:
        if mark["種類"] != "壁" or mark["位置_mm"] is None:
            continue
        entry, _ = _section(job, mark, sections, defaults)
        widths = _section_widths(entry)
        near = [s for s in state["対"] if _span_distance(mark["位置_mm"], s) <= NEAR_TIE_MM]
        fit = [s for s in near if _width_matches(s, widths, WIDTH_TOL_MM)]
        chosen = fit or near
        state["壁との競合"].update(s["番号"] for s in chosen)
    return state, proofs


def run_stage(truth, roles, base, lists_result, raw_pages, *, shelves=(), judge=None, reviewer=None,
              supports=(), shapes=(), answers=None, prior_records=(), hand_picks=(), previous_gate=None,
              continuation=None, category_review=None, workers=WORKERS, crop_image=None,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN,
              pair_max_width=geometry.PAIR_MAX_WIDTH_MM, pair_min_overlap=geometry.PAIR_MIN_OVERLAP,
              pick_radius=PICK_RADIUS_MM, near_tie=NEAR_TIE_MM,
              leader_start_fraction=LEADER_START_FRACTION, leader_diagnostic_em=LEADER_DIAGNOSTIC_EM,
              parts=None):
    """S4 の入口。図面の原文と確定した土台を照合し、階ごとの結果を保存する。"""
    sections = lists_result.get("断面", [])
    defaults = lists_result.get("既定の部材", [])
    list_questions = {q["番号"]: q for q in lists_result.get("questions", ()) if q["状態"] != "閉じた"}
    links = {(v.get("図"), v.get("床の階"), v.get("符号"), tuple(v.get("bbox_紙pt") or ())): row
             for row in lists_result.get("照合", ()) if (v := row.get("値"))}
    known = dict(schedules._known_symbols(sections))
    answers = answers or {}
    shelves = list(shelves)
    ambiguous_lines = []
    jobs, pending, upstream, questions = _plans(truth, roles, base, raw_pages, known, evidence=ambiguous_lines)
    for prior in (base, lists_result):
        gate = prior.get("gate") or {}
        if gate.get("門") == gates.STOP:
            causes = dict(gate.get("上流がずれる原因") or [("前段の門が止まっている", 1)])
            for cause, count in causes.items():
                upstream[cause] = max(upstream[cause], count)

    work_by_figure = {}
    matching = {"radius": pick_radius, "tie_mm": near_tie, "leader_start_fraction": leader_start_fraction,
                "leader_diagnostic_em": leader_diagnostic_em, "pair_max_width_mm": pair_max_width,
                "pair_min_overlap": pair_min_overlap}

    def read_lines(figure):
        def measure():
            return _figure_lines(figure, sections, defaults, supports,
                                 pair_max_width=pair_max_width, pair_min_overlap=pair_min_overlap, pick_radius=pick_radius)

        if parts is None:
            return measure()
        selected = [_section(figure, mark, sections, defaults) for mark in figure["字"]
                    if mark["種類"] in ("柱", "壁")]
        supplied = [r for r in supports if r["値"].get("図") == figure["図"]
                    and r["値"].get("床の階") == figure["床の階"]]
        refs = [*figure["頼った値"], *(r["番号"] for pair in selected for r in pair if r),
                *(r["番号"] for r in supplied)]

        def calculate():
            shared, proofs = measure()
            spans = [{**span, "線の番号": sorted(span["線の番号"]), "引出線": sorted(span["引出線"])}
                     for span in shared["対"]]
            return [{**shared, "対": spans, "壁との競合": sorted(shared["壁との競合"])}, proofs], ()

        shape = {k: v for k, v in figure.items() if k not in ("紙面に戻す", "切り出しの画像")}
        shared, proofs = parts.calculate(f"{figure['番号']}:線", refs, [shape, selected, supplied, pair_max_width, pair_min_overlap, pick_radius], calculate)
        shared["壁との競合"] = set(shared["壁との競合"])
        for span in shared["対"]:
            span["線の番号"] = set(span["線の番号"])
            span["引出線"] = set(span["引出線"])
            for key in ("向き", "範囲", "両側", "両側の線番号"):
                span[key] = tuple(span[key])
            span["線の端_mm"] = tuple(tuple(tuple(point) for point in line) for line in span["線の端_mm"])
        return shared, proofs

    def read(job, part):
        found, prompts, observations, checks = [], [], [], Counter()
        for figure in job["図別"]:
            figure["切り出しの画像"] = crop_image
            number = figure["番号"]
            if number not in work_by_figure:
                shared, proofs = read_lines(figure)
                work_by_figure[number] = shared
                found.extend(proofs)
                checks["探索条件で保留した原線"] += sum(r["対象"] == "線の対の探索保留" for r in proofs)
            else:
                shared = work_by_figure[number]
            rows, issues, labelled, open_points = _mark_results(
                figure, part, sections, defaults, judge, answers, shared, workers, list_questions, links, matching)
            local = list(rows)
            if part in ("基礎", "梁") and shared["対"]:
                sign_rows = {r["番号"]: r for r in rows if r.get("対象") == "伏図の符号と位置"}
                labelled = [item for item in labelled if sign_rows[item[2]]["値"]["種類"] in BEAMS]
                claimed = Counter(span["番号"] for span, _, _ in labelled)
                competing = {}
                for span, _, row_id in labelled:
                    if span["番号"] in shared["壁との競合"]:
                        competing[row_id] = "梁と壁の候補が同じ線を使う"
                    elif claimed[span["番号"]] > 1 or any(_share_face(span, other) for other, _, _ in labelled):
                        competing[row_id] = "同じ線の対を複数の札が候補にしている"
                for row in rows:
                    if row["番号"] in competing:
                        reason = competing[row["番号"]]
                        trace = row["値"]["線の絞り込み"]
                        options = list(dict.fromkeys([*trace["候補"], *(c["候補"] for c in trace["候補別の根拠"]
                                                     if c.get("探索範囲内") and c.get("幅を照合")
                                  and c.get("通り芯の区間"))]))
                        q = question(row["番号"], "4-4", figure, "それぞれの札が付く線を確かめてください",
                                     reason, options=options, box=row["値"]["bbox_紙pt"])
                        q["線の候補"] = [c for c in trace["候補別の根拠"] if c["候補"] in options]
                        earlier = next((old for old in issues if old["番号"] == q["番号"]), None)
                        if earlier and earlier.get("答え"):
                            q["競合した答え"] = earlier["答え"]
                            q["受けなかった答え"] = reason
                        issues = [old for old in issues if old["番号"] != q["番号"]]
                        issues.append(q)
                        value = row["値"]
                        if earlier and earlier.get("答え"):
                            value["回答が競合"] = True
                        value["位置の仮候補"] = {k: value.pop(k) for k in ("線の端_mm", "通り芯の区間") if k in value}
                        row.update({"状態": "仮", "確かめ": "未", "理由": reason, "問いの番号": q["番号"]})
                open_points.update(competing.values())
                new_sections = [r for r in rows if r["対象"] == "人が確かめた断面"]
                pieces, more = _pieces(figure, shared["対"], [x for x in labelled if x[2] not in competing],
                                        rows, [*sections, *new_sections], defaults, answers,
                                        wall_candidates=shared["壁との競合"])
                local.extend(pieces)
                local.extend(_pending_lengths(figure, rows, pieces, shared["壁との競合"]))
                issues.extend(more)
                checks.update(r["理由"] for r in pieces if r["対象"] == "線の対の照合保留")
            observations.extend(r for r in rows if r["対象"] == "伏図の符号と位置")
            found.extend(local)
            prompts.extend(_bundle_questions(figure, local, issues))
            checks.update(open_points)
        return {"状態": "仮" if prompts or checks else "済", "records": found,
                "観測": observations, "questions": prompts, "保留": dict(checks)}

    # 4-0 で素の行を後続へ渡す。紙面を戻す関数と生の線は書き出さない。
    worked = run_floors(jobs, read, continuation=continuation, category_review=category_review, workers=workers,
                        observations_only=continuation is None and category_review is None)
    # 先に読めた原文は保存し、順番が確かめられた区分だけ配置に渡す。
    placement = worked
    if reviewer is not None and continuation is None and category_review is None:
        reading = {(j.get("棟"), j["床の階"], p["区分"]): p for j in worked for p in j["区分別"]}
        placement = run_floors(jobs, lambda job, part: dict(reading.get(
            (job.get("棟"), job["床の階"], part), {"状態": "待ち"}
        )), workers=workers)
    scopes = {(j.get("棟"), j["床の階"]): j for j in placement}
    waiting = {}
    observations, records = [], [*hand_picks, *ambiguous_lines]
    for job in worked:
        if job.get("待ち"):
            pending[job["待ち"]] += len(job["図別"])
        for part in job["区分別"]:
            records.extend(part["records"])
            observations.extend(part["観測"])
            questions.extend(part["questions"])
            pending.update(part["保留"])
            category = part.get("区分の審査", {})
            category_questions = category.get("questions", ())
            questions.extend(category_questions)
            pending["区分の審査の確認待ち"] += gates.count_pending_reviews(category_questions)
            upstream.update(dict(category.get("上流がずれる原因", ())))
            if part["状態"] not in READY:
                pending["前の区分の審査・確認待ち"] += 1
        performed = {part["区分"] for part in job["区分別"]}
        if "基礎" not in performed:
            for figure in job["図別"]:
                for mark in figure["字"]:
                    if _category(mark["種類"]) not in performed:
                        row = _record_mark(figure, mark, None, "仮", "文字", "前の区分が決まるまで保留",
                                           figure["土台の問い"], None, None, [])
                        records.append(row)
                        observations.append(row)
                        pending["前の区分の確認待ちの符号"] += 1
        ordered = scopes[job.get("棟"), job["床の階"]]
        step_id = next((r["番号"] for r in job["図別"]), job["床の階"])
        done = [{"区分": x["区分"], "状態": x["状態"],
                 **({"待ち": x["区分の確定待ち"]} if x.get("区分の確定待ち") else {})} for x in ordered["区分別"]]
        if placement is not worked:
            approved = {part["区分"] for part in done if part["状態"] in READY}
            for part in job["区分別"]:
                if part["区分"] not in approved:
                    for candidate in part["records"]:
                        waiting[candidate["番号"]] = f"{step_id}-order"
        records.append(record(f"{step_id}-order", "階と区分の作業順", {"棟": job.get("棟"), "床の階": job["床の階"], "区分": done},
                              "仮" if ordered.get("待ち") or any(p["状態"] != "済" for p in done) else "確定",
                              "検算", ordered.get("待ち") or "基礎から先に読み、各階で区分の確認を待った",
                              "建物", depends=[r["番号"] for p in job["区分別"] for r in p["観測"]],
                              rules=("D5", "D10", "D16")))

    if waiting:
        pending["区分の配置が確認待ち"] += len(waiting)
    questions = _merge_figure_questions(questions)
    shelves, comparisons, shelf_questions = _compare_shelves(shelves, observations, answers)
    records.extend(comparisons)
    questions.extend(shelf_questions)
    pending["棚の符号と伏図の照合待ち"] += sum(q["状態"] != "閉じた" for q in shelf_questions)
    for row in observations:
        value = row["値"]
        if value["括弧の文字"]:
            read_ahead = {"記号の原文": value["原文"], "括弧の文字": value["括弧の文字"],
                          "階識別子": value["階識別子"], "図": value["図"]}
            shelf = s0.shelf_record(f"{row['番号']}-height-shelf", "部材の符号に付いた高さの手がかり",
                                    read_ahead, "S4 4-1", "7-1", "高さの段で括弧の意味を確かめる",
                                    "符号と一緒に書かれた括弧を保持した", row["根拠の位置"]["頁"],
                                    value["bbox_紙pt"], [row["番号"]], source="文字")
            shelf["段"] = "S4"
            shelves.append(shelf)
            records.append(s0.complete_record(shelf)[0])
    thickness = schedules.thickness_handoff(shapes, sections, defaults, answers=answers,
                                            measurements=[*prior_records, *records]) if shapes else None
    if thickness:
        records.extend(thickness["records"])
        questions.extend(thickness["questions"])
    ai_count = sum(ai_roles.attempt_count(r.get("AI の試行", [])) for r in observations)
    options = {"pending": pending, "min_ratio": min_ratio, "max_open": max_open}
    gate, facts = exit_gate(observations, questions, records, upstream, ai_count=ai_count, **options)
    measured = observations + [r for r in records if r.get("対象") in ("梁のスパン", "手拾いの範囲") and r.get("段") == "S4"]
    placements = {figure["図"]: figure["土台"] for job in jobs for figure in job["図別"]}
    review, review_questions, calls = _review(reviewer, measured, gate, facts, answers,
                                              original={r["番号"]: r for r in prior_records}, placements=placements)
    verified_grids = [r for r in facts if "通り芯" in r and r.get("原因の段") != "S4"]
    if verified_grids:
        upstream["引き渡した通り芯が確定した土台の記録と一致しない"] += len(verified_grids)
    if not review:
        pending["審査の回答が未測定"] += 1
    if review:
        records.append(review)
    pending["審査の確認待ち"] += gates.count_pending_reviews(review_questions)
    questions.extend(review_questions)
    gate, facts = exit_gate(observations, questions, records, upstream, ai_count=ai_count + calls, **options)
    facts.extend(verified_grids)
    if verified_grids:
        gate["原因の記録"] = sorted({n for row in verified_grids for n in row["頼った値"]})
    gate["審査"] = review["状態"] if review else "未測定"
    if review is None:
        gate["審査の理由"] = "審査役の回答がまだ無い"
    gate["図"] = sum(len(job["図別"]) for job in jobs)
    gate["階"] = len(jobs)
    gate["スパン"] = len(measured) - len(observations)
    gate["線の対の照合保留"] = sum(r["対象"] == "線の対の照合保留" for r in records)
    manage = gates.accept_management(gate, previous_gate, answers, records=[*prior_records, *records], facts=facts)
    if manage:
        questions.append(manage)
        if gate["管理の問い"]:
            gate["管理の問い"] = manage
    refs = [r["番号"] for r in records]
    refs.extend(f"{step}-gate" for step, result in (("S2", base), ("S3", lists_result)) if result.get("gate"))
    records.append(record("S4-gate", "符号の出口の門", gate,
                          {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]],
                          "検算", gate["門"], "建物", depends=list(dict.fromkeys(refs)),
                          question=manage["番号"] if manage else None, rules=("D6", "D16", "D55", "D71")))
    by_ref = defaultdict(list)
    for row in [*prior_records, *records]:
        for ref in row["頼った値"]:
            by_ref[ref].append(row["番号"])
    replay = []
    for row in observations:
        if row.get("AI の試行") or row["出どころ"] == "人":
            remaining = [row["番号"]]
            consumed = {row["番号"]}
            while remaining:
                for number in by_ref[remaining.pop()]:
                    if number not in consumed and number != "S4-gate":
                        consumed.add(number)
                        remaining.append(number)
            replay.append({"根拠の記録": row["番号"], "流し直す記録": sorted(consumed),
                           "続き": "4-4 と、その梁に頼る床・壁"})
    spans = _shown_spans(records)
    for row in records:
        if order := waiting.get(row["番号"]):
            row["値"]["区分の配置待ち"] = order
            if row["状態"] == "確定":
                row.update({"状態": "仮", "確かめ": "未", "理由": "先行区分とこの区分の確認待ち"})
    placement_spans = [row for row in spans if row["番号"] not in waiting or row["状態"] == "手拾い"]
    gate["配置待ちのスパン"] = len(spans) - len(placement_spans)
    return {"gate": gate, "records": records, "questions": questions, "符号": observations,
            "スパン": placement_spans, "形の観測用スパン": [row for row in spans if row["番号"] in waiting],
            "棚": shelves,
            "厚さ": thickness["採用"] if thickness else {}, "流し直し": replay,
            "帳票の段別測定": list(lists_result.get("帳票の段別測定", [])) + gates.internal_report(records),
            "検算": facts}
