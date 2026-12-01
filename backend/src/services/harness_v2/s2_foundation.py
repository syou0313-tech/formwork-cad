"""S2 土台の入口、図ごとの保留、審査、出口の門。"""
from __future__ import annotations

import math
from collections import Counter
from typing import Any

from src.services.harness_v2 import (
    ai_roles, gates, s0_intake as s0, s1_page_roles as s1,
    s2_grid as grid, s2_levels as levels, s2_notes as notes,
    s2_overlay as overlay, s2_spacing as spacing, s2_zones as zones,
)

PLAN_ROLES = frozenset(s1.PLAN_ROLES)
SECTION_ROLES = frozenset(levels.ROLE_RANK)
POSITION_ROLES = PLAN_ROLES | SECTION_ROLES | {"詳細図"}
METRICS = (
    "通り芯の名前の並びが連続", "工区が人に確かめられている", "範囲外の図に印", "縮尺の後回しの図が 0",
)


def _open(questions):
    return {q["番号"]: q for q in questions if q.get("状態", "開いている") == "開いている"}


def _issue(number, page, kind, reason, candidates=()):
    prompts = {"I1": "この図の縮尺を 1/いくつかで入力してください",
               "I2": "図の通り芯を指してください", "I3": "図の役目・階・範囲を確かめてください"}
    q = s0.question(f"Q-{number}-foundation", "土台", f"図 {number}", prompts[kind], reason,
                    candidates, f"図 {number} に頼る値")
    return {**q, "段": "S2", "手": "2-12", "入力の型": kind, "図": [number], "頁": page}


def hold_figures(items, roles, placements, ranges, zone, questions):
    """2-12。未入力の土台は図単位で止め、座標と確定値の組を渡さない。"""
    results, ready, records, added = {}, {}, [], []
    open_q = _open(questions)
    by_figure = {}
    for q in open_q.values():
        for number in q.get("図") or []:
            by_figure.setdefault(number, q["番号"])
    for item in items:
        f, page = item["figure"], item["page"]
        number = f["number"]
        role = roles.get(number) or {}
        place = placements.get(number) or {}
        scope = ranges.get(number) or {}
        next_q = None
        form = "I3"
        if scope.get("結果") == "範囲外" and scope.get("印"):
            state, reason = "範囲外", "確認した工区の外にある図"
        elif role.get("対象外") or f.get("数量に使う") is False or (role.get("役目") and role["役目"] not in POSITION_ROLES):
            state, reason = "対象外", "位置の土台を渡さない図"
        elif not role.get("読む"):
            state, reason, next_q = "不明", "図の役目または階が確定していない", role.get("答え待ち")
        elif role.get("役目") in PLAN_ROLES and (not role.get("階の対応")
                 or any(not link["支える柱"] for link in role["階の対応"])):
            state, reason = "不明", "床の階か支える柱の階が確定していない"
        elif not grid.data_scale(f)[2] or (f.get("決め直し") or {}).get("0-7") == "保留" or (f.get("check") or {}).get("result") == "保留":
            state, reason, form = "不明", "図の縮尺または実寸化が確定していない", "I1"
            next_q = item.get("縮尺の問い") or f.get("question")
        elif (place.get("結果") != "重ねた"
              or (role.get("役目") in PLAN_ROLES and set((place.get("建物の座標") or {}).get("軸", {})) != {"X", "Y"})
              or any(not g["連続"] for g in item["grids"].get("groups", {}).values())
              or item["grids"].get("questions")
              or item.get("spacings", {}).get("questions")):
            state, reason, form = "不明", "通り芯か建物座標が確定していない", "I2"
            own_q = item["grids"].get("questions") or item.get("spacings", {}).get("questions") or []
            next_q = (own_q[0]["番号"] if own_q else None) or place.get("問い") or place.get("待つ問い")
        elif not zone or scope.get("結果") not in ("範囲内", "範囲外"):
            state, reason = "不明", "拾う工区または図の範囲が確定していない"
            next_q = zones.CONFIRM_NUMBER if not zone else None
        else:
            state, reason = "確定", "図の縮尺・通り芯・工区を確認した"
        if state == "不明" and next_q not in open_q:
            next_q = by_figure.get(number)
            if next_q not in open_q:
                q = _issue(number, page, form, reason)
                added.append(q)
                next_q = q["番号"]
        result = {"状態": state, "理由": reason, "問い": next_q}
        results[number] = result
        if state == "確定":
            ready[number] = {"建物の座標": place["建物の座標"], "階の対応": role.get("階の対応", []),
                             "役目": role["役目"], "工区": scope.get("工区", zone["工区"]),
                             "縮尺_mm_per_紙pt": f["mm_per_pt"]}
        rec_state = "不明" if state == "不明" else "確定"
        refs = [f"{number}-scale", f"{number}-place", f"{number}-zone"] if state == "確定" else []
        records.append(grid.record(f"{number}-foundation", f"図 {number} の土台", {**result, "下流へ": ready.get(number)},
                                   rec_state, "検算", ["D9", "D20", "D73"], reason, page,
                                   check="通った" if rec_state == "確定" else "未", depends=refs, question=next_q,
                                   bbox_pt=f.get("bbox_pt")))
    return {"図": results, "渡す図": ready, "records": records, "questions": added}


