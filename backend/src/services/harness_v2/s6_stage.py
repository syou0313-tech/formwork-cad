"""S6。梁、床、壁の順に形と接する面を読み、実寸の根拠を残す。"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter, defaultdict

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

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
    by_record = {item["記録"]: item for item in dimensions}
    for key, candidate in numbered.items():
        pair = [other, other]
        pair[side] = candidate
        measured, refs = _end_measurement(rails, pair, width, written, dimensions)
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
        if candidate:
            pair = [other, other]
            pair[side] = candidate
            measured, _ = _end_measurement(rails, pair, width, written, dimensions)
            if measured and measured["長さの照合"]:
                return None, None
        return None, "端を確かめられないか、寸法の文字と合わない"

    wide = schedules._wider_crop(paper, job["raw"]) if job.get("raw") else {}
    yes, trace = schedules._ask(judge, "Q9", request, validate,
                                {"切り出し_紙pt": wide.get("bbox_紙pt", paper)})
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
        q = _question(f"{number}-ends", "6-3", job, "梁の両端の面を確かめてください", reason,
                      form="I3", paper=paper)
        q["受ける形"] = {side: [c["番号"] for c in options] for side, options in zip(sides, choices)}
        q["候補"] = list(dict.fromkeys(c["番号"] for options in choices for c in options))
        answer_keys = dict(enumerate(sides))
    q["端の候補"] = {side: options for side, options in zip(sides, choices)}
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


def _beam(source, seeds, support_rows, job, sections, defaults, dimensions, judge, answers, *, member_index=None):
    value = dict(source["値"])
    number = f"{source['番号']}-S6"
    paper = _paper(source)
    refs = [source["番号"], *source.get("頼った値", ())]
    questions, trace = [], []
    step = "6-1" if value.get("符号") else "6-4"
    width, section_rows = _beam_source_parts(source, job, sections, defaults)
    refs.extend(r["番号"] for r in section_rows)
    if len(section_rows) == 1:
        refs.extend(section_rows[0].get("頼った値", ()))
        value["断面の記録"] = section_rows[0]["番号"]
        section = section_rows[0]["値"]
        value["断面"] = schedules._dimension_mm(section.get("断面") or {})
        value["断面の根拠の位置"] = section_rows[0].get("根拠の位置")
    if value.get("階識別子") and value.get("断面の記録"):
        value["上の階の柱へ渡す断面"] = {"梁": number, "断面の記録": value["断面の記録"],
                                        "階識別子": value["階識別子"], "符号": value.get("符号")}
    rails = value.get("線の端_mm") if job.get("土台") else None
    generated = False
    if not rails and job.get("土台") and not value.get("線の絞り込み", {}).get("候補"):
        seen, source_line = _single_rail(source, job)
        if seen:
            step = "6-2"
            new = geometry.second_rail(seen, width, offset_side=value.get("片寄り側"),
                                       grid_point=_grid_point(seen, job))
            value.update({"見える線_mm": seen, "原線": source_line, "補った線_mm": new})
            if source_line in job.get("破線の根拠", {}):
                provenance = job["破線の根拠"][source_line]
                value["元の破線"] = provenance
                refs.append(symbols._rail_record_number(job, source_line))
            if new:
                rails = [seen, new]
                check = value.get("詳細図の照合") or {}
                generated = not (check.get("記録") and check.get("補った線_mm") == new)
                if not generated:
                    refs.append(check["記録"])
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
    if beam_ready and raw_measure and raw_measure["幅の照合"]:
        if member_index is None:
            members = _candidate_members(support_rows, seeds, job)
            nearby = [members, members]
        else:
            nearby = [[r["値"] for r in member_index(LineString([line[side] for line in rails]), geometry.TOLERANCE_MM)]
                      for side in (0, 1)]
        choices = [geometry.end_candidates(rails, [m for m in members if m["番号"] != source["番号"]],
                                           side, width_mm=width) for side, members in enumerate(nearby)]
        picked = value.get("両端の支え") or {}
        for side, key in enumerate(("始端", "終端")):
            prior = [c for c in choices[side] if c["番号"] == picked.get(key)]
            if prior:
                choices[side] = prior
        chosen, questions, trace = _choose_ends(number, job, value, rails, choices, width, written,
                                                dimensions, judge, paper, answers)
    both = all(chosen) and chosen[0]["番号"] != chosen[1]["番号"]
    measurement, face_refs = _end_measurement(rails, chosen, width, written, dimensions)
    refs.extend(face_refs)
    if not measurement and raw_measure:
        value["線を測った長さ_mm"] = raw_measure["長さ_mm"]
        measurement = {**raw_measure, "長さ_mm": None, "長さの照合": None}
    if measurement:
        value.update(measurement)
    else:
        value.update({"幅_mm": width, "長さ_mm": None, "長さの照合": None})
    provisional_polygon = (
        geometry.beam_polygon(measurement["面の線_mm"]) if measurement else None
    )
    if rails and not both and value.get("支えの面_mm"):
        fallback = geometry.beam_measure(rails, width, written,
                                         end_faces=[value["支えの面_mm"][at] for at in ("始端", "終端")])
        value["柱面で切った仮の長さ_mm"] = fallback["長さ_mm"] if fallback else None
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
    human_end = any(q["手"] == "6-3" and q["状態"] == "閉じた" for q in questions)
    question_no = next((q["番号"] for q in questions if q["状態"] != "閉じた"), None)
    if question_no is None:
        question_no = questions[0]["番号"] if human_end or human_length else (
            first_question if state != "確定" else None
        )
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
    higher = sorted((entry["高さ_1階基準_mm"], name) for name, entry in entries.items()
                    if entry.get("状態") == "確定" and entry["高さ_1階基準_mm"] > ground)
    if not higher:
        return {}
    elevation, next_floor = higher[0]
    tag = re.sub(r"[^0-9A-Za-z]+", "", building) or "all"

    def overlap(rows, target):
        return [(row, p.intersection(footprint).area)
                for row in rows if row["状態"] == "確定" and row["値"].get("棟") == value.get("棟")
                and row["値"].get("階識別子") == target
                and (p := geometry.polygon_of(row["値"].get("外周_mm"))) is not None
                and p.intersection(footprint).area > geometry.EPSILON_MM]

    above = overlap(beams, next_floor)
    lower = overlap(slabs, floor)
    if not above:
        upper = overlap(slabs, next_floor)
        if len(upper) != 1:
            return {}
        (row, contact), = upper
        depth = row["値"].get("厚さ_mm")
        offset = row["値"].get("天端の床からの高さ_mm", 0)
    else:
        if len(above) != 1:
            return {}
        (row, contact), = above
        depth = (row["値"].get("断面") or {}).get("せい_mm")
        offset = row["値"].get("天端の床からの高さ_mm")
        if offset is None and (book.get("梁天端の既定") or {}).get("状態") == "確定":
            offset = book["梁天端の既定"].get("床からの高さ_mm")
    if not tables._positive_number(depth) or type(offset) not in (int, float):
        return {}
    refs = [f"S2-height-{tag}-{floor}", f"S2-height-{tag}-{next_floor}", row["番号"]]
    if len(lower) == 1:
        refs.append(lower[0][0]["番号"])
    return {"下端_mm": 0, "上端_mm": elevation - ground + offset - depth,
            "上に接する部材": row["番号"], "下に接する部材": lower[0][0]["番号"] if len(lower) == 1 else None,
            "上の接続面積_mm2": contact, "頼った値": refs}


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
            value["外周_mm"] = _from_polygon(polygon)
        refs.extend(height.get("頼った値", ()))
        if polygon is None or ambiguous or value.get("高さ_mm") is None or not upper:
            q = _question(number, "6-7", job, "壁の端と高さの基準を確かめてください",
                          "柱の面・上の梁下または床下・床の基準が確認待ち", form="I1", paper=paper,
                          fields={"階識別子": value.get("階識別子"), "下端_mm": "床から", "上端_mm": "床から",
                                  "上に接する部材": "梁または床の記録番号", "高さの根拠": "図番と図面の位置"})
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


def _outline(job, edge_sources, answers, *, tolerance):
    number = f"{job['番号']}-S6-outline"
    polygon, open_edges = geometry.outline(edge_sources)
    written = geometry.grid_perimeter(polygon, job["土台"].get("通り芯_mm"), tolerance=tolerance)
    perimeter = polygon.length if polygon is not None else None
    checked = bool(perimeter is not None and written is not None and abs(perimeter - written) <= tolerance and not open_edges)
    q = None
    if not checked:
        q = _question(number, "6-0", job, "外周の閉じない場所と通り芯間の寸法を確かめてください",
                      "外形が閉じないか、外周の通り芯の寸法と合わない",
                      paper=job["図の範囲_紙pt"], fields={"外周_紙pt": "外周を順に選ぶ", "周長_mm": "通り芯の寸法の和"})
        submitted = answers.get(q["番号"])
        if isinstance(submitted, dict) and job.get("土台"):
            points = submitted.get("外周_紙pt")
            if (isinstance(points, list) and len(points) >= 3
                    and all(isinstance(p, (list, tuple)) and len(p) == 2
                            and all(type(v) in (int, float) and math.isfinite(v) for v in p)
                            and tables._inside(job["図の範囲_紙pt"], *p) for p in points)):
                transform, _ = symbols._building_coordinates(job["土台"])
                proposal = geometry.polygon_of([transform(p) for p in points])
                if proposal is not None:
                    check = geometry.grid_perimeter(proposal, job["土台"]["通り芯_mm"], tolerance=tolerance)
                    if check is not None and submitted.get("周長_mm") == check and abs(proposal.length - check) <= tolerance:
                        polygon, perimeter, written, checked = proposal, proposal.length, check, True
                        q.update({"状態": "閉じた", "答え": submitted})
    value = {"外周_mm": _from_polygon(polygon), "面積_mm2": polygon.area if polygon is not None else None,
             "外形の長さ_mm": perimeter, "外周の通り芯間の和_mm": written, "閉じない辺_mm": open_edges}
    row = make_record(number, "6-0", "建物の外形", value, "確定" if checked else "仮",
                      "人" if q and q["状態"] == "閉じた" else "線",
                      "外形と通り芯間の寸法を照合した" if checked else "外周を確かめられない",
                      job, paper=job["図の範囲_紙pt"], refs=job["頼った値"], question=q["番号"] if q else None)
    return row, q, polygon


def _floor_rows(job, outline, slab_edges, marks, beams, columns, sections, defaults, answers, *, cutouts=()):
    certified = [row for row in [*beams, *columns] if row["状態"] == "確定"]
    contacts = _named_contact_shapes(certified)
    regions, gaps = geometry.floor_regions([p for _, p in contacts], slab_edges)
    if outline is not None:
        regions = [part for region in regions for part in geometry.parts(region.intersection(outline), "Polygon")]
    remaining = [p for p in regions if not any(o.covers(p) for o in cutouts)]
    regions = [
        Polygon(p.exterior, [ring.coords for ring in p.interiors
                              if not any(o.equals(Polygon(ring)) for o in cutouts)])
        for p in remaining
    ]
    rows, queries, adopted = [], [], []
    for i, region in enumerate(regions, 1):
        number = f"{job['番号']}-S6-floor-{i}"
        evidence = [mark for mark in marks if region.covers(Point(mark["位置_mm"]))]
        code = evidence[0]["符号"] if len({m["符号"] for m in evidence}) == 1 else None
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
        if len({m["符号"] for m in evidence}) > 1:
            state = "仮"
            queries.append(_question(number, "6-5", job, "この区画の符号を一つに確かめてください",
                                     "一つの区画に複数の符号がある", form="I3",
                                     options=sorted({m["符号"] for m in evidence}), paper=box))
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
        q = _question(number, "6-5", job, "床の閉じない辺を確かめてください", "床の区画が閉じない",
                      paper=job["図の範囲_紙pt"])
        queries.append(q)
        rows.append(make_record(number, "6-5", "床の輪郭待ち", {"閉じない辺_mm": gaps},
                                "仮", "線", "床の区画が閉じない", job, refs=job["頼った値"], question=q["番号"]))
    if outline is not None and (adopted or contacts):
        occupied = unary_union([p for _, p in contacts])
        candidate = outline.difference(occupied).area
        measured = unary_union(adopted).area
        if not math.isclose(candidate, measured, abs_tol=geometry.EPSILON_MM):
            n = f"{job['番号']}-S6-floor-area"
            reason = "床の区画の面積の和と、外形から柱・梁を除いた面積が合わない"
            q = _question(n, "6-5", job, "閉じていない床の区画を確かめてください", reason, paper=job["図の範囲_紙pt"])
            queries.append(q)
            for row in rows:
                if row["対象"] == "床の範囲" and row["状態"] == "確定":
                    row.update({"状態": "仮", "確かめ": "未", "理由": reason, "問いの番号": q["番号"]})
            rows.append(make_record(n, "6-5", "床の面積の検算",
                                    {"外形から柱・梁を除いた面積_mm2": candidate, "区画の面積_mm2": measured,
                                     "流し直し": "9-3"}, "仮", "検算", reason, job,
                                    refs=[*job["頼った値"], *(r["番号"] for r in rows)], question=q["番号"]))
    return rows, queries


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
        closes, _ = geometry.polygonize_edges(plan_edges)
        near = [region for region in closes if region.covers(Point(center))]
        isolated = [region for region in near if any(p.covers(region) and not p.equals(region) for _, p in regions)]
        candidates.append({"記号": text, "原文": word["text"] if note else None,
                           "外周_mm": _from_polygon(isolated[0]) if len(isolated) == 1 else None,
                           "bbox_紙pt": word["bbox"], "頼った値": job["頼った値"]})
    distinct = set()
    for i, evidence in enumerate(candidates, 1):
        number = f"{job['番号']}-S6-floor-void-{i}"
        polygon = geometry.polygon_of(evidence.get("外周_mm"))
        exists = polygon is not None and polygon.wkb in distinct
        if exists:
            continue
        if polygon is not None:
            distinct.add(polygon.wkb)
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
        q = None
        if not known or len(owners) != 1 or polygon is None:
            q = _question(number, "6-6", job, "床開口の記号と閉じる範囲を確かめてください",
                          "記号の意味か、開口の閉じる位置が未確定", form="I3", paper=paper,
                          options=("床の開口", "床の開口ではない"))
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
            if isinstance(response, dict) and response.get("選んだ") == "床の開口" and len(owners) == 1:
                known = True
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
        if trace:
            row["AI の答え"] = trace["答え"]
            row["AI の試行"] = trace["試行"]
        rows.append(row)
    return rows, questions


def _door_ledger(table, marks, walls, meanings, judge, answers):
    """同じ記号について、表の一行、伏図の個数、壁の位置を結ぶ。"""
    rows, questions, additions = [], [], []
    matches = details.joinery_counts(table, marks)
    for i, (code, counts) in enumerate(matches.items(), 1):
        number = f"S6-joinery-{i}"
        entries = [entry for entry in table if entry["記号"] == code]
        occurrences = [mark for mark in marks if mark["記号"] == code]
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
        ready = len(entries) == 1 and counts[0] == counts[1] and all(
            tables._positive_number(chosen.get(k)) for k in ("幅_mm", "高さ_mm")
        )
        q = None
        human_kind = False
        if not (ready and kind) or answer or chosen.get("AI の試行"):
            step = "6-8b" if ready else "6-8a"
            reason = "建具の種類を人が確かめる" if ready else "建具表の内法か、平面図の個数が一致しない"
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
            "種類の状態": "確定" if kind_confirmed else "仮" if kind else "不明",
            "寸法の候補": [{k: e.get(k) for k in ("幅_mm", "高さ_mm", "個数", "切り出し")} for e in entries],
            "平面図の根拠": [{k: o.get(k) for k in ("頁", "壁", "位置_mm", "bbox_紙pt")} for o in occurrences],
        }
        if not entries and occurrences:
            value["伏図で測った仮の幅_mm"] = mark.get("伏図の幅_mm")
            value["仮の高さ_mm"] = mark.get("仮の高さ_mm")
        row = make_record(number, "6-8b" if answer else "6-8a", "建具の台帳", value,
                          "確定" if confirmed else "仮", "人" if human_kind else "AI:Q14" if answer else
                          chosen.get("出どころ", "リスト") if entries else "文字",
                          "建具の内法・種類・個数を照合した" if confirmed else "建具の内法・種類・個数を確認待ち",
                          job, paper=paper, refs=[*(o.get("壁") for o in occurrences),
                          *(n for entry in entries for n in entry.get("頼った値", ()))], question=q["番号"] if q else None)
        if trace:
            _with_trace(row, trace, "Q14", bool(answer))
        if cell_trials:
            row["AI の試行"] = [*cell_trials, *row.get("AI の試行", ())]
            row["AI の答え"] = [trial["答え"] for trial in row["AI の試行"]]
        rows.append(row)
    return rows, questions, additions, [a == b for a, b in matches.values()]


def _wall_openings(ledger, marks, walls, *, opening_limit_mm2):
    by_code = {row["値"]["記号"]: row for row in ledger}
    by_wall = {row["番号"]: row for row in walls}
    rows, queries = [], []
    for i, mark in enumerate(marks, 1):
        code = mark["記号"]
        number = f"S6-wall-opening-{i}"
        job = mark.get("図の情報") or {}
        wall = by_wall.get(mark.get("壁"))
        entry = by_code.get(code)
        value = entry["値"] if entry else {}
        known = (wall and entry and entry["状態"] == "確定"
                 and value["種類"] != "壁の開口ではない（家具・間仕切り など）")
        excluded = entry and entry["状態"] == "確定" and value["種類"] == "壁の開口ではない（家具・間仕切り など）"
        width, height = value.get("幅_mm"), value.get("高さ_mm")
        # 見付座標は壁の長手と、その階の床からの高さの mm。平面は別の欄で残す。
        start = mark.get("壁の端からの距離_mm")
        base = mark.get("床からの開口下端_mm")
        if base is None and value.get("種類") in ("ドア・出入口", "シャッター・大きな出入口"):
            base = wall["値"].get("下端_mm") if wall else None
        if start is None and mark.get("位置_mm") and wall:
            rails = wall["値"].get("線の端_mm")
            if rails:
                start = LineString(rails[0]).project(Point(mark["位置_mm"])) - width / 2 if width else None
        position_known = all(type(n) in (int, float) and math.isfinite(n) for n in (start, base))
        output = {"記号": code, "壁": wall["番号"] if wall else None, "位置_mm": mark.get("位置_mm"),
                  "床からの開口下端_mm": base, "壁の端からの距離_mm": start,
                  "控除する面積_mm2": None, "抜く": None}
        edges = []
        if known:
            if position_known:
                ring = [(start, base), (start + width, base), (start + width, base + height), (start, base + height)]
                measurement = details.wall_opening(value, ring, limit_mm2=opening_limit_mm2)
            else:
                measurement = geometry.opening(width * height, (), wall["番号"], limit_mm2=opening_limit_mm2, faces=2)
            edges = measurement.pop("辺ごとの接する物")
            for edge in edges:
                edge["座標"] = "壁に沿った距離と、階の床からの高さ_mm"
                edge["接する物"] = wall["番号"]
            output.update(measurement)
        elif excluded:
            output.update({"控除する面積_mm2": 0, "抜く": False, "対象外": True})
        complete = bool(excluded or known and position_known)
        q = None
        if not complete:
            q = _question(number, "6-8", job, "この開口の内法と壁の位置を確認してください",
                          "壁・建具の内法または開口の上下位置を確認待ち", paper=mark.get("bbox_紙pt"), form="I1")
            queries.append(q)
            if not known:
                output["仮の扱い"] = "壁から抜かない"
        rows.append(make_record(number, "6-8", "壁の開口", output, "確定" if complete else "仮",
                                "リスト" if entry else "文字", "建具の根拠を壁に結んだ" if complete else
                                "開口を確かめるまで控除を保留", job, paper=mark.get("bbox_紙pt"),
                                refs=[wall["番号"] if wall else None, entry["番号"] if entry else None],
                                edges=edges, question=q["番号"] if q else None))
    return rows, queries


def _net_openings(owners, openings, key, gross, net):
    by_owner = defaultdict(list)
    for opening in openings:
        by_owner[opening["値"].get(key)].append(opening)
    for owner in owners:
        if owner["値"].get(gross) is None:
            continue
        candidates = by_owner[owner["番号"]]
        valid = [opening for opening in candidates if opening["状態"] == "確定"]
        deduction = sum(opening["値"]["控除する面積_mm2"] for opening in valid)
        quantity = owner["値"][gross]
        if len(valid) == len(candidates) and deduction <= quantity:
            owner["値"].update({"開口の控除_mm2": deduction, net: quantity - deduction})
        else:
            owner["値"].update({"開口の控除候補_mm2": deduction, net: None})
            owner.update({"状態": "仮", "確かめ": "未", "理由": "開口が未確認か、開口面積が外形を超える"})
        # The openings already refer to the body. Keep the quantification links separate from the shape graph.
        owner["値"]["開口の記録"] = [opening["番号"] for opening in candidates]


def manual_proof(step, location, routes, response):
    return {"場所": location, "手": step,
            "試した道": [{"道": name, "足りない物": what}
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
            measured = details.small_part(source.get("断面の辺"), source.get("長さ_mm"), source.get("断面の記録"))
            if measured:
                value.update(measured)
                refs.append(source["断面の記録"])
            else:
                reason = "小物の断面または伏図の長さが足りない"
        else:
            measured = None
            answer, reason = details.ground_face(source.get("部材の種類"), source.get("面"), source.get("接する物"),
                                                 note=source.get("注記"), adjacent=source.get("隣地が近い"),
                                                 slope=source.get("勾配"))
            value.update({"型枠あり": answer, "出どころ": reason})
            origin = reason
            if answer is None:
                state = "仮"
            if answer is None:
                q = _question(number, step, job, "この地盤に接する面に型枠を使いますか", reason, form="I3",
                              options=("型枠あり", "型枠なし", "捨て型枠"), paper=paper)
                response = answers.get(q["番号"])
                if isinstance(response, dict) and response.get("選んだ") in q["候補"]:
                    value.update({"型枠あり": response["選んだ"] != "型枠なし", "出どころ": "人"})
                    state, origin = "確定", "人"
                    q.update({"状態": "閉じた", "答え": response})
        if step != "6-9b" and measured is None:
            q = _question(number, step, job, "詳細図の寸法か手拾いの根拠を入力してください", reason,
                          form="I7", paper=paper, fields={"数量": "数", "単位": "単位", "根拠": "図番と計算式"})
            image = crop_image(job["頁番号"], paper) if crop_image and paper else None
            placement = source.get("通り")
            response = answers.get(q["番号"])
            if manual_quantity.png_crop(image) and placement and kind:
                location = {"図番": job["頁"], "切り出し画像": image, "通り": placement}
                directions = (
                    "詳細図の寸法を読めない", "伏図の区画・段線とリストから必要な寸法が決まらない",
                    "位置を示して手拾いの数量を聞く",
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
                          question=q["番号"] if q else None)
        if proof:
            row["手拾いの証明"] = proof
        rows.append(row)
    return rows, queries


def _contact_pass(row, allowed):
    edges = row.get("辺ごとの接する物") or []
    if not edges:
        return False
    polygon = geometry.polygon_of(row["値"].get("外周_mm"))
    if polygon is not None:
        planar_edges = [LineString(e["辺"]) for e in edges if e.get("辺") and str(e.get("面", "")).startswith("側面")]
        if not planar_edges or polygon.boundary.difference(unary_union(planar_edges)).length > geometry.EPSILON_MM:
            return False
    return all(
        edge.get("辺") and edge.get("接する物") in allowed
        for edge in edges
    )


def exit_gate(measurements, records, questions, upstream, *, pending=None, ai_count=0,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    short, bad = Counter(pending or {}), Counter(upstream)
    metrics = {name: [sum(result is True for result in measurements[name]), len(measurements[name])] for name in METRICS}
    success, count = (sum(result[k] for result in metrics.values()) for k in (0, 1))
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
            "AI に聞いた回数": ai_count, "手拾い": len(manual), "仮": assumptions, "開いた問い": open_count}
    gate["管理の問い"] = gates.management_question("Q-S6-gate", "S6", "部材の形", gate)
    return gate


def _review(reviewer, records, gate, questions, answers):
    if not reviewer:
        return None, 0
    spec = ai_roles.spec("Q12")
    table = [{
        "行": row["番号"], "手": row["手"], "状態": row["状態"], "根拠": row["頼った値"],
        "値": {key: value for key, value in row["値"].items()
               if isinstance(value, (int, float, bool)) and (key.endswith(("_mm", "_mm2")) or key.endswith("個数"))},
        "辺の数": len(row["辺ごとの接する物"]),
    } for row in records]
    request = {"型": "Q12", "番号": "Q12-S6", "役": spec["role"],
               "問い": spec["prompt"].replace("{段の名前}", "部材の形"), "表": table, "門の数": gate}
    reply, attempts = gates.review_attempts(reviewer, request)
    issues, review_questions = [], []
    by_number = {row["番号"]: row for row in records}
    for i, issue in enumerate(reply["ありえない"], 1):
        source = by_number.get(issue["行"])
        value = source["値"] if source else {}
        raw, measured = value.get("寸法の文字_mm"), value.get("長さ_mm")
        checked = bool(type(raw) in (int, float) and type(measured) in (int, float)
                       and str(issue["数字"]) in (str(raw), str(measured))
                       and abs(measured - raw) > geometry.TOLERANCE_MM
                       and issue["合わない相手"] in ("寸法の文字", "線の長さ"))
        if checked:
            issues.append({**issue, "確かめ": "通った", "根拠": source["頼った値"]})
            continue
        number = f"S6-review-{i}"
        q = _question(number, "6-門", {}, "審査の指摘と根拠を確かめてください",
                      "元の記録から指摘を独立に確かめられない", form="I6", options=gates.I6_CHOICES,
                      fields={"選んだ": list(gates.I6_CHOICES), "理由": "空でない理由"})
        q["対象の記録"] = issue["行"]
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


def _compare_shelves(shelves, records, questions):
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
        copy = {**shelf, "後の読み": [{"記録": r["番号"], **{k: r["値"].get(k) for k in fields}} for r in matches],
                "出どころが別か": different, "行き先": "数量に使った（S6）" if different else "後回し（S6 の照合）"}
        carry.append({**row, "仮置き": copy})
        if not matched and matches:
            reason = "棚の最初の読みと部材形状が食い違う"
            q = _question(f"{row['番号']}-S6", "6-10", {}, "棚と図面の両方を確かめてください", reason, form="I3")
            q.update({"最初の読み": first, "後の読み": copy["後の読み"]})
            questions.append(q)
            for candidate in matches:
                candidate.update({"状態": "仮", "確かめ": "未", "理由": reason, "問いの番号": q["番号"]})
                candidate["頼った値"].append(row["番号"])
    return carry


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
                table.append(row)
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
            normalized.append({
                "記号": code, "記号の原文": row["記号"], "名称": row["名称"], "幅の原文": row["幅"], "高さの原文": row["高さ"],
                "幅_mm": width, "高さ_mm": height, "個数": int(count),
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


def _raw_opening_marks(jobs, table, walls, *, opening_symbol):
    entries = {r["記号"] for r in table}
    result = []
    locations = {wall["番号"]: _paper(wall) for wall in walls}
    for job in jobs.values():
        shapes = _named_contact_shapes(_scoped(walls, job))
        dimensions = job.get("寸法の根拠", ())
        transform = symbols._building_coordinates(job["土台"])[0] if job.get("土台") else None
        for word in job.get("原文", ()):
            text = tables._norm(word["text"])
            match = details.JOINERY_SYMBOL.fullmatch(text)
            if not match or (text not in entries and match[1] not in details.JOINERY_PREFIXES and text not in opening_symbol):
                continue
            point = transform(tables._centre(word)) if transform else None
            candidate = [n for n, shape in shapes if point and shape.covers(Point(point))]
            width = [d["寸法_mm"] for d in dimensions if point and LineString(d["端_mm"]).distance(Point(point)) <= geometry.TOLERANCE_MM]
            wall = candidate[0] if len(candidate) == 1 else None
            crop = geometry.planar.box_of([
                *geometry.planar.corners(word["bbox"]),
                *geometry.planar.corners(locations[wall]),
            ]) if wall and locations.get(wall) else None
            result.append({"記号": text, "図の情報": job, "位置_mm": point, "頁": job["頁"], "bbox_紙pt": word["bbox"],
                           "壁": wall,
                           "壁の切り出し": {"頁": job["頁番号"], "bbox_紙pt": crop} if crop else None,
                           "伏図の幅_mm": width[0] if len(set(width)) == 1 else None})
    return result


def _misc_observations(job, confirmed_shapes, outer, stair_details, base):
    rows = []
    transform = symbols._building_coordinates(job["土台"])[0] if job.get("土台") else None
    for word in job.get("原文", ()):
        text = roles.norm(word["text"])
        kind = "階段" if text.startswith("階段") else next((k for k in SMALL_WORDS if text.startswith(k)), None)
        if not kind:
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
            steps = re.search(r"段線\s*[:=]?\s*(\d+)\s*本", text)
            if steps:
                item["平面の段線の数"] = int(steps[1])
            floor = levels.floor_identifier(job["床の階"])
            ledger = base.get("高さ", {}).get(job["棟"] or levels.WHOLE, {})
            heights = [rise for pair, rise in ledger.get("階高", {}).items() if floor and pair.startswith(f"{floor}→")]
            if len(heights) == 1:
                item["床の差_mm"] = heights[0]
            item.setdefault("幅_mm", details.stair_dimensions(word["text"]).get("幅_mm"))
        rows.append(item)
    if job["床の階"] == "基礎":
        for shape in confirmed_shapes:
            value = shape["値"]
            kind = value.get("種類") or ("基礎梁" if shape["対象"] == "梁の形" else "基礎")
            footprint = geometry.polygon_of(value.get("外周_mm"))
            if footprint is not None:
                for edge in geometry.ring_edges(footprint):
                    if outer is not None and outer.boundary.distance(LineString(edge)) > geometry.TOLERANCE_MM:
                        continue
                    rows.append({
                        "種類": "地盤面", "部材の種類": kind, "面": "側面", "接する物": "地盤",
                        "隣地が近い": None, "部材": shape["番号"], "頼った値": [shape["番号"]],
                        "辺ごとの接する物": [{"辺": list(edge), "面": "側面", "接する物": "地盤"}],
                        "bbox_紙pt": _paper(shape),
                    })
            for edge in shape.get("辺ごとの接する物") or ():
                if edge["接する物"] == "地盤":
                    rows.append({"種類": "地盤面", "部材の種類": value.get("種類"), "面": edge.get("面", "側面"),
                                 "接する物": "地盤", "頼った値": [shape["番号"]],
                                 "辺ごとの接する物": [edge], "bbox_紙pt": _paper(shape)})
    return rows


def _read_stair_details(raw_pages, roles_result, tag):
    result = defaultdict(list)
    for page in roles_result["pages"]:
        title = page.get("図名") or ""
        raw = raw_pages.get(page["page"])
        if "階段" not in title or "詳細" not in title or raw is None or raw.error or page.get("版の保留"):
            continue
        for word in raw.words:
            text = unicodedata.normalize("NFKC", word["text"])
            code = details.STAIR_TAG.search(text.upper())
            values = details.stair_dimensions(text)
            if code and values:
                ref = f"S0-{tag}-p{page['page']}-raw"
                result[code[0].replace(" ", "")].append({
                    **values, "詳細の記録": ref, "頼った値": [ref],
                    "詳細の位置": {"頁": page.get("図番") or f"p{page['page']}", "bbox_紙pt": word["bbox"]},
                })
    return result


def run_stage(truth, page_roles, base, list_result, symbol_result, support_result, raw_pages, *,
              evidence=None, shelves=None, meanings=(), answers=None, reader=None, judge=None, reviewer=None,
              crop_image=None, previous_gate=None, prior_records=(), remeasure=None, recalculate=None,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN, tolerance=geometry.TOLERANCE_MM,
              opening_limit_mm2=geometry.OPENING_LIMIT_MM2, parts=None):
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

        def measure():
            row, issues = _beam(source, beam_seeds, foundations, job, sections, defaults,
                                job.get("寸法の根拠", ()), judge, answers, member_index=member_indices.get(key))
            return [row, issues], {q["番号"] for q in issues}

        if parts is None:
            row, issues = measure()[0]
        else:
            width, linked = _beam_source_parts(source, job, sections, defaults)
            refs = [source["番号"], *job["頼った値"], *(r["番号"] for r in linked)]
            row, issues = parts.calculate(f"{source['番号']}:梁の形", refs,
                                           [source, scope_versions.get(key), width, linked], measure)
        beam_rows.append(row)
        questions.extend(issues)
    primary = []
    for row in foundations:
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
        status = row["状態"] if contacts and not upstream else "仮"
        draft = make_record(f"{number}-S6-shape", "6-10", "支えの形",
                            {**value, "元の部材": number, "外周_mm": _from_polygon(footprint)}, status, "線",
                            "支えと周囲の部材の平面形を保持した", job, paper=_paper(row),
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
            {"記号": "×", "意味": "床の開口", "外周_mm": _from_polygon(polygon),
             "bbox_紙pt": geometry.planar.box_of([job["紙面に戻す"](p) for p in polygon.exterior.coords]),
             "頼った値": job["頼った値"]} for polygon in crossed
        )]
        cutouts = [polygon for item in observed_voids
                   if (item.get("意味") == "床の開口" or item.get("記号") in VOID_WORDS)
                   and (polygon := geometry.polygon_of(item.get("外周_mm"))) is not None]
        floors, issues = _floor_rows(job, outer, slab_edges, marks, plot_beams, plot_columns,
                                     sections, defaults, answers, cutouts=cutouts)
        for floor in floors:
            floor["頼った値"].append(outline_row["番号"])
            if outline_row["状態"] != "確定" and floor["状態"] == "確定":
                floor.update({"状態": "仮", "確かめ": "未", "理由": "建物の外形の検算待ち"})
        floor_rows.extend(floors)
        questions.extend(issues)
        floor_voids, issues = _floor_voids(job, floors, observed_voids, meanings, answers,
                                          opening_limit_mm2=opening_limit_mm2, judge=judge)
        openings.extend(floor_voids)
        questions.extend(issues)
        observed = _misc_observations(job, [*plot_columns, *plot_beams], outer, stair_details, base)
        misc, issues = _misc_rows(job, [*observed, *extra.get("詳細", ())],
                                  crop_image, answers, tolerance=tolerance)
        shapes.extend(misc)
        questions.extend(issues)
    for source in wall_seeds:
        job = job_for(source)
        if upstream:
            job = {**job, "土台": None}
        matching = evidence.get("壁の高さ", {}).get(source["番号"]) or _height_for_wall(source, beam_rows, floor_rows, base)
        related = {r["番号"] for r in [*beam_rows, *floor_rows] if r["状態"] == "確定"}
        row, issues = _wall(source, job, _scoped(foundations, job), sections, defaults, matching, answers, related=related)
        wall_rows.append(row)
        questions.extend(issues)
    pending_slabs, issues = _pending_floor_marks(symbol_result.get("符号", ()), floor_rows, job_for)
    floor_rows.extend(pending_slabs)
    questions.extend(issues)
    table, empty_tables = _read_joinery(raw_pages, page_roles, truth, reader=reader) if not upstream else ([], [])
    entered, issues, unread = _enter_joinery_tables(empty_tables, answers)
    table.extend(entered)
    questions.extend(issues)
    table.extend(evidence.get("建具表", ()))
    marks = [] if upstream else _raw_opening_marks(jobs, table, wall_rows, opening_symbol=evidence.get("建具の記号", ()))
    marks = [*marks, *evidence.get("平面図の建具", ())] if not upstream else []
    door_rows, issues, new_meanings, door_checks = _door_ledger(table, marks, wall_rows, meanings, judge, answers)
    questions.extend(issues)
    for info, q in unread:
        door_rows.append(make_record(q["対象"], "6-8a", "建具表の文字待ち", {}, "不明", "文字",
                                     q["理由"], info, paper=info["bbox_紙pt"], question=q["番号"],
                                     refs=info.get("頼った値", ())))
    wall_voids, issues = _wall_openings(door_rows, marks, wall_rows, opening_limit_mm2=opening_limit_mm2)
    questions.extend(issues)
    _net_openings(floor_rows, openings, "床", "面積_mm2", "開口控除後の面積_mm2")
    _net_openings(wall_rows, wall_voids, "壁", "両面の外形の面積_mm2", "開口控除後の両面の面積_mm2")
    records = [*shapes, *primary, *beam_rows, *floor_rows, *wall_rows, *door_rows, *openings, *wall_voids]
    shelved = len(questions)
    carried = [*_compare_shelves(relevant_shelves, records, questions), *later]
    for issue in questions[shelved:]:
        if issue["手"] != "6-10":
            continue
        affected = {row["番号"] for row in records if row.get("問いの番号") == issue["番号"]}
        while next_rows := [r for r in records if r["番号"] not in affected and affected.intersection(r["頼った値"])]:
            for row in next_rows:
                affected.add(row["番号"])
                if row["状態"] == "確定":
                    row.update({"状態": "仮", "確かめ": "未", "理由": issue["理由"], "問いの番号": issue["番号"]})
    # Contacts between known shapes can be reported even when a different face is still pending.
    body = [*primary, *beam_rows, *wall_rows, *[r for r in floor_rows if r["対象"] != "床の面積の検算"],
            *(r for r in shapes if r["手"] in ("6-9", "6-9a"))]
    all_ids = {r["番号"] for r in [*records, *foundations, *beam_seeds, *prior_records]} | {"小口", "地盤"}
    measurements = {
        LENGTH: [r["値"].get("長さの照合") for r in beam_rows],
        CONTACT: [_contact_pass(r, all_ids) for r in body],
        JOINERY: [*door_checks, *[False for _ in unread]],
    }
    pending.update(r["理由"] for r in records if r["状態"] in ("仮", "不明"))
    ai_count = sum(ai_roles.attempt_count(r.get("AI の試行", [])) for r in records)
    details_count = sum(q["状態"] == "開いている" for q in questions)
    questions = _bundle_questions(records, questions)
    gate = exit_gate(measurements, records, questions, upstream, pending=pending, ai_count=ai_count,
                     min_ratio=min_ratio, max_open=max_open)
    before_review = len(questions)
    review, calls = _review(reviewer, records, gate, questions, answers)
    if not review:
        pending["審査の回答が未測定"] += 1
    pending["審査の確認待ち"] += gates.count_pending_reviews(questions[before_review:])
    if review:
        records.append(review)
    gate = exit_gate(measurements, records, questions, upstream, pending=pending, ai_count=ai_count + calls,
                     min_ratio=min_ratio, max_open=max_open)
    gate["審査"] = review["状態"] if review else "未測定"
    gate["束ねる前の開いた確認項目"] = details_count
    managed = gates.accept_management(gate, previous_gate, answers, records=[*prior_records, *records], remeasure=remeasure)
    if managed:
        questions.append(managed)
        if gate["管理の問い"]:
            gate["管理の問い"] = managed
    changed = [r for r in records if r["出どころ"] in ("AI:Q9", "AI:Q14", "人") and r["状態"] == "確定"]
    if recalculate and changed:
        records = gates.recalculate_dependents(records, changed, recalculate)
    records.extend(later)
    records.append(make_record("S6-gate", "6-門", "部材の形の出口の門", gate,
                               {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]],
                               "検算", gate["門"], {}, refs=[*(r["番号"] for r in records), "S5-gate"],
                               question=managed["番号"] if managed else None))
    return {"gate": gate, "records": records, "questions": questions, "支え": primary, "梁": beam_rows,
            "床": floor_rows, "壁": wall_rows, "建具": door_rows, "開口": [*openings, *wall_voids],
            "棚": carried, "意味の辞書": [*meanings, *new_meanings],
            "流し直し": supports._replay(records, changed),
            "帳票の段別測定": list(support_result.get("帳票の段別測定", ())) + gates.internal_report(records)}
