"""S2 土台の入口、図ごとの保留、審査、出口の門。"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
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
    return {q["番号"]: q for q in questions if q.get("状態", "開いている") in ("開いている", "直す待ち")}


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
    for item in items:
        f, page = item["figure"], item["page"]
        number = f["number"]
        role = roles.get(number) or {}
        place = placements.get(number) or {}
        scope = ranges.get(number) or {}
        own_q = next((q["番号"] for q in [*(item["grids"].get("questions") or ()),
                      *(item.get("spacings", {}).get("questions") or ())] if q["番号"] in open_q), None)
        next_q = None
        form = "I3"
        if scope.get("結果") == "範囲外" and scope.get("印"):
            state, reason = "範囲外", "確認した工区の外にある図"
        elif role.get("対象外") or f.get("数量に使う") is False or (role.get("役目") and role["役目"] not in POSITION_ROLES):
            state, reason = "対象外", "位置の土台を渡さない図"
        elif not role.get("読む"):
            state, reason, next_q = "不明", "図の役目または階が確定していない", role.get("答え待ち")
            if open_q.get(next_q, {}).get("種類") == "図の分け方":
                reason, form = "図の境目または寸法線の所属が確定していない", "I2"
        elif role.get("役目") in PLAN_ROLES and (not role.get("階の対応")
                 or any(not link["支える柱"] for link in role["階の対応"])):
            state, reason = "不明", "床の階か支える柱の階が確定していない"
            next_q = role.get("階の問い")
        elif (not grid.data_scale(f)[2] or (f.get("決め直し") or {}).get("0-7") == "保留"
              or (f.get("check") or {}).get("result") in ("保留", "戻す")):
            state, reason, form = "不明", "図の縮尺または実寸化が確定していない", "I1"
            next_q = item.get("縮尺の問い") or f.get("question")
        elif (place.get("結果") != "重ねた"
              or (role.get("役目") in PLAN_ROLES and set((place.get("建物の座標") or {}).get("軸", {})) != {"X", "Y"})
              or any(not g["連続"] for g in item["grids"].get("groups", {}).values())
              or own_q):
            state, reason, form = "不明", "通り芯か建物座標が確定していない", "I2"
            next_q = own_q or place.get("問い") or place.get("待つ問い")
        elif not zone or scope.get("結果") not in ("範囲内", "範囲外"):
            state, reason = "不明", "拾う工区または図の範囲が確定していない"
            next_q = zones.CONFIRM_NUMBER if not zone else None
        else:
            state, reason = "確定", "図の縮尺・通り芯・工区を確認した"
        if state == "不明" and next_q not in open_q:
            q = _issue(number, page, form, reason)
            q["前提の問い"] = [n for n in (role.get("答え待ち"), role.get("階の問い"))
                           if n and n in open_q]
            added.append(q)
            next_q = q["番号"]
        result = {"状態": state, "理由": reason, "問い": next_q}
        results[number] = result
        if state == "確定":
            ready[number] = {"建物の座標": place["建物の座標"], "階の対応": role.get("階の対応", []),
                             "役目": role["役目"], "工区": scope.get("工区", zone["工区"]),
                             "縮尺_mm_per_紙pt": f["mm_per_pt"]}
            if marks := (f.get("check") or {}).get("marks"):
                ready[number][s0.ACTUAL_MARK_REASON] = marks
        rec_state = "不明" if state == "不明" else "確定"
        refs = [grid.scale_record(f), f.get("実寸化の記録") or f"{number}-actual", f"{number}-place", f"{number}-zone",
                f"{role['記録番号']}-floor"] if state == "確定" and role.get("記録番号") else []
        if state == "範囲外":
            refs = [f"{number}-zone"]
        elif state == "不明":
            classification = role.get("記録番号")
            refs = [n for n in (f"{classification}-split" if classification else None,
                                role.get("役目の回答の記録")) if n]
        if state == "確定" and role.get("役目の回答の記録"):
            refs.append(role["役目の回答の記録"])
        records.append(grid.record(f"{number}-foundation", f"図 {number} の土台", {**result, "下流へ": ready.get(number)},
                                   rec_state, "検算", ["D9", "D20", "D73"], reason, page,
                                   check="通った" if rec_state == "確定" else "未", depends=refs, question=next_q,
                                   bbox_pt=f.get("bbox_pt")))
    return {"図": results, "渡す図": ready, "records": records, "questions": added}


def group_questions(questions, records):
    """頁と理由は一つの見出しにまとめ、違う入力は元の番号で受ける。"""
    affected = defaultdict(list)
    for record in records:
        if number := record.get("問いの番号"):
            affected[number].append(record)
    groups = defaultdict(list)
    for q in questions:
        page = q.get("頁") or q.get("頁番号") or (q.get("見せる図") or {}).get("頁")
        if page is None and affected[q["番号"]]:
            page = (affected[q["番号"]][0].get("根拠の位置") or {}).get("頁")
        match = re.fullmatch(r"p?(\d+)", str(page))
        if not match or q.get("状態") != "開いている" or q.get("実寸の再確認"):
            groups[(q["番号"],)].append(q)
            continue
        groups[(int(match[1]), q.get("理由"), q.get("入力の型"))].append(q)
    grouped = []
    for key, entries in groups.items():
        if len(entries) == 1:
            grouped.extend(entries)
            continue
        page, reason, form = key
        token = hashlib.sha256(repr((reason, form)).encode()).hexdigest()[:16]
        first = entries[0]
        number = f"Q-S2-p{page}-review-{token}"
        items = []
        for q in entries:
            rows = affected[q["番号"]]
            items.append({**q, "差し替える記録": [r["番号"] for r in rows]})
            for row in rows:
                row["まとめた問いの番号"] = number
        grouped.append({**first, "番号": number, "頁": page, "対象": f"頁 {page}",
                        "問い": "該当する箇所を順に確かめてください", "候補": [],
                        "図": list(dict.fromkeys(n for q in entries for n in q.get("図", ()))),
                        "前提の問い": list(dict.fromkeys(n for q in entries for n in q.get("前提の問い", ()))),
                        "受ける形": {"項目": "それぞれの番号の入力欄"}, "項目": items})
    return grouped


def _answer_figure_roles(handoff, pages, answers):
    sizes = {p["page"]: p["size_pt"] for p in pages if p.get("size_pt")}
    sources = {f["number"]: f for p in pages for f in p.get("figures", ())}
    ledger = {"受けた": {}, "受けない": []}
    records = []
    for q in handoff["questions"]:
        figure = handoff["figures"][q["図"][0]]
        who = s1.answer_author(answers.get(q["番号"]))
        def choose_role(answer):
            chosen = answer.get("選んだ") or answer.get("文字")
            if chosen not in q["候補"]:
                raise ValueError("候補にある図の役目を選んでください")
            return chosen

        answer = s1.take_answer(q, answers, who, sizes, ledger, choose_role)
        if not answer:
            continue
        chosen = ledger["受けた"][q["番号"]]["影響"]
        number = f"{q['番号']}-answer"
        figure.update({"役目": chosen, "役目の状態": "確定", "読む": True,
                       "答え待ち": None, "役目の回答の記録": number})
        record = s1.answer_record(q, f"p{q['頁']}", who, {"図": q["図"], "役目": chosen})
        record["段"] = "S2"
        record["頼った値"] = [figure["記録番号"]]
        records.append(record)
        if source := sources.get(q["図"][0]):
            figure.update({"縮尺の状態": source.get("state"), "縮尺": source.get("scale_on_page"),
                           "役目の出どころ": "人の答え"})
            label = f"p{q['頁']}"
            checked = s1.no_scale_recheck(figure, source, {}, number, q["対象"], label)
            if checked:
                checked.update({"段": "S2", "頼った値": [number, grid.scale_record(source)]})
                records.append(checked)
    return records


def exit_gate(sequences, zone, ranges, scale_results, questions, records, *,
              upstream=None, other_pending=None, min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    """2-門。確認した出口を個別に数え、未確定値の不足と契約違反を区別する。"""
    open_q = _open(questions)
    subjects = list(ranges["figures"].values())
    outside = [r for r in subjects if r.get("結果") == "範囲外"]
    inside_count = sum(r.get("結果") == "範囲内" for r in subjects)
    marked = sum(r.get("印") == "範囲外（読まない・計算しない）" for r in outside)
    decided = sum(r.get("結果") == "決まった" for r in scale_results.values())
    asked = sum(r.get("結果") == "人に聞く" and r.get("問い") in open_q for r in scale_results.values())
    covered = decided + asked
    left = len(scale_results) - covered
    confirmed = int(bool(zone and zone.get("状態") == "確定"))
    measured = dict(zip(METRICS, ([sum(sequences), len(sequences)], [confirmed, 1],
                                 [marked + inside_count, len(subjects)], [covered, len(scale_results)])))
    total = sum(d for _, d in measured.values())
    ratio = (sum(sequences) + confirmed + marked + inside_count + decided) / total
    hand_picks = [r for r in records if r.get("状態") == "手拾い"]
    unproved = sum(not all((r.get("手拾いの証明") or {}).get(k) for k in s0.HAND_PICK_PROOF) for r in hand_picks)
    provisional = sum(r.get("状態") == "仮" and not r.get("仮置き") for r in records)
    up = Counter(upstream or {})
    up.update({"行き先の無い後回しの図": left, "範囲外の印が無い図": len(outside) - marked, "証明が無い手拾い": unproved})
    pending = Counter(other_pending or {})
    pending.update({"並びが連続でない": len(sequences) - sum(sequences), "工区の人の確かめ": 1 - confirmed,
                    "縮尺を人に聞く図": asked, "範囲を確かめる図": sum(r.get("結果") == "分からない" for r in ranges["figures"].values())})
    if ratio < min_ratio:
        pending["確定割合の下限に届かない項目"] += total - sum(sequences) - confirmed - marked - inside_count - decided
    open_count = len(open_q) + len(hand_picks) + provisional
    if open_count > max_open:
        pending["仮・人に聞く・手拾いの合計"] += open_count
    result = gates.outcome(up, pending)
    result.update({"測定": measured, "決まった割合": ratio, "手拾い": len(hand_picks), "仮": provisional,
                   "開いた問い": len(open_q), "縮尺の決まった図": decided, "後回しの残り": left,
                   "範囲の内訳": {"対象": len(subjects), "範囲内": inside_count, "範囲外": len(outside),
                              "範囲外の印": marked, "判定待ち": len(subjects) - inside_count - len(outside)}})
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
               "表": table, "門の数": gate, "検算": facts}
    answer, attempts = gates.review_attempts(reviewer, request)
    failure = answer.get("失敗")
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
    q.update({"状態": "直す待ち" if chosen == "直す" else "閉じた", "答え": answer})
    for point in review.get("指摘", []):
        if point.get("問いの番号") == number:
            point["人の確かめ"] = answer
    review["records"].append(grid.record(f"{number}-answer", "審査の確認", answer, "確定", "人",
                                         ["D16", "D19", "D59"], reason, "建物",
                                         depends=["S2-review"], question=number))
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


def _read_figure(figure, page, role, reader, answers):
    usable = role.get("読む") and role.get("役目") in POSITION_ROLES and figure.get("数量に使う", True)
    read = grid.read_grids(figure, page, reader, answers=answers) if usable else {"groups": {}, "grids": [], "records": [], "questions": [], "ai": []}
    spans = spacing.read_spacings(figure, read, page, answers=answers) if read["groups"] else {"spacings": [], "records": [], "questions": []}
    return {"figure": figure, "page": page, "role": role.get("役目"), "grids": read, "spacings": spans, "棟": role.get("棟"),
            "階の対応": role.get("階の対応", [])}


def _grid_attempts(item):
    for inquiry in item["grids"]["ai"]:
        for attempt in inquiry["試行"]:
            ai_id = attempt["番号"]
            name = f"{ai_id}-try-{attempt['試行']}"
            yield name, inquiry["依頼"], attempt


def _grid_attempt_record(name, request, attempt, figure, label, *, before_rescale=False):
    number = attempt["番号"]
    value = attempt
    source = grid.scale_record(figure)
    reason = "原回答と形の検査"
    if before_rescale:
        value = {**attempt, "行き先": "参考として残した", "図": request.get("図"), "両隣": request.get("両隣")}
        if not grid.data_scale(figure)[2]:
            source = grid.split_record(figure)
        reason = "縮尺を確かめる前の丸の原回答。確かめた後の通り芯には採用していない"
    return grid.record(name, "通り芯の文字の照会", value,
                       "仮" if attempt["形"] == "通った" else "不明", f"AI:{attempt['型']}",
                       ["D16", "D54"], reason, label, depends=[source], question=number,
                       ai_answer=attempt.get("答え") if before_rescale else None,
                       bbox_pt=attempt.get("切り出し_pt") or request.get("切り出し_pt"))


def _trusted(item):
    figure, grids = item["figure"], item["grids"]
    return (grid.data_scale(figure)[2] is not None and
            (figure.get("check") or {}).get("result") not in ("保留", "戻す")
            and not (figure.get("分け方") or {}).get("保留")
            and not _open(grids.get("questions", [])) and not _open(item["spacings"].get("questions", []))
            and all(g["連続"] for g in grids["groups"].values()))


def _scale_answers(page, raw, rescale, answers, grid_axes_by_figure=None):
    """2-4b の I1 に答えた図は、元の紙面座標と寸法線で再検査する。"""
    filled = {}
    by_number = {f["number"]: f for f in page["figures"]}
    for q in rescale["questions"]:
        submitted = answers.get(q["番号"])
        inherited = None
        if submitted is None and not q.get("実寸の再確認"):
            sources = [(by_number.get(n) or {}).get("切り直す前の縮尺") for n in q["図"]]
            if sources and all(sources) and len({s["問い"] for s in sources}) == 1:
                previous = sources[0]["問い"]
                old = answers.get(previous)
                if isinstance(old, dict) and ("図" not in old or isinstance(old["図"], list)
                                               and all(s["図"] in old["図"] for s in sources)):
                    submitted = {**old, "図": q["図"]}
                    inherited = previous
        if submitted is None:
            continue
        denominator = submitted.get("分母") if isinstance(submitted, dict) else None
        if raw is None or type(denominator) is not int or denominator <= 0:
            q["受けなかった答え"] = "元の頁と正の整数の縮尺の分母を指定してください"
            continue
        if "図" in submitted and submitted["図"] != q["図"]:
            q["受けなかった答え"] = "答えが指す図が現在の縮尺の問いと一致しません"
            continue
        temp = {"truth": {"pages": [page]}, "questions": [q], "records": []}
        s0.answer_scale(temp, q["番号"], denominator, raw, grid_axes_by_figure=grid_axes_by_figure)
        if q["状態"] != "閉じた":
            continue
        q["答えの範囲"] = {"図": list(q["図"])}
        if inherited:
            q["引き継いだ縮尺の問い"] = inherited
        for f in page["figures"]:
            if f["number"] in q["図"]:
                number = f["number"]
                scale_id, actual_id = f"{number}-scale-2-4b-person", f"{number}-actual-2-4b-person"
                f.update({"縮尺の記録": scale_id, "実寸化の記録": actual_id})
                rescale["records"].append(grid.record(
                    scale_id, "人が確かめた縮尺", {"縮尺_mm_per_紙pt": f["mm_per_pt"],
                                      **({"切り直す前の縮尺": f["切り直す前の縮尺"]} if inherited else {})},
                    "確定", "人", ["D16", "D19"], "人の答えを元の寸法線で確かめた",
                    f"p{page['page']}", check="通った", question=q["番号"],
                    depends=[f"{number}-scale-2-4b"]))
                for rec in temp["records"]:
                    if rec["番号"] == f"{number}-actual":
                        axes = sorted({axis for span in f["check"]["通り芯間の根拠"] for axis in span})
                        rescale["records"].append({**rec, "段": "S2", "番号": actual_id, "頼った値": [scale_id, *axes]})
                filled[number] = {"結果": "決まった", "figure": f, "問い": q["番号"]}
    return filled


def _apply_height_answers(heights, answers):
    for q in heights["questions"]:
        ans = answers.get(q["番号"])
        if not isinstance(ans, dict):
            continue
        if q.get("高さの既定候補"):
            choice = q["高さの既定候補"].get(ans.get("選んだ"))
            if choice:
                value = {"状態": "確定", "既定": choice[0], "床からの高さ_mm": choice[1], "出どころ": "人"}
                heights["棟"][q["棟"]]["梁天端の既定"] = value
                q.update({"状態": "閉じた", "答え": ans})
                for record in heights["records"]:
                    if record.get("問いの番号") == q["番号"]:
                        record.update({"差し替え": {"前の値": record["値"], "前の状態": record["状態"]},
                                       "値": value, "状態": "確定", "出どころ": "人", "確かめ": "通った"})
        elif q.get("高さの入力"):
            supplied = ans.get("高さ_mm")
            names = q["高さの入力"]
            if not isinstance(supplied, dict) or set(supplied) != set(names):
                q["受けなかった答え"] = f"{'・'.join(names)} の高さをそろえて入力してください"
                continue
            taken = levels.answer_floors(heights, q.get("棟", levels.WHOLE), supplied, question_number=q["番号"])
            if isinstance(taken, dict) and taken.get("結果") == "打ち直し":
                # 段が捨てる答えは、理由（どの階と食い違ったか）を問いに残し、問いは開いたままにする。
                q["受けなかった答え"] = taken["理由"]


def _apply_meaning_answers(result, answers):
    by_question = defaultdict(list)
    for record in result["records"]:
        if number := record.get("問いの番号"):
            by_question[number].append(record)
    for q in result["questions"]:
        item = answers.get(q["番号"])
        if not isinstance(item, dict):
            continue
        selected = item.get("選んだ")
        if selected == "どれでもない（入力する）":
            selected = item.get("文字")
        elif selected not in q["候補"]:
            q["受けなかった答え"] = "この問いの候補から選んでください"
            continue
        if not isinstance(selected, str) or not selected.strip():
            q["受けなかった答え"] = "図面にある意味を入力してください"
            continue
        kind = "凡例" if q.get("手") == "2-11" else "注記"
        who = s1.answer_author(item)
        changes = []
        for record in by_question[q["番号"]]:
            original = record["値"] or {}
            key = original.get("原文") or original.get("言い回し")
            value = selected
            if selected == notes.ACCEPT_MEANING:
                value = original.get("意味") if kind == "凡例" else original.get("読み")
            if key and value:
                changes.append((record, original, key, value))
        if not changes or len(changes) != len(by_question[q["番号"]]):
            q["受けなかった答え"] = "関係する箇所の原文か読みを確かめられません"
            continue
        for record, original, key, value in changes:
            faces = q.get("適用の候補", ())
            adopted = {}
            if (selected == notes.ACCEPT_MEANING and len(faces) == 1
                    and (face_number := faces[0].get("面の番号"))):
                adopted.update({"採用した面の番号": face_number, "採用した面": dict(faces[0])})
            confirmed = {"種類": kind, "言い回し": key, "意味": value, "状態": "確定",
                         "根拠の記録": record["番号"], "確認した人": who, "適用図": q.get("図", []), **adopted}
            result.setdefault("確定した辞書", []).append(confirmed)
            if kind == "注記":
                result["台帳"].append(confirmed)
            elif (mark := original.get("支えの見本")) and value in notes.SUPPORT_LEGEND_TYPES:
                number = f"{record['番号']}-support"
                support = {**record, "番号": number, "頼った値": [record["番号"]], "状態": "確定", "確かめ": "通った",
                           "出どころ": "人", "値": {**mark, "種類": value}, "理由": "人が線の四角の意味を確かめた"}
                result["支えの凡例"].append(support)
                result["records"].append(support)
            record.update({"差し替え": {"前の値": original, "前の状態": record["状態"]},
                           "値": {**original, "意味": value, **adopted}, "状態": "確定", "出どころ": "人", "確かめ": "通った"})
        q.update({"状態": "閉じた", "答え": item, "答えた人": who})


def list_note_meanings(notes_result):
    """人が本文全体を対象外と確認した時だけリストの照会を省く。"""
    return [
        {**row, "意味": {"対象外": True}}
        for row in notes_result.get("確定した辞書", ())
        if isinstance(row["意味"], list) and row["意味"]
        and all(rule.get("種類") == "関係しない" for rule in row["意味"])
    ]


def run_foundation(truth, s1_result, *, shelves=(), upstream_records=(), scale_questions=(), members=(),
                   zone_answer=None, reader=None, judge=None, reviewer=None, symbols=None, min_ratio=gates.EXIT_MIN_RATIO,
                   max_open=gates.EXIT_MAX_OPEN, raw_pages=None, answers=None, previous_gate=None, parts=None):
    """段全体を順に流す。AI と人の答えは呼び出し元から受ける。実際の AI はこの入口自身から呼ばない。"""
    answers = answers or {}
    raw_pages = raw_pages or {}
    edited = s1_result.get("図の再検算") or {}
    pages = [edited.get(p["page"], p) for p in truth["pages"]]
    members = list(members)
    handoff = s1.foundation_inputs(s1_result["pages"])
    roles = handoff["figures"]
    role_answers = _answer_figure_roles(handoff, pages, answers)
    shelves_by_id = {row["番号"]: row for row in shelves}
    questions = [dict(q) for q in s1_result.get("questions", [])]
    questions.extend(handoff["questions"])
    questions.extend(dict(q) for q in scale_questions)
    boundary_questions = {number: q for number, q in _open(questions).items() if q.get("種類") == "図の分け方"}
    records = list({r["番号"]: dict(r) for r in (*upstream_records, *s1_result.get("records", []), *role_answers)}.values())
    actual_state = {r["番号"]: r["状態"] for r in records if r["番号"].endswith("-actual")}

    def read_figure(figure, label, role, pass_name):
        if parts is None:
            return _read_figure(figure, label, role, reader, answers)
        number = figure["number"]
        refs = [grid.scale_record(figure)]
        if role_number := role.get("記録番号"):
            refs.append(f"{role_number}-split")
            if role.get("階の対応"):
                refs.append(f"{role_number}-floor")
        if response := role.get("役目の回答の記録"):
            refs.append(response)

        def calculate():
            read = _read_figure(figure, label, role, reader, answers)
            scoped = {key: read[key] for key in ("grids", "spacings")}
            questions = {q["番号"] for value in scoped.values() for q in value["questions"]}
            return scoped, questions

        local = parts.calculate(f"{number}:{pass_name}", refs, [figure, label, role], calculate)
        return {"figure": figure, "page": label, "role": role.get("役目"), **local,
                "棟": role.get("棟"), "階の対応": role.get("階の対応", [])}

    page_items = []
    ai_grid_attempts = 0
    for page in pages:
        label = f"p{page['page']}"
        items = []
        for f in page.get("figures", []):
            f = s1.foundation_scale_input(f, roles.get(f["number"], {}))
            if actual_state.get(f"{f['number']}-actual") == "仮" and f.get("state") == "確定":
                f = {**f, "check": {**(f.get("check") or {}), "result": "保留"}}
            items.append(read_figure(f, label, roles.get(f["number"], {}), "最初"))
        ai_grid_attempts += sum(i["grids"].get("summary", {}).get("AI に聞いた回数", 0) for i in items)
        page_items.append((page, label, items))
    table = spacing.spacing_table(i["spacings"] for _, _, items in page_items for i in items
                                  if _trusted(i))
    all_items, scale_results = [], {}
    for page, label, items in page_items:
        raw = raw_pages.get(page["page"])
        page_input = {**page, "figures": [dict(i["figure"]) for i in items]}
        wait_for_boundary = {
            number: boundary_questions[wait] for item in items
            if (number := item["figure"]["number"])
            and (wait := roles.get(number, {}).get("答え待ち")) in boundary_questions
        }
        scale_items = [i for i in items if i["figure"]["number"] not in wait_for_boundary]
        rescales = spacing.redecide_page(label, scale_items, table["表"], raw, page_input,
                                        plans=page.get("deferred_groups") or [], shelves=shelves_by_id, require_raw=True)
        grid_axes = {i["figure"]["number"]: spacing.confirmed_grid_axes(i["grids"]) for i in scale_items}
        rescales["figures"].update(_scale_answers(page_input, raw, rescales, answers, grid_axes))
        for item in items:
            figure = item["figure"]
            if (q := wait_for_boundary.get(figure["number"])) and figure.get("deferred"):
                rescales["figures"][figure["number"]] = {
                    "結果": "人に聞く", "問い": q["番号"], "理由": "図の境目を確かめてから実寸を検算する"}
        scale_results.update(rescales["figures"])
        records.extend(rescales["records"])
        if parts is not None:
            parts.records.update((row["番号"], row) for row in rescales["records"])
        questions.extend(rescales["questions"])
        for item in items:
            number = item["figure"]["number"]
            rescale = rescales["figures"].get(number) or {}
            initial = None
            if rescale.get("結果") == "決まった":
                initial = item
                item = read_figure(rescale["figure"], label, roles.get(number, {}), "縮尺を確かめた後")
                ai_grid_attempts += item["grids"].get("summary", {}).get("AI に聞いた回数", 0)
            if comparison := rescale.get("棚"):
                records.append({**grid.record(
                    f"{number}-shelf-2-4b", f"図 {number} の縮尺と棚の最初の読み", comparison,
                    "確定" if rescale["結果"] == "決まった" else "不明", "線+文字",
                    ["D16", "D63", "D67"], comparison["理由"], label,
                    depends=[comparison["棚"], f"{number}-scale-2-4b"], question=rescale.get("問い"),
                ), "手": "2-4b"})
            if rescale.get("問い"):
                item["縮尺の問い"] = rescale["問い"]
            all_items.append(item)
            records.extend(item["grids"]["records"] + item["spacings"]["records"])
            trials = {name: _grid_attempt_record(name, req, attempt, item["figure"], label)
                      for name, req, attempt in _grid_attempts(item)}
            if initial is not None:
                for name, req, attempt in _grid_attempts(initial):
                    if name not in trials:
                        trials[name] = _grid_attempt_record(name, req, attempt, initial["figure"], label,
                                                           before_rescale=True)
                    elif trials[name]["値"] != attempt:
                        old = _grid_attempt_record(name, req, attempt, initial["figure"], label, before_rescale=True)
                        trials[name]["縮尺を確かめる前の試行"] = {
                            key: old[key] for key in ("値", "根拠の位置", "頼った値", "出どころ", "理由")
                        }
            records.extend(trials.values())
            questions.extend(item["grids"]["questions"] + item["spacings"]["questions"])
    positioned = [i for i in all_items if roles.get(i["figure"]["number"], {}).get("読む") and i["role"] in POSITION_ROLES]
    trusted = [i for i in positioned if _trusted(i)]
    coordinate = overlay.overlay(trusted, shelves)
    regions = zones.zone_sources(pages, s1_result["pages"])
    proposed = zones.zone_candidates(regions, coordinate, judge)
    zone_q = zones.confirm_question(proposed)
    zone_input = answers.get(zone_q["番号"], zone_answer)
    zone_result = zones.answer_zone(zone_q, zone_input, proposed["台帳"]) if isinstance(zone_input, dict) else {}
    zone = zone_result.get("工区")
    if zone:
        zone_q.update({"状態": "閉じた", "答え": zone_input})
    elif zone_result.get("理由"):
        zone_q["受けなかった答え"] = zone_result["理由"]
    questions.append(zone_q)
    scoped_figures = {i["figure"]["number"]: coordinate["figures"].get(i["figure"]["number"], {"結果": "保留"})
                      for i in positioned}
    if zone and zones.selected_scope_requires_placement(zone):
        position_records = {r["番号"]: r for r in coordinate["records"]}
        actual_numbers = {r["番号"] for r in records if "-actual" in r["番号"]}
        for item in positioned:
            figure = item["figure"]
            number = figure["number"]
            place = scoped_figures[number]
            position = position_records.get(f"{number}-place")
            if position is None or place["結果"] != "重ねた":
                continue
            position["値"]["描画の範囲_mm"] = zones.drawn_spans(figure, place)
            actual = figure.get("実寸化の記録") or f"{number}-actual"
            if actual in actual_numbers:
                position["頼った値"].append(actual)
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
    selected_floors = defaultdict(set)
    for i in open_items:
        selected_floors[i["棟"] or levels.WHOLE].update(r["床の階"] for r in roles[i["figure"]["number"]]["階の対応"])
    height_items = open_items + [i for i in all_items if i["role"] in ("特記仕様", "柱・梁・基礎リスト")
                                 and roles[i["figure"]["number"]]["読む"]]
    source_buildings = {item["figure"]["number"]: item["棟"] or levels.WHOLE for item in all_items}
    height_texts = [(*row, source_buildings.get(row[2], levels.WHOLE)) for row in source["height_texts"]]
    heights = levels.height_ledger(height_items, height_texts, floors=selected_floors)
    plans = [item for item in open_items if item["role"] in POSITION_ROLES]
    single_plan = plans[0]["figure"]["number"] if len(plans) == 1 else None
    plan_buildings = {item["棟"] for item in plans}
    single_building = next(iter(plan_buildings)) if len(plan_buildings) == 1 else None
    samples, observations = notes.collect_lines(open_items + [
        {"figure": region, "page": f"p{p['page']}",
         "棟": roles.get(region.get("attached_to") or region["number"], {}).get("棟") or single_building,
         "適用図": single_plan}
        for p in pages for region in [*p.get("figures", []), *p.get("blocks", [])]
        if (region.get("kind") == "凡例" or region.get("block_kind") == "凡例")
        and region["number"] not in coordinate["figures"]
    ])
    legend = notes.read_legend(samples, observations, set(symbols) if symbols is not None else None, judge,
                               meanings=s1_result.get("synonyms") or [])
    annotations = notes.read_notes(source["annotations"], source["standards"], judge, meanings=s1_result.get("synonyms") or [])
    _apply_height_answers(heights, answers)
    for output in (legend, annotations):
        _apply_meaning_answers(output, answers)
    for output in (heights, legend, annotations):
        records.extend(output["records"])
        questions.extend(output["questions"])
    records.extend({**r, "段": "S2"} for r in legend["棚"])
    held = hold_figures(all_items, roles, coordinate["figures"], ranges["figures"], zone, questions)
    handoff_records = {r["番号"]: r for r in held["records"]}
    for number, ready in held["渡す図"].items():
        axes = ready["建物の座標"]["軸"]
        lines = {}
        for axis, entry in axes.items():
            series = entry["系"]
            positions = coordinate["building"][axis, series]["位置"]
            lines[axis] = {name: positions[name]["位置"] for name in entry["使った通り芯"]
                           if positions[name]["状態"] == "確定"}
            handoff_records[f"{number}-foundation"]["頼った値"].append(
                f"S2-building-{axis}-{series or 'name'}")
        ready["通り芯_mm"] = lines
    inclined = read_inclined_grids(open_items, held["渡す図"])
    for number, ready in held["渡す図"].items():
        ready["斜めの通り芯"] = [row for row in inclined if row["図"] == number]
        ready["交点"] = support_grid(ready)
    records.extend(held["records"])
    questions.extend(held["questions"])
    questions = list({q["番号"]: q for q in questions}.values())
    questions_by_id = {q["番号"]: q for q in questions}
    for number, item in held["図"].items():
        if q := questions_by_id.get(item["問い"]):
            drawings = q.get("図") or []
            if number not in drawings:
                q["図"] = [*drawings, number]
    sequences = [g["連続"] for i in positioned if i["role"] in PLAN_ROLES for g in (list(i["grids"]["groups"].values()) or [{"連続": False}])]
    counts = Counter(r["理由"] for r in held["図"].values() if r["状態"] == "不明")
    counts[s0.ACTUAL_MARK_REASON] = sum(len((i["figure"].get("check") or {}).get("marks", ())) for i in positioned)
    counts.update({"採用した伏図で通り芯の並びが見つからない": sum(
        i["role"] in PLAN_ROLES and not i["grids"]["groups"] for i in open_items),
        "採用できる伏図が未確定": int(not any(i["role"] in PLAN_ROLES for i in open_items)),
        "高さに関する問い": len(_open(heights["questions"])),
        "凡例・注記に関する問い": len(_open(legend["questions"] + annotations["questions"])),
        "標準図の仕分け待ち": sum(r["行き先"] == "8-2b" for r in annotations["標準図"])})
    records.extend(inclined_member_notes(members, inclined))
    facts = review_facts(open_items, held["渡す図"])
    causes = Counter(f["何"] for f in facts)
    gate = exit_gate(sequences, zone, ranges, scale_results, questions, records, upstream=causes, other_pending=counts,
                     min_ratio=min_ratio, max_open=max_open)
    review_table = [r for r in records if r["番号"].endswith(("-seq", "-foundation", "-zone", "-inclined"))]
    review = review_foundation(reviewer, gate, review_table, facts)
    for number in _open(review["questions"]):
        submitted = answers.get(number)
        if isinstance(submitted, dict):
            answer_review(review, number, submitted.get("選んだ"), submitted.get("理由"), submitted.get("答えた人", "人"))
    records.extend(review["records"])
    questions.extend(review["questions"])
    if open_reviews := _open(review["questions"]):
        counts["確かめ待ちの審査"] = len(open_reviews)
    for cause, amount in review["上流がずれる原因"].items():
        causes[cause] = max(causes[cause], amount)
    gate = exit_gate(sequences, zone, ranges, scale_results, questions, records, upstream=causes, other_pending=counts,
                     min_ratio=min_ratio, max_open=max_open)
    q = gates.accept_management(gate, previous_gate, answers, records=[*upstream_records, *records], facts=facts)
    if q:
        questions.append(q)
        if gate["管理の問い"]:
            gate["管理の問い"] = q
    ai_count = ai_grid_attempts + proposed["summary"]["AI に聞いた回数"]
    ai_count += len({(a["番号"], a["試行"]) for r in legend["records"] + annotations["records"]
                     for a in r.get("AI の試行", ())}) + review["呼んだ回数"]
    gate.update({"AI に聞いた回数": ai_count, "審査": review["状態"], "図": len(all_items),
                 "範囲判定待ち": ranges["summary"]["工区待ち"] + ranges["summary"]["分からない"]})
    records.append(grid.record("S2-gate", "土台の出口の門", gate, "不明" if gate["門"] == gates.STOP else
                               "仮" if gate["門"] == gates.PROVISIONAL else "確定", "検算",
                               ["D55", "D71", "D16"], gate["門"], "建物", question=q["番号"] if q else None,
                               depends=[r["番号"] for r in records if r.get("段") == "S2" and
                                        r["番号"].endswith(("-seq", "-zone", "-foundation", "-scale-2-4b", "-review"))]))
    intersections = [{"X通り": x, "Y通り": y, "位置_mm": row["位置"]}
                     for (x, y), row in coordinate["intersections"].items() if row["状態"] == "確定"
                     and any(number in held["渡す図"] for number in row["図"])]
    return {"gate": gate, "records": records, "questions": group_questions(questions, records), "帳票の段別測定": gates.internal_report(records), "座標": coordinate, "工区": zone, "交点": intersections,
            "部材の工区": assigned, "注記の原文": source["annotations"], "工区の候補": proposed,
            "頁の図": normalized_pages, "図の役目": roles, "AI の問い": s1.ai_question_ledger(records, questions),
            "工区の回答": zone_result, "範囲": ranges, "図の土台": held, "斜めの通り芯": inclined, "高さ": heights, "凡例": legend,
            "注記": annotations, "リストの注記の辞書": list_note_meanings(annotations), "審査": review, "縮尺": scale_results, "支えの凡例": legend["支えの凡例"]}


def support_grid(handoff: dict[str, Any]) -> list[dict[str, Any]]:
    """図に載る交点を、2-5 の建物座標と図上の位置で渡す。"""
    grids = handoff["通り芯_mm"]
    axes = handoff["建物の座標"]["軸"]
    scale = handoff["縮尺_mm_per_紙pt"]
    result = []
    def paper_point(point):
        paper = {}
        for axis, coordinate in zip(("X", "Y"), point):
            entry = axes[axis]
            paper[entry["図の向き"]] = (coordinate - entry["ずらし_mm"]) / entry["向き"] / scale
        return paper["x"], paper["y"]

    for x_name, x in grids.get("X", {}).items():
        for y_name, y in grids.get("Y", {}).items():
            result.append({"通り": {"X": x_name, "Y": y_name}, "位置_mm": (x, y),
                           "位置_紙pt": paper_point((x, y))})
    for inclined in handoff.get("斜めの通り芯", ()):
        a, b = inclined["端_mm"]
        for i, axis in enumerate(("X", "Y")):
            if a[i] == b[i]:
                continue
            for name, coordinate in grids.get(axis, {}).items():
                part = (coordinate - a[i]) / (b[i] - a[i])
                if 0 <= part <= 1:
                    point = tuple(round(start + part * (stop - start), 8) for start, stop in zip(a, b))
                    result.append({"通り": {axis: name, "斜め": inclined["名前"]}, "位置_mm": point,
                                   "位置_紙pt": paper_point(point), "頼った値": [inclined["記録番号"]]})
    return result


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