def exit_gate(sequences, zone, ranges, scale_results, questions, records, *,
              upstream=None, other_pending=None, min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    """2-門。確認した出口を個別に数え、未確定値の不足と契約違反を区別する。"""
    open_q = _open(questions)
    outside = [r for r in ranges["figures"].values() if r.get("結果") == "範囲外"]
    marked = sum(r.get("印") == "範囲外（読まない・計算しない）" for r in outside)
    decided = sum(r.get("結果") == "決まった" for r in scale_results.values())
    asked = sum(r.get("結果") == "人に聞く" and r.get("問い") in open_q for r in scale_results.values())
    covered = decided + asked
    left = len(scale_results) - covered
    confirmed = int(bool(zone and zone.get("状態") == "確定"))
    measured = dict(zip(METRICS, ([sum(sequences), len(sequences)], [confirmed, 1],
                                 [marked, len(outside)], [covered, len(scale_results)])))
    total = sum(d for _, d in measured.values())
    ratio = (sum(sequences) + confirmed + marked + decided) / total
    hand_picks = [r for r in records if r.get("状態") == "手拾い"]
    unproved = sum(not all((r.get("手拾いの証明") or {}).get(k) for k in s0.HAND_PICK_PROOF) for r in hand_picks)
    provisional = sum(r.get("状態") == "仮" and not r.get("仮置き") for r in records)
    up = Counter(upstream or {})
    up.update({"行き先の無い後回しの図": left, "範囲外の印が無い図": len(outside) - marked, "証明が無い手拾い": unproved})
    pending = Counter(other_pending or {})
    pending.update({"並びが連続でない": len(sequences) - sum(sequences), "工区の人の確かめ": 1 - confirmed,
                    "縮尺を人に聞く図": asked, "範囲を確かめる図": sum(r.get("結果") == "分からない" for r in ranges["figures"].values())})
    if ratio < min_ratio:
        pending["確定割合の下限に届かない項目"] += total - sum(sequences) - confirmed - marked - decided
    open_count = len(open_q) + len(hand_picks) + provisional
    if open_count > max_open:
        pending["仮・人に聞く・手拾いの合計"] += open_count
    result = gates.outcome(up, pending)
    result.update({"測定": measured, "決まった割合": ratio, "手拾い": len(hand_picks), "仮": provisional,
                   "開いた問い": len(open_q), "縮尺の決まった図": decided, "後回しの残り": left})
    result["管理の問い"] = gates.management_question("Q-S2-gate", "S2", "土台", result)
    return result


def review_foundation(reviewer, gate, table, facts):
    """2-13 と 2-門の審査を一度だけ呼び、計算で裏づけた指摘だけを門へ送る。"""
    result = {"records": [], "questions": [], "上流がずれる原因": Counter(), "呼んだ回数": 0}
    if reviewer is None:
        result["状態"] = "未測定"
        return result
    request = {"型": "Q12", "番号": "Q12-S2-gate", "役": "審査役", "段": "S2",
               "工程の区切り": "土台", "問い": ai_roles.spec("Q12")["prompt"],
               "結果の表": table, "出口の門": gate, "プログラムの検算": facts}
    attempts = []
    for trial in (1, 2):
        answer = gates.ask_reviewer(reviewer, {**request, "試行": trial})
        attempts.append(answer)
        failure = answer.get("失敗") or ai_roles.shape_problem("Q12", answer)
        if not failure or getattr(reviewer, "checks_shape", False):
            break
    result["呼んだ回数"] = len(attempts)
    result["指摘"] = []
    points = answer.get("ありえない", []) if not failure else [{"行": "土台", "理由": failure}]
    for index, point in enumerate(points, 1):
        fact = next((f for f in facts if all(str(f[key]).strip() == str(point.get(field) or "").strip()
                        for key, field in (("行", "行"), ("数字", "数字"), ("何", "合わない相手")))), None)
        if fact:
            result["上流がずれる原因"][fact["何"]] += 1
            result["指摘"].append({**point, "確かめ": "通った", "検算": fact})
            continue
        q = s0.question(f"Q-S2-review-{index}", "審査", point["行"], "指摘された箇所を確かめてください",
                        point["理由"], gates.I6_CHOICES, "指摘に頼る値")
        q.update({"手": "2-13", "段": "S2", "入力の型": "I6",
                  "受ける形": {"選んだ": list(gates.I6_CHOICES), "理由": "空でない理由"}})
        result["questions"].append(q)
        result["指摘"].append({**point, "確かめ": "未", "問いの番号": q["番号"]})
    result["状態"] = "不明" if failure else "仮" if result["questions"] else "確定"
    result["records"].append(grid.record("S2-review", "土台の審査", result["指摘"], result["状態"], "AI:Q12",
                                         ["D6", "D16", "D38", "D54"], failure or "指摘を根拠のある検算と照合した",
                                         "建物", ai_answer=answer, question=request["番号"]))
    result["records"][0]["AI の試行"] = attempts
    return result


def answer_review(review: dict[str, Any], number: str, chosen: str, reason: str, who: str) -> dict[str, Any]:
    q = _open(review["questions"]).get(number)
    if q is None:
        return {"結果": "打ち直し", "理由": "開いた審査の問いを指定してください"}
    try:
        answer = gates.i6_answer(chosen, reason, who)
    except ValueError as error:
        return {"結果": "打ち直し", "理由": str(error)}
    q.update({"状態": "閉じた", "答え": answer})
    if chosen == "直す":
        review["上流がずれる原因"]["審査で修正が必要"] += 1
    return {"結果": "受けた", "答え": answer, "流し直す範囲": q["止める範囲"]}


def review_facts(items, accepted):
    """確定して下流へ出す値だけを、図の寸法と独立に照合する。"""
    facts = []
    for item in items:
        figure, result = item["figure"], item["grids"]
        number = figure["number"]
        if number not in accepted:
            continue
        names = {g["番号"]: g for g in result["grids"]}
        raw = grid.figure_raw(figure)
        pairs = s0.dimension_pairs(raw)
        for axis, group in result["groups"].items():
            if axis not in spacing.AXES or len(group["通り芯"]) < 3:
                continue
            gs = [names[n] for n in group["通り芯"]]
            written = {p["value"] for p in spacing.dimension_on(pairs, axis, gs[0]["位置_pt"], gs[-1]["位置_pt"])}
            if len(written) != 1:
                continue
            spans = [s for s in item["spacings"]["spacings"] if s["向き"] == axis and s["状態"] == "確定"]
            if len(spans) != len(gs) - 1:
                continue
            total = sum(s["値"] for s in spans)
            reference = next(iter(written))
            if abs(total - reference) > spacing.SPACING_TOL_MM:
                facts.append({"何": "通り芯間の和", "行": f"{number}-{axis}", "数字": str(total),
                              "図": number, "理由": f"全体の寸法 {reference} mm と間隔の和 {total} mm が食い違う"})
    return facts


def _read_figure(figure, page, role, reader):
    usable = role.get("読む") and role.get("役目") in POSITION_ROLES and figure.get("数量に使う", True)
    read = grid.read_grids(figure, page, reader) if usable else {"groups": {}, "grids": [], "records": [], "questions": [], "ai": []}
    spans = spacing.read_spacings(figure, read, page) if read["groups"] else {"spacings": [], "records": [], "questions": []}
    return {"figure": figure, "page": page, "role": role.get("役目"), "grids": read, "spacings": spans}


def run_foundation(truth, s1_result, *, shelves=(), upstream_records=(), scale_questions=(), members=(),
                   zone_answer=None, reader=None, judge=None, reviewer=None, symbols=(), min_ratio=gates.EXIT_MIN_RATIO,
                   max_open=gates.EXIT_MAX_OPEN):
    """段全体を順に流す。AI と人の答えは呼び出し元から受ける。実際の AI はこの入口自身から呼ばない。"""
    pages = truth["pages"]
    members = list(members)
    handoff = s1.foundation_inputs(s1_result["pages"])
    roles = handoff["figures"]
    shelves_by_id = {row["番号"]: row for row in shelves}
    questions = [*s1_result.get("questions", []), *handoff["questions"], *scale_questions]
    records = list(upstream_records)
    actual_state = {r["番号"]: r["状態"] for r in records if r["番号"].endswith("-actual")}
    page_items = []
    ai_grid_attempts = 0
    for page in pages:
        label = f"p{page['page']}"
        items = []
        for f in page.get("figures", []):
            f = s1.foundation_scale_input(f, roles.get(f["number"], {}))
            if actual_state.get(f"{f['number']}-actual") == "仮":
                f = {**f, "check": {"result": "保留"}}
            items.append(_read_figure(f, label, roles.get(f["number"], {}), reader))
        ai_grid_attempts += sum(i["grids"].get("summary", {}).get("AI に聞いた回数", 0) for i in items)
        page_items.append((page, label, items))
    table = spacing.spacing_table(i["spacings"] for _, _, items in page_items for i in items
                                  if i["figure"].get("state") == "確定" and (i["figure"].get("check") or {}).get("result") != "保留")
    all_items, scale_results = [], {}
    for page, label, items in page_items:
        rescales = spacing.redecide_page(label, items, table["表"], plans=page.get("deferred_groups") or [],
                                         shelves=shelves_by_id)
        scale_results.update(rescales["figures"])
        records.extend(rescales["records"])
        questions.extend(rescales["questions"])
        for item in items:
            number = item["figure"]["number"]
            rescale = rescales["figures"].get(number) or {}
            if rescale.get("結果") == "決まった":
                item = _read_figure(rescale["figure"], label, roles.get(number, {}), reader)
                ai_grid_attempts += item["grids"].get("summary", {}).get("AI に聞いた回数", 0)
            if comparison := rescale.get("棚"):
                records.append(grid.record(
                    f"{number}-shelf-2-4b", f"図 {number} の縮尺と棚の最初の読み", comparison,
                    "確定" if rescale["結果"] == "決まった" else "不明", "線+文字",
                    ["D16", "D63", "D67"], comparison["理由"], label,
                    depends=[comparison["棚"], f"{number}-scale-2-4b"], question=rescale.get("問い"),
                ))
            if rescale.get("問い"):
                item["縮尺の問い"] = rescale["問い"]
            all_items.append(item)
            records.extend(item["grids"]["records"] + item["spacings"]["records"])
            questions.extend(item["grids"]["questions"] + item["spacings"]["questions"])
    positioned = [i for i in all_items if roles.get(i["figure"]["number"], {}).get("読む") and i["role"] in POSITION_ROLES]
    trusted = [i for i in positioned if (i["figure"].get("check") or {}).get("result") != "保留"
               and (i["figure"].get("決め直し") or {}).get("0-7") != "保留"]
    coordinate = overlay.overlay(trusted, shelves)
    scoped_figures = {i["figure"]["number"]: coordinate["figures"].get(i["figure"]["number"], {"結果": "保留"})
                      for i in positioned}
    regions = zones.zone_sources(pages, s1_result["pages"])
    proposed = zones.zone_candidates(regions, coordinate, judge)
    zone_q = zones.confirm_question(proposed)
    zone_result = zones.answer_zone(zone_q, zone_answer, proposed["台帳"]) if zone_answer is not None else {}
    zone = zone_result.get("工区")
    if not zone:
        questions.append(zone_q)
    records.extend(coordinate["records"] + proposed["records"])
    if zone:
        records.append(zone_result["record"])
    questions.extend(coordinate["questions"])
    assigned = zones.assign_members(members, zone)
    ranges = zones.figure_ranges({**coordinate, "figures": scoped_figures}, zone)
    records.extend(assigned["records"] + ranges["records"])
    questions.extend(assigned["questions"])
    open_items = [i for i in positioned if ranges["figures"].get(i["figure"]["number"], {}).get("結果") != "範囲外"]
    outside = {number for number, r in ranges["figures"].items() if r.get("結果") == "範囲外"}
    normalized_pages = [{**p, "figures": [i["figure"] for i in all_items if i["page"] == f"p{p['page']}"]} for p in pages]
    source = notes.collect_notes(normalized_pages, roles, shelves, outside=outside, page_roles={
        r["page"]: r.get("役目") for r in s1_result["pages"] if r.get("使う", True) and r.get("役目の状態") == "確定"
    })
    selected_floors = [r["床の階"] for i in open_items for r in roles[i["figure"]["number"]]["階の対応"]]
    height_items = open_items + [i for i in all_items if i["role"] in ("特記仕様", "柱・梁・基礎リスト")
                                 and roles[i["figure"]["number"]]["読む"]]
    heights = levels.height_ledger(height_items, source["height_texts"], floors=selected_floors)
    samples, observations = notes.collect_lines(open_items + [
        {"figure": region, "page": f"p{p['page']}"} for p in pages for region in [*p.get("figures", []), *p.get("blocks", [])]
        if region.get("kind") == "凡例" and region["number"] not in coordinate["figures"]
    ])
    legend = notes.read_legend(samples, observations, set(symbols), judge, meanings=s1_result.get("synonyms") or [])
    annotations = notes.read_notes(source["annotations"], source["standards"], judge, meanings=s1_result.get("synonyms") or [])
    for output in (heights, legend, annotations):
        records.extend(output["records"])
        questions.extend(output["questions"])
    records.extend({**r, "段": "S2"} for r in legend["棚"])
    held = hold_figures(all_items, roles, coordinate["figures"], ranges["figures"], zone, questions)
    records.extend(held["records"])
    questions.extend(held["questions"])
    questions = list({q["番号"]: q for q in questions}.values())
    sequences = [g["連続"] for i in positioned if i["role"] in PLAN_ROLES for g in i["grids"]["groups"].values()]
    counts = Counter(r["理由"] for r in held["図"].values() if r["状態"] == "不明")
    counts.update({"採用した伏図で通り芯の並びが見つからない": sum(
        i["role"] in PLAN_ROLES and not i["grids"]["groups"] for i in open_items),
        "採用できる伏図が未確定": int(not any(i["role"] in PLAN_ROLES for i in open_items)),
        "高さに関する問い": len(heights["questions"]),
        "凡例・注記に関する問い": len(legend["questions"] + annotations["questions"]),
        "標準図の仕分け待ち": sum(r["行き先"] == "8-2b" for r in annotations["標準図"])})
    inclined = read_inclined_grids(open_items, held["渡す図"])
    records.extend(inclined_member_notes(members, inclined))
    facts = review_facts(open_items, held["渡す図"])
    causes = Counter(f["何"] for f in facts)
    gate = exit_gate(sequences, zone, ranges, scale_results, questions, records, upstream=causes, other_pending=counts,
                     min_ratio=min_ratio, max_open=max_open)
    review_table = [r for r in records if r["番号"].endswith(("-seq", "-foundation", "-zone", "-inclined"))]
    review = review_foundation(reviewer, gate, review_table, facts)
    records.extend(review["records"])
    questions.extend(review["questions"])
    if review["questions"]:
        counts["確かめ待ちの審査"] = len(review["questions"])
    for cause, amount in review["上流がずれる原因"].items():
        causes[cause] = max(causes[cause], amount)
    gate = exit_gate(sequences, zone, ranges, scale_results, questions, records, upstream=causes, other_pending=counts,
                     min_ratio=min_ratio, max_open=max_open)
    q = gate["管理の問い"]
    if q:
        questions.append(q)
    ai_count = ai_grid_attempts + proposed["summary"]["AI に聞いた回数"]
    ai_count += sum(len(r.get("AI の試行", [])) for r in legend["records"] + annotations["records"]) + review["呼んだ回数"]
    gate.update({"AI に聞いた回数": ai_count, "審査": review["状態"], "図": len(all_items),
                 "範囲判定待ち": ranges["summary"]["工区待ち"] + ranges["summary"]["分からない"]})
    records.append(grid.record("S2-gate", "土台の出口の門", gate, "不明" if q else
                               "仮" if gate["門"] == gates.PROVISIONAL else "確定", "検算",
                               ["D55", "D71", "D16"], gate["門"], "建物", question=q["番号"] if q else None))
    intersections = [{"X通り": x, "Y通り": y, "位置_mm": row["位置"]}
                     for (x, y), row in coordinate["intersections"].items() if row["状態"] == "確定"
                     and any(number in held["渡す図"] for number in row["図"])]
    return {"gate": gate, "records": records, "questions": questions, "座標": coordinate, "工区": zone, "交点": intersections,
            "工区の回答": zone_result, "範囲": ranges, "図の土台": held, "斜めの通り芯": inclined, "高さ": heights, "凡例": legend,
            "注記": annotations, "審査": review, "縮尺": scale_results}


def building_point(handoff: dict[str, Any] | None, x_paper_pt: float, y_paper_pt: float) -> dict[str, float] | None:
    """5-1・5-3 の入口。確定した図の紙面 pt を原点と軸の向きのある建物 mm に写す。"""
    if not handoff:
        return None
    scale = handoff["縮尺_mm_per_紙pt"]
    x, y = overlay.to_building(handoff, x_paper_pt * scale, y_paper_pt * scale)
    return {"X_mm": x, "Y_mm": y} if x is not None and y is not None else None



def read_inclined_grids(items, ready):
    """確定した図の斜めの通り芯を、建物の座標・角度で渡す。"""
    rows = []
    for item in items:
        number = item["figure"]["number"]
        placement = ready.get(number)
        if not placement or set(placement["建物の座標"]["軸"]) != {"X", "Y"}:
            continue
        for g in item["grids"]["grids"]:
            if g["向き"] != "斜め" or g["状態"] != "確定":
                continue
            start, end = [overlay.to_building(placement, *point) for point in g["端"]]
            angle = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])) % 180
            rows.append({"名前": g["名前"], "端_mm": [list(start), list(end)], "角度": angle,
                         "注意": True, "記録番号": g["番号"], "図": number})
    return rows


