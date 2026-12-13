"""S6。梁、床、壁の順に形と接する面を読み、実寸の根拠を残す。"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from itertools import product

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from . import ai_roles, gates, manual_quantity
from . import s0_intake as intake
from . import s1_page_roles as roles
from . import s2_levels as levels
from . import s3_lists as tables
from . import s3_stage as schedules
from . import s4_stage as symbols
from . import s5_stage as supports
from . import s6_details as details
from . import s6_geometry as geometry

LENGTH = "線の長さと寸法の文字が 20 mm 以内"
CONTACT = "全部の面の辺に接する物がある"
JOINERY = "平面図の建具の記号の数＝建具表の個数"
METRICS = (LENGTH, CONTACT, JOINERY)
RULES = {
    "6-0": ("D36",), "6-1": ("D8",), "6-2": ("D17",), "6-3": ("D14", "D54"),
    "6-4": ("D13",), "6-5": ("D35", "D36"), "6-6": ("D46", "D36", "D41"),
    "6-7": ("D8", "D42", "D36"), "6-8a": ("D48", "D41"),
    "6-8b": ("D14", "D41", "D44", "D48", "D54"), "6-8": ("D47", "D48", "D36"),
    "6-9": ("D49", "D36", "D50"), "6-9a": ("D49", "D50"), "6-9b": ("D40", "D36"),
    "6-10": ("D38", "D36"), "6-門": ("D55", "D38", "D6", "D20", "D71"),
}
BEAM_TYPES = symbols.BEAMS | {"基礎梁", "地中梁"}
VOID_WORDS = {"吹抜", "吹抜け", "吹き抜け", "開口", "床なし", "床開口"}
SMALL_WORDS = ("庇", "パラペット", "ドライエリア", "設備基礎", "設備の基礎")


def make_record(number, step, target, value, state, source, reason, job, *, paper=None, refs=(),
                edges=(), question=None):
    if step != "6-門":
        value = dict(value)
        for name in ("棟", "図", "床の階"):
            value.setdefault(name, job.get(name))
        if "階識別子" not in value:
            floor = value.get("床の階")
            value["階識別子"] = levels.floor_identifier(floor) or floor
    real = value.get("bbox_mm")
    if value.get("外周_mm"):
        real = geometry.planar.box_of(value["外周_mm"])
    record = intake.make_record(
        number, target, value, state, source, (*RULES[step], "D16", "D73"), reason,
        page=job.get("頁") or "建物", bbox_pt=paper, bbox_mm=real,
        depends=list(dict.fromkeys(n for n in refs if n)), question=question,
        check="通った" if state == "確定" else "未",
    )
    record.update({"段": "S6", "手": step, "辺ごとの接する物": list(edges)})
    record, absent = intake.complete_record(record)
    if absent:
        record.update({"状態": "不明", "確かめ": "未", "不足した欄": absent})
    return record


def _question(number, step, job, prompt, reason, *, form="I2", options=(), paper=None, fields=None):
    q = intake.question(f"Q-{number}", "確認", number, prompt, reason, options, number)
    q.update({"段": "S6", "手": step, "入力の型": form,
              "見せる図": {"頁": job.get("頁番号"), "bbox_紙pt": paper}})
    if fields:
        q["受ける形"] = fields
    return q


def _bundle_questions(records, questions):
    """同じ頁と理由の確認を開き、各箇所は元の番号で回答する。"""
    affected = defaultdict(list)
    for row in records:
        if row.get("問いの番号"):
            affected[row["問いの番号"]].append(row)
    groups = defaultdict(list)
    for q in questions:
        page = (q.get("見せる図") or {}).get("頁")
        if page is not None and q["状態"] == "開いている" and q.get("入力の型") in ("I1", "I2", "I3", "I4"):
            groups[(page, q["理由"])].append(q)
        else:
            groups[(q["番号"],)].append(q)
    result = []
    for key, entries in groups.items():
        if len(entries) == 1:
            result.extend(entries)
            continue
        first = entries[0]
        page, reason = key
        token = hashlib.sha256(reason.encode()).hexdigest()[:16]
        group = _question(f"S6-{page}-review-{token}", first["手"], {"頁番号": page},
                          "図面の該当箇所を順に確かめてください", reason, form=first["入力の型"])
        group["受ける形"] = {"項目": "それぞれの番号の入力欄"}
        group["項目"] = []
        for q in entries:
            rows = affected[q["番号"]]
            group["項目"].append({**q, "差し替える記録": [r["番号"] for r in rows]})
            for row in rows:
                row["まとめた問いの番号"] = group["番号"]
        result.append(group)
    return result


def _paper(source):
    return ((source.get("根拠の位置") or {}).get("紙の上の位置") or {}).get("bbox_pt")


def _from_polygon(polygon):
    return list(polygon.exterior.coords)[:-1] if polygon is not None else None


def _scoped(rows, job):
    return [
        row for row in rows
        if isinstance(row.get("値"), dict)
        and not any(row["値"].get(name) is not None and row["値"][name] != job.get(name)
                    for name in ("棟", "図", "床の階"))
    ]


def _key(value):
    return value.get("棟"), value.get("図"), value.get("床の階")


def _member_scope(value):
    return value.get("棟"), value.get("床の階")


def default_sections(defaults, job, kind, width=None, *, sections=()):
    accepted = BEAM_TYPES if kind == "梁" else {kind}
    result = []
    for record in defaults:
        value = record["値"]
        scope = value.get("範囲") or value.get("適用先") or {}
        member = value.get("部材") or value.get("部材の種類")
        if record["状態"] != "確定" or member not in accepted:
            continue
        applicable = (all(scope.get(name) in (None, "", "全体", job.get(mapping))
                          for name, mapping in (("階", "床の階"), ("棟", "棟"), ("図", "図")))
                      if isinstance(scope, dict) and scope else schedules._applies(value, job))
        if not applicable:
            continue
        if value.get("符号"):
            resolved = [r for r in schedules._section_hits(job, sections, value["符号"], member)
                        if r["状態"] == "確定"]
            if len(resolved) != 1:
                continue
            record = {**record, "頼った値": [*record.get("頼った値", ()), resolved[0]["番号"]],
                      "値": {**value, "断面": resolved[0]["値"].get("断面")}}
        if width is None or any(abs(n - width) <= geometry.TOLERANCE_MM for n in symbols._section_widths(record)):
            result.append(record)
    return result


def _dimension_evidence(job, raw):
    if not job["土台"] or raw is None:
        return [], []
    _, _, _, values, records = supports._parts(job, raw, min_side_mm=supports.geometry.MIN_SIDE_MM)
    return values, records


def _length_text(rails, dimensions):
    """長手側の寸法の両端が梁の範囲を示す物だけを候補にする。"""
    if not rails or len(rails) != 2 or math.dist(*rails[0]) <= geometry.EPSILON_MM:
        return None, []
    start, stop = rails[0]
    length = math.dist(start, stop)
    axis = [(b - a) / length for a, b in zip(start, stop)]
    normal = geometry.planar.normal(axis)
    projected = [geometry.planar.dot(point, axis) for point in (start, stop)]
    bounds = sorted(projected)
    width = abs(geometry.planar.dot(rails[1][0], normal) - geometry.planar.dot(start, normal))
    across = sorted(geometry.planar.dot(point, normal) for point in (start, rails[1][0]))
    matches = []
    for entry in dimensions:
        points = entry.get("端_mm")
        if not points or len(points) != 2:
            continue
        u, v = points
        delta = tuple(q - p for p, q in zip(u, v))
        span = sorted(geometry.planar.dot(point, axis) for point in points)
        reach = max(width, geometry.TOLERANCE_MM)
        if (abs(geometry.planar.dot(delta, normal)) <= geometry.TOLERANCE_MM
                and all(abs(a - b) <= geometry.TOLERANCE_MM for a, b in zip(bounds, span))
                and all(across[0] - reach <= geometry.planar.dot(p, normal) <= across[1] + reach for p in points)):
            matches.append(entry)
    values = {entry["寸法_mm"] for entry in matches}
    return (next(iter(values)) if len(values) == 1 else None), [entry["記録"] for entry in matches]


def _single_rail(source, job):
    value = source["値"]
    explicit = value.get("見える線_mm")
    if explicit:
        return explicit, value.get("原線")
    point = value.get("位置_mm")
    angle = value.get("文字の向き_deg")
    if not point or angle is None:
        return None, None
    candidates = []
    hidden = job.get("破線の根拠", {})
    for number, line in job["線"]:
        if (line[5] and number not in hidden) or line[:2] == line[2:4]:
            continue
        if geometry.planar.difference(angle, geometry.planar.angle(
            (line[2] - line[0], line[3] - line[1])
        )) <= geometry.planar.ANGLE_TOLERANCE_DEG:
            rail = (line[:2], line[2:4])
            if LineString(rail).distance(Point(point)) <= symbols.NEAR_TIE_MM:
                candidates.append((rail, number))
    return candidates[0] if len(candidates) == 1 else (None, None)


def _grid_point(rail, job):
    a, b = rail
    if a == b:
        return None
    axis = 0 if abs(b[1] - a[1]) > abs(b[0] - a[0]) else 1
    cross = ("X", "Y")[axis]
    values = list(job["土台"].get("通り芯_mm", {}).get(cross, {}).values())
    if not values:
        return None
    nearest = sorted(values, key=lambda value: abs(value - a[axis]))
    if len(nearest) > 1 and math.isclose(abs(nearest[0] - a[axis]), abs(nearest[1] - a[axis])):
        return None
    return tuple(nearest[0] if i == axis else value for i, value in enumerate(a))


def _beam_source_parts(source, job, sections, defaults):
    value = source["値"]
    code = value.get("符号")
    ids = [value.get("断面の記録"), value.get("既定の断面"), *source.get("頼った値", ())]
    candidates = [r for r in sections if r["番号"] in ids and r["状態"] == "確定"]
    if code and not candidates:
        candidates = [r for r in schedules._section_hits(value, sections, code, "梁") if r["状態"] == "確定"]
    if not code and not candidates:
        candidates = default_sections(defaults, job, "梁", value.get("幅_mm"), sections=sections)
    # 同じ記録が断面の一覧と人が確かめた記録の両方に載ると二つに見えるので、番号で一つにまとめる。
    candidates = list({r["番号"]: r for r in candidates}.values())
    widths = {n for r in candidates for n in symbols._section_widths(r)}
    return (next(iter(widths)) if len(widths) == 1 else None), candidates


def _candidate_members(support_rows, seeds, job):
    members = []
    for row in _scoped(support_rows, job):
        value = row["値"]
        if row["状態"] == "確定" and value.get("外周_mm"):
            kind = "柱" if value.get("種類") == "柱" else "基礎" if job["床の階"] == "基礎" else None
            if kind:
                members.append({**value, "番号": row["番号"], "種類": kind})
    for row in _scoped(seeds, job):
        value = row["値"]
        if row["状態"] != "確定":
            continue
        polygon = geometry.beam_polygon(value.get("面から面までの線_mm") or value.get("線の端_mm"))
        if polygon is not None:
            members.append({**value, "番号": row["番号"], "種類": "梁", "外周_mm": _from_polygon(polygon)})
    return members


def _end_measurement(rails, chosen, width, written, dimensions):
    if not all(chosen) or chosen[0]["番号"] == chosen[1]["番号"]:
        return None, []
    faces = [c["面_mm"] for c in chosen]
    face_text, refs = _length_text(list(zip(*faces)), dimensions)
    return geometry.beam_measure(rails, width, face_text if refs else written, end_faces=faces), refs


def _ask_end(number, job, value, rails, candidates, side, other, width, written, judge, paper, *, dimensions=()):
    if not judge or not paper or not other or not candidates or len(candidates) > 3:
        return None, []
    spec = ai_roles.spec("Q9")
    numbered = {str(i): c for i, c in enumerate(candidates, 1)}
    locations = []
    opposite = other if isinstance(other, list) else [other]
    by_record = {item["記録"]: item for item in dimensions}

    def measurements(candidate):
        for partner in opposite:
            pair = [partner, partner]
            pair[side] = candidate
            measured, refs = _end_measurement(rails, pair, width, written, dimensions)
            if measured:
                yield measured, refs

    for key, candidate in numbered.items():
        checked = list(measurements(candidate))
        measured, refs = next(((m, r) for m, r in checked if m["長さの照合"]), checked[0] if checked else (None, []))
        locations.append({"番号": key, "線_紙pt": [job["紙面に戻す"](p) for p in candidate["面_mm"]],
                          "端面_mm": candidate["面_mm"], "寸法線の記録": [by_record[ref] for ref in refs],
                          "測定": measured})
    bounds = geometry.planar.box_of([point for option in locations for point in option["線_紙pt"]])
    if job.get("raw"):
        padding = max(paper[2] - paper[0], paper[3] - paper[1], tables._TEXT_TOL)
        paper = [bounds[0] - padding, bounds[1] - padding, bounds[2] + padding, bounds[3] + padding]
    request = {
        "型": "Q9", "番号": f"Q9-{number}-{side}", "役": spec["role"],
        "問い": spec["prompt"].replace("{符号}", str(value.get("符号") or "無符号"))
        .replace("{向き}", ("始端", "終端")[side]),
        "選択肢": [*numbered, "不明"], "頁番号": job.get("頁番号"), "切り出し_紙pt": paper,
        "端の候補": locations, "符号": str(value.get("符号") or "無符号"),
        "向き": ("始端", "終端")[side], "寸法文字_mm": written,
    }

    def validate(answer):
        malformed = ai_roles.shape_problem("Q9", answer)
        if malformed:
            return malformed, None
        candidate = numbered.get(answer["端"])
        if candidate and any(m["幅の照合"] and m["長さの照合"] for m, _ in measurements(candidate)):
            return None, None
        return None, "端を確かめられないか、寸法の文字と合わない"

    wide = schedules._wider_crop(paper, job["raw"]) if job.get("raw") else {}
    yes, trace = schedules._ask(judge, "Q9", request, validate,
                                {"切り出し_紙pt": wide.get("bbox_紙pt", paper)})
    for trial in trace:
        trial["向き"] = request["向き"]
        selection = numbered.get(trial["答え"].get("端")) if isinstance(trial["答え"], dict) else None
        trial["支えの記録"] = selection["番号"] if selection else None
    return (numbered[yes["端"]] if yes else None), trace


def _choose_ends(number, job, value, rails, choices, width, written, dimensions, judge, paper, answers):
    chosen = [options[0] if len(options) == 1 else None for options in choices]
    if all(chosen) or not all(choices):
        return chosen, [], []
    missing = [i for i, candidate in enumerate(chosen) if candidate is None]
    trace = []
    sides = ("始端", "終端")
    reason = "柱の幅または直交する梁の面で端を特定できない"
    if len(missing) == 1:
        side = missing[0]
        q = _question(f"{number}-end-{side}", "6-3", job, "梁の端の面を確かめてください", reason,
                      form="I3", options=[c["番号"] for c in choices[side]], paper=paper)
        if q["番号"] not in answers:
            selected, trace = _ask_end(number, job, value, rails, choices[side], side, chosen[1 - side],
                                       width, written, judge, paper, dimensions=dimensions)
            if selected:
                chosen[side] = selected
                return chosen, [], trace
        answer_keys = {side: "選んだ"}
    else:
        pairs, independently_measured = [], []
        for pair in product(*choices):
            measured, refs = _end_measurement(rails, pair, width, written, dimensions)
            if measured and measured["幅の照合"] and measured["長さの照合"]:
                pairs.append(pair)
                if refs:
                    independently_measured.append(pair)
        if len(pairs) == len(independently_measured) == 1 and f"Q-{number}-ends" not in answers:
            return list(pairs[0]), [], []
        if pairs and f"Q-{number}-ends" not in answers:
            picked = []
            for side in (0, 1):
                selected, attempts = _ask_end(number, job, value, rails, choices[side], side, choices[1 - side],
                                              width, written, judge, paper, dimensions=dimensions)
                picked.append(selected)
                trace.extend(attempts)
            if tuple(picked) in pairs:
                return picked, [], trace
        q = _question(f"{number}-ends", "6-3", job, "梁の両端の面を確かめてください", reason,
                      form="I3", paper=paper)
        q["受ける形"] = {side: [c["番号"] for c in options] for side, options in zip(sides, choices)}
        q["候補"] = list(dict.fromkeys(c["番号"] for options in choices for c in options))
        answer_keys = dict(enumerate(sides))
    q["端の候補"] = {side: options for side, options in zip(sides, choices)}
    if trace:
        q["AI の候補"] = [{k: trial[k] for k in ("番号", "向き", "型", "支えの記録", "答え", "検算")}
                         for trial in trace if not trial["形"]]
    response = answers.get(q["番号"])
    if isinstance(response, dict):
        pair = list(chosen)
        for side, field in answer_keys.items():
            pair[side] = next((c for c in choices[side] if c["番号"] == response.get(field)), None)
        measured, _ = _end_measurement(rails, pair, width, written, dimensions)
        if measured and measured["幅の照合"] and measured["長さの照合"]:
            chosen = pair
            q.update({"状態": "閉じた", "答え": response})
        else:
            q["受けなかった答え"] = "選んだ面と幅・長さの寸法を確かめてください"
    return chosen, [q], trace


def _take_length_answer(question, answers, job, measurement):
    submitted = answers.get(question["番号"])
    if not isinstance(submitted, dict):
        return None
    length = submitted.get("長さ_mm")
    evidence = submitted.get("根拠")
    box = evidence.get("bbox_紙pt") if isinstance(evidence, dict) else None
    bounds = job.get("図の範囲_紙pt")
    if (submitted.get("単位") == "mm" and tables._positive_number(length)
            and abs(length - measurement["長さ_mm"]) <= geometry.TOLERANCE_MM
            and job.get("頁番号") is not None and isinstance(evidence, dict)
            and evidence.get("頁") == job["頁番号"]
            and isinstance(box, (tuple, list)) and len(box) == 4
            and all(type(n) in (int, float) and math.isfinite(n) for n in box)
            and 0 <= box[0] < box[2] and 0 <= box[1] < box[3]
            and (not bounds or tables._inside(bounds, *box[:2]) and tables._inside(bounds, *box[2:]))
            and (not job.get("raw") or box[2] <= job["raw"].size[0] and box[3] <= job["raw"].size[1])):
        lengths = {n for word in getattr(job.get("raw"), "words", ())
                   if tables._inside(box, *tables._centre(word))
                   and (n := intake.dimension_value(word["text"])) is not None}
        if lengths and lengths != {length}:
            question["受けなかった答え"] = "指定した箇所の寸法の文字と入力が一致しません"
            return None
        question.update({"状態": "閉じた", "答え": submitted})
        return submitted
    question["受けなかった答え"] = "図面で寸法の位置と、両端の面から測った長さを確かめてください"
    return None


def _observed_connections(value, rails, choices):
    """区分の審査前でも、原線が直接届く一意な支持面を第5段の観測と突き合わせる。"""
    observation = value["支えの面の観測"]
    if any((value.get("端ごとの確認待ち") or {}).values()) or any(
            observation.get(key) != value.get(key) for key in ("両端の支え", "支えの面_mm", "内法の長さ_mm")):
        return None
    picked = value.get("両端の支え") or {}
    faces = value.get("支えの面_mm") or {}
    matched = []
    for side, key in enumerate(("始端", "終端")):
        # 台を包む基礎の外面や、投影して延長した先の面は直接の当たりに含めない。
        direct = [c for c in choices[side] if c["種類"] in ("柱", "基礎") and all(
            math.dist(line[side], point) <= geometry.TOLERANCE_MM for line, point in zip(rails, c["面_mm"]))]
        if len(direct) != 1 or direct[0]["番号"] != picked.get(key):
            return None
        actual = direct[0]["面_mm"]
        if len(faces.get(key) or ()) != 2 or any(
                math.dist(a, b) > geometry.EPSILON_MM for a, b in zip(actual, faces[key])):
            return None
        matched.append(direct[0])
    if matched[0]["番号"] == matched[1]["番号"]:
        return None
    return matched


def _beam(source, seeds, support_rows, job, sections, defaults, dimensions, judge, answers, *, member_index=None, notes=()):
    value = dict(source["値"])
    number = f"{source['番号']}-S6"
    paper = _paper(source)
    refs = [source["番号"], *source.get("頼った値", ())]
    questions, trace = [], []
    step = "6-1" if value.get("符号") else "6-4"
    width, section_rows = _beam_source_parts(source, job, sections, defaults)
    source_answer = answers.get(f"Q-{number}")
    source_answer = source_answer if isinstance(source_answer, dict) else {}
    section_answer = None
    section_options = section_rows
    if width is None and not value.get("符号"):
        section_options = [r for r in sections if r["状態"] == "確定"
                           and r["値"].get("符号") and symbols._section_widths(r)
                           and r in schedules._section_hits({**job, **value}, sections, r["値"]["符号"], "梁")]
    if width is None:
        approved = [r for r in section_options if r["番号"] == source_answer.get("選んだ")]
        if len(approved) == 1 and len(widths := symbols._section_widths(approved[0])) == 1:
            width, section_rows = next(iter(widths)), approved
            section_answer = source_answer
    refs.extend(r["番号"] for r in section_rows)
    if len(section_rows) == 1:
        refs.extend(section_rows[0].get("頼った値", ()))
        value["断面の記録"] = section_rows[0]["番号"]
        section = section_rows[0]["値"]
        value["断面"] = schedules._dimension_mm(section.get("断面") or {})
        value["断面の根拠の位置"] = section_rows[0].get("根拠の位置")
        if (not value.get("種類") and value.get("符号") and value.get("符号") == section.get("符号")
                and section.get("部材の種類") in ("梁", "大梁", "小梁", "基礎梁")):
            # 線の対から起きた梁は種類を持たない。符号の断面が一つに決まる時だけ、その断面の種類を渡す。
            value["種類"] = section["部材の種類"]
    if value.get("階識別子") and value.get("断面の記録"):
        value["上の階の柱へ渡す断面"] = {"梁": number, "断面の記録": value["断面の記録"],
                                        "階識別子": value["階識別子"], "符号": value.get("符号")}
    rails = value.get("線の端_mm") if job.get("土台") else None
    generated = False
    if not rails and job.get("土台") and not value.get("線の絞り込み", {}).get("候補"):
        seen, source_line = _single_rail(source, job)
        if seen:
            step = "6-2"
            side = value.get("片寄り側")
            if side is None and type(side_answer := source_answer.get("片寄り側")) is int and side_answer in (-1, 1):
                proposed = geometry.second_rail(seen, width, offset_side=side_answer)
                if proposed:
                    axis = LineString(seen)
                    other = LineString(proposed)
                    for dim in dimensions:
                        if (dim["記録"] == source_answer.get("根拠の記録")
                                and (dim.get("bbox_紙pt") or dim.get("文字の位置_紙pt")) == source_answer.get("根拠_紙pt")
                                and dim["寸法_mm"] == source_answer.get("片寄りの寸法_mm")
                                and dim["寸法_mm"] == width
                                and any(axis.distance(Point(a)) <= geometry.EPSILON_MM
                                        and other.distance(Point(b)) <= geometry.EPSILON_MM
                                        for a, b in (dim["端_mm"], list(reversed(dim["端_mm"]))))):
                            side = side_answer
                            refs.append(dim["記録"])
                            value["片寄りの根拠"] = dim
                            break
            new = geometry.second_rail(seen, width, offset_side=side, grid_point=_grid_point(seen, job))
            value.update({"見える線_mm": seen, "原線": source_line, "補った線_mm": new})
            if source_line in job.get("破線の根拠", {}):
                provenance = job["破線の根拠"][source_line]
                value["元の破線"] = provenance
                refs.append(symbols._rail_record_number(job, source_line))
            if new:
                rails = [seen, new]
                check = value.get("詳細図の照合") or {}
                draft = next((r for r in sections if r["番号"] == check.get("記録") and r["状態"] == "確定"
                              and r["値"].get("図") and r["値"]["図"] != job["図"]
                              and r["値"].get("階識別子") == value.get("階識別子")
                              and r["値"].get("符号") == value.get("符号")), None)
                generated = not (draft and draft["値"].get("詳細図の線_mm") == new and _paper(draft))
                if not generated:
                    refs.append(draft["番号"])
    beam_ready = (source["状態"] == "確定" or
                  job["床の階"] != "基礎" and value.get("上流の梁の状態") == "確定" and tables._positive_number(width)
                  and (value.get("端部・中央の長さ") or {}).get("確かめ", "通った") == "通った")
    written, written_refs = _length_text(
        value.get("面から面までの線_mm") or rails, dimensions
    ) if beam_ready else (None, [])
    refs.extend(written_refs)
    if written is None and value.get("寸法の記録") and tables._positive_number(value.get("寸法の文字_mm")):
        written = value["寸法の文字_mm"]
        refs.append(value["寸法の記録"])
    original_polygon = geometry.beam_polygon(rails)
    chosen = [None, None]
    raw_measure = geometry.beam_measure(rails, width, written) if original_polygon is not None else None
    observed = (source["状態"] == "仮" and not beam_ready and not generated and value.get("線の照合済み")
                and value.get("区分の配置待ち") and value.get("支えの面の観測")
                and not value.get("端の面の拾い方") and tables._positive_number(value.get("内法の長さ_mm")))
    measurement, face_refs = None, []
    if (beam_ready or observed) and raw_measure and raw_measure["幅の照合"]:
        if member_index is None:
            members = _candidate_members(support_rows, seeds, job)
            nearby = [members, members]
        else:
            nearby = [[r["値"] for r in member_index(LineString([line[side] for line in rails]), geometry.TOLERANCE_MM)]
                      for side in (0, 1)]
        choices = [geometry.end_candidates(rails, [m for m in members if m["番号"] != source["番号"]],
                                           side, width_mm=width) for side, members in enumerate(nearby)]
        if observed:
            direct = _observed_connections(value, rails, choices)
            if direct:
                check, face_refs = _end_measurement(rails, direct, width, written, dimensions)
                if (check and check["長さの照合"] is not False and not (face_refs and check["寸法の文字_mm"] is None)
                        and round(check["長さ_mm"], 4) == value["内法の長さ_mm"]):
                    chosen, measurement = direct, check
                    value["接続の根拠"] = "両端の原線と支えの外周が一意に接し、第5段の面と内法に一致"
                    value["柱面で切った仮の長さ_mm"] = round(check["長さ_mm"], 1)
                elif check:
                    value["接続の照合保留"] = "支持面の実測と内法または寸法表記が一致しない"
            else:
                value["接続の照合保留"] = "両端の支えを原線の位置と支持面から一意に照合できない"
        else:
            picked = value.get("両端の支え") or {}
            for side, key in enumerate(("始端", "終端")):
                prior = [c for c in choices[side] if c["番号"] == picked.get(key)]
                if prior:
                    choices[side] = prior
            chosen, questions, trace = _choose_ends(number, job, value, rails, choices, width, written,
                                                    dimensions, judge, paper, answers)
            measurement, face_refs = _end_measurement(rails, chosen, width, written, dimensions)
    both = all(chosen) and chosen[0]["番号"] != chosen[1]["番号"]
    refs.extend(face_refs)
    if not measurement and raw_measure:
        value["線を測った長さ_mm"] = raw_measure["長さ_mm"]
        measurement = {**raw_measure, "長さ_mm": None, "長さの照合": None}
    if rails and not both and value.get("支えの面_mm"):
        faces = value["支えの面_mm"]
        if all(faces.get(side) for side in ("始端", "終端")):
            fallback = geometry.beam_measure(rails, width, written, end_faces=[faces["始端"], faces["終端"]])
            if fallback:
                fallback = {**fallback, "長さ_mm": round(fallback["長さ_mm"], 1)}
                value["柱面で切った仮の長さ_mm"] = fallback["長さ_mm"]
                measurement = {**fallback, "長さの照合": None}
    if measurement:
        value.update(measurement)
    else:
        value.update({"幅_mm": width, "長さ_mm": None, "長さの照合": None})
    provisional_polygon = geometry.beam_polygon(measurement["面の線_mm"]) if measurement else None
    value["外周_mm"] = _from_polygon(provisional_polygon)
    value["両端の接続"] = [c["番号"] if c else None for c in chosen]
    refs.extend(c["番号"] for c in chosen if c)
    edges = geometry.contacts(provisional_polygon, [], exposed=False) if provisional_polygon else []
    if edges and both:
        for edge in edges:
            for c in chosen:
                if LineString(edge["辺"]).equals(LineString(c["面_mm"])):
                    edge["接する物"] = c["番号"]
    # Width conflict retains both values, but product geometry never consumes a provisional record.
    state = "確定" if (beam_ready and measurement and measurement["幅の照合"]
                    and measurement["長さの照合"] and both and not generated) else "仮"
    if not job.get("土台"):
        reason = "伏図の土台が確認待ち"
    elif value.get("接続の照合保留"):
        reason = value["接続の照合保留"]
    elif observed and both:
        reason = "梁端の接続を原線と支持面で照合した。区分の配置は確認待ち"
    elif not beam_ready and value.get("内法の長さは仮") and value.get("柱面で切った仮の長さ_mm"):
        reason = "両端の支持面から仮の長さを出した。上流の区分の配置が確認待ち"
    elif not beam_ready and source.get("問いの番号"):
        reason = "上流の梁の線・符号・支えが確認待ち"
    elif not rails:
        reason = "梁の線の対か補う向きが決まらない"
    elif width is None:
        reason = "断面か注記の既定の幅が一つに決まらない"
    elif not measurement or not measurement["幅の照合"]:
        reason = "線の間隔がリスト幅と合わない。断面はリストを参照する"
    elif generated:
        reason = "補った片側の線を詳細図で確認する"
    elif not both:
        reason = "両端の面は確認待ち"
    elif not measurement["長さの照合"]:
        reason = "梁の長さの寸法の文字が足りないか、実測と合わない"
    else:
        reason = "リスト幅・両端の面と寸法の文字を照合した"
    first_question = source.get("問いの番号")
    value["先に確かめる問い"] = list(dict.fromkeys(
        n for n in [first_question, *value.get("先に確かめる問い", ())] if n
    ))
    waiting = not beam_ready or not both
    human_length = None
    if state == "仮" and not questions and job.get("土台") and not (waiting and value["先に確かめる問い"]):
        numeric = beam_ready and both and not generated and bool(measurement and measurement["幅の照合"])
        q = _question(number, step, job, "梁の線・幅・長さの根拠を確認してください",
                      reason, form="I1" if numeric else "I2", paper=paper,
                      fields={"長さ_mm": "寸法の文字", "単位": "mm",
                              "根拠": {"頁": "頁番号", "bbox_紙pt": "寸法の文字の位置"}} if numeric else None)
        if numeric:
            human_length = _take_length_answer(q, answers, job, measurement)
            if human_length:
                state, reason = "確定", "人が図面で確かめた寸法と両端の面の実測が合う"
                value.update({"寸法の文字_mm": human_length["長さ_mm"], "長さの照合": True,
                              "寸法の文字の根拠": human_length["根拠"]})
        questions.append(q)
    if section_answer and state == "確定":
        q = _question(number, step, job, "照合する断面を選んでください", "線の幅と長さを照合した", form="I3",
                      options=[r["番号"] for r in section_options], paper=paper)
        q.update({"状態": "閉じた", "答え": section_answer})
        questions.append(q)
        human_length = section_answer
    elif section_options and width is None:
        for q in questions:
            if q["番号"] == f"Q-{number}":
                q.update({"入力の型": "I3", "候補": [r["番号"] for r in section_options]})
    human_end = any(q["手"] == "6-3" and q["状態"] == "閉じた" for q in questions)
    question_no = next((q["番号"] for q in questions if q["状態"] != "閉じた"), None)
    if question_no is None:
        question_no = questions[0]["番号"] if human_end or human_length else (
            first_question if state != "確定" else None
        )
    end_notes = _beam_end_notes(notes, job, value, value.get("面の線_mm"))
    if end_notes:
        value["梁端の天端の補正"] = end_notes
        refs.extend(item["記録"] for item in end_notes.values())
    row = make_record(number, step, "梁の形", value, state,
                      "人" if human_length or human_end else "AI:Q9" if any(not a["形"] and not a["検算"] for a in trace)
                      else "注記から" if not value.get("符号") and section_rows else "線",
                      reason, job, paper=paper, refs=refs, edges=edges,
                      question=question_no)
    if trace:
        _with_trace(row, trace, "Q9", any(not a["形"] and not a["検算"] for a in trace))
    return row, questions


def _with_trace(row, trace, kind, accepted):
    row["AI の試行"] = trace
    chosen = next((a for a in reversed(trace) if not a["形"] and not a["検算"]), trace[-1])
    answer = chosen["答え"]
    row["AI の答え"] = (
        {key: value for key, value in answer.items() if key not in ("送信回数", "提供元の試行")}
        if isinstance(answer, dict) else answer
    )
    row["AI の問い"] = {"番号": trace[0]["番号"], "型": kind,
                     "状態": "閉じた" if accepted else "人の確認待ち"}
    if not row["問いの番号"]:
        row["問いの番号"] = trace[0]["番号"]


def _height_for_wall(source, beams, slabs, base):
    value = source["値"]
    footprint = geometry.beam_polygon(value.get("線の端_mm"))
    building = value.get("棟") or levels.WHOLE
    floor = value.get("階識別子") or levels.floor_identifier(value.get("床の階"))
    book = base.get("高さ", {}).get(building, {})
    entries = book.get("階", {})
    here = entries.get(floor, {})
    if footprint is None or here.get("状態") != "確定":
        return {}
    ground = here["高さ_1階基準_mm"]
    order = levels.floor_key(floor)
    higher = sorted((key, name) for name in entries if (key := levels.floor_key(name)) is not None
                    and order is not None and key > order)
    if not higher:
        return {}
    next_order, next_floor = higher[0]
    next_level = entries[next_floor]
    if next_level.get("状態") != "確定" or next_order > order + 1 and next_floor != "RFL":
        return {}
    elevation = next_level["高さ_1階基準_mm"]
    tag = re.sub(r"[^0-9A-Za-z]+", "", building) or "all"
    axis = LineString(value["線の端_mm"][0])

    def overlaps(rows, target):
        for row in rows:
            item = row["値"]
            if (item.get("棟") != value.get("棟") or item.get("階識別子") != target
                    or not (polygon := geometry.polygon_of(item.get("外周_mm")))):
                continue
            for part in geometry.parts(polygon.intersection(footprint), "Polygon"):
                distances = [axis.project(Point(point)) for point in part.exterior.coords]
                if max(distances) - min(distances) > geometry.EPSILON_MM:
                    yield min(distances), max(distances), row

    above = list(overlaps(beams, next_floor))
    upper = list(overlaps(slabs, next_floor))
    lower = list(overlaps(slabs, floor))
    stops = sorted({0, axis.length, *(point for low, high, _ in [*above, *upper] for point in (low, high))})
    refs = [here.get("記録番号") or f"S2-height-{tag}-{floor}",
            next_level.get("記録番号") or f"S2-height-{tag}-{next_floor}"]
    lower_ids = {row["番号"] for _, _, row in lower if row["状態"] == "確定"}
    intervals = []
    for start, end in zip(stops, stops[1:]):
        middle = (start + end) / 2
        beam_hits = [row for low, high, row in above if low <= middle <= high]
        hits = beam_hits or [row for low, high, row in upper if low <= middle <= high]
        refs.extend(row["番号"] for row in hits)
        top = None
        if len(hits) == 1 and hits[0]["状態"] == "確定":
            item = hits[0]["値"]
            depth = (item.get("断面") or {}).get("せい_mm") if beam_hits else item.get("厚さ_mm")
            offset = item.get("天端の床からの高さ_mm", None if beam_hits else 0)
            default = book.get("梁天端の既定") or {}
            if offset is None and beam_hits and default.get("状態") == "確定":
                offset = default.get("床からの高さ_mm")
            if tables._positive_number(depth) and type(offset) in (int, float) and math.isfinite(offset):
                top = elevation - ground + offset - depth
                if top <= 0:
                    top = None
        intervals.append({"始点_mm": start, "終点_mm": end, "上端_mm": top,
                          "上に接する部材": hits[0]["番号"] if len(hits) == 1 else None})
    if not above and not upper:
        return {}
    ends = [interval["上端_mm"] for interval in intervals]
    upper_ids = {interval["上に接する部材"] for interval in intervals}
    contact = None
    if len(upper_ids) == 1 and None not in upper_ids:
        partner = next(row for _, _, row in [*above, *upper] if row["番号"] in upper_ids)
        contact = geometry.polygon_of(partner["値"]["外周_mm"]).intersection(footprint).area
    return {"下端_mm": 0, "上端_mm": max(ends) if all(end is not None for end in ends) else None,
            "上に接する部材": next(iter(upper_ids)) if len(upper_ids) == 1 else None,
            "下に接する部材": next(iter(lower_ids)) if len(lower_ids) == 1 else None,
            "高さの区間": intervals, "上の接続面積_mm2": contact, "頼った値": list(dict.fromkeys([*refs, *sorted(lower_ids)]))}


def _wall(source, job, columns, sections, defaults, height, answers, *, related=()):
    value = dict(source["値"])
    number = f"{source['番号']}-S6-wall"
    rails = value.get("線の端_mm") if job.get("土台") else None
    polygon = geometry.beam_polygon(rails)
    refs = [source["番号"], *source.get("頼った値", ())]
    paper = _paper(source)
    q = None
    edges = []
    measured = None
    if polygon is not None:
        candidates = [row for row in columns if row["状態"] == "確定" and row["値"].get("外周_mm")]
        faces = []
        for side in (0, 1):
            close = [(row, geometry.supports.end_face(rails, row["値"]["外周_mm"], side)) for row in candidates]
            faces.append([(row, face) for row, face in close if face])
        independent = value.get("独立壁") is True or not candidates and value.get("両端の確認") == "小口"
        ambiguous = any(len(side) > 1 for side in faces)
        offsets = [
            side[0][1] if len(side) == 1 else [line[i] for line in rails]
            for i, side in enumerate(faces)
        ]
        thickness = geometry.beam_measure(rails, None, None)["線の幅_mm"]
        scope = {**value, "番号": number, "種類": "壁", "頁": job["頁"], "線の間隔_mm": thickness,
                 "bbox_mm": list(polygon.bounds), "頼った値": refs}
        measured = geometry.beam_measure(rails, None, None, end_faces=offsets)
        value["面の線_mm"] = measured["面の線_mm"]
        polygon = geometry.beam_polygon(measured["面の線_mm"])
        thickness_result = schedules.thickness_handoff([scope], sections, defaults, answers=answers)
        reading = thickness_result["採用"].get(number)
        value.update({"厚さ_mm": (reading or {}).get("値", {}).get("厚さ_mm"), "線の厚さ_mm": thickness})
        if reading:
            refs.extend(reading["頼った値"])
            value["厚さの状態"] = reading["状態"]
        bottom, top = height.get("下端_mm"), height.get("上端_mm")
        upper = height.get("上に接する部材")
        above = top - bottom if all(type(n) in (int, float) and math.isfinite(n) for n in (bottom, top)) and top > bottom else None
        column_contacts = [(row["番号"], Polygon(row["値"]["外周_mm"])) for side in faces for row, _ in side]
        if polygon is not None:
            out = geometry.wall_faces(polygon, measured["長さ_mm"], above, column_contacts, bottom, upper,
                                      independent, bottom_contact=height.get("下に接する部材"),
                                      above_overlap_mm2=height.get("上の接続面積_mm2"))
            edges = out.pop("辺ごとの接する物")
            value.update(out)
            if intervals := height.get("高さの区間"):
                value["高さの区間"] = intervals
                if above is not None:
                    value["両面の外形の面積_mm2"] = 2 * sum(
                        (item["終点_mm"] - item["始点_mm"]) * (item["上端_mm"] - bottom)
                        for item in intervals
                    )
            value["外周_mm"] = _from_polygon(polygon)
        refs.extend(height.get("頼った値", ()))
        if polygon is None or ambiguous or value.get("高さ_mm") is None or not (upper or height.get("高さの区間")):
            q = _question(number, "6-7", job, "壁の端と高さの基準を確かめてください",
                          "柱の面・上の梁下または床下・床の基準が確認待ち", form="I1", paper=paper,
                          fields={"階識別子": value.get("階識別子"), "下端_mm": "床から", "上端_mm": "床から",
                                  "上に接する部材": "梁または床の記録番号", "高さの根拠": "図番と図面の位置"})
            if (polygon is not None and not ambiguous and source["状態"] == "確定"
                    and value.get("厚さの状態") == "確定" and type(bottom) in (int, float)
                    and math.isfinite(bottom) and top is None and upper in related and height.get("頼った値")):
                q["答えで決まる根拠"] = {"手": "6-7", "頼った値": list(dict.fromkeys(refs)),
                                     "再検査": "照合済みの壁幅・輪郭と上の接続相手から高さを測り直す"}
            submitted = answers.get(q["番号"])
            if polygon is not None and not ambiguous and isinstance(submitted, dict):
                low, high = submitted.get("下端_mm"), submitted.get("上端_mm")
                evidence = submitted.get("高さの根拠")
                if (all(type(n) in (int, float) and math.isfinite(n) for n in (low, high)) and high > low
                        and submitted.get("階識別子") == value.get("階識別子")
                        and isinstance(evidence, dict) and evidence.get("図番") and evidence.get("位置_紙pt")):
                    upper = submitted.get("上に接する部材")
                    if isinstance(upper, str) and upper in related:
                        detail = geometry.wall_faces(polygon, measured["長さ_mm"], high - low, column_contacts,
                                                     low, upper, independent, bottom_contact=height.get("下に接する部材"))
                        edges = detail.pop("辺ごとの接する物")
                        value.update({**detail, "高さの根拠": evidence})
                        refs.append(upper)
                        q.update({"状態": "閉じた", "答え": submitted})
        thickness_questions = thickness_result["questions"]
    else:
        thickness_questions = []
        q = _question(number, "6-7", job, "壁の両側の線を確かめてください", "実寸の壁の輪郭が未確定", paper=paper)
    state = ("確定" if value.get("高さ_mm") is not None and value.get("厚さの状態") == "確定"
             and (q is None or q["状態"] == "閉じた") and source["状態"] == "確定" else "仮")
    reason = ("壁の厚さ・内法・高さの根拠を照合した" if state == "確定" else
              "壁の線・端・厚さ・高さのいずれかを確認待ち")
    questions = [*thickness_questions, *([q] if q else [])]
    row = make_record(number, "6-7", "壁の形", value, state, "人" if q and q["状態"] == "閉じた" else "線",
                      reason, job, paper=paper, refs=refs, edges=edges, question=questions[0]["番号"] if questions else None)
    if q and q["状態"] == "閉じた":
        row["差し替え"] = {"前の値": {"下端_mm": height.get("下端_mm"), "上端_mm": height.get("上端_mm")},
                       "時刻": schedules._now()}
    return row, questions


def _drawn_slab_edges(job):
    """符号または床外形の記載がある区画から、原線の外形候補を得る。"""
    raw = [(number, (line[:2], line[2:4])) for number, line in job["線"] if not line[5] and line[:2] != line[2:4]]
    marks = [row for row in job["字"] if row["種類"] == "スラブ" and row["位置_mm"]]
    if not marks:
        return [], []
    regions, _ = geometry.polygonize_edges([line for _, line in raw])
    selected = []
    for mark in marks:
        matches = [region for region in regions if region.covers(Point(mark["位置_mm"]))]
        if len(matches) == 1:
            selected.append(matches[0])
    return [edge for polygon in selected for edge in geometry.ring_edges(polygon)], marks


def _named_contact_shapes(rows):
    result = []
    for row in rows:
        polygon = geometry.polygon_of(row["値"].get("外周_mm"))
        if polygon is not None:
            result.append((row["番号"], polygon))
    return result


def _perimeter_dimensions(polygon, dimensions, tolerance):
    if polygon is None or not dimensions:
        return None, []
    result, refs = 0, []
    for start, end in geometry.ring_edges(polygon.simplify(geometry.EPSILON_MM)):
        length = math.dist(start, end)
        axis = [(b - a) / length for a, b in zip(start, end)]
        normal = geometry.planar.normal(axis)
        low, high = sorted(geometry.planar.dot(point, axis) for point in (start, end))
        side = geometry.planar.dot(start, normal)
        possible = []
        for entry in dimensions:
            a, b = entry["端_mm"]
            if abs(geometry.planar.dot(a, normal) - geometry.planar.dot(b, normal)) > tolerance:
                continue
            u, v = sorted(geometry.planar.dot(point, axis) for point in (a, b))
            if low - tolerance <= u < v <= high + tolerance:
                possible.append((u, v, abs(geometry.planar.dot(a, normal) - side), entry))
        costs = {low: (0, 0, [])}
        for u, v, gap, entry in sorted(possible, key=lambda option: option[:3]):
            paths = [path for point, path in costs.items() if abs(point - u) <= geometry.EPSILON_MM and point < v]
            if not paths:
                continue
            distance, total, history = min(paths, key=lambda path: path[0])
            candidate = (distance + gap * (v - u), total + entry["寸法_mm"], [*history, entry["記録"]])
            prior = costs.get(v)
            if prior is None or candidate[0] < prior[0]:
                costs[v] = candidate
            elif candidate[0] == prior[0] and candidate[1] != prior[1]:
                return None, [*candidate[2], *prior[2]]
        terminal = [path for point, path in costs.items() if abs(point - high) <= geometry.EPSILON_MM]
        if len(terminal) != 1:
            return None, refs
        _, total, history = terminal[0]
        result += total
        refs.extend(history)
    return result, list(dict.fromkeys(refs))


def _outline_material(job, polygon, open_edges, expected, tolerance):
    """画面で外周を順に指す材料。頂点は外形の角と閉じない辺の点（紙の pt と建物の mm の組）。

    受け取りは指した角を通り芯の寸法の端と突き合わせる（_perimeter_dimensions）ので、角は線の端そのものでないと
    寸法の和を測れない。画面はここにある頂点だけを指す（点数で切らない）。周長の目安は今の外形を通り芯の寸法で
    測った和（測れない時は None）。指し直した外周の和は段が測り直す。
    """
    basis = job.get("土台") or {}
    if not job.get("図の範囲_紙pt") or not basis.get("縮尺_mm_per_紙pt") or "紙面に戻す" not in job:
        return None
    rings = [list(polygon.exterior.coords)] if polygon is not None else []
    seen, vertices = set(), []
    for coords in [*rings, *(list(edge) for edge in open_edges)]:
        for point in coords:
            key = tuple(float(v) for v in point[:2])
            if key not in seen:
                seen.add(key)
                vertices.append({"紙pt": list(job["紙面に戻す"](key)), "mm": list(key)})
    material = {"図の範囲_紙pt": list(job["図の範囲_紙pt"]), "縮尺_mm_per_紙pt": basis["縮尺_mm_per_紙pt"],
                "頂点": vertices, "周長の目安_mm": expected, "周長の許容_mm": tolerance}
    if not job.get("寸法の根拠"):
        # 受け取りは指した外周を通り芯の寸法の和で照合する。寸法が無い図では答えを受けられない。
        material["受けない理由"] = "この図は通り芯の寸法が読めていないため、指した外周を寸法の和で照合できません"
    elif len(vertices) < 3:
        material["受けない理由"] = "外形の角が 3 点に足りないため、図の上で外周を指せません"
    return material


def _outline(job, edge_sources, answers, *, tolerance):
    number = f"{job['番号']}-S6-outline"
    polygon, open_edges = geometry.outline(edge_sources)
    dimensions = job.get("寸法の根拠", ())
    written, dimension_refs = _perimeter_dimensions(polygon, dimensions, tolerance)
    perimeter = polygon.length if polygon is not None else None
    checked = bool(perimeter is not None and written is not None and abs(perimeter - written) <= tolerance and not open_edges)
    q = None
    former = None
    if not checked:
        q = _question(number, "6-0", job, "外周の閉じない場所と通り芯間の寸法を確かめてください",
                      "外形が閉じないか、外周の通り芯の寸法と合わない",
                      paper=job["図の範囲_紙pt"], fields={"外周_紙pt": "外周を順に選ぶ", "周長_mm": "通り芯の寸法の和"})
        q["指す材料"] = _outline_material(job, polygon, open_edges, written, tolerance)
        submitted = answers.get(q["番号"])
        refusal = ("外周は図の範囲の内の点を 3 点以上、順に指してください" if job.get("土台")
                   else "図の位置合わせが済んでいないため、指した外周を受けられません")
        if isinstance(submitted, dict) and job.get("土台"):
            points = submitted.get("外周_紙pt")
            if (isinstance(points, list) and len(points) >= 3
                    and all(isinstance(p, (list, tuple)) and len(p) == 2
                            and all(type(v) in (int, float) and math.isfinite(v) for v in p)
                            and tables._inside(job["図の範囲_紙pt"], *p) for p in points)):
                transform, _ = symbols._building_coordinates(job["土台"])
                proposal = geometry.polygon_of([transform(p) for p in points])
                refusal = "指した点が閉じた外周になりません"
                if proposal is not None:
                    check, checked_refs = _perimeter_dimensions(proposal, dimensions, tolerance)
                    refusal = ("指した角で外周の通り芯の寸法の和を測れません（角は外形の線の端を指し、各辺に通り芯の寸法が要ります）"
                               if check is None else
                               f"周長_mm が、指した外周の通り芯の寸法の和 {check:g} mm と合いません"
                               if submitted.get("周長_mm") != check else
                               f"通り芯の寸法の和 {check:g} mm と指した外周の長さ {proposal.length:,.0f} mm が合いません")
                    if check is not None and submitted.get("周長_mm") == check and abs(proposal.length - check) <= tolerance:
                        former = {"外周_mm": _from_polygon(polygon), "外形の長さ_mm": perimeter,
                                  "外周の通り芯間の和_mm": written, "閉じない辺_mm": open_edges}
                        polygon, perimeter, written, checked = proposal, proposal.length, check, True
                        open_edges = []
                        dimension_refs = checked_refs
                        q.update({"状態": "閉じた", "答え": submitted})
        if isinstance(submitted, dict) and q.get("状態") != "閉じた":
            # 受けない答えは黙って捨てず、本当の理由を問いに残して開いたままにする。
            q["受けなかった答え"] = refusal
    if q and open_edges:
        endpoints = Counter(tuple(point) for edge in open_edges for point in (edge[0], edge[-1]))
        exposed = [point for point, count in endpoints.items() if count == 1]
        q["閉じない辺_紙pt"] = ([list(map(job["紙面に戻す"], exposed))] if len(exposed) == 2 else [])
        q["端点_紙pt"] = list(map(job["紙面に戻す"], exposed))
    used_edges = geometry.ring_edges(polygon) if polygon is not None else open_edges
    line_union = unary_union([LineString(edge) for edge in used_edges])
    sources = []
    strokes = [(index, LineString((stroke[:2], stroke[2:4]))) for index, stroke in job["線"]]
    tree = STRtree([segment for _, segment in strokes])
    for hit in sorted(tree.query(line_union, predicate="intersects")):
        index, segment = strokes[hit]
        for part in geometry.parts(segment.intersection(line_union), "LineString"):
            if part.length > geometry.EPSILON_MM:
                sources.append({"原線": index, "頁": job["頁"], "図": job["図"],
                                "区間_mm": list(part.coords), "区間_紙pt": [job["紙面に戻す"](p) for p in part.coords]})
    value = {"外周_mm": _from_polygon(polygon), "面積_mm2": polygon.area if polygon is not None else None,
             "外形の長さ_mm": perimeter, "外周の通り芯間の和_mm": written, "閉じない辺_mm": open_edges,
             "bbox_mm": geometry.planar.box_of([p for edge in used_edges for p in edge]) if used_edges else None,
             "原線の根拠": sources}
    row = make_record(number, "6-0", "建物の外形", value, "確定" if checked else "仮",
                      "人" if q and q["状態"] == "閉じた" else "線",
                      "外形と通り芯間の寸法を照合した" if checked else "外周を確かめられない",
                      job, paper=job["図の範囲_紙pt"], refs=[*job["頼った値"], *dimension_refs],
                      question=q["番号"] if q else None)
    if former is not None:
        row["差し替え"] = {"前の値": former, "前の状態": "仮", "時刻": schedules._now()}
    return row, q, polygon


def _floor_rows(job, outline, slab_edges, marks, beams, columns, sections, defaults, answers, *, cutouts=()):
    certified = [row for row in [*beams, *columns] if row["状態"] == "確定"]
    contacts = _named_contact_shapes(certified)
    occupied = [p for _, p in contacts]
    regions, gaps = geometry.floor_regions(occupied, slab_edges)
    number = f"{job['番号']}-S6-floor-open"
    area_number = f"{job['番号']}-S6-floor-area"
    repaired = None
    area_before = None
    repair_number = area_number if f"Q-{area_number}" in answers else number
    missing, closures = [], []
    if gaps:
        lines = [(idx, LineString([stroke[:2], stroke[2:4]])) for idx, stroke in job.get("線", ()) if not stroke[5]]
        tree = STRtree([segment for _, segment in lines])
        for edge in gaps:
            ruler = LineString(edge)
            paper = [list(job["紙面に戻す"](point)) for point in edge]
            missing.append({"辺_mm": [list(point) for point in edge], "辺_紙pt": paper, "bbox_紙pt": geometry.planar.box_of(paper),
                            "原線": [lines[i][0] for i in tree.query(ruler, predicate="intersects")
                                    if ruler.intersection(lines[i][1]).length > geometry.EPSILON_MM]})
        endpoints = Counter(tuple(p) for segment in gaps for p in (segment[0], segment[-1]))
        loose = [Point(p) for p, count in endpoints.items() if count == 1]
        end_index = STRtree(loose)
        existing = unary_union([LineString(segment) for segment in gaps])
        for hit in sorted({i for p in loose for i in tree.query(p, predicate="dwithin", distance=geometry.EPSILON_MM)}):
            number, ink = lines[hit]
            if (all(len(end_index.query(Point(end), predicate="dwithin", distance=geometry.EPSILON_MM))
                    for end in (ink.coords[0], ink.coords[-1]))
                    and ink.difference(existing).length > geometry.EPSILON_MM):
                closure = [list(job["紙面に戻す"](p)) for p in (ink.coords[0], ink.coords[-1])]
                closures.append({"辺_紙pt": closure, "原線": [number]})

    def areas(regions):
        clipped = unary_union(regions).intersection(outline)
        objects = unary_union(occupied)
        if cutouts:
            void = unary_union(cutouts)
            return outline.difference(objects.union(void)).area, clipped.difference(void).area
        return outline.difference(objects).area, clipped.area

    if gaps and isinstance(response := answers.get(f"Q-{repair_number}"), dict):
        repair_line = response.get("辺_紙pt")
        selected_ids = response.get("原線")
        if (job.get("土台") and isinstance(selected_ids, list) and selected_ids and
                isinstance(repair_line, list) and len(repair_line) == 2 and
                all(isinstance(p, list) and len(p) == 2 and all(type(n) in (float, int) and math.isfinite(n) for n in p)
                    and tables._inside(job["図の範囲_紙pt"], *p) for p in repair_line)):
            convert = symbols._building_coordinates(job["土台"])[0]
            proposed = tuple(convert(point) for point in repair_line)
            ink = [LineString((stroke[:2], stroke[2:4])) for index, stroke in job["線"] if index in selected_ids]
            if ink and LineString(proposed).difference(unary_union(ink)).length <= geometry.EPSILON_MM:
                reread, remainder = geometry.floor_regions(occupied, [*slab_edges, proposed])
                before = areas(regions) if outline is not None else None
                after = areas(reread) if outline is not None else None
                area_repaired = (after and not math.isclose(*before, abs_tol=geometry.EPSILON_MM)
                                 and math.isclose(*after, abs_tol=geometry.EPSILON_MM))
                if len(reread) > len(regions) and (area_repaired if repair_number == area_number else len(remainder) < len(gaps)):
                    regions, gaps = reread, remainder
                    area_before = before if repair_number == area_number else None
                    repaired = _question(repair_number, "6-5", job, "床の閉じない辺を確かめてください",
                                         "原線で床の区画を閉じた", paper=geometry.planar.box_of(repair_line))
                    repaired.update({"状態": "閉じた", "答え": response})
                    repaired["不足辺"] = missing
    if outline is not None:
        regions = [part for region in regions for part in geometry.parts(region.intersection(outline), "Polygon")]
    remaining = [p for p in regions if not any(o.covers(p) for o in cutouts)]
    regions = [
        Polygon(p.exterior, [ring.coords for ring in p.interiors
                              if not any(o.equals(Polygon(ring)) for o in cutouts)])
        for p in remaining
    ]
    rows, queries, adopted = [], [repaired] if repaired else [], []
    for i, region in enumerate(regions, 1):
        number = f"{job['番号']}-S6-floor-{i}"
        evidence = [mark for mark in marks if region.covers(Point(mark["位置_mm"]))]
        codes = {m["符号"] for m in evidence}
        code = next(iter(codes)) if len(codes) == 1 else None
        choice = None
        if len(codes) > 1:
            choice = _question(number, "6-5", job, "この区画の符号を一つに確かめてください",
                               "一つの区画に複数の符号がある", form="I3", options=sorted(codes))
            answer = answers.get(choice["番号"])
            if isinstance(answer, dict) and isinstance(answer.get("選んだ"), str) and answer["選んだ"] in codes:
                code = answer["選んだ"]
                choice.update({"状態": "閉じた", "答え": answer})
        border = geometry.contacts(region, contacts, exposed=True)
        refs = [*job["頼った値"], *(e["接する物"] for e in border if e["接する物"] not in ("小口", "不明"))]
        box = geometry.planar.box_of([job["紙面に戻す"](p) for p in region.exterior.coords])
        subject = {**{k: job.get(k) for k in ("棟", "図", "床の階", "頁")}, "番号": number, "種類": "スラブ",
                   "符号": code, "bbox_mm": list(region.bounds), "bbox_紙pt": box, "頼った値": refs}
        result = schedules.thickness_handoff([subject], sections, defaults, answers=answers)
        queries.extend(result["questions"])
        thickness = result["採用"].get(number)
        if thickness:
            refs.extend(thickness["頼った値"])
        state = (thickness or {}).get("状態") or "不明"
        if choice:
            choice["見せる図"]["bbox_紙pt"] = box
            queries.append(choice)
            if choice["状態"] == "開いている":
                state = "仮"
        for edge in border:
            edge["小口あり"] = edge["接する物"] == "小口"
        value = {"外周_mm": _from_polygon(region), "面積_mm2": region.area, "符号": code,
                 "厚さ_mm": (thickness or {}).get("値", {}).get("厚さ_mm"), "小口あり": any(e["小口あり"] for e in border),
                 "開口の控除_mm2": None, "開口控除後の面積_mm2": None}
        rows.append(make_record(number, "6-5", "床の範囲", value, state, "線",
                                "梁・柱の面と床の外形線で囲んだ区画", job, paper=box,
                                refs=refs, edges=border, question=next((q["番号"] for q in queries if q["対象"] == number), None)))
        adopted.append(region)
    if gaps:
        number = f"{job['番号']}-S6-floor-open"
        remaining_gaps = {tuple(map(tuple, edge)) for edge in gaps}
        unresolved = [item for item in missing if tuple(map(tuple, item["辺_mm"])) in remaining_gaps]
        paper = geometry.planar.box_of([point for item in unresolved for point in item["辺_紙pt"]])
        q = _question(number, "6-5", job, "床の閉じない辺を確かめてください", "床の区画が閉じない",
                      paper=paper)
        q["不足辺"] = unresolved
        queries.append(q)
        rows.append(make_record(number, "6-5", "床の輪郭待ち", {"閉じない辺_mm": gaps, "不足辺": unresolved, "閉じる原線の候補": closures,
                                "bbox_mm": geometry.planar.box_of([point for edge in gaps for point in edge])},
                                "仮", "線", "床の区画が閉じない", job, paper=paper,
                                refs=job["頼った値"], question=q["番号"]))
    if outline is not None and (adopted or contacts):
        candidate, measured = areas(adopted)
        fields = {"外形から柱・梁を除いた面積_mm2": candidate, "区画の面積_mm2": measured}
        if cutouts:
            fields["控除した開口の範囲_mm"] = [_from_polygon(o) for o in cutouts]
        if area_before is not None and math.isclose(candidate, measured, abs_tol=geometry.EPSILON_MM):
            check = make_record(area_number, "6-5", "床の面積の検算", {**fields, "採用した原線": response["原線"]},
                                "確定", "人", "原線を追加して外形と区画の和を再照合した", job,
                                paper=repaired["見せる図"]["bbox_紙pt"],
                                refs=[*job["頼った値"], *(r["番号"] for r in rows)], question=repaired["番号"])
            check["差し替え"] = {"前の値": {**fields, **dict(zip(fields, area_before))}, "前の状態": "仮",
                                  "時刻": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            rows.append(check)
        elif not math.isclose(candidate, measured, abs_tol=geometry.EPSILON_MM):
            n = area_number
            reason = "床の区画の面積の和と、外形から柱・梁を除いた面積が合わない"
            q = _question(n, "6-5", job, "閉じていない床の区画を確かめてください", reason, paper=job["図の範囲_紙pt"])
            absent = outline.difference(unary_union([*occupied, *adopted, *cutouts]))
            q["不足する区画_mm"] = [_from_polygon(part) for part in geometry.parts(absent, "Polygon")]
            q["不足辺"] = missing
            q["受ける形"] = {"原線": "同じ区画の原線番号", "辺_紙pt": "原図の両端"}
            queries.append(q)
            for row in rows:
                if row["対象"] == "床の範囲" and row["状態"] == "確定":
                    row.update({"状態": "仮", "確かめ": "未", "理由": reason, "問いの番号": q["番号"]})
            rows.append(make_record(n, "6-5", "床の面積の検算",
                                    {**fields, "流し直し": "9-3"}, "仮", "検算", reason, job,
                                    refs=[*job["頼った値"], *(r["番号"] for r in rows)], question=q["番号"]))
    return rows, queries


def _open_floor_marks(job, outer, closed):
    """外周内に残った斜線の交差と並びを、意味が未確定の原線として残す。"""
    if outer is None:
        return []
    occupied = STRtree(closed)
    marks = []
    for number, stroke in job["線"]:
        start, end = stroke[:2], stroke[2:4]
        if stroke[5] or any(abs(a - b) <= geometry.EPSILON_MM for a, b in zip(start, end)):
            continue
        line = LineString([start, end])
        if outer.contains(line) and not len(occupied.query(line, predicate="covered_by")):
            marks.append((number, line))
    lines = [line for _, line in marks]
    tree = STRtree(lines)
    shared = defaultdict(set)
    for i, line in enumerate(lines):
        for j in tree.query(line, predicate="dwithin", distance=geometry.TOLERANCE_MM * 5):
            if j <= i:
                continue
            other = lines[j]
            intersection = line.intersection(other)
            vectors = [tuple(b - a for a, b in zip(l.coords[0], l.coords[-1])) for l in (line, other)]
            parallel = geometry.planar.difference(*(geometry.planar.angle(v) for v in vectors)) <= geometry.planar.ANGLE_TOLERANCE_DEG
            crossing = intersection.geom_type == "Point" and line.contains(intersection) and other.contains(intersection)
            if crossing or (parallel and line.disjoint(other) and abs(line.length - other.length) <= geometry.TOLERANCE_MM):
                shared[i].add(j)
                shared[j].add(i)
    result, visited = [], set()
    for i in shared:
        if i in visited:
            continue
        pending, group = [i], set()
        while pending:
            at = pending.pop()
            if at in group:
                continue
            group.add(at)
            pending.extend(shared[at] - group)
        visited.update(group)
        result.append({"記号": "閉じない×印・斜線の候補", "原線": sorted(marks[q][0] for q in group),
                       "bbox_紙pt": geometry.planar.box_of([
                           job["紙面に戻す"](point) for q in group for point in lines[q].coords]),
                       "bbox_mm": geometry.planar.box_of([point for q in group for point in lines[q].coords]),
                       "頼った値": job["頼った値"]})
    return result


def _floor_voids(job, floors, supplied, meanings, answers, *, opening_limit_mm2, judge=None):
    rows, questions = [], []
    regions = _named_contact_shapes([r for r in floors if r["対象"] == "床の範囲"])
    plan_edges = [(stroke[:2], stroke[2:4]) for _, stroke in job["線"] if not stroke[5] and stroke[:2] != stroke[2:4]]
    candidates = list(supplied)
    words = {entry["言い回し"] for entry in meanings if entry.get("状態") == "確定"
             and entry.get("意味") in ("吹抜け", "床の開口")}
    for word in job.get("原文", ()):
        text = roles.norm(word["text"])
        known_mark = text in VOID_WORDS | words
        note = bool(re.search(r"開口|吹抜|吹き抜", text) and re.search(r"記号|印", text))
        if not known_mark and not note:
            continue
        to_mm, _ = symbols._building_coordinates(job["土台"])
        center = to_mm(tables._centre(word))
        point = Point(center)
        closed_marks = [region for item in supplied if item.get("意味") == "床の開口"
                        and (region := geometry.polygon_of(item.get("外周_mm"))) is not None and region.covers(point)]
        closes, _ = geometry.polygonize_edges(plan_edges) if not closed_marks else (closed_marks, None)
        near = [region for region in closes if region.covers(point)]
        isolated = [region for region in near if any(p.covers(region) and not p.equals(region) for _, p in regions)]
        candidates.append({"記号": text, "原文": word["text"] if note else None,
                           "外周_mm": _from_polygon(isolated[0]) if len(isolated) == 1 else None,
                           "bbox_紙pt": word["bbox"], "頼った値": job["頼った値"]})
    distinct = defaultdict(list)
    for i, evidence in enumerate(candidates, 1):
        number = f"{job['番号']}-S6-floor-void-{i}"
        polygon = geometry.polygon_of(evidence.get("外周_mm"))
        owners = [(name, p) for name, p in regions
                  if polygon is not None and Polygon(p.exterior).covers(polygon)]
        known = evidence.get("記号") in VOID_WORDS | words or evidence.get("意味") == "床の開口"
        paper = evidence.get("bbox_紙pt")
        refs = [*evidence.get("頼った値", ()), *(name for name, _ in owners)]
        trace = None
        phrase = evidence.get("原文")
        if not known and phrase and paper and judge:
            from . import s2_notes

            source = {"番号": number, "頁": job.get("頁番号"), "図": job.get("図"),
                      "原文": phrase, "範囲_紙pt": paper}
            trace = s2_notes._ask("Q13", source, judge, lambda answer: s2_notes._note_check(source, answer))
        proof = {"AI の試行": trace["試行"], "AI の答え": trace["答え"]} if trace else {}
        q = None
        if not known or len(owners) != 1 or polygon is None:
            q = _question(number, "6-6", job, "床開口の記号と閉じる範囲を確かめてください",
                          "記号の意味か、開口の閉じる位置が未確定", form="I3", paper=paper,
                          options=("床の開口", "床の開口ではない"))
            if trace and trace["試行"]:
                q["前の問い"] = trace["試行"][-1]["番号"]
            if trace and not trace["理由"]:
                q["読みの候補"] = trace["答え"]["決まり"]
            q["受ける形"] = {"選んだ": "床の開口、または床の開口ではない",
                              "外周_紙pt": "閉じる辺を順に選ぶ"}
            response = answers.get(q["番号"])
            if isinstance(response, dict) and polygon is None and job.get("土台"):
                boundary = response.get("外周_紙pt")
                if (isinstance(boundary, list) and len(boundary) >= 3
                        and all(isinstance(p, (tuple, list)) and len(p) == 2
                                and all(type(v) in (int, float) and math.isfinite(v) for v in p)
                                and tables._inside(job["図の範囲_紙pt"], *p) for p in boundary)):
                    transform = symbols._building_coordinates(job["土台"])[0]
                    proposal = geometry.polygon_of([transform(point) for point in boundary])
                    if proposal is not None:
                        support = unary_union([LineString(edge) for edge in plan_edges])
                        if proposal.boundary.difference(support).length <= geometry.EPSILON_MM:
                            polygon = proposal
                            owners = [(name, p) for name, p in regions if Polygon(p.exterior).contains(polygon)]
                            refs.extend(name for name, _ in owners)
            if isinstance(response, dict) and response.get("選んだ") == "床の開口ではない":
                q.update({"状態": "閉じた", "答え": response})
                questions.append(q)
                value = {**evidence, "床": None, "対象外": True, "抜く": False, "控除する面積_mm2": None}
                row = make_record(number, "6-6", "床の開口", value, "確定", "人",
                                  "床の開口ではないと確認した", job, paper=paper, refs=refs, question=q["番号"])
                rows.append({**row, **proof, "人の答え": response})
                continue
            if isinstance(response, dict) and response.get("選んだ") == "床の開口" and len(owners) == 1:
                known = True
                proof["人の答え"] = response
                q.update({"状態": "閉じた", "答え": response})
            questions.append(q)
        checked = known and len(owners) == 1 and polygon is not None
        value = {**evidence, "外周_mm": _from_polygon(polygon), "床": owners[0][0] if len(owners) == 1 else None}
        edges = []
        if checked:
            measurement = geometry.opening(polygon.area, geometry.ring_edges(polygon), owners[0][0],
                                           limit_mm2=opening_limit_mm2)
            edges = measurement.pop("辺ごとの接する物")
            value.update(measurement)
        row = make_record(number, "6-6", "床の開口", value, "確定" if checked else "仮", "線",
                                "開口の閉じる辺と内法を照合した" if checked else "開口を確認待ち",
                                job, paper=paper, refs=refs, edges=edges, question=q["番号"] if q else None)
        row.update(proof)
        if checked:
            key = (value["床"], polygon.bounds)
            duplicate = next((prior for ring, prior in distinct[key] if ring.equals(polygon)), None)
            if duplicate is not None:
                duplicate["頼った値"] = list(dict.fromkeys([*duplicate["頼った値"], *row["頼った値"]]))
                duplicate["値"].setdefault("同じ開口の根拠", []).append(
                    {"記号": evidence.get("記号"), "bbox_紙pt": paper, "問いの番号": row["問いの番号"], **proof})
                if trace:
                    duplicate["AI の試行"] = [*duplicate.get("AI の試行", ()), *trace["試行"]]
                continue
            distinct[key].append((polygon, row))
        rows.append(row)
    return rows, questions


def _joinery_checks(entry, occurrences, counts):
    conflicts = []
    for field, observed in (("幅_mm", "伏図の幅_mm"), ("高さ_mm", "断面の高さ_mm")):
        reported = entry.get(field)
        if not tables._positive_number(reported):
            continue
        for mark in occurrences:
            measured = mark.get(observed)
            if tables._positive_number(measured) and abs(measured - reported) > geometry.TOLERANCE_MM:
                conflicts.append({"欄": field, "表の値_mm": reported, "原図で測った値_mm": measured,
                                  "頁": mark.get("頁"), "bbox_紙pt": mark.get("bbox_紙pt"),
                                  "頼った値": mark.get("頼った値", [])})
    ready = not conflicts and counts[0] == counts[1] and all(
        tables._positive_number(entry.get(field)) for field in ("幅_mm", "高さ_mm")
    )
    return ready, conflicts


def _door_ledger(table, marks, walls, meanings, judge, answers, *, parts=None):
    """同じ記号について、表の一行、伏図の個数、壁の位置を結ぶ。"""
    entries_by_code, marks_by_code = defaultdict(list), defaultdict(list)
    for entry in table:
        entries_by_code[entry["記号"]].append(entry)
    for mark in marks:
        marks_by_code[mark["記号"]].append(mark)
    rows, questions, additions, count_checks = [], [], [], []
    for i, (code, counts) in enumerate(details.joinery_counts(table, marks).items(), 1):
        number = f"S6-joinery-{i}"
        entries, occurrences = entries_by_code[code], marks_by_code[code]

        def calculate():
            result = _one_joinery(number, code, counts, entries, occurrences, meanings, judge, answers)
            return result, {q["番号"] for q in result[1]}

        if parts is None:
            result, _ = calculate()
        else:
            refs = [n for item in (*entries, *occurrences) for n in item.get("頼った値", ()) if n in parts.records]
            for mark in occurrences:
                refs.extend(n for n in (mark.get("図の情報") or {}).get("頼った値", ()) if n in parts.records)
            inputs = [{**mark, "図の情報": _geometry_inputs(mark.get("図の情報") or {})} for mark in occurrences]
            result = parts.calculate(f"{number}:建具表:{code}", refs, [entries, inputs, counts, meanings], calculate)
        for group, measured in zip((rows, questions, additions, count_checks), result):
            group.extend(measured)
    return rows, questions, additions, count_checks


def _one_joinery(number, code, counts, entries, occurrences, meanings, judge, answers):
    rows, questions, additions, count_checks = [], [], [], []
    chosen = entries[0] if len(entries) == 1 else {"記号": code}
    crop = chosen.get("切り出し") or {}
    mark = occurrences[0] if occurrences else {}
    job = mark.get("図の情報") or {"頁": crop.get("頁")}
    paper = crop.get("bbox_紙pt") or mark.get("bbox_紙pt")
    kind, prefix = details.joinery_kind(chosen, meanings)
    trace, answer = [], None
    wall_crop = next((o["壁の切り出し"] for o in occurrences if o.get("壁の切り出し")), None)
    if not kind and len(entries) == 1:
        answer, trace = details.ask_joinery(number, chosen, wall_crop, counts, judge)
        kind = answer["種類"] if answer and answer["種類"] != "不明" else None
    ready, conflicts = _joinery_checks(chosen, occurrences, counts)
    ready = len(entries) == 1 and ready
    q = None
    human_kind = False
    old = None
    if not (ready and kind) or answer or chosen.get("AI の試行"):
        step = "6-8b" if ready else "6-8a"
        reason = "建具の種類を人が確かめる" if ready else "建具表の内法か、平面図の個数が一致しない"
        if not entries and kind == "窓" and not mark.get("仮の高さの根拠"):
            reason = "建具表と、窓の仮の高さを示す根拠付きの既定がない"
        kinds = ai_roles.spec("Q14")["choices"][:-1]
        proposed = list(dict.fromkeys(
            choice for choice in (answer or {}).get("読み方の候補", ()) if choice in kinds
        ))
        options = [*proposed, "どれでもない（種類を打ち込む）"] if proposed else kinds
        q = _question(number, step, job, "建具表と平面図の記号を確かめてください", reason,
                      form="I3", options=options, paper=paper)
        q["建具表の根拠"] = chosen
        q["種類の候補"] = answer
        response = answers.get(q["番号"])
        selection = (response or {}).get("選んだ") if isinstance(response, dict) else None
        if selection == "どれでもない（種類を打ち込む）":
            selection = response.get("文字")
        if not ready and len(entries) == 1 and isinstance(response, dict):
            original = response.get("根拠")
            raw = {name: response.get(name) for name in ("幅", "高さ", "個数")}
            corrected = {name: details.joinery_number(text, count=name == "個数")
                         for name, text in raw.items() if isinstance(text, str)}
            written_height = details.joinery_number(chosen.get("高さの原文") or "")
            section_heights = {o["断面の高さ_mm"] for o in occurrences
                               if tables._positive_number(o.get("断面の高さ_mm"))}
            height_matches = (corrected.get("高さ") is not None and (
                corrected["高さ"] == written_height
                or len(section_heights) == 1 and corrected["高さ"] in section_heights))
            if isinstance(raw["高さ"], str) and not height_matches:
                q["高さの原文"] = chosen.get("高さの原文")
                q["断面の高さの候補_mm"] = sorted(section_heights)
            if (height_matches and isinstance(original, dict) and original.get("頁") == crop.get("頁")
                    and original.get("bbox_紙pt") == crop.get("bbox_紙pt")
                    and original.get("記録") in chosen.get("頼った値", ())
                    and all(tables._positive_number(corrected.get(k)) for k in raw)
                    and corrected["個数"] == counts[0]):
                old = chosen
                chosen = {**chosen, "幅_mm": corrected["幅"], "高さ_mm": corrected["高さ"],
                          "個数": counts[0], **{f"{k}の原文": v for k, v in raw.items()}}
                counts = details.joinery_counts([chosen], occurrences)[code]
                ready, conflicts = _joinery_checks(chosen, occurrences, counts)
        if conflicts:
            q["内法の食い違い"] = conflicts
        if not ready:
            q.setdefault("受ける形", {}).update({"幅": "建具表の原文", "高さ": "建具表の原文",
                               "個数": "建具表の原文", "根拠": "頁、升目の位置、記録番号"})
        if ready and selection in kinds:
            kind = selection
            human_kind = True
            q.update({"状態": "閉じた", "答え": response})
        questions.append(q)
        if prefix and kind and (answer or q["状態"] == "閉じた"):
            additions.append({"種類": "建具", "言い回し": prefix, "意味": kind,
                              "状態": "確定" if q["状態"] == "閉じた" else "仮", "根拠の記録": number})
    cell_trials = chosen.get("AI の試行", ())
    dimensions_confirmed = bool(ready and (not cell_trials or human_kind))
    kind_confirmed = bool(kind and (not answer or human_kind))
    confirmed = dimensions_confirmed and kind_confirmed
    value = {
        **chosen, "種類": kind, "平面図の個数": counts[0], "建具表の個数": counts[1],
        "内法と個数の状態": "確定" if dimensions_confirmed else "仮",
        "内法の食い違い": conflicts,
        "種類の状態": "確定" if kind_confirmed else "仮" if kind else "不明",
        "寸法の候補": [{k: e.get(k) for k in ("幅_mm", "高さ_mm", "個数", "切り出し")} for e in entries],
        "平面図の根拠": [{k: o.get(k) for k in ("頁", "壁", "位置_mm", "bbox_紙pt")} for o in occurrences],
    }
    if not entries and occurrences:
        value["伏図で測った仮の幅_mm"] = mark.get("伏図の幅_mm")
        value["仮の高さ_mm"] = mark.get("仮の高さ_mm")
        value["仮の高さの根拠"] = mark.get("仮の高さの根拠")
    row = make_record(number, "6-8b" if answer else "6-8a", "建具の台帳", value,
                      "確定" if confirmed else "仮", "人" if human_kind else "AI:Q14" if answer else
                      chosen.get("出どころ", "リスト") if entries else "文字",
                      "建具の内法・種類・個数を照合した" if confirmed else "建具の内法・種類・個数を確認待ち",
                      job, paper=paper, refs=[*(o.get("壁") for o in occurrences),
                      *(n for entry in [*entries, *occurrences] for n in entry.get("頼った値", ()))],
                      question=q["番号"] if q else None)
    if old:
        row["差し替え"] = {"前の値": old, "時刻": schedules._now()}
    count_checks.append(counts[0] == counts[1])
    if trace:
        _with_trace(row, trace, "Q14", bool(answer))
    if cell_trials:
        row["AI の試行"] = [*cell_trials, *row.get("AI の試行", ())]
        row["AI の答え"] = [trial["答え"] for trial in row["AI の試行"]]
    rows.append(row)
    return rows, questions, additions, count_checks

def _opening_scope(mark, walls, by_wall, answer):
    wall = by_wall.get(mark.get("壁"))
    position = (wall or {}).get("根拠の位置") or {}
    job = mark.get("図の情報") or {**(wall or {}).get("値", {}), "頁": position.get("頁")}
    scoped = _scoped(walls, job) if any(job.get(k) is not None for k in ("棟", "図", "床の階")) else []
    selected = by_wall.get(answer.get("壁")) if isinstance(answer.get("壁"), str) else None
    return job, scoped, selected if selected in scoped else wall if wall in scoped else None


def _wall_openings(ledger, marks, walls, *, opening_limit_mm2, answers=None, numbers=None):
    by_code = {row["値"]["記号"]: row for row in ledger}
    by_wall = {row["番号"]: row for row in walls}
    rows, queries, candidates = [], [], defaultdict(list)
    answers = answers or {}
    for i, mark in zip(numbers if numbers is not None else range(1, len(marks) + 1), marks):
        code = mark["記号"]
        number = f"S6-wall-opening-{i}"
        answer = answers.get(f"Q-{number}")
        answer = answer if isinstance(answer, dict) else {}
        job, scoped, wall = _opening_scope(mark, walls, by_wall, answer)
        entry = by_code.get(code)
        value = entry["値"] if entry else {}
        known = (wall and wall["状態"] == "確定" and entry and entry["状態"] == "確定"
                 and value["種類"] != "壁の開口ではない（家具・間仕切り など）")
        excluded = entry and entry["状態"] == "確定" and value["種類"] == "壁の開口ではない（家具・間仕切り など）"
        width, height = value.get("幅_mm"), value.get("高さ_mm")
        # 見付座標は壁の長手と、その階の床からの高さの mm。平面は別の欄で残す。
        observed_wall = bool(wall and wall["番号"] == mark.get("壁"))
        start = mark.get("壁の端からの距離_mm") if observed_wall else None
        base = mark.get("床からの開口下端_mm") if observed_wall else None
        if base is None and value.get("種類") in ("ドア・出入口", "シャッター・大きな出入口"):
            base = wall["値"].get("下端_mm") if wall else None
        evidence = answer.get("位置の根拠")
        original_outline = mark.get("開口輪郭の根拠") or {}
        contour = geometry.polygon_of(original_outline.get("輪郭_mm"))
        outline_wall = original_outline.get("壁") or mark.get("壁")
        verified = (wall and outline_wall == wall["番号"] and
                    isinstance(evidence, dict) and original_outline.get("記録") and
                    original_outline.get("bbox_紙pt") and contour is not None and
                    evidence.get("図") == job.get("図") and
                    all(evidence.get(k) == original_outline.get(k) for k in ("図", "記録", "bbox_紙pt")))
        if verified:
            x0, y0, x1, y1 = contour.bounds
            proposed = (answer.get("壁の端からの距離_mm"), answer.get("床からの開口下端_mm"), width, height)
            verified = all(type(n) in (int, float) and math.isfinite(n) for n in proposed) and all(
                math.isclose(a, b, rel_tol=0, abs_tol=geometry.EPSILON_MM)
                for a, b in zip(proposed, (x0, y0, x1 - x0, y1 - y0))
            )
            if verified:
                start, base = x0, y0
        wall_value = wall["値"] if wall else {}
        length, low, high = (wall_value.get(key) for key in ("長さ_mm", "下端_mm", "上端_mm"))
        position_known = (
            all(type(n) in (int, float) and math.isfinite(n) for n in (start, base, length, low, high, width, height))
            and width > 0 and height > 0 and 0 <= start <= start + width <= length
            and low <= base <= base + height <= high
        )
        if observed_wall and contour is not None and position_known:
            x0, y0, x1, y1 = contour.bounds
            # 伏図の枠で確かめられるのは長手の位置・幅と下端。高さには確定した建具台帳を使う。
            contour_height = height if original_outline.get("高さは仮") else y1 - y0
            position_known = all(math.isclose(entered, measured, rel_tol=0, abs_tol=geometry.EPSILON_MM)
                                 for entered, measured in zip((start, base, width, height),
                                                              (x0, y0, x1 - x0, contour_height)))
        for interval in wall_value.get("高さの区間", ()):
            if (position_known and start < interval["終点_mm"] and start + width > interval["始点_mm"]
                    and (interval["上端_mm"] is None or base + height > interval["上端_mm"])):
                position_known = False
        output = {"記号": code, "壁": wall["番号"] if wall else None, "位置_mm": mark.get("位置_mm"),
                  "候補の壁": [r["番号"] for r in scoped] if not wall and not excluded else [],
                  "床からの開口下端_mm": base, "壁の端からの距離_mm": start,
                  "控除する面積_mm2": None, "抜く": None}
        if position_known and (verified or observed_wall and contour is not None):
            output["位置の根拠"] = original_outline
        edges = []
        if known and position_known:
            ring = [(start, base), (start + width, base), (start + width, base + height), (start, base + height)]
            measurement = details.wall_opening(value, ring, limit_mm2=opening_limit_mm2)
            edges = measurement.pop("辺ごとの接する物")
            for edge in edges:
                edge["座標"] = "壁に沿った距離と、階の床からの高さ_mm"
                edge["接する物"] = wall["番号"]
            output.update({**measurement, "幅_mm": width, "高さ_mm": height})
            if rails := wall_value.get("線の端_mm"):
                output["bbox_mm"] = geometry.planar.box_of([
                    LineString(rail).interpolate(distance).coords[0]
                    for rail in rails for distance in (start, start + width)
                ])
            candidates[wall["番号"]].append((len(rows), Polygon(ring)))
        elif excluded:
            output.update({"控除する面積_mm2": 0, "抜く": False, "対象外": True})
        complete = bool(excluded or known and position_known)
        q = None
        if not complete:
            q = _question(number, "6-8", job, "この開口の内法と壁の位置を確認してください",
                          "壁・建具の内法または開口の上下位置を確認待ち", paper=mark.get("bbox_紙pt"), form="I1")
            queries.append(q)
            q["受ける形"] = {"壁": "候補の壁の記録番号", "壁の端からの距離_mm": "mm",
                              "床からの開口下端_mm": "mm", "位置の根拠": "原図の開口輪郭の記録・図・紙の位置"}
            if original_outline:
                q["開口輪郭の根拠"] = original_outline
            if answer and not verified:
                q["受けなかった答え"] = "原図の開口輪郭の根拠または内法が合わない"
            output["仮の扱い"] = "壁から抜かない"
        elif verified:
            q = _question(number, "6-8", job, "開口の位置を確かめる", "内法が壁に収まる", form="I1")
            q.update({"状態": "閉じた", "答え": answer})
            queries.append(q)
        rows.append(make_record(number, "6-8", "壁の開口", output, "確定" if complete else "仮",
                                "リスト" if entry else "文字", "建具の根拠を壁に結んだ" if complete else
                                "開口を確かめるまで控除を保留", job, paper=mark.get("bbox_紙pt"),
                                refs=[wall["番号"] if wall else None, entry["番号"] if entry else None,
                                      *mark.get("頼った値", ()), evidence["記録"] if verified else None],
                                edges=edges, question=q["番号"] if q else None))
    for group in candidates.values():
        boxes = [box for _, box in group]
        if len(boxes) < 2:
            continue
        tree = STRtree(boxes)
        overlapping = {i for i, box in enumerate(boxes)
                       if any(j != i and box.intersection(boxes[j]).area > 0 for j in tree.query(box))}
        for i in sorted(overlapping):
            row = rows[group[i][0]]
            reason = "同じ壁で開口の内法が重なる"
            q = next((q for q in queries if q["番号"] == row["問いの番号"]), None)
            if q is None:
                q = _question(row["番号"], "6-8", row["値"], "開口の位置を確かめてください", reason, form="I1",
                              paper=_paper(row))
                queries.append(q)
            q.update({"状態": "開いている", "理由": reason})
            row.update({"状態": "仮", "確かめ": "未", "理由": reason, "問いの番号": q["番号"],
                        "辺ごとの接する物": []})
            row["値"].update({"控除する面積_mm2": None, "抜く": None, "仮の扱い": "壁から抜かない"})
    return rows, queries


def _wall_opening_parts(ledger, marks, walls, answers, parts, limit):
    if parts is None:
        rows, questions = _wall_openings(ledger, marks, walls, opening_limit_mm2=limit, answers=answers)
        _net_openings(walls, rows, "壁", "両面の外形の面積_mm2", "開口控除後の両面の面積_mm2")
        return rows, questions

    by_wall = {r["番号"]: r for r in walls}
    by_code = {r["値"]["記号"]: r for r in ledger}
    parts.records.update((r["番号"], r) for r in [*walls, *ledger])
    groups = defaultdict(list)
    for i, mark in enumerate(marks, 1):
        answer = answers.get(f"Q-S6-wall-opening-{i}")
        answer = answer if isinstance(answer, dict) else {}
        job, scoped, wall = _opening_scope(mark, walls, by_wall, answer)
        candidates = [wall] if wall else scoped
        group = ("壁", wall["番号"]) if wall else ("候補", *_key(job))
        groups[group].append((i, mark, candidates, answer))

    rows, questions = [], []
    for group, entries in groups.items():
        numbers, observations, candidates, submitted = zip(*entries)
        candidates = list({r["番号"]: r for scope in candidates for r in scope}.values())
        joinery = list({mark["記号"]: by_code[mark["記号"]] for mark in observations if mark["記号"] in by_code}.values())
        inputs = [{**mark, **({"図の情報": _geometry_inputs(mark["図の情報"])} if mark.get("図の情報") else {})}
                  for mark in observations]
        batch, issues = _calculate_geometry(
            parts, f"建具の位置:{group}", [r["番号"] for r in [*candidates, *joinery]],
            [numbers, inputs, submitted, limit],
            lambda: _wall_openings(joinery, observations, candidates, opening_limit_mm2=limit,
                                   answers=answers, numbers=numbers),
        )
        rows.extend(zip(numbers, batch))
        questions.extend(issues)
    ordered = [r for _, r in sorted(rows)]
    query_by_number = {q["番号"]: q for q in questions}
    questions = [query_by_number[r["問いの番号"]] for r in ordered if r["問いの番号"] in query_by_number]

    by_owner = defaultdict(list)
    for row in ordered:
        value = row["値"]
        if not value.get("対象外"):
            for number in [value["壁"]] if value.get("壁") else value["候補の壁"]:
                by_owner[number].append(row)
    parts.records.update((r["番号"], r) for r in ordered)
    for index, owner in enumerate(walls):
        openings = by_owner[owner["番号"]]
        def measure():
            fresh = {**owner, "値": dict(owner["値"])}
            _net_openings([fresh], openings, "壁", "両面の外形の面積_mm2", "開口控除後の両面の面積_mm2")
            return fresh, []
        walls[index], _ = _calculate_geometry(
            parts, f"{owner['番号']}:開口の控除", [owner["番号"], *(r["番号"] for r in openings)],
            [], measure,
        )
    return ordered, questions


def _net_openings(owners, openings, key, gross, net):
    by_owner = defaultdict(list)
    for opening in openings:
        value = opening["値"]
        if value.get("対象外"):
            continue
        if value.get(key):
            by_owner[value[key]].append(opening)
        elif key == "壁":
            for candidate in value.get("候補の壁", ()):
                by_owner[candidate].append(opening)
    for owner in owners:
        value = owner["値"]
        if value.get(gross) is None:
            continue
        candidates = by_owner[owner["番号"]]
        valid = [opening for opening in candidates if opening["状態"] == "確定"]
        deduction = sum(opening["値"]["控除する面積_mm2"] for opening in valid)
        quantity = value[gross]
        value.pop("開口_mm", None)
        value.pop("開口の根拠", None)
        if len(valid) == len(candidates) and deduction <= quantity:
            value.update({"開口の控除_mm2": deduction, net: quantity - deduction})
            sizes = [_opening_size(opening["値"], key) for opening in valid]
            if all(size is not None for size in sizes):
                value["開口_mm"] = sizes
                value["開口の根拠"] = [owner["番号"], *(entry["番号"] for entry in valid)]
        else:
            value.update({"開口の控除候補_mm2": deduction, net: None})
            owner.update({"状態": "仮", "確かめ": "未", "理由": "開口が未確認か、開口面積が外形を超える"})
        # The openings already refer to the body. Keep the quantification links separate from the shape graph.
        owner["値"]["開口の記録"] = [opening["番号"] for opening in candidates]


def _opening_size(value, key):
    if key == "壁":
        width, height = value.get("幅_mm"), value.get("高さ_mm")
    else:
        polygon = geometry.polygon_of(value.get("外周_mm"))
        if polygon is None or not polygon.equals(polygon.envelope):
            return None
        x0, y0, x1, y1 = polygon.bounds
        width, height = x1 - x0, y1 - y0
    return [width, height] if all(tables._positive_number(n) for n in (width, height)) else None


def manual_proof(step, location, routes, response):
    return {"場所": location, "手": step,
            "試した道": [what if isinstance(what, dict) else {"道": name, "足りない物": what}
                        for name, what in zip(("通常", "代替", "最後"), routes)],
            "問いと答え": response}


def _misc_rows(job, evidence, crop_image, answers, *, tolerance):
    rows, queries = [], []
    for i, source in enumerate(evidence, 1):
        kind = source.get("種類")
        step = "6-9" if kind == "階段" else "6-9b" if kind == "地盤面" else "6-9a"
        number = f"{job['番号']}-S6-detail-{i}"
        paper = source.get("bbox_紙pt")
        refs = [*job["頼った値"], *source.get("頼った値", ())]
        value = dict(source)
        edges = source.get("辺ごとの接する物", [])
        q, proof = None, None
        type_question = None
        state, reason, origin = "確定", "図面の寸法と接続を照合した", "線"
        if step == "6-9":
            count = source.get("段数")
            rise = source.get("蹴上_mm")
            tread = source.get("踏面_mm")
            height = source.get("床の差_mm")
            length = source.get("平面の長さ_mm")
            if not count and source.get("平面の段線の数") and tables._positive_number(height):
                count = source["平面の段線の数"]
                rise = height / count
                tread = length / count if tables._positive_number(length) else None
                state, reason = "仮", "詳細図がなく、平面の段の線と床の差で仮に測った"
            measured = details.stair_faces(count, tread, rise, source.get("幅_mm"), height, length,
                                           source.get("側面の接続") or {}, waist_mm=source.get("ささらの腰厚_mm"),
                                           tolerance=tolerance)
            if measured:
                value.update(measured)
                if not measured["寸法の照合"] or measured["面積_mm2"]["ささら"] is None or not source.get("詳細の記録"):
                    state, reason = "仮", "階段の段数・寸法または側面の接続を確認待ち"
            else:
                reason = "段数・蹴上・踏面・幅を、詳細図と平面図から決められない"
        elif step == "6-9a":
            if kind == _UNCLASSIFIED_SMALL:
                type_question = _question(number, step, job, "この外形の種類を確かめてください",
                                          "伏図の外形に対応する名称が無い", form="I3", paper=paper, options=SMALL_WORDS)
                response = answers.get(type_question["番号"])
                if isinstance(response, dict) and response.get("選んだ") in type_question["候補"]:
                    kind = response["選んだ"]
                    type_question.update({"状態": "閉じた", "答え": response})
                    queries.append(type_question)
                    candidates = [detail for detail in source.get("断面の候補", ()) if detail.get("断面の種類") == kind]
                    value.update(candidates[0] if len(candidates) == 1 else {})
                    value["種類"] = kind
                    origin = "人"
            measured = details.small_part(value.get("断面の辺"), value.get("長さ_mm"), value.get("断面の記録"))
            if measured:
                value.update(measured)
                refs.append(value["断面の記録"])
            else:
                reason = "小物の断面または伏図の長さが足りない"
        else:
            measured = None
            answer, reason = details.ground_face(source.get("部材の種類"), source.get("面"), source.get("接する物"),
                                                 note=source.get("注記"), adjacent=source.get("隣地が近い"),
                                                 slope=source.get("勾配"))
            value.update({"型枠あり": answer, "出どころ": reason})
            treatment = source.get("注記") if reason == "注記" else None
            origin = reason
            if answer is None:
                state = "仮"
            if answer is None:
                q = _question(number, step, job, "この地盤に接する面に型枠を使いますか", reason, form="I3",
                              options=("型枠あり", "型枠なし", "捨て型枠"), paper=paper)
                response = answers.get(q["番号"])
                if isinstance(response, dict) and response.get("選んだ") in q["候補"]:
                    value.update({"型枠あり": response["選んだ"] != "型枠なし", "出どころ": "人"})
                    treatment = response["選んだ"]
                    state, origin = "確定", "人"
                    q.update({"状態": "閉じた", "答え": response})
            if value["型枠あり"] is not None:
                value["型枠の扱い"] = treatment or ("型枠あり" if value["型枠あり"] else "型枠なし")
                edges = [{**edge, "型枠の扱い": value["型枠の扱い"]} for edge in edges]
        if kind == _UNCLASSIFIED_SMALL:
            q = type_question
            state = "仮"
        elif step != "6-9b" and measured is None:
            q = _question(f"{number}-measure" if type_question else number, step, job, "詳細図の寸法か手拾いの根拠を入力してください", reason,
                          form="I7", paper=paper, fields={"数量": "数", "単位": "単位", "根拠": "図番と計算式"})
            image = crop_image(job["頁番号"], paper) if crop_image and paper else None
            placement = source.get("通り")
            response = answers.get(q["番号"])
            if manual_quantity.png_crop(image) and placement and kind:
                location = {"図番": job["頁"], "切り出し画像": image, "通り": placement}
                directions = (
                    {"道": "通常", "資料": [source.get("詳細の位置") or {"参照した図": "当該部材の詳細図",
                                "符号": source.get("原文"), "該当": source.get("詳細の記録")}],
                     "足りない物": "階段の詳細寸法" if step == "6-9" else "断面の各面寸法"},
                    {"道": "代替", "資料": [source.get("調べた伏図") or {"図番": job["頁"], "bbox_紙pt": paper}],
                     "足りない物": (["伏図の長さ"] if not source.get("長さ_mm") else []) + ["断面の根拠"]},
                    {"道": "最後", "資料": [location], "足りない物": "手拾いの数量と計算式"},
                )
                proof = manual_proof(step, location, directions, {"番号": q["番号"], "答え": response})
                state = "手拾い"
                evidence = response.get("根拠") if isinstance(response, dict) else None
                if isinstance(evidence, dict) and evidence.get("図番") == job["頁"] and response.get("単位") in ("本", "mm", "㎡", "m³") and (
                    manual_quantity.matches(evidence.get("計算式"), response.get("数量"))
                ):
                    value["手拾い"] = response
                    q.update({"状態": "閉じた", "答え": response})
            else:
                state = "仮"
                value["不足した証明"] = [k for k, v in (("切り出し画像", image), ("通り", placement), ("種類", kind)) if not v]
        if state == "仮" and q is None:
            q = _question(number, step, job, "部材の詳細図、寸法と接続を確かめてください", reason, form="I1", paper=paper)
        if q:
            queries.append(q)
        row = make_record(number, step, "地盤に接する面" if step == "6-9b" else "階段の形" if step == "6-9" else "小物の形",
                          value, state, origin, reason, job, paper=paper, refs=refs, edges=edges,
                          question=(q or type_question or {}).get("番号"))
        if proof:
            row["手拾いの証明"] = proof
        rows.append(row)
    return rows, queries


def _contact_inventory_complete(row):
    edges = row.get("辺ごとの接する物") or []
    if not edges:
        return False
    polygon = geometry.polygon_of(row["値"].get("外周_mm"))
    if polygon is not None:
        for face in ("上端", "下端"):
            horizontal = [LineString(e["辺"]) for e in edges if e.get("辺") and e.get("面") == face]
            if not horizontal or polygon.boundary.difference(unary_union(horizontal)).length > geometry.EPSILON_MM:
                return False
        planar_edges = [LineString(e["辺"]) for e in edges if e.get("辺") and str(e.get("面", "")).startswith("側面")]
        if not planar_edges or polygon.boundary.difference(unary_union(planar_edges)).length > geometry.EPSILON_MM:
            return False
    return all(edge.get("辺") for edge in edges)


def _contact_pass(row, allowed):
    return _contact_inventory_complete(row) and all(
        edge.get("接する物") in allowed for edge in row["辺ごとの接する物"]
    )


def exit_gate(measurements, records, questions, upstream, *, pending=None, ai_count=0,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    short, bad = Counter(pending or {}), Counter(upstream)
    metrics = {name: [sum(result is True for result in measurements[name]), len(measurements[name])] for name in METRICS}
    measured = {row["番号"]: row for row in records
                if row["手"] != "6-門" and not row.get("仮置き")}
    success = sum(row["状態"] == "確定" for row in measured.values())
    count = len(measured)
    if count and success / count < min_ratio:
        short["部材・建具の記録が未確定"] += count - success
    missing = {
        LENGTH: "線の長さの照合が未確定", CONTACT: "面の辺の接続が未確定", JOINERY: "建具の個数の照合が未確定",
    }
    for name, (n, total) in metrics.items():
        if not total:
            short[f"{name}の測定対象なし"] += 1
        elif n / total < min_ratio:
            short[missing[name]] += total - n
    manual = [row for row in records if row["状態"] == "手拾い"]
    assumptions = sum(row["状態"] in ("仮", "不明") for row in records)
    open_count = sum(q["状態"] in ("開いている", "直す待ち") for q in questions)
    if assumptions + open_count + len(manual) > max_open:
        short["仮・確認待ち・手拾い"] += assumptions + open_count + len(manual)
    if any(not all((row.get("手拾いの証明") or {}).get(k) for k in intake.HAND_PICK_PROOF) for row in manual):
        bad["手拾いの証明に不足がある"] += 1
    gate = {**gates.outcome(bad, short), **metrics, "決まった割合": success / count if count else 0,
            "決まった": success, "全部": count,
            "AI に聞いた回数": ai_count, "手拾い": len(manual), "仮": assumptions, "開いた問い": open_count}
    gate["管理の問い"] = gates.management_question("Q-S6-gate", "S6", "部材の形", gate)
    return gate


def _contact_inventory(rows, allowed):
    checks = []
    for row in rows:
        complete = _contact_inventory_complete(row)
        checked = complete and all(edge.get("接する物") in allowed for edge in row["辺ごとの接する物"])
        value = row["値"]
        value["辺の一覧を確認"] = bool(
            complete and row["状態"] == "確定"
            and geometry.polygon_of(value.get("外周_mm")) is not None
            and not value.get("穴_mm")
            and (not value.get("開口の記録") or "開口_mm" in value)
        )
        contacts = {edge["接する物"] for edge in row["辺ごとの接する物"]} if checked else set()
        if checked and value["辺の一覧を確認"] and "地盤" not in contacts:
            value["接続部材の記録"] = sorted(contacts - {"小口", row["番号"]})
            value["接続の根拠"] = [row["番号"]]
        elif value.get("接続の根拠") == [row["番号"]]:
            value.pop("接続部材の記録", None)
            value.pop("接続の根拠")
        checks.append(checked)
    return checks


def _review_number_matches(reported, stored):
    if type(stored) not in (int, float) or not math.isfinite(stored):
        return False
    text = roles.norm(str(reported))
    if not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", text):
        return False
    return Decimal(text.replace(",", "")) == Decimal(str(stored))


def _review_geometry(issue, record, evidence):
    if not record:
        return None
    value = record["値"]
    target = issue["合わない相手"]
    if target in ("床の区画の面積", "区画の面積_mm2") and record["対象"] == "床の面積の検算":
        zones = [evidence[n] for n in record["頼った値"]
                 if n in evidence and evidence[n]["対象"] == "床の範囲"]
        polygons = [geometry.polygon_of(row["値"].get("外周_mm")) for row in zones]
        original = value.get("区画の面積_mm2")
        if polygons and all(p is not None for p in polygons) and _review_number_matches(issue["数字"], original):
            cutouts = [geometry.polygon_of(points) for points in value.get("控除した開口の範囲_mm", ())]
            if any(p is None for p in cutouts):
                return None
            measured = unary_union(polygons).difference(unary_union(cutouts)).area
            if not math.isclose(original, measured, abs_tol=geometry.EPSILON_MM):
                return {"測り直した値": measured, "元の値": original, "検算の根拠": [row["番号"] for row in zones]}
    if target in ("辺の接続", "辺の数") and issue["数字"] is not None:
        edges = record["辺ごとの接する物"]
        if not _review_number_matches(issue["数字"], len(edges)):
            return None
        unsupported = []
        for edge in edges:
            partner = edge.get("接する物")
            if partner in (None, "地盤", "捨てコンクリート", "小口", "不明"):
                continue
            peer = evidence.get(partner)
            polygon = geometry.polygon_of(peer["値"].get("外周_mm")) if peer and peer["状態"] == "確定" else None
            if polygon is not None and edge.get("辺") and LineString(edge["辺"]).distance(polygon) > geometry.TOLERANCE_MM:
                unsupported.append({"辺_mm": edge["辺"], "相手": partner})
        if unsupported:
            return {"測り直した値": len(edges) - len(unsupported), "元の値": len(edges),
                    "接していない辺": unsupported, "検算の根拠": [item["相手"] for item in unsupported]}
    return None


def _shape_review_facts(records, evidence):
    """表の数字と、文字・輪郭・接続から独立に確かめられる値を対応づける。"""
    facts = []

    def add(row, targets, reported, calculated, reference, tolerance, **proof):
        for target in targets:
            facts.append({"行": row["番号"], "合わない相手": target, "数字": str(reported),
                          "計算値": calculated, "照合値": reference, "許容差": tolerance, **proof})

    for row in records:
        value = row["値"]
        raw, measured = value.get("寸法の文字_mm"), value.get("長さ_mm")
        if all(type(n) in (int, float) and math.isfinite(n) for n in (raw, measured)):
            for reported in dict.fromkeys((raw, measured)):
                add(row, ("寸法の文字", "線の長さ"), reported, measured, raw, geometry.TOLERANCE_MM)
        width = value.get("幅_mm")
        if value.get("種類") == "柱" and tables._positive_number(width):
            polygon = geometry.polygon_of(value.get("外周_mm"))
            if polygon is not None:
                edges = geometry.ring_edges(polygon.minimum_rotated_rectangle)
                nearest = min((LineString(edge).length for edge in edges), key=lambda n: abs(n - width))
                add(row, ("柱の輪郭の幅",), width, nearest, width, geometry.TOLERANCE_MM)
        comparisons = []
        if row["対象"] == "床の面積の検算" and value.get("区画の面積_mm2") is not None:
            comparisons.append((("床の区画の面積", "区画の面積_mm2"), value["区画の面積_mm2"], geometry.EPSILON_MM))
        if row["辺ごとの接する物"]:
            comparisons.append((("辺の接続", "辺の数"), len(row["辺ごとの接する物"]), 0))
        for targets, reported, tolerance in comparisons:
            proof = _review_geometry({"数字": str(reported), "合わない相手": targets[0]}, row, evidence)
            if proof:
                add(row, targets, reported, proof["測り直した値"], proof["元の値"], tolerance, **proof)
    return facts


def _review(reviewer, records, gate, questions, answers, *, prior_records=()):
    if not reviewer:
        return None, 0
    spec = ai_roles.spec("Q12")
    table = [{
        "行": row["番号"], "手": row["手"], "状態": row["状態"], "根拠": row["頼った値"],
        "値": {key: value for key, value in row["値"].items()
               if isinstance(value, (int, float, bool)) and (key.endswith(("_mm", "_mm2")) or key.endswith("個数"))},
        "辺の数": len(row["辺ごとの接する物"]),
    } for row in records]
    from .question_receipt import review_findings

    by_number = {row["番号"]: row for row in records}
    evidence = {**{row["番号"]: row for row in prior_records}, **by_number}
    facts = _shape_review_facts(records, evidence)
    request = {"型": "Q12", "番号": "Q12-S6", "役": spec["role"],
               "問い": spec["prompt"].replace("{段の名前}", "部材の形"), "表": table, "門の数": gate, "検算": facts}
    reply, attempts = gates.review_attempts(reviewer, request)
    findings = getattr(reply, "findings", None)
    if findings is None:
        findings = review_findings("S6", reply, facts)
    proofs = {(fact["行"], fact["合わない相手"], fact["数字"]): fact for fact in facts}
    issues, review_questions = [], []
    for i, finding in enumerate(findings, 1):
        issue, verdict = finding["指摘"], finding["確かめ"]
        source = by_number.get(issue["行"])
        if verdict != "未":
            fact = finding["検算"] or {}
            full = proofs.get((issue["行"], issue["合わない相手"], fact.get("数字")), fact)
            issues.append({**issue, "確かめ": verdict, "検算": fact,
                           "根拠": source["頼った値"] if source else [],
                           **{k: full[k] for k in ("測り直した値", "元の値", "検算の根拠", "接していない辺") if k in full},
                           "上流がずれる": bool(verdict == "通った" and source and source["状態"] == "確定")})
            continue
        number = f"S6-review-{i}"
        q = _question(number, "6-門", {}, "審査の指摘と根拠を確かめてください",
                      "元の記録から指摘を独立に確かめられない", form="I6", options=gates.I6_CHOICES,
                      fields={"選んだ": list(gates.I6_CHOICES), "理由": "空でない理由"},
                      paper=_paper(source) if source else None)
        q["対象の記録"] = issue["行"]
        q["頼った値"] = [issue["行"], *source["頼った値"]] if source else []
        review_questions.append(q)
        issues.append({**issue, "確かめ": "未", "問いの番号": q["番号"]})
    failure = reply.get("失敗")
    failure_question = None
    if failure:
        failure_question = gates.review_failure_question(request["番号"], "S6", "6-門", "部材の形", failure)
        review_questions.append(failure_question)
    for q in review_questions:
        gates.take_review_answer(q, answers)
    open_count = gates.count_pending_reviews(review_questions)
    state = "不明" if failure else "仮" if open_count else "確定"
    row = make_record("S6-review", "6-門", "部材形状の審査", {"指摘": issues},
                      state, "AI:Q12", failure or "審査の指摘を独立に確かめた", {}, refs=by_number,
                      question=failure_question["番号"] if failure_question else None)
    row.update({"AI の答え": attempts[-1], "AI の試行": attempts,
                "AI の問い": {"番号": request["番号"], "型": "Q12", "状態": "人の確認待ち" if open_count else "閉じた"}})
    questions.extend(review_questions)
    return row, sum(max(0, response.get("送信回数", 1)) for response in attempts)


def _compare_shelves(shelves, records, questions, answers):
    carry = []
    for row in shelves:
        shelf = row.get("仮置き") or {}
        first = shelf.get("最初の読み")
        if not re.match(r"^(?:S6 )?6-", str(shelf.get("使う段の手") or "")) or not isinstance(first, dict):
            carry.append(row)
            continue
        matches = [r for r in records if _key(r["値"]) == _key(first)
                   and first.get("符号") and r["値"].get("符号") == first["符号"]]
        fields = set(first) & {"幅_mm", "厚さ_mm", "長さ_mm", "外周_mm"}
        matched = len(matches) == 1 and fields and all(first[k] == matches[0]["値"].get(k) for k in fields)
        different = bool(matched and row["根拠の位置"]["頁"] != matches[0]["根拠の位置"]["頁"])
        adopted = bool(different and matches[0]["状態"] == "確定" and matches[0].get("手"))
        copy = {**shelf, "後の読み": [{"記録": r["番号"], **{k: r["値"].get(k) for k in fields}} for r in matches],
                "出どころが別か": different, "行き先": "後回し（S6 の照合）", "使用先の記録": []}
        if adopted:
            candidate = matches[0]
            candidate["頼った値"] = list(dict.fromkeys([*candidate["頼った値"], row["番号"]]))
            copy.update({"行き先": "数量に使った（形の寸法を原図と再照合）", "使用先の記録": [candidate["番号"]]})
        elif matched and not different and matches[0]["状態"] == "確定":
            copy["行き先"] = "参考として残した（同じ図で同じ寸法を読み直した）"
        carry.append({**row, "仮置き": copy})
        if not matched and matches:
            reason = "棚の最初の読みと部材形状が食い違う"
            q = _question(f"{row['番号']}-S6", "6-10", {}, "棚と図面の両方を確かめてください", reason, form="I3")
            q.update({"最初の読み": first, "後の読み": copy["後の読み"]})
            submitted = answers.get(q["番号"])
            for candidate in matches:
                scope = candidate["値"]
                if (len(matches) == 1 and fields and candidate["状態"] == "確定" and isinstance(submitted, dict)
                        and submitted.get("選んだ") == candidate["番号"]
                        and submitted.get("確認した値") == {k: scope.get(k) for k in fields}
                        and submitted.get("根拠の記録") in candidate["頼った値"]
                        and submitted.get("根拠の位置") and submitted["根拠の位置"] in (
                            scope.get("断面の根拠の位置"), candidate["根拠の位置"])):
                    q.update({"状態": "閉じた", "答え": submitted})
                    candidate.update({"出どころ": "人", "問いの番号": q["番号"],
                                      "差し替え": {"前の値": first, "時刻": schedules._now()}})
                    copy.update({"行き先": "参考として残した（人が原図の形を確かめ、棚の値を採らなかった）",
                                 "人の確認": q["番号"], "確認した記録": candidate["番号"]})
                else:
                    candidate.update({"状態": "仮", "確かめ": "未", "理由": reason, "問いの番号": q["番号"]})
                candidate["頼った値"] = list(dict.fromkeys([*candidate["頼った値"], row["番号"]]))
            questions.append(q)
    return carry


def reapply_shelf(original, source):
    """形の手に棚を戻し、図・符号・寸法をもう一度照合する。"""
    if source.get("段") != "S6" or source.get("状態") != "確定":
        return None
    shelf = {**original, "仮置き": {**original["仮置き"], "使う段の手": source["手"]}}
    candidate = {**source, "頼った値": list(source["頼った値"])}
    questions = []
    carried, = _compare_shelves([shelf], [candidate], questions, {})
    if not questions and carried["仮置き"]["使用先の記録"]:
        return {**carried, "再照合した部材": candidate}
    return None


def _later_height_evidence(job):
    rows = []
    for i, word in enumerate(job.get("原文", ())):
        text = roles.norm(word["text"])
        if "下がり床" not in text and "床段差" not in text and "スラブ段差" not in text:
            continue
        row = intake.shelf_record(f"{job['番号']}-S6-later-{i}", "下がり床・床段差",
                                  {"原文": word["text"], "図": job["図"], "階識別子": levels.floor_identifier(job["床の階"])},
                                  "S6 6-6", "7-4", "床高さの手で読み直す", "平面図の段差の原文を残した",
                                  job["頁"], word["bbox"], job["頼った値"], source="文字")
        row.update({"段": "S6", "手": "6-6"})
        rows.append(row)
    return rows


def _pending_floor_marks(source_rows, measured, job_for):
    rows, questions = [], []
    for source in source_rows:
        value = source["値"]
        if value.get("種類") != "スラブ":
            continue
        position = value.get("位置_mm")
        if position and any(
            _key(row["値"]) == _key(value) and row["値"].get("符号") == value.get("符号")
            and (shape := geometry.polygon_of(row["値"].get("外周_mm"))) is not None
            and shape.covers(Point(position)) for row in measured
        ):
            continue
        job = job_for(source)
        number = f"{source['番号']}-S6-floor"
        reason = "床の符号に対応する閉じた区画が未確定"
        q = None
        if job.get("土台"):
            q = _question(number, "6-5", job, "この符号が付く床の外形を確かめてください", reason,
                          paper=_paper(source), form="I2")
            questions.append(q)
        rows.append(make_record(number, "6-5", "床の輪郭待ち", value, "仮", "文字", reason, job,
                                paper=_paper(source), refs=[source["番号"], *source.get("頼った値", ())],
                                question=(q or {}).get("番号") or source.get("問いの番号")))
    return rows, questions


def _read_joinery(raw_pages, page_roles, truth, *, reader=None):
    table, pending = [], []
    by_page = {p["page"]: p for p in page_roles["pages"]}
    for page in truth["pages"]:
        number = page["page"]
        raw = raw_pages.get(number)
        info = by_page.get(number, {})
        if not raw or raw.error or info.get("版の保留"):
            continue
        is_table = any("建具表" in str(info.get(k) or "") for k in ("役目", "図名", "表題"))
        figures = [r for r in [*page.get("figures", ()), *page.get("blocks", ())]
                   if "建具表" in str(r.get("title") or r.get("kind") or "")]
        if not is_table and not figures:
            is_table = any("建具表" in roles.norm(w["text"]) for w in raw.words)
        if not is_table and not figures:
            continue
        for figure in figures or [{}]:
            rows = details.joinery_table(raw, figure.get("bbox_pt"), reader=reader)
            if not rows:
                pending.append({"頁": info.get("図番") or f"p{number}", "頁番号": number,
                                "bbox_紙pt": figure.get("bbox_pt") or (0, 0, *raw.size),
                                "頼った値": [f"S0-{truth['source_sha256'][:12]}-p{number}-raw"]})
            for row in rows:
                row["頼った値"] = [f"S0-{truth['source_sha256'][:12]}-p{number}-raw"]
                if row["記号"]:
                    table.append(row)
                else:
                    pending.append({"頁": info.get("図番") or f"p{number}", "頁番号": number,
                                    "bbox_紙pt": row["記号の位置_紙pt"], "升目の読み": row,
                                    "頼った値": row["頼った値"]})
    return table, pending


def _enter_joinery_tables(waiting, answers):
    entered, questions, missing = [], [], []
    for i, info in enumerate(waiting, 1):
        number = f"S6-joinery-unread-{i}"
        q = _question(number, "6-8a", info, "建具表の記号、幅、高さ、個数を入力してください",
                      "建具表の升目から文字を読めない", form="I4", paper=info["bbox_紙pt"],
                      fields={"升目": [{"記号": "原文", "名称": "原文", "幅": "原文", "高さ": "原文", "個数": "原文"}]})
        q["型が未接続"] = "表の升目と列の見出しを特定できないため人に確認"
        submitted = answers.get(q["番号"])
        raw_rows = submitted.get("升目") if isinstance(submitted, dict) else None
        normalized = []
        for row in raw_rows if isinstance(raw_rows, list) else ():
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("記号", "名称", "幅", "高さ", "個数")):
                continue
            code = tables._norm(row["記号"])
            width, height, count = [details.joinery_number(row[k], count=k == "個数") for k in ("幅", "高さ", "個数")]
            if (not details.JOINERY_SYMBOL.fullmatch(code) or not all(tables._positive_number(v) for v in (width, height, count))
                    or count != int(count)):
                continue
            if info.get("升目の読み") and len(raw_rows) != 1:
                continue
            normalized.append({
                **info.get("升目の読み", {}),
                "記号": code, "記号の原文": row["記号"], "名称": row["名称"], "幅の原文": row["幅"], "高さの原文": row["高さ"],
                "幅_mm": width, "高さ_mm": height, "個数": int(count), "個数の原文": row["個数"],
                "切り出し": {"頁": info["頁番号"], "bbox_紙pt": info["bbox_紙pt"]},
                "頼った値": info.get("頼った値", ()), "出どころ": "人", "問いの番号": q["番号"],
            })
        if normalized and len(normalized) == len(raw_rows) and len({r["記号"] for r in normalized}) == len(normalized):
            q.update({"状態": "閉じた", "答え": submitted})
            entered.extend(normalized)
        else:
            missing.append((info, q))
        questions.append(q)
    return entered, questions, missing


def _raw_door_contour(job, wall, point, paper, dimensions, ink, tree, height, height_refs):
    """平面図で読み取った枠の両端と下端に、高さの根拠を添える。"""
    if not wall or wall["状態"] != "確定" or height is None or len(dimensions) != 1:
        return None
    value = wall["値"]
    low = value.get("下端_mm")
    top, bottom = (value.get(key) for key in ("上に接する部材", "下に接する部材"))
    rails = value.get("面の線_mm")
    footprint = geometry.beam_polygon(rails)
    if (not (top and bottom) or footprint is None or not {top, bottom} <= set(wall["頼った値"])
            or not any(ink[i][1].intersects(footprint)
                       for i in tree.query(point, predicate="dwithin", distance=geometry.TOLERANCE_MM))):
        return None
    rail, opposite = (LineString(line) for line in rails)
    dimension = dimensions[0]
    d0, d1 = sorted(float(rail.project(Point(p))) for p in dimension["端_mm"])
    if abs(d1 - d0 - dimension["寸法_mm"]) > geometry.EPSILON_MM:
        return None
    jambs = []
    for distance in (d0, d1):
        on_rail = rail.interpolate(distance)
        expected = LineString([on_rail, opposite.interpolate(opposite.project(on_rail))])
        hits = [ink[i][0] for i in tree.query(expected)
                if expected.difference(ink[i][1].buffer(geometry.EPSILON_MM)).length <= geometry.EPSILON_MM]
        if len(hits) != 1:
            return None
        jambs.extend(hits)
    if len(set(jambs)) != 2:
        return None
    tag = hashlib.sha256(repr([job["図"], list(paper)]).encode()).hexdigest()[:16]
    return {"記録": f"{job['番号']}-S6-opening-contour-{tag}", "壁": wall["番号"], "図": job["図"],
            "bbox_紙pt": list(paper), "原線": jambs, "高さは仮": not height_refs,
            "輪郭_mm": [[d0, low], [d1, low], [d1, low + height], [d0, low + height]],
            "根拠の記録": [wall["番号"], top, bottom, dimension["記録"], *height_refs,
                         *job.get("頼った値", ())]}


def _opening_outline_records(marks):
    for mark in marks:
        if proof := mark.get("開口輪郭の根拠"):
            provisional = proof["高さは仮"]
            yield make_record(proof["記録"], "6-8", "開口の原図の輪郭", proof, "仮" if provisional else "確定",
                              "線" if provisional else "線+文字",
                              "枠の幅と下端を照合し、開口の高さを確認待ち" if provisional else
                              "枠の幅と下端を、建具表の高さと結んだ", mark["図の情報"],
                              paper=proof["bbox_紙pt"], refs=proof["根拠の記録"])


def _raw_opening_marks(jobs, table, walls, *, opening_symbol, window_default=None):
    entries = defaultdict(list)
    for entry in table:
        entries[entry["記号"]].append(entry)
    result = []
    by_wall = {wall["番号"]: wall for wall in walls}
    locations = {number: _paper(wall) for number, wall in by_wall.items()}
    for job in jobs.values():
        shapes = _named_contact_shapes(_scoped(walls, job))
        dimensions = list(job.get("寸法の根拠", ()))
        dimension_index = STRtree([LineString(d["端_mm"]) for d in dimensions])
        shape_index = STRtree([shape for _, shape in shapes])
        transform = symbols._building_coordinates(job["土台"])[0] if job.get("土台") else None
        ink = [(n, LineString((s[:2], s[2:4]))) for n, s in job["線"]
               if not s[5] and s[:2] != s[2:4]]
        tree = STRtree([line for _, line in ink])
        for word in job.get("原文", ()):
            text = tables._norm(word["text"])
            match = details.JOINERY_SYMBOL.fullmatch(text)
            if not match:
                continue
            point = Point(transform(tables._centre(word))) if transform else None
            near = [dimensions[i] for i in sorted(
                dimension_index.query(point, predicate="dwithin", distance=geometry.TOLERANCE_MM)
            )] if point else []
            candidate = [shapes[i][0] for i in shape_index.query(point, predicate="covered_by")] if point else []
            known = text in entries or match[1] in details.JOINERY_PREFIXES or text in opening_symbol
            if not known:
                located = []
                for dimension in near:
                    a, b = dimension["端_mm"]
                    length = math.dist(a, b)
                    if not length or abs(length - dimension["寸法_mm"]) > geometry.TOLERANCE_MM:
                        continue
                    axis = [(v - u) / length for u, v in zip(a, b)]
                    jambs = []
                    for end in (a, b):
                        hits = []
                        for index in tree.query(Point(end), predicate="dwithin", distance=geometry.TOLERANCE_MM * 3):
                            n, line = ink[index]
                            direction = [v - u for u, v in zip(line.coords[0], line.coords[-1])]
                            if abs(geometry.planar.dot(direction, axis)) <= geometry.EPSILON_MM:
                                hits.append((n, line))
                        jambs.append(hits)
                    leader = tree.query(point, predicate="dwithin", distance=geometry.TOLERANCE_MM)
                    if all(len(side) == 1 for side in jambs) and len(leader):
                        located.append(dimension)
                if len(located) != 1:
                    continue
                near = located
            width = {d["寸法_mm"] for d in near}
            wall = candidate[0] if len(candidate) == 1 else None
            wall_info = by_wall[wall]["値"] if wall else {}
            crop = geometry.planar.box_of([
                *geometry.planar.corners(word["bbox"]), *geometry.planar.corners(locations[wall]),
            ]) if wall and locations.get(wall) else None
            kind = details.JOINERY_PREFIXES.get(match[1])
            height = height_ref = None
            if kind == "ドア・出入口" and wall_info.get("上に接する部材"):
                low, high = (wall_info.get(k) for k in ("下端_mm", "上端_mm"))
                if type(low) in (int, float) and type(high) in (int, float) and high > low:
                    height, height_ref = high - low, wall_info["上に接する部材"]
            elif kind == "窓" and isinstance(window_default, dict):
                basis = window_default.get("根拠")
                if isinstance(basis, str) and basis.strip() and tables._positive_number(window_default.get("高さ_mm")):
                    height, height_ref = window_default["高さ_mm"], basis
            rows = entries.get(text, ())
            entry = rows[0] if len(rows) == 1 else {}
            printed_height = details.joinery_number(entry.get("高さの原文") or "")
            height_refs = entry.get("頼った値", ()) if (
                printed_height is not None and printed_height == entry.get("高さ_mm") and not entry.get("AI の試行")
            ) else ()
            outline = (_raw_door_contour(job, by_wall.get(wall), point, crop or word["bbox"], near, ink, tree,
                                         printed_height if height_refs else height, height_refs)
                       if kind == "ドア・出入口" else None)
            location = {}
            if outline:
                start, lower = outline["輪郭_mm"][0]
                location = {"壁の端からの距離_mm": start, "床からの開口下端_mm": lower,
                            "開口輪郭の根拠": outline}
            result.append({"記号": text, "図の情報": job, "位置_mm": list(point.coords[0]) if point else None,
                           "頁": job["頁"], "bbox_紙pt": word["bbox"], "壁": wall,
                           "壁の切り出し": {"頁": job["頁番号"], "bbox_紙pt": crop} if crop else None,
                           "伏図の幅_mm": next(iter(width)) if len(width) == 1 else None,
                           "仮の高さ_mm": height, "仮の高さの根拠": height_ref,
                           **location,
                           "頼った値": [*(d["記録"] for d in near), *([height_ref] if height_ref else []),
                                       *([outline["記録"]] if outline else [])]})
    return result


def _stair_plan(lines, point):
    if point is None:
        return {}
    spans = [(number, LineString((stroke[:2], stroke[2:4]))) for number, stroke in lines
             if not stroke[5] and stroke[:2] != stroke[2:4]]
    if not spans:
        return {}
    tree = STRtree([line for _, line in spans])
    candidates = []
    for i, (number, left) in enumerate(spans):
        center = Point(point)
        if left.distance(center) > left.length:
            continue
        a, b = left.coords
        direction = [(v - u) / left.length for u, v in zip(a, b)]
        axis = geometry.planar.normal(direction)
        for j in tree.query(left, predicate="dwithin", distance=left.length):
            if j <= i:
                continue
            other_number, right = spans[j]
            c, d = sorted(right.coords, key=lambda p: geometry.planar.dot(p, direction))
            if any(abs(geometry.planar.dot(u, direction) - geometry.planar.dot(v, direction)) > geometry.TOLERANCE_MM
                   for u, v in ((a, c), (b, d))) and any(
                abs(geometry.planar.dot(u, direction) - geometry.planar.dot(v, direction)) > geometry.TOLERANCE_MM
                for u, v in ((b, c), (a, d))
            ):
                continue
            footprint = geometry.beam_polygon([list(left.coords), list(right.coords)])
            if footprint is None or not footprint.covers(center):
                continue
            treads = {}
            for k in tree.query(footprint):
                tread_id, tread = spans[k]
                if k in (i, j) or not footprint.covers(tread):
                    continue
                u, v = tread.coords
                delta = [q - p for p, q in zip(u, v)]
                if abs(geometry.planar.dot(delta, direction)) <= geometry.EPSILON_MM and (
                    (left.distance(Point(u)) <= geometry.EPSILON_MM and right.distance(Point(v)) <= geometry.EPSILON_MM)
                    or (left.distance(Point(v)) <= geometry.EPSILON_MM and right.distance(Point(u)) <= geometry.EPSILON_MM)
                ):
                    position = round(geometry.planar.dot(u, direction), 4)
                    treads[position] = tread_id
            levels = sorted(treads)
            gaps = [v - u for u, v in zip(levels, levels[1:])]
            if gaps and max(gaps) - min(gaps) <= geometry.TOLERANCE_MM:
                width = abs(geometry.planar.dot([v - u for u, v in zip(a, c)], axis))
                candidates.append({"平面の段線の数": len(treads), "幅_mm": width, "平面の長さ_mm": left.length,
                                   "段線の原線": [treads[key] for key in levels], "側線の原線": [number, other_number],
                                   "外周_mm": _from_polygon(footprint)})
    return candidates[0] if len(candidates) == 1 else {}


_SMALL_TAG = re.compile(r"(?<![A-Z0-9])([A-Z][A-Z0-9-]*[0-9][A-Z]?)(?![A-Z0-9])")
_UNCLASSIFIED_SMALL = "小物の種類未確認"


def _read_small_details(raw_pages, page_roles, tag):
    result = defaultdict(list)
    for page in page_roles["pages"]:
        raw = raw_pages.get(page["page"])
        title = page.get("図名") or ""
        if not raw or raw.error or page.get("版の保留") or "詳細" not in title:
            continue
        descriptions = [word for word in raw.words if "型枠" in word["text"]]
        headings = [(word, match) for word in raw.words if "断面" in word["text"]
                    and any(kind in word["text"] for kind in SMALL_WORDS)
                    and (match := _SMALL_TAG.search(roles.norm(word["text"]).upper()))]
        if len(headings) != 1 or not descriptions:
            continue
        word, code = headings[0]
        section = []
        for description in descriptions:
            match = re.fullmatch(r"(側面|底面|上面|小口)\s*型枠\s*([0-9][0-9,]*(?:\.[0-9]+)?)",
                                 roles.norm(description["text"]))
            if match:
                section.append({"面": match[1], "長さ_mm": float(match[2].replace(",", "")), "型枠あり": True,
                                "原文": description["text"], "bbox_紙pt": description["bbox"]})
        if section:
            ref = f"S0-{tag}-p{page['page']}-raw"
            kind = next(kind for kind in SMALL_WORDS if kind in word["text"])
            result[code[1]].append({"断面の記録": ref, "断面の辺": section, "断面の種類": kind,
                                   "詳細の位置": {"頁": page.get("図番") or f"p{page['page']}", "bbox_紙pt": word["bbox"]}})
    return result


def _stair_contacts(plan, ink, contacts):
    by_number = dict(ink)
    sides, segments = {}, {}
    for side, number in zip(("左", "右"), plan["側線の原線"]):
        source = by_number[number]
        line = LineString((source[:2], source[2:4]))
        matches = [edge for edge in contacts
                   if line.intersection(LineString(edge["辺"])).length > geometry.EPSILON_MM]
        partners = {edge["接する物"] for edge in matches}
        covered = unary_union([LineString(edge["辺"]) for edge in matches])
        sides[side] = (next(iter(partners)) if len(partners) == 1
                       and line.difference(covered).length <= geometry.EPSILON_MM else "不明")
        segments[side] = {"原線": number, "辺_mm": list(line.coords), "区間": matches}
    return sides, segments


def _stair_accessories(job, code, footprint, candidates):
    if not job.get("土台") or not code or not footprint:
        return []
    transform = symbols._building_coordinates(job["土台"])[0]
    stair = Polygon(footprint)
    types = {"踊り場": "床の範囲", "手すり壁": "壁の形"}
    located = [(row, polygon) for row in candidates
               if row["対象"] in types.values() and (polygon := geometry.polygon_of(row["値"].get("外周_mm")))]
    result = []
    for word in job["原文"]:
        name = roles.norm(word["text"]).replace(" ", "")
        kind = next((kind for kind in types if name == kind + code), None)
        if not kind:
            continue
        point = Point(transform(tables._centre(word)))
        matches = [row for row, footprint in located if row["対象"] == types[kind]
                   and footprint.covers(point) and stair.intersection(footprint).length > geometry.EPSILON_MM]
        result.append({"種類": kind, "部材": matches[0]["番号"] if len(matches) == 1 else None,
                       "候補": [row["番号"] for row in matches], "原文": word["text"], "bbox_紙pt": word["bbox"]})
    return result


def _property_lines(job, transform):
    if transform is None:
        return []
    result = []
    for word in job.get("原文", ()):
        if roles.norm(word["text"]) not in ("隣地境界線", "敷地境界線"):
            continue
        location = Polygon([transform(p) for p in geometry.planar.corners(word["bbox"])])
        matches = [(number, LineString([line[:2], line[2:4]])) for number, line in job["線"]
                   if LineString([line[:2], line[2:4]]).intersects(location)]
        if len(matches) == 1:
            number, edge = matches[0]
            result.append((edge, {"原線": number, "頁": job["頁"], "bbox_紙pt": word["bbox"],
                                  "原文": word["text"], "辺_mm": list(edge.coords)}))
    return result


def _beam_end_notes(notes, job, member, rails):
    if not rails or len(rails) != 2 or any(len(rail) != 2 for rail in rails) or not job.get("土台"):
        return {}
    transform, _ = symbols._building_coordinates(job["土台"])
    matched = defaultdict(list)
    for note in notes:
        face = note.get("採用した面") or {}
        endpoints = face.get("面の線_紙pt") or ()
        original = note.get("言い回し") or ""
        if (note.get("状態") != "確定" or not note.get("根拠の記録") or not face.get("面の番号")
                or face.get("図") != job.get("図") or not member.get("符号")
                or face.get("部材の符号") != member["符号"] or len(endpoints) != 2):
            continue
        meaning = note.get("意味")
        if not isinstance(meaning, list):
            continue
        for rule in meaning:
            body = rule.get("中身") or {}
            text = unicodedata.normalize("NFKC", original)
            printed = re.search(r"天端[^。]*?([0-9][0-9,]*(?:\.[0-9]+)?)\s*mm\s*下げ", text, re.I)
            entered = str(body.get("値", "")).replace(",", "")
            if (rule.get("種類") != "高さの既定" or rule.get("原文") != original
                    or body.get("単位") != "mm" or body.get("対象") != member["符号"] or not printed
                    or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", entered)):
                continue
            amount = float(entered)
            if not math.isfinite(amount) or amount <= 0 or amount != float(printed[1].replace(",", "")):
                continue
            observed = LineString([transform(point) for point in endpoints])
            sides = [side for i, side in enumerate(("始端", "終端"))
                     if observed.length > geometry.EPSILON_MM
                     and observed.difference(LineString([rail[i] for rail in rails]).buffer(
                         geometry.EPSILON_MM)).length <= geometry.EPSILON_MM]
            if len(sides) == 1:
                matched[sides[0]].append({"補正_mm": -amount, "記録": note["根拠の記録"],
                                           "面の番号": face["面の番号"]})
    return {side: entries[0] for side, entries in matched.items() if len(entries) == 1}


def _confirmed_ground_note(notes, job, member, part, transform):
    if transform is None:
        return None
    symbols_in_member = {member.get("符号"), *(member.get("符号の札") or ())}
    matched = []
    for entry in notes:
        face = entry.get("採用した面") or {}
        original = entry.get("言い回し") or ""
        words = [word for word in ("地山打ち", "捨て型枠", "型枠あり", "型枠なし") if word in original]
        endpoints = face.get("面の線_紙pt") or ()
        if (entry["状態"] != "確定" or not entry.get("根拠の記録") or len(words) != 1
                or face.get("図") != job["図"] or not face.get("部材の符号")
                or face["部材の符号"] not in symbols_in_member or len(endpoints) != 2):
            continue
        line = LineString([transform(point) for point in endpoints])
        if part.difference(line.buffer(geometry.EPSILON_MM)).length <= geometry.EPSILON_MM:
            matched.append({"原文": original, "注記": words[0], "記録": entry["根拠の記録"], "面": face})
    return matched[0] if len(matched) == 1 else None


def _misc_observations(job, confirmed_shapes, outer, stair_details, base, small_details=None, *, stair_neighbors=()):
    rows = []
    small_details = small_details or {}
    regions = None
    transform = symbols._building_coordinates(job["土台"])[0] if job.get("土台") else None
    for word in job.get("原文", ()):
        text = roles.norm(word["text"])
        kind = "階段" if text.startswith("階段") else next((k for k in SMALL_WORDS if text.startswith(k)), None)
        code = _SMALL_TAG.search(text.upper())
        if not kind and (not code or text != code[0] or schedules.symbol_kind(text)):
            continue
        center = transform(tables._centre(word)) if transform else None
        grid = geometry.planar.grid_interval([center], job["土台"]["通り芯_mm"]) if center else None
        item = {"種類": kind, "原文": text, "bbox_紙pt": word["bbox"], "位置_mm": center, "通り": grid}
        if kind == "階段":
            code = details.STAIR_TAG.search(unicodedata.normalize("NFKC", word["text"]).upper())
            known = stair_details.get(code[0].replace(" ", ""), ()) if code else ()
            if len(known) == 1:
                item.update(known[0])
            length = re.search(r"(?:階段長さ|階段長|水平長さ)\s*[:=]?\s*(\d+(?:\.\d+)?)", text)
            if length:
                item["平面の長さ_mm"] = float(length[1])
            plan = _stair_plan(job["線"], center)
            for key, measured in plan.items():
                item.setdefault(key, measured)
            if plan and item.get("外周_mm"):
                footprint = Polygon(item["外周_mm"])
                contacts = geometry.contacts(footprint, _named_contact_shapes([*confirmed_shapes, *stair_neighbors]), exposed=True)
                item["辺ごとの接する物"] = contacts
                item["平面の原線"] = plan["段線の原線"] + plan["側線の原線"]
                item["側面の接続"], item["側面の根拠"] = _stair_contacts(plan, job["線"], contacts)
            floor = levels.floor_identifier(job["床の階"])
            ledger = base.get("高さ", {}).get(job["棟"] or levels.WHOLE, {})
            heights = [rise for pair, rise in ledger.get("階高", {}).items() if floor and pair.startswith(f"{floor}→")]
            if len(heights) == 1:
                item["床の差_mm"] = heights[0]
            item.setdefault("幅_mm", details.stair_dimensions(word["text"]).get("幅_mm"))
        elif center is not None:
            if regions is None:
                regions = geometry.polygonize_edges([(s[:2], s[2:4]) for _, s in job["線"] if not s[5]])[0]
            candidates = [region for region in regions if region.contains(Point(center))]
            if len(candidates) == 1:
                footprint = candidates[0]
                edges = geometry.ring_edges(footprint.minimum_rotated_rectangle)
                lengths = [math.dist(a, b) for a, b in edges]
                if min(lengths) > geometry.EPSILON_MM and max(lengths) > min(lengths) + geometry.TOLERANCE_MM:
                    item.update({"外周_mm": _from_polygon(footprint), "長さ_mm": max(lengths),
                                 "bbox_紙pt": geometry.planar.box_of([
                                     job.get("紙面に戻す", lambda point: point)(p) for p in footprint.exterior.coords]),
                                 "調べた伏図": {"頁": job["頁"], "記録": job["頼った値"]}})
            if code and (sections := small_details.get(code[1], ())):
                item["断面の候補"] = sections
                eligible = [section for section in sections if section["断面の種類"] == kind]
                if len(eligible) == 1:
                    item.update(eligible[0])
            if kind is None and "外周_mm" in item:
                item["種類"] = _UNCLASSIFIED_SMALL
            elif kind is None:
                continue
        rows.append(item)
    if job["床の階"] == "基礎":
        property_lines = _property_lines(job, transform)
        for shape in confirmed_shapes:
            value = shape["値"]
            kind = value.get("種類") or ("基礎梁" if shape["対象"] == "梁の形" else "基礎")
            footprint = geometry.polygon_of(value.get("外周_mm"))
            edges = shape.get("辺ごとの接する物") or ()
            bottom = [edge for edge in edges if edge.get("面") in ("底面", "下端")
                      and edge.get("接する物") in ("地盤", "捨てコンクリート")]
            common = {"種類": "地盤面", "部材の種類": kind, "部材": shape["番号"],
                      "頼った値": [shape["番号"]], "bbox_紙pt": _paper(shape)}
            if bottom and len(partners := {e["接する物"] for e in bottom}) == 1:
                against = next(iter(partners))
                rows.append({**common, "面": "底面", "接する物": against, "辺ごとの接する物": bottom,
                             "隣地が近い": False})
            if footprint is None:
                continue
            if outer is None:
                rows.append({**common, "面": "側面", "接する物": "不明", "隣地が近い": None})
                continue
            known_sides = [LineString(e["辺"]) for e in edges if e.get("辺") and e.get("接する物") == "地盤"
                           and str(e.get("面", "")).startswith("側面")]
            adjacent = outer.boundary.buffer(geometry.TOLERANCE_MM)
            for edge in geometry.ring_edges(footprint):
                segment = LineString(edge)
                verified = segment.intersection(unary_union(known_sides)) if known_sides else LineString()
                near = segment.intersection(adjacent).difference(verified)
                for part, confirmed in [(p, yes) for shape_, yes in ((verified, True), (near, False))
                                       for p in geometry.parts(shape_, "LineString")]:
                    if part.length <= geometry.EPSILON_MM:
                        continue
                    location = list(part.coords)
                    adjacent_evidence = [{**proof, "距離_mm": part.distance(boundary)}
                                         for boundary, proof in property_lines]
                    closest = min(adjacent_evidence, key=lambda item: item["距離_mm"], default=None)
                    note = _confirmed_ground_note(base.get("注記", {}).get("台帳", ()),
                                                  job, value, part, transform)
                    if transform and note is None:
                        for word in job.get("原文", ()):
                            if roles.norm(word["text"]) != "地山打ち":
                                continue
                            point = Point(transform(tables._centre(word)))
                            if any(not s[5] and LineString((s[:2], s[2:4])).distance(point) <= geometry.TOLERANCE_MM
                                   and part.distance(Point(s[2:4])) <= geometry.EPSILON_MM for _, s in job["線"]):
                                note = {"原文": word["text"], "位置_紙pt": word["bbox"], "頁": job["頁"]}
                                break
                    rows.append({**common, "面": "側面", "接する物": "地盤" if confirmed else "不明",
                                 "隣地が近い": None, "注記": note.get("注記", "地山打ち") if note else None,
                                 "注記の根拠": note,
                                 "頼った値": [*common["頼った値"], *([note["記録"]] if note and note.get("記録") else [])],
                                 "隣地境界の根拠": closest,
                                 "辺ごとの接する物": [{"辺": location, "面": "側面",
                                             "接する物": "地盤" if confirmed else "不明"}]})
    return rows


def _read_stair_details(raw_pages, roles_result, tag):
    result = defaultdict(list)
    for page in roles_result["pages"]:
        title = page.get("図名") or ""
        raw = raw_pages.get(page["page"])
        if "階段" not in title or "詳細" not in title or raw is None or raw.error or page.get("版の保留"):
            continue
        segments = [(s[:2], s[2:4]) for s in raw.segments if not s[5]]
        regions = geometry.polygonize_edges(segments)[0]
        labels = [(w, m) for w in raw.words if (m := details.STAIR_TAG.search(unicodedata.normalize("NFKC", w["text"]).upper()))]
        ref = f"S0-{tag}-p{page['page']}-raw"
        for word, code in labels:
            values = details.stair_dimensions(word["text"])
            selected = [region for region in regions if region.contains(Point(tables._centre(word)))]
            bounded = (len(selected) == 1 and sum(
                selected[0].contains(Point(tables._centre(other))) for other, _ in labels) == 1)
            located = []
            if bounded:
                for other in raw.words:
                    if not selected[0].contains(Point(tables._centre(other))):
                        continue
                    read = details.stair_dimensions(other["text"])
                    if any(k in values and values[k] != v for k, v in read.items()):
                        values = {}
                        break
                    if read:
                        located.append({"原文": other["text"], "bbox_紙pt": other["bbox"]})
                    values.update(read)
            if values:
                result[code[0].replace(" ", "")].append({
                    **values, "詳細の記録": ref, "頼った値": [ref], "寸法の根拠": located,
                    "詳細の位置": {"頁": page.get("図番") or f"p{page['page']}", "bbox_紙pt": word["bbox"]},
                })
    return result


def _shape_replay(records, adopted, previous, dependencies):
    if not previous:
        return supports._replay(records, adopted)
    by_number = {r["番号"]: r for r in records}
    previous = {r["番号"]: r for r in previous if r.get("番号") != "S6-gate"}
    fields = ("値", "状態", "辺ごとの接する物")
    updated = {n for n, row in by_number.items() if n != "S6-gate" and
               any(row.get(k) != previous.get(n, {}).get(k) for k in fields)}
    removed = previous.keys() - by_number.keys()
    changed = updated | removed
    roots = [row for n in sorted(changed) if (row := by_number.get(n) or previous[n])
             and not changed.intersection(row.get("頼った値", ()))]
    graph = list({row["番号"]: row for row in (*previous.values(), *records, *dependencies)
                  if row["番号"] != "S6-gate"}.values())
    traces = supports._replay(graph, roots)
    for trace in traces:
        affected = set(trace["流し直す記録"])
        trace.update({"更新した記録": sorted(affected & updated), "保留・除外した記録": sorted(affected & removed),
                      "続き": "形・面の接続・開口控除・門の再検算", "門の記録": "S6-gate"})
    return traces


def _thickness_inputs(subject, kind, symbols, sections, defaults):
    """壁・床の厚さを変え得るリストと既定を、厚さの照合に使う範囲で選ぶ。"""
    local_rules = [row for row in defaults
                   if row["値"].get("部材") == kind and schedules._applies(row["値"], subject)]
    names = dict.fromkeys([*symbols, *(row["値"].get("符号") for row in local_rules)])
    selected = {}
    for name in names:
        for row in schedules._section_hits(subject, sections, name, kind):
            selected[row["番号"]] = row
    return list(selected.values()), local_rules


def _geometry_inputs(job):
    return {k: v for k, v in job.items() if k not in ("紙面に戻す", "切り出しの画像", "raw")}


def _calculate_geometry(parts, key, dependencies, inputs, measure):
    if parts is None:
        return measure()

    def calculation():
        rows, questions = measure()
        return [rows, questions], {q["番号"] for q in questions}

    return parts.calculate(key, dependencies, inputs, calculation)


def _unbound_contour(row):
    """交点付近の線だけでは柱にしない。札・断面・接続・人への問いは個別に追う。"""
    value = row.get("値") or {}
    return (row.get("対象") == "支えの輪郭の観測" and row.get("状態") == "不明"
            and not row.get("問いの番号") and bool(value.get("輪郭候補_mm"))
            and "種類" in value and not any(value.get(key) for key in (
                "種類", "部材の種類", "部材の番号", "符号", "符号の札", "候補の札", "断面の候補",
                "断面の記録", "先に確かめる問い", "梁端の近く", "外周_mm", "断面_mm",
            )))


def contour_inventory_current(support_result, shape_result):
    """旧版で輪郭を柱にした保存結果を同じ入力として再利用しない。"""
    recorded = shape_result.get("gate", {}).get("部材に結び付かない輪郭", {}).get("元の記録", ())
    return set(recorded) == {r["番号"] for r in support_result.get("支え", ()) if _unbound_contour(r)}


def member_supports(support_result, shape_result, *, adopted=None):
    """形の段で観測に残した輪郭を、柱の補完で再登録しない。"""
    removed = set(shape_result.get("gate", {}).get("部材に結び付かない輪郭", {}).get("元の記録", ()))
    if not removed or "支え" not in support_result:
        return support_result
    rows = []
    for row in support_result["支え"]:
        number = row.get("番号")
        if number in removed and _unbound_contour(row):
            current = adopted(number, row) if adopted else row
            if _unbound_contour(current):
                continue
        rows.append(row)
    return {**support_result, "支え": rows}


def run_stage(truth, page_roles, base, list_result, symbol_result, support_result, raw_pages, *,
              evidence=None, shelves=None, meanings=(), answers=None, reader=None, judge=None, reviewer=None,
              crop_image=None, previous_gate=None, prior_records=(), remeasure=None, recalculate=None,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN, tolerance=geometry.TOLERANCE_MM,
              opening_limit_mm2=geometry.OPENING_LIMIT_MM2, parts=None, previous_records=()):
    """S2〜S5 のうち確かめ済みの図だけを実寸で読み、保留の元資料も数える。"""
    answers, evidence = answers or {}, evidence or {}
    defaults = list_result.get("既定の部材", [])
    sections = [*list_result.get("断面", []), *(r for r in prior_records if r.get("対象") == "人が確かめた断面")]
    incoming_shelves = support_result.get("棚", ()) if shelves is None else shelves
    relevant_shelves = list(incoming_shelves)
    jobs_out, pending, upstream, upstream_questions = symbols._plans(
        truth, page_roles, base, raw_pages, dict(schedules._known_symbols(sections))
    )
    for output in (base, list_result, symbol_result, support_result):
        gate = output.get("gate") or {}
        if gate.get("門") == gates.STOP:
            for name, count in gate.get("上流がずれる原因") or [("前段の門が止まっている", 1)]:
                upstream[name] = max(upstream[name], count)
    jobs = {_key(job): job for group in jobs_out for job in group["図別"]}
    def job_for(source):
        value = source["値"]
        return jobs.get(_key(value)) or {
            "番号": source["番号"], **{k: value.get(k) for k in ("棟", "図", "床の階")},
            "頁": source["根拠の位置"].get("頁"), "土台": None, "線": [], "頼った値": [source["番号"]],
        }

    shapes, beam_rows, wall_rows, floor_rows, openings, later = [], [], [], [], [], []
    questions = list(upstream_questions)
    foundations = support_result.get("支え", [])
    beam_seeds = support_result.get("梁", [])
    wall_seeds = [r for r in symbol_result.get("符号", []) if r["値"].get("種類") == "壁"]
    for job in jobs.values():
        job["raw"] = raw_pages.get(job["頁番号"])
    stair_details = _read_stair_details(raw_pages, page_roles, truth["source_sha256"][:12]) if not upstream else {}
    small_details = _read_small_details(raw_pages, page_roles, truth["source_sha256"][:12]) if not upstream else {}
    dimension_rows = []
    plot_inputs = {}
    for job in jobs.values():
        if job.get("土台") and not upstream:
            later.extend(_later_height_evidence(job))
            dimensions, saved = _dimension_evidence(job, job["raw"])
            job["寸法の根拠"] = dimensions
            dimension_rows.extend({**r, "段": "S6", "手": "6-1", "番号": f"{r['番号']}-S6",
                                   "値": {**r["値"], "記録": f"{r['番号']}-S6"}}
                                  for r in saved)
            job["寸法の根拠"] = [{**d, "記録": f"{d['記録']}-S6"} for d in dimensions]
            slab_edges, marks = _drawn_slab_edges(job)
            extra = evidence.get("図", {}).get(job["図"], {})
            slab_edges = [*slab_edges, *extra.get("スラブの外形線_mm", ())]
            contour = [*slab_edges, *extra.get("外形線_mm", ())]
            for source in _scoped([*beam_seeds, *wall_seeds], job):
                if source["状態"] == "確定":
                    shape = geometry.beam_polygon(
                        source["値"].get("面から面までの線_mm") or source["値"].get("線の端_mm")
                    )
                    if shape is not None:
                        contour.extend(geometry.ring_edges(shape))
            outline_row, issue, outer = _outline(job, contour, answers, tolerance=tolerance)
            shapes.append(outline_row)
            if issue:
                questions.append(issue)
            plot_inputs[_key(job)] = (outline_row, outer, slab_edges, marks, extra)
    shapes.extend(dimension_rows)
    member_indices, scope_versions = {}, {}
    for source in beam_seeds:
        job = job_for(source)
        if upstream:
            job = {**job, "土台": None}
        key = _key(job)
        if job.get("土台") and key not in member_indices:
            members = _candidate_members(foundations, beam_seeds, job)
            member_indices[key] = supports.geometry.nearby_index([{"値": member} for member in members])
            if parts is not None:
                from .stage_parts import fingerprint
                scoped_job = {k: v for k, v in job.items() if k not in ("紙面に戻す", "切り出しの画像", "raw")}
                scope_versions[key] = fingerprint([scoped_job, members])

        notes = [note for note in (base.get("注記") or {}).get("台帳", ())
                 if (face := note.get("採用した面")) and face.get("図") == job["図"]
                 and face.get("部材の符号") == source["値"].get("符号")]

        def measure():
            row, issues = _beam(source, beam_seeds, foundations, job, sections, defaults,
                                job.get("寸法の根拠", ()), judge, answers, member_index=member_indices.get(key), notes=notes)
            return [row, issues], {q["番号"] for q in issues}

        if parts is None:
            row, issues = measure()[0]
        else:
            width, linked = _beam_source_parts(source, job, sections, defaults)
            refs = [source["番号"], *job["頼った値"], *(r["番号"] for r in linked)]
            row, issues = parts.calculate(f"{source['番号']}:梁の形", refs,
                                           [source, scope_versions.get(key), width, linked, notes], measure)
        beam_rows.append(row)
        questions.extend(issues)
    primary = []
    unbound = []
    for row in foundations:
        if _unbound_contour(row):
            unbound.append(row["番号"])
            continue
        value, number = row["値"], row["番号"]
        job = job_for(row)
        footprint = geometry.polygon_of(value.get("外周_mm")) if job.get("土台") and not upstream else None
        basis = (evidence.get("辺の確認", {}) or {}).get(number)
        if footprint is not None:
            neighbors = _named_contact_shapes([
                member for member in [*beam_rows, *wall_rows] if member["状態"] == "確定"
                and _member_scope(member["値"]) == _member_scope(value)
            ])
            contacts = geometry.contacts(footprint, neighbors, exposed=basis == "周囲に他の部材なし")
            for edge in contacts:
                references = edge["接続候補"]
                if references:
                    edge["相手の平面形"] = [{"記録": n, "外周_mm": _from_polygon(p)} for n, p in neighbors if n in references]
        else:
            contacts = []
        pending_tag = row["状態"] == "不明" and value.get("探索結果") and footprint is None
        status = row["状態"] if pending_tag or contacts and not upstream else "仮"
        reason = row["理由"] if pending_tag else "支えと周囲の部材の平面形を保持した"
        draft = make_record(f"{number}-S6-shape", "6-10", "支えの形",
                            {**value, "元の部材": number, "外周_mm": _from_polygon(footprint)}, status,
                            row["出どころ"] if pending_tag else "線", reason, job, paper=_paper(row),
                            question=row.get("問いの番号") if pending_tag else None,
                            refs=[number, *row.get("頼った値", ()), *(e["接する物"] for e in contacts
                                  if e["接する物"] not in ("不明", "小口", "地盤"))], edges=contacts)
        primary.append(draft)
    for job in jobs.values():
        if not job.get("土台") or upstream:
            continue
        outline_row, outer, slab_edges, marks, extra = plot_inputs[_key(job)]
        plot_beams = _scoped(beam_rows, job)
        plot_columns = _scoped(primary, job)
        ink = [(s[:2], s[2:4]) for _, s in job["線"] if not s[5] and s[:2] != s[2:4]]
        crossed = geometry.crossed_regions([outer], ink) if outer is not None else []
        observed_voids = [*extra.get("床の開口", ()), *(
            {"記号": "×", "意味": "床の開口" if not any(
                polygon.covers(Point(mark["位置_mm"])) for mark in marks) else None,
             "外周_mm": _from_polygon(polygon),
             "bbox_紙pt": geometry.planar.box_of([job["紙面に戻す"](p) for p in polygon.exterior.coords]),
             "頼った値": job["頼った値"]} for polygon in crossed
        )]
        observed_voids.extend(_open_floor_marks(job, outer, crossed))
        cutouts = [polygon for item in observed_voids
                   if (item.get("意味") == "床の開口" or item.get("記号") in VOID_WORDS)
                   and (polygon := geometry.polygon_of(item.get("外周_mm"))) is not None]
        slab_sections, slab_rules = _thickness_inputs(job, "スラブ", [m["符号"] for m in marks], sections, defaults)
        slab_refs = [*job["頼った値"], *(r["番号"] for r in [*slab_sections, *slab_rules])]
        floors, issues = _calculate_geometry(
            parts, f"{job['番号']}:床の形", slab_refs,
            [_geometry_inputs(job), outline_row, outer.wkb_hex if outer is not None else None,
             slab_edges, marks, plot_beams, plot_columns, slab_sections, slab_rules, [p.wkb_hex for p in cutouts]],
            lambda: _floor_rows(job, outer, slab_edges, marks, plot_beams, plot_columns,
                                slab_sections, slab_rules, answers, cutouts=cutouts),
        )
        for floor in floors:
            floor["頼った値"].append(outline_row["番号"])
            if outline_row["状態"] != "確定" and floor["状態"] == "確定":
                floor.update({"状態": "仮", "確かめ": "未", "理由": "建物の外形の検算待ち"})
        floor_rows.extend(floors)
        questions.extend(issues)
        floor_voids, issues = _calculate_geometry(
            parts, f"{job['番号']}:床の開口", job["頼った値"],
            [_geometry_inputs(job), floors, observed_voids, meanings, opening_limit_mm2],
            lambda: _floor_voids(job, floors, observed_voids, meanings, answers,
                                 opening_limit_mm2=opening_limit_mm2, judge=judge),
        )
        openings.extend(floor_voids)
        questions.extend(issues)
    for source in wall_seeds:
        job = job_for(source)
        if upstream:
            job = {**job, "土台": None}
        matching = evidence.get("壁の高さ", {}).get(source["番号"]) or _height_for_wall(source, beam_rows, floor_rows, base)
        related = {r["番号"] for r in [*beam_rows, *floor_rows] if r["状態"] == "確定"}
        columns = _scoped(foundations, job)
        wall_sections, wall_rules = _thickness_inputs(
            source["値"], "壁", [source["値"].get("符号")], sections, defaults
        )
        wall_refs = [source["番号"], *job["頼った値"], *(r["番号"] for r in [*columns, *wall_sections, *wall_rules])]
        scoped_related = {
            *matching.get("頼った値", ()), matching.get("上に接する部材"), matching.get("下に接する部材")
        } & related
        answer = answers.get(f"Q-{source['番号']}-S6-wall")
        if isinstance(answer, dict) and answer.get("上に接する部材") in related:
            scoped_related.add(answer["上に接する部材"])
        row, issues = _calculate_geometry(
            parts, f"{source['番号']}:壁の形", wall_refs,
            [_geometry_inputs(job), source, columns, wall_sections, wall_rules, matching, sorted(scoped_related)],
            lambda: _wall(source, job, columns, wall_sections, wall_rules, matching, answers, related=scoped_related),
        )
        wall_rows.append(row)
        questions.extend(issues)
    for job in jobs.values():
        if _key(job) not in plot_inputs:
            continue
        _, outer, _, _, extra = plot_inputs[_key(job)]
        supports_and_beams = [*_scoped(primary, job), *_scoped(beam_rows, job)]
        observed = _misc_observations(job, supports_and_beams, outer, stair_details, base, small_details,
                                      stair_neighbors=[r for r in _scoped(wall_rows, job) if r["状態"] == "確定"])
        scoped_accessories = _scoped([*floor_rows, *wall_rows], job)
        for item in observed:
            if item["種類"] != "階段" or not (tag := details.STAIR_TAG.search(item["原文"].upper())):
                continue
            linked = _stair_accessories(job, tag[0].replace(" ", ""), item.get("外周_mm"), scoped_accessories)
            if linked:
                item["踊り場と手すり壁"] = linked
                item["頼った値"] = [*item.get("頼った値", ()), *(r["部材"] for r in linked if r["部材"])]
        misc, issues = _misc_rows(job, [*observed, *extra.get("詳細", ())],
                                  crop_image, answers, tolerance=tolerance)
        shapes.extend(misc)
        questions.extend(issues)
    pending_slabs, issues = _pending_floor_marks(symbol_result.get("符号", ()), floor_rows, job_for)
    floor_rows.extend(pending_slabs)
    questions.extend(issues)
    table, empty_tables = _read_joinery(raw_pages, page_roles, truth, reader=reader) if not upstream else ([], [])
    entered, issues, unread = _enter_joinery_tables(empty_tables, answers)
    table.extend(entered)
    questions.extend(issues)
    table.extend(evidence.get("建具表", ()))
    marks = [] if upstream else _raw_opening_marks(
        jobs, table, wall_rows, opening_symbol=evidence.get("建具の記号", ()),
        window_default=evidence.get("窓の仮の高さの既定"),
    )
    shapes.extend(_opening_outline_records(marks))
    marks = [*marks, *evidence.get("平面図の建具", ())] if not upstream else []
    door_rows, issues, new_meanings, door_checks = _door_ledger(table, marks, wall_rows, meanings, judge, answers, parts=parts)
    questions.extend(issues)
    for info, q in unread:
        door_rows.append(make_record(q["対象"], "6-8a", "建具表の文字待ち", {}, "不明", "文字",
                                     q["理由"], info, paper=info["bbox_紙pt"], question=q["番号"],
                                     refs=info.get("頼った値", ())))
    wall_voids, issues = _wall_opening_parts(door_rows, marks, wall_rows, answers, parts, opening_limit_mm2)
    questions.extend(issues)
    _net_openings(floor_rows, openings, "床", "面積_mm2", "開口控除後の面積_mm2")
    records = [*shapes, *primary, *beam_rows, *floor_rows, *wall_rows, *door_rows, *openings, *wall_voids]
    shelved = len(questions)
    carried = [*_compare_shelves(relevant_shelves, records, questions, answers), *later]
    for issue in questions[shelved:]:
        if issue["手"] != "6-10" or issue["状態"] == "閉じた":
            continue
        affected = {row["番号"] for row in records if row.get("問いの番号") == issue["番号"]}
        while next_rows := [r for r in records if r["番号"] not in affected and affected.intersection(r["頼った値"])]:
            for row in next_rows:
                affected.add(row["番号"])
                if row["状態"] == "確定":
                    row.update({"状態": "仮", "確かめ": "未", "理由": issue["理由"], "問いの番号": issue["番号"]})
    changed = [r for r in records if r["出どころ"] in ("AI:Q9", "AI:Q14", "人") and r["状態"] == "確定"]
    if recalculate and changed:
        records = gates.recalculate_dependents(records, changed, recalculate)
        by_number = {row["番号"]: row for row in records}
        for handed_off in (shapes, primary, beam_rows, floor_rows, wall_rows, openings, wall_voids, door_rows):
            handed_off[:] = [by_number[row["番号"]] for row in handed_off]
        _net_openings(floor_rows, openings, "床", "面積_mm2", "開口控除後の面積_mm2")
        _net_openings(wall_rows, wall_voids, "壁", "両面の外形の面積_mm2", "開口控除後の両面の面積_mm2")
    # Contacts between known shapes can be reported even when a different face is still pending.
    body = [*primary, *beam_rows, *wall_rows, *[r for r in floor_rows if r["対象"] != "床の面積の検算"],
            *(r for r in shapes if r["手"] in ("6-9", "6-9a"))]
    all_ids = {r["番号"] for r in [*records, *foundations, *beam_seeds, *prior_records]} | {"小口", "地盤"}
    measurements = {
        LENGTH: [r["値"].get("長さの照合") for r in beam_rows],
        CONTACT: _contact_inventory(body, all_ids),
        JOINERY: [*door_checks, *[False for _ in unread]],
    }
    if unbound:
        pending["部材に結び付かない輪郭"] += len(unbound)
    pending.update(r["理由"] for r in records if r["状態"] in ("仮", "不明"))
    ai_count = sum(ai_roles.attempt_count(r.get("AI の試行", [])) for r in records)
    details_count = sum(q["状態"] == "開いている" for q in questions)
    questions = _bundle_questions(records, questions)
    gate = exit_gate(measurements, records, questions, upstream, pending=pending, ai_count=ai_count,
                     min_ratio=min_ratio, max_open=max_open)
    before_review = len(questions)
    review, calls = _review(reviewer, records, gate, questions, answers, prior_records=prior_records)
    if not review:
        pending["審査の回答が未測定"] += 1
    pending["審査の確認待ち"] += gates.count_pending_reviews(questions[before_review:])
    if review:
        confirmed_issues = [issue["行"] for issue in review["値"]["指摘"] if issue.get("上流がずれる")]
        if confirmed_issues:
            upstream["審査で確定値の不一致を検算"] += len(set(confirmed_issues))
        records.append(review)
    else:
        confirmed_issues = []
    gate = exit_gate(measurements, records, questions, upstream, pending=pending, ai_count=ai_count + calls,
                     min_ratio=min_ratio, max_open=max_open)
    gate["審査"] = review["状態"] if review else "未測定"
    gate["原因の記録"] = sorted(set(confirmed_issues))
    gate["束ねる前の開いた確認項目"] = details_count
    if unbound:
        gate["部材に結び付かない輪郭"] = {"件数": len(unbound), "面積_mm2": None, "元の記録": unbound}
    managed = gates.accept_management(gate, previous_gate, answers, records=[*prior_records, *records], remeasure=remeasure)
    if managed:
        questions.append(managed)
        if gate["管理の問い"]:
            gate["管理の問い"] = managed
    records.extend(later)
    records.append(make_record("S6-gate", "6-門", "部材の形の出口の門", gate,
                               {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]],
                               "検算", gate["門"], {}, refs=[*(r["番号"] for r in records), "S5-gate"],
                               question=managed["番号"] if managed else None))
    return {"gate": gate, "records": records, "questions": questions, "支え": primary, "梁": beam_rows,
            "床": floor_rows, "壁": wall_rows, "建具": door_rows, "開口": [*openings, *wall_voids],
            "棚": carried, "意味の辞書": [*meanings, *new_meanings],
            "流し直し": _shape_replay(records, changed, previous_records, prior_records),
            "帳票の段別測定": list(support_result.get("帳票の段別測定", ())) + gates.internal_report(records)}