def inclined_intersection(line: dict[str, Any], axis: str, coordinate_mm: float) -> dict[str, float] | None:
    """斜めの通り芯と、片方の座標が一定の直交通り芯との交点。"""
    if axis not in ("X", "Y"):
        return None
    index = 0 if axis == "X" else 1
    a, b = line["端_mm"]
    delta = b[index] - a[index]
    if not delta:
        return None
    t = (coordinate_mm - a[index]) / delta
    return {f"{key}_mm": a[i] + t * (b[i] - a[i]) for i, key in enumerate(("X", "Y"))}


def inclined_member_notes(members, lines):
    """同じ斜めの通り芯に載る部材を Q12 に見せ、位置の根拠を残す。"""
    result = []
    for member in members:
        points = member.get("点") or []
        if not points or any(len(p) != 2 or None in p for p in points):
            continue
        for line in lines:
            if member.get("図") and line.get("図") != member["図"]:
                continue
            (a, b), (c, d) = line["端_mm"]
            dx, dy = c - a, d - b
            length = math.hypot(dx, dy)
            if not length or any(abs(dx * (y - b) - dy * (x - a)) / length > spacing.SPACING_TOL_MM for x, y in points):
                continue
            number = member["番号"]
            result.append(grid.record(f"{number}-{line['名前']}-inclined", "斜めの通り芯に載る部材",
                                      {"部材": number, "通り芯": line["名前"], "注意": True}, "確定", "検算",
                                      ["D28", "D16"], "部材の点と斜めの通り芯の距離を照合した", member.get("頁"),
                                      check="通った", depends=[line["記録番号"]] if line.get("記録番号") else []))
    return result
