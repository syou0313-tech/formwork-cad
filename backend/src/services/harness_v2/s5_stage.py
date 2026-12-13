"""S5。交点の支えを読み、基礎の順番と梁の両端の根拠を渡す。"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree

from . import ai_roles, gates, manual_quantity, q8_view, support_tags
from . import s0_intake as s0
from . import s1_page_roles as roles
from . import s2_foundation as foundation
from . import s2_levels as levels
from . import s3_lists as lists
from . import s3_stage as schedules
from . import s4_geometry as planar
from . import s4_stage as symbols
from . import s5_geometry as geometry
from . import s5_tag_beams, s5_tag_questions

EXIT = "梁の両端に支えがある"
FOUNDATION_ORDER = ("杭頭", "独立基礎", "基礎の上の台", "基礎梁", "耐圧スラブ")
SUPPORT_TYPES = ("柱", "基礎の上の台", "独立基礎", "杭", "設備の基礎")
PREFIXES = {"C": "柱", "F": "独立基礎", "FP": "基礎の上の台", "P": "杭"}
SUPPORT_LABEL = re.compile(r"(FP|C|F|P)[- ]?\d+[A-Z0-9-]*")
NON_MEMBER = "型枠に関係しない"
MANUAL = "手拾いにする"


def record(
    number,
    target,
    value,
    status,
    source,
    reason,
    job,
    *,
    box=None,
    real_box=None,
    refs=(),
    question=None,
    decisions=("D16", "D73"),
):
    row = s0.make_record(
        number,
        target,
        value,
        status,
        source,
        decisions,
        reason,
        page=job.get("頁") or "建物",
        bbox_pt=box,
        bbox_mm=real_box,
        depends=list(dict.fromkeys(refs)),
        question=question,
        check="通った" if status == "確定" else "未",
    )
    row["段"] = "S5"
    return s0.complete_record(row)[0]


def question(number, step, job, prompt, reason, *, choices=(), form="I3", box=None):
    q = s0.question(f"Q-{number}", "確認", number, prompt, reason, choices, "この支えと接する部材")
    return {
        **q,
        "段": "S5",
        "手": step,
        "入力の型": form,
        "見せる図": {"頁": job.get("頁番号"), "bbox_紙pt": box},
        "受ける形": {"選んだ": list(choices), "文字": "候補に無い場合の図面の原文（I4）"},
    }


def _floor(job, kind):
    floor = job["柱の階"] if kind == "柱" else job["床の階"]
    return levels.floor_identifier(floor) or floor


def _scope(job):
    return {key: job.get(key) for key in ("棟", "図", "床の階", "柱の階")}


def _paper_box(job, points):
    return planar.box_of([job["紙面に戻す"](p) for p in points])


def _support_section_kind(job, value):
    tag = SUPPORT_LABEL.fullmatch(value.get("符号") or "")
    kind = PREFIXES[tag[1]] if tag else value.get("部材の種類")
    if kind == "基礎" or kind not in SUPPORT_TYPES:
        return None
    if any(value.get(src) and value[src] != job.get(dst) for src, dst in (("棟", "棟"), ("適用図", "図"))):
        return None
    floor = job["柱の階"] if kind == "柱" else job["床の階"]
    return kind if value.get("階") == floor or (kind != "柱" and not value.get("階")) else None


def _section_candidates(job, shape, sections, labels):
    """図・階と断面の縦横を確認し、候補の近さと元の記録を返す。"""
    matches = []
    for row in sections:
        if row["状態"] != "確定":
            continue
        kind = _support_section_kind(job, row["値"])
        code = row["値"].get("符号") or ""
        if not kind or (labels and code not in labels):
            continue
        value = row["値"]
        section = schedules._dimension_mm(value.get("断面") or {})
        dims = (section.get("幅_mm"), section.get("奥行_mm", section.get("せい_mm")))
        if not all(lists._positive_number(n) for n in dims):
            continue
        error = max(abs(a - b) for a, b in zip(sorted(dims), shape["断面_mm"]))
        matches.append(
            {
                "種類": kind,
                "符号": code,
                "記録": row["番号"],
                "寸法_mm": sorted(dims),
                "差_mm": error,
            }
        )
    return sorted(matches, key=lambda r: (r["差_mm"], r["記録"]))


def gap_kinds(job, repaired, labels, sections, fill_meanings):
    """足りない線を補った四角で受ける種類。受け取りの条件（読んだ種類で照合済み、または候補が一つ）と同じ。"""
    kind, _, verified, _, candidates = _kind_read(job, repaired, labels, sections, fill_meanings)
    kinds = [kind] if kind and verified else []
    for name in SUPPORT_TYPES:
        if name not in kinds and len([c for c in candidates if c["種類"] == name
                                      and c["差_mm"] <= geometry.TOLERANCE_MM]) == 1:
            kinds.append(name)
    return kinds


def _gap_material(job, points, path, source_lines, labels, sections, fill_meanings, *, min_side_mm):
    """画面で足りない線の両端を指す材料。両端は輪郭の開いた端、原線は両端を通る線だけ（受け取りと同じ照合）。"""
    basis = job.get("土台") or {}
    if not job.get("図の範囲_紙pt") or not basis.get("縮尺_mm_per_紙pt") or not basis.get("建物の座標"):
        return None
    _, to_paper = symbols._building_coordinates(job["土台"])
    ends = (points[0], points[-1])
    lines = sorted(number for number, line in source_lines.items()
                   if all(LineString((line[:2], line[2:4])).distance(Point(p)) <= geometry.COORDINATE_EPSILON_MM
                          for p in ends))
    repaired = geometry.rectangle(list(path.simplify(geometry.COORDINATE_EPSILON_MM).coords), min_side_mm=min_side_mm)
    kinds = gap_kinds(job, repaired, labels, sections, fill_meanings) if repaired else []
    return {"図の範囲_紙pt": list(job["図の範囲_紙pt"]), "縮尺_mm_per_紙pt": job["土台"]["縮尺_mm_per_紙pt"],
            "足りない辺_紙pt": [list(to_paper(p)) for p in ends], "原線の候補": lines, "種類の候補": kinds}


def _kind_read(job, shape, labels, sections, fill_meanings):
    """5-1。四角の描き方、札、断面寸法の順に当てる。"""
    known = [
        r
        for r in fill_meanings
        if r.get("状態") == "確定"
        and r["値"].get("図") in (None, job["図"])
        and r["値"].get("棟") in (None, job["棟"])
        and r["値"].get("種類") in SUPPORT_TYPES
        and (
            r["値"].get("描き方") == "線の四角"
            and shape["原線"]
            and not shape["塗り"]
            or any(f["色"] == r["値"].get("色") for f in shape["塗り"])
        )
    ]
    kinds = {r["値"]["種類"] for r in known}
    by_label = {PREFIXES[tag[1]] for code in labels if (tag := SUPPORT_LABEL.fullmatch(code))}
    if shape.get("符号段の柱の札"):
        by_label.add("柱")
    candidates = _section_candidates(job, shape, sections, labels)
    if not candidates:
        candidates = _section_candidates(job, shape, sections, ())
    fitting = [r for r in candidates if r["差_mm"] <= geometry.TOLERANCE_MM]
    if known and (by_label - kinds or labels and candidates and not any(r["種類"] in kinds for r in fitting)):
        return None, "線", [], known, candidates
    method, claim = "線", kinds
    if not claim:
        method, claim = "文字", by_label
    if len(claim) == 1:
        kind = next(iter(claim))
        eligible = [r for r in fitting if r["種類"] == kind]
        if eligible or method == "線":
            return kind, method, eligible, known, candidates
    if claim:
        fitting = [r for r in fitting if r["種類"] in claim]
    if len({r["種類"] for r in fitting}) == 1:
        return fitting[0]["種類"], "リスト", fitting, known, candidates
    return None, "線", [], known, candidates


def column_position(shape, crossing, dimensions):
    """5-3。符号付きの片寄りを寸法の端と輪郭で照合する。"""
    center, grid = shape["芯_mm"], crossing["位置_mm"]
    measured = [round(a - b, 4) for a, b in zip(center, grid)]
    offset, refs, sources, evidence, checks = [], [], {}, {}, {}
    for i, axis in enumerate(planar.AXES):
        low, high = sorted((grid[i], center[i]))
        along = [
            d
            for d in dimensions
            if d["軸"] == axis
            and all(
                abs(end[i] - bound) <= geometry.TOLERANCE_MM
                for end, bound in zip(sorted(d["端_mm"], key=lambda p: p[i]), (low, high))
            )
            and abs(measured[i]) > geometry.COORDINATE_EPSILON_MM
            and shape["bbox_mm"][1 - i] - geometry.GRID_REACH_MM
            <= d["端_mm"][0][1 - i]
            <= shape["bbox_mm"][3 - i] + geometry.GRID_REACH_MM
        ]
        readings = {d["寸法_mm"] for d in along}
        sources[axis] = "文字" if readings else "線"
        evidence[axis] = [dict(d) for d in along]
        refs.extend(d["記録"] for d in along)
        conflict = len(readings) > 1 or any(
            abs(n - abs(measured[i])) > geometry.TOLERANCE_MM for n in readings
        )
        checks[axis] = "不明" if conflict else "確定" if readings else "仮"
        offset.append(
            math.copysign(next(iter(readings)), measured[i]) if len(readings) == 1 else measured[i]
        )
    wrong = "不明" in checks.values()
    values = {
        "片寄り_mm": offset if not wrong else None,
        "線の片寄り_mm": measured,
        "片寄りの出どころ": sources,
        "片寄りの根拠": evidence,
        "片寄りの軸別の状態": checks,
        "向き_deg": shape["向き_deg"],
        "位置_mm": [round(b + a, 4) for a, b in zip(offset, grid)] if not wrong else None,
    }
    state = (
        "不明"
        if wrong
        else "確定"
        if refs
        and all(
            abs(measured[i]) <= geometry.COORDINATE_EPSILON_MM or sources[axis] == "文字"
            for i, axis in enumerate(planar.AXES)
        )
        else "仮"
    )
    reason = {
        "確定": "片寄りの寸法の文字と線が合う",
        "不明": "片寄りの寸法の文字と線が食い違う",
        "仮": "片寄りを線で測った。寸法の文字が足りない",
    }[state]
    return values, state, reason, refs


def _parts(job, raw, *, min_side_mm, local=()):
    to_mm, _ = symbols._building_coordinates(job["土台"])
    bounds = job["図の範囲_紙pt"]
    fills = [
        (i, color, [to_mm(p) for p in points])
        for i, (box, color, points) in enumerate(raw.fills)
        if lists._inside(bounds, *lists._centre({"bbox": box}))
        and all(lists._inside(bounds, *p) for p in points)
    ]
    words = [w for w in raw.words if lists._inside(bounds, *lists._centre(w))]
    clipped = s0.PageRaw(
        raw.page,
        raw.size,
        segments=[
            (*job["紙面に戻す"](segment[:2]), *job["紙面に戻す"](segment[2:4]), *segment[4:])
            for _, segment in job["線"]
        ],
        words=words,
    )
    dimensions, dimension_records = [], []
    original_words = {tuple(word["bbox"]): word["text"] for word in clipped.words}
    for i, pair in enumerate(s0.dimension_pairs(clipped)):
        paper = pair["line"]
        ends = [to_mm(paper[:2]), to_mm(paper[2:4])]
        direction = max(range(2), key=lambda idx: abs(ends[0][idx] - ends[1][idx]))
        number = f"{job['番号']}-S5-dim-{i + 1}"
        value = {
            **{key: job.get(key) for key in ("棟", "図", "床の階")},
            "軸": planar.AXES[direction],
            "端_mm": ends,
            "寸法_mm": pair["value"],
            "寸法の原文": original_words.get(tuple(pair["text_bbox"])),
            "文字の位置_紙pt": pair["text_bbox"],
            "記録": number,
        }
        dimensions.append(value)
        dimension_records.append(
            record(
                number,
                "片寄りに使える寸法線",
                value,
                "仮",
                "文字",
                "寸法の文字と線を観測した",
                job,
                box=pair["text_bbox"],
                real_box=planar.box_of(ends),
                refs=job["頼った値"],
            )
        )
    incomplete = []
    shapes = geometry.rectangles(job["線"], fills, min_side_mm=min_side_mm, incomplete=incomplete,
                                 local=local)
    return shapes, incomplete, words, dimensions, dimension_records


def _scope_key(value):
    return value.get("棟"), value.get("図"), value.get("床の階")


def _nearby_text(box, words):
    return [w["text"] for w in words if lists._inside(box, *lists._centre(w))]


def _support_drafts(job, raw, sections, fill_meanings, *, grid_reach_mm, min_side_mm,
                    column_proofs=(), beams=(), answers=None, links=()):
    if not job["土台"]:
        _, unbound, questions, _ = support_tags.prepare_records(job, links, [], [], answers or {}, grid_reach_mm)
        return [], unbound, [], questions
    basis = job["土台"]
    crossings = basis["交点"] if "交点" in basis else foundation.support_grid(basis)
    ends = [LineString([a, b]) for beam in beams if (rails := _verified_rails(beam))
            for a, b in zip(*rails)]
    grid_index = STRtree([Point(r["位置_mm"]) for r in crossings])
    end_index = STRtree(ends)
    local = [geometry.search_area([r["位置_mm"]], grid_reach_mm) for r in crossings]
    local.extend(geometry.search_area(end.coords, geometry.TOLERANCE_MM) for end in ends)
    shapes, incomplete, words, dimensions, records = _parts(
        job, raw, min_side_mm=min_side_mm, local=local,
    )
    marks = {f"{mark['番号']}-face": mark["符号"] for mark in job["字"] if mark["種類"] == "柱"}
    by_ring = {tuple(sorted(row["外周_mm"])): row for row in shapes}
    for proof in column_proofs:
        label = marks.get(proof["番号"])
        bounds = proof["値"].get("bbox_mm")
        if not label or not bounds:
            continue
        left, low, right, high = bounds
        outline = proof["値"].get("外周_mm") or [(left, low), (right, low), (right, high), (left, high)]
        shape = geometry.rectangle(outline, min_side_mm=min_side_mm)
        if shape is None:
            continue
        key = tuple(sorted(shape["外周_mm"]))
        if key not in by_ring:
            by_ring[key] = {**shape, "原線": [], "塗り": []}
            shapes.append(by_ring[key])
        row = by_ring[key]
        row.setdefault("符号段の柱面", []).append(proof["番号"])
        row.setdefault("符号段の柱の札", []).append(label)
        row.setdefault("面の根拠", []).extend(proof["値"].get("面の根拠", ()))
        row["原線"] = sorted(set(row["原線"]).union(proof["値"].get("原線", ())))
    drafts, pending_rows, questions = [], [], []
    answers = answers or {}
    source_lines = dict(job["線"])
    for i, partial in enumerate(incomplete):
        points = partial["輪郭候補_mm"]
        path = LineString(points)
        near_grid = bool(len(grid_index.query(path, predicate="dwithin", distance=grid_reach_mm)))
        number = f"{job['番号']}-S5-incomplete-{i + 1}"
        box = _paper_box(job, points)
        labels = sorted({roles.norm(w) for w in _nearby_text(box, words)
                         if SUPPORT_LABEL.fullmatch(roles.norm(w))})
        near_beam = bool(len(end_index.query(path, predicate="dwithin", distance=geometry.TOLERANCE_MM)))
        real_box = planar.box_of(points)
        dims = sorted([real_box[2] - real_box[0], real_box[3] - real_box[1]])
        fittings = []
        eligible = near_grid and not partial.get("支えの候補外")
        if eligible and len(path.simplify(geometry.COORDINATE_EPSILON_MM).coords) >= 4:
            fittings = [r for r in _section_candidates(job, {"断面_mm": dims}, sections, labels)
                        if r["差_mm"] <= geometry.TOLERANCE_MM]
        q = None
        if eligible and (labels or near_beam or fittings):
            q = question(number, "5-2", job, "この輪郭の種類と足りない線を確かめてください",
                         partial["理由"], choices=labels, form="I4", box=box)
            q["断面の候補"] = fittings
            q["入力の型"] = "I2"
            q["受ける形"] = {"選んだ": "種類", "原線": ["原線番号"], "辺_紙pt": "不足する区間の両端"}
            if partial["理由"] == "輪郭が閉じない":
                q["指す材料"] = _gap_material(job, points, path, source_lines, labels, sections, fill_meanings,
                                          min_side_mm=min_side_mm)
            else:
                # 段は輪郭が閉じない時だけ足りない線の答えを受ける。ほかの理由の輪郭は画面でも受けない。
                q["指す材料"] = {"受けない理由": f"この輪郭は「{partial['理由']}」のため、足りない線の答えを受けられません"}
            questions.append(q)
        submitted = answers.get(q["番号"]) if q else None
        if q and isinstance(submitted, dict) and partial["理由"] == "輪郭が閉じない":
            selected = submitted.get("原線")
            paper_edge = submitted.get("辺_紙pt")
            chosen_kind = submitted.get("選んだ")
            if (isinstance(selected, list) and len(selected) == 1 and type(selected[0]) is int
                    and selected[0] in source_lines and isinstance(paper_edge, list) and len(paper_edge) == 2
                    and all(isinstance(p, list) and len(p) == 2 and all(
                        type(n) in (int, float) and math.isfinite(n) for n in p
                    ) and lists._inside(job["図の範囲_紙pt"], *p) for p in paper_edge)):
                transform = symbols._building_coordinates(job["土台"])[0]
                ends_mm = [transform(p) for p in paper_edge]
                original = source_lines[selected[0]]
                raw_line = LineString((original[:2], original[2:4]))
                same_ends = min(max(math.dist(a, b) for a, b in zip(ends_mm, original_ends))
                                for original_ends in ((points[0], points[-1]), (points[-1], points[0])))
                outline = list(path.simplify(geometry.COORDINATE_EPSILON_MM).coords)
                repaired = geometry.rectangle(outline, min_side_mm=min_side_mm)
                if (repaired and same_ends <= geometry.COORDINATE_EPSILON_MM
                        and all(raw_line.distance(Point(p)) <= geometry.COORDINATE_EPSILON_MM for p in ends_mm)):
                    kind, source, verified, legends, candidates = _kind_read(job, repaired, labels, sections, fill_meanings)
                    eligible = [item for item in candidates if item["種類"] == chosen_kind
                                and item["差_mm"] <= geometry.TOLERANCE_MM]
                    if (kind == chosen_kind and verified) or (len(eligible) == 1 and chosen_kind in SUPPORT_TYPES):
                        q.update({"状態": "閉じた", "答え": submitted, "入力の型": "I2"})
                        repaired.update({"原線": sorted(set([*partial["原線"], *selected])), "塗り": []})
                        repaired["復元の答え"] = {"番号": number, "種類": chosen_kind,
                                             "照合": verified or eligible, "問い": q["番号"],
                                             "前の値": partial}
                        shapes.append(repaired)
                        continue
        if q and isinstance(submitted, dict) and q.get("状態") != "閉じた":
            # 受けない答えは黙って捨てず、理由を問いに残して開いたままにする。
            q["受けなかった答え"] = ("輪郭の開いた両端・その両端を通る原線・照合できる種類の組で答えてください"
                                   if partial["理由"] == "輪郭が閉じない" else "この輪郭は足りない線の答えを受けられません")
        pending_rows.append(record(
            number, "支えの輪郭の観測",
            {**_scope(job), **partial, "種類": None, "交点の近く": near_grid, "符号の札": labels,
             "梁端の近く": near_beam, "輪郭が閉じない": partial["理由"] == "輪郭が閉じない",
             "断面の候補": fittings},
            "不明", "線", partial["理由"], job, box=box, real_box=real_box,
            refs=[*job["頼った値"], *(r["記録"] for r in fittings)],
            question=q["番号"] if q else None,
        ))
    original_count = 0
    for shape in shapes:
        if shape.get("接点で復元"):
            token = hashlib.sha256(repr(sorted(shape["外周_mm"])).encode()).hexdigest()[:16]
            suffix = f"recovered-{token}"
        else:
            original_count += 1
            suffix = original_count
        repair = shape.get("復元の答え")
        number = repair["番号"] if repair else f"{job['番号']}-S5-support-{suffix}"
        shape["記録"] = number
    tagged, unbound, issues, contours = support_tags.prepare_records(
        job, links, shapes, dimensions, answers, grid_reach_mm,
    )
    pending_rows.extend(tagged)
    records.extend(unbound)
    questions.extend(issues)
    for item in [*contours["統合輪郭"], *contours["除外輪郭"]]:
        shape = item["輪郭"]
        records.append(record(
            shape["記録"], "支えの輪郭の照合", {**_scope(job), **shape, "統合先": item.get("候補番号", [])},
            "確定", "線", item.get("理由", "符号と同じ四辺を観測した"), job,
            box=_paper_box(job, shape["外周_mm"]), real_box=shape["bbox_mm"], refs=job["頼った値"],
        ))
    for shape in contours["残す輪郭"]:
        number = shape["記録"]
        repair = shape.get("復元の答え")
        near = grid_index.query(Polygon(shape["外周_mm"]), predicate="dwithin",
                                distance=grid_reach_mm + geometry.TOLERANCE_MM)
        hits = geometry.grid_hits(shape, [crossings[n] for n in sorted(near)], reach_mm=grid_reach_mm)
        if not hits:
            records.append(record(
                number, "支えの交点探索の候補外",
                {**_scope(job), **shape, "交点探索の上限_mm": grid_reach_mm, "最小辺_mm": min_side_mm},
                "不明", "線", "探索範囲に通り芯の交点がない", job,
                box=_paper_box(job, shape["外周_mm"]), real_box=shape["bbox_mm"], refs=job["頼った値"],
            ))
            continue
        box = _paper_box(job, shape["外周_mm"])
        clip = schedules._wider_crop(box, raw)["bbox_紙pt"]
        near = _nearby_text(clip, words)
        labels = sorted(
            {
                label
                for w in _nearby_text(box, words)
                if SUPPORT_LABEL.fullmatch(label := roles.norm(w))
            }
        )
        labels = sorted(set(labels).union(shape.get("符号段の柱の札", ())))
        if not labels:
            nearby = {label for w in near if SUPPORT_LABEL.fullmatch(label := roles.norm(w))}
            if len(nearby) == 1:
                labels = sorted(nearby)
        kind, source, fitting, legends, candidates = _kind_read(
            job, shape, labels, sections, fill_meanings
        )
        if repair:
            kind, source, fitting = repair["種類"], "人", repair["照合"]
        drafts.append(
            {
                "番号": number,
                "図": job,
                "形": shape,
                "交点": hits,
                "範囲_紙pt": box,
                "切り出し_紙pt": clip,
                "周辺の文字": near,
                "紙の大きさ_紙pt": raw.size,
                "リストの断面": _section_candidates(job, shape, sections, ()) if not kind else [],
                "札": labels,
                "種類": kind,
                "出どころ": source,
                "照合": fitting,
                "凡例": [r["番号"] for r in legends],
                "候補": candidates,
                "寸法線": dimensions,
                "試行": [],
                "復元の答え": repair,
            }
        )
    return drafts, records, pending_rows, questions


def _beam_sources(symbol_result):
    """照合したスパンと、線の対が未確定の梁の札を一件ずつ渡す。"""
    rows = [r for r in [*symbol_result.get("スパン", ()), *symbol_result.get("形の観測用スパン", ())]
            if not r["値"].get("対象外")
            and r.get("対象") != "線の対の照合保留"
            and (r["状態"] in ("確定", "手拾い") or r["値"].get("符号の札")
                 or len(set(r["値"].get("支えの記録", ()))) >= 2
                 or r["値"].get("決めた道") in ("隣から", "人"))]
    represented = {row["値"]["符号の札"] for row in rows if row["値"].get("符号の札")}
    represented.update(n for row in rows if row["値"].get("決めた道") == "符号の札"
                       and row["値"].get("同定した線の対") for n in row["値"].get("候補の札", ()))
    # 旧い保存記録では照合した札を頼った値に記録していた。
    represented.update(n for row in rows if row["値"].get("決めた道") == "符号の札"
                       for n in row.get("頼った値", ()))
    for row in symbol_result.get("符号", ()):
        if row["値"].get("種類") not in symbols.BEAMS or row["番号"] in represented:
            continue
        if row["状態"] != "確定":
            value = {k: v for k, v in row["値"].items() if k not in {
                "線の端_mm", "線の対", "線ごとの原線", "支えの記録", "内法の長さ_mm", "幅_mm", "向き_deg"
            }}
            row = {**row, "値": value}
        rows.append(row)
    return list({r["番号"]: r for r in rows}.values())


def _fit_faces(beam, candidates):
    rails = beam["値"].get("線の端_mm")
    if not rails:
        return [[], []]
    faces = []
    preferred = set(beam["値"].get("支えの記録", ()))
    for side in (0, 1):
        across = LineString([rail[side] for rail in rails])
        rows = []
        for row in candidates(across, geometry.TOLERANCE_MM):
            contact = geometry.end_face(rails, row["値"]["外周_mm"], side)
            if contact:
                distance = sum(math.dist(rail[side], p) for rail, p in zip(rails, contact))
                rows.append((distance, row, contact))
        named = [
            candidate for candidate in rows if preferred.intersection(
                [candidate[1]["番号"], *candidate[1]["値"].get("符号段の柱面", ())]
            )
        ]
        if named:
            rows = named
        best = min((distance for distance, _, _ in rows), default=math.inf)
        faces.append(
            [
                (row, contact)
                for distance, row, contact in rows
                if math.isclose(distance, best, rel_tol=0, abs_tol=geometry.MIN_SIDE_MM)
            ]
        )
    return faces


def _verified_rails(beam):
    value = beam["値"]
    if (beam["状態"] == "確定" or value.get("線の照合済み")
            or "線の照合済み" not in value and beam.get("対象") == "梁端と支えの照合"):
        return value.get("線の端_mm")
    return None


def _end_diagnostics(rails, side, hits, eligible, candidates, outside, elsewhere, incomplete, reach):
    if not rails:
        return "実寸の梁の線が未確定", []
    if hits:
        if not eligible:
            return "種類か位置が未確定", []
        return ("候補が複数" if len(hits) > 1 else None), []
    if candidates is None:
        return "輪郭なし", []
    end = LineString([rail[side] for rail in rails])
    references = []
    for query, reason in ((outside, "交点探索の範囲外にある"), (elsewhere, "別の図か階にだけ端面の候補がある")):
        if query:
            references = [r["番号"] for r in query(end, geometry.TOLERANCE_MM)
                          if geometry.end_face(rails, r["値"]["外周_mm"], side)]
        if references:
            return reason, references
    near = candidates(end, geometry.TOLERANCE_MM)
    if near:
        return "梁の二本線が同じ支え面に合わない", [r["番号"] for r in near]
    if incomplete and (partials := incomplete(end, geometry.TOLERANCE_MM)):
        return "端の近くの輪郭が未確定", [r["番号"] for r in partials]
    distant = candidates(end, reach)
    if distant:
        return "梁の端から支えの輪郭まで許容距離を超える", [r["番号"] for r in distant]
    return "輪郭なし", []


def _q8(draft, judge):
    spec = ai_roles.spec("Q8")
    job = draft["図"]
    mark = draft["範囲_紙pt"]
    size = draft["紙の大きさ_紙pt"]
    box = q8_view.square(mark, size)
    wide = q8_view.square(mark, size, reread=True)
    dimensions = defaultdict(set)
    matches = set()
    for candidate in draft["リストの断面"]:
        kind, dims = candidate["種類"], tuple(candidate["寸法_mm"])
        dimensions[kind].add(dims)
        if candidate["差_mm"] <= geometry.TOLERANCE_MM:
            matches.add((kind, dims))
    prompt = {
        "型": "Q8",
        "番号": f"Q8-{draft['番号']}",
        "頁": job["頁番号"],
        "役": spec["role"],
        "問い": spec["prompt"],
        "答えの型": spec["answer"],
        "選択肢": spec["choices"],
        "指示文の指紋": hashlib.sha256(repr(spec).encode()).hexdigest(),
        "切り出し_紙pt": box,
        "読み直しの範囲_紙pt": wide,
        "対象_紙pt": mark,
        "周辺の文字": draft["周辺の文字"],
        "赤い枠の大きさ_mm": [round(n) for n in draft["形"]["断面_mm"]],
        "寸法が合うリストの部材": [{"種類": k, "寸法_mm": list(d)} for k, d in sorted(matches)],
        "リストにある断面の寸法_mm": {k: [list(d) for d in sorted(v)] for k, v in dimensions.items()},
    }

    def check(answer):
        shape = ai_roles.shape_problem("Q8", answer, prompt)
        if shape:
            return shape, None
        if answer["種類"] in ("不明", q8_view.NOT_SUPPORT):
            return None, None
        fits = [
            r
            for r in draft["候補"]
            if r["種類"] == answer["種類"] and r["差_mm"] <= geometry.TOLERANCE_MM
        ]
        if not fits:
            if any(kind == answer["種類"] for kind, _ in matches):
                return None, "寸法が合うリストの部材はあるが、四角の札に対応する断面と一致しない"
            return None, "答えの種類に合うリストの確定寸法がない"
        return None, None

    answer, attempts = schedules._ask(judge, "Q8", prompt, check, {"切り出し_紙pt": wide})
    for attempt in attempts:
        attempt["指示文の指紋"] = prompt["指示文の指紋"]
    if answer and attempts[-1]["型"] == "Q11":
        first = next((r["答え"] for r in attempts if r["型"] == "Q8" and not r["形"]), None)
        if not first or first["種類"] != answer["種類"]:
            return None, attempts
    return answer, attempts


def _human(q, answers, choices):
    answer = answers.get(q["番号"])
    if not isinstance(answer, dict):
        return None
    choice = answer.get("選んだ")
    if choice == "どれでもない":
        choice = answer.get("文字")
    if choice not in choices:
        q["受けなかった答え"] = "候補と図面を照らして選んでください"
        return None
    q.update({"状態": "閉じた", "答え": {**answer, "答えた人": answer.get("答えた人") or "人"}})
    return choice


def _kind_question(draft):
    candidates = list(dict.fromkeys(r["種類"] for r in draft["候補"]))
    q = question(
        draft["番号"], "5-2", draft["図"], "この四角は何ですか", "四角の種類を決められない",
        choices=[*dict.fromkeys([*candidates, *SUPPORT_TYPES, NON_MEMBER]), "どれでもない", MANUAL],
        box=draft["切り出し_紙pt"],
    )
    q["断面の候補"] = draft["候補"]
    q["AI の試行"] = draft["試行"]
    return q


def _position_column(number, job, shape, crossing, dimensions, answers, box, source):
    q = None
    position, state, reason, dependencies = column_position(shape, crossing, dimensions)
    value = dict(position)
    if state == "不明":
        q = question(
            f"{number}-offset",
            "5-3",
            job,
            "柱の片寄りの寸法を確かめてください",
            reason,
            form="I1",
            box=box,
        )
        q["受ける形"] = {"片寄り_mm": {"X": "符号付きの数", "Y": "符号付きの数"}, "単位": "mm",
                          "照合した寸法": value["片寄りの根拠"]}
        previous = answers.get(q["番号"])
        proposed = previous.get("片寄り_mm", {}) if isinstance(previous, dict) else {}
        if (
            isinstance(proposed, dict)
            and previous
            and previous.get("単位") == "mm"
            and isinstance(previous.get("照合した寸法"), dict)
            and all(value["片寄りの根拠"][axis]
                    and previous["照合した寸法"].get(axis) == value["片寄りの根拠"][axis]
                    for axis in planar.AXES)
            and all(
                type(proposed.get(axis)) in (int, float)
                and math.isfinite(proposed[axis])
                and abs(proposed[axis] - value["線の片寄り_mm"][i]) <= geometry.TOLERANCE_MM
                and any(
                    abs(proposed[axis] - math.copysign(witness["寸法_mm"], value["線の片寄り_mm"][i]))
                    <= geometry.TOLERANCE_MM for witness in value["片寄りの根拠"][axis]
                )
                for i, axis in enumerate(planar.AXES)
            )
        ):
            shift = [proposed[axis] for axis in planar.AXES]
            value.update(
                {
                    "片寄り_mm": shift,
                    "片寄りの軸別の状態": dict.fromkeys(planar.AXES, "確定"),
                    "位置_mm": [x + d for x, d in zip(crossing["位置_mm"], shift)],
                }
            )
            state, source, reason = "確定", "人", "人の寸法と図面の線が合う"
            q.update({"状態": "閉じた", "答え": previous})
    if value.get("位置_mm"):
        delta = [new - old for new, old in zip(value["位置_mm"], shape["芯_mm"])]
        value["図面の外周_mm"] = shape["外周_mm"]
        value["外周_mm"] = [
            tuple(x + d for x, d in zip(point, delta)) for point in shape["外周_mm"]
        ]
        value["bbox_mm"] = planar.box_of(value["外周_mm"])
    return value, state, source, reason, dependencies, q


def _support_record(draft, answers):
    job, shape = draft["図"], draft["形"]
    kind, source = draft["種類"], draft["出どころ"]
    crossing = draft["交点"][0] if len(draft["交点"]) == 1 else None
    q = manual_choice = None
    reason = "輪郭・札・断面の根拠を照合した"
    questions = []
    state = "確定"
    if kind == q8_view.NOT_SUPPORT:
        reason = "AI が支えではないと判断した。" + draft["試行"][-1]["答え"]["根拠"]
    if kind is None:
        reason = "四角の種類を決められない"
        q = _kind_question(draft)
        kind = _human(q, answers, set(SUPPORT_TYPES) | {NON_MEMBER, MANUAL})
        if kind:
            source, reason = "人", "図で確認した種類を人が入力した"
            if kind == MANUAL:
                manual_choice = q
        else:
            state = "不明"
        questions.append(q)
    if not crossing:
        choices = {" / ".join(r["通り"].values()): r for r in draft["交点"]}
        q = question(
            f"{draft['番号']}-grid",
            "5-2",
            job,
            "この四角が載る通りを選んでください",
            "四角の周りに通り芯の交点の候補が複数ある",
            choices=list(choices),
            box=draft["範囲_紙pt"],
        )
        crossing = choices.get(_human(q, answers, set(choices)))
        questions.append(q)
        if not crossing:
            state, reason = "不明", q["理由"]
    value = {
        **_scope(job),
        **shape,
        "種類": kind,
        "符号の札": draft["札"],
        "通り": crossing["通り"] if crossing else None,
        "階識別子": _floor(job, kind),
        "断面の記録": [r["記録"] for r in draft["照合"] if r["種類"] == kind],
        "断面の候補": draft["候補"],
        "種類の確認範囲_紙pt": draft["切り出し_紙pt"],
        "Q8 の照会条件": draft.get("Q8 の照会条件"),
        "両端を検算できる梁": draft.get("両端を検算できる梁", []),
    }
    if source == "人":
        value["断面の記録"] = [
            r["記録"]
            for r in draft["候補"]
            if r["種類"] == kind and r["差_mm"] <= geometry.TOLERANCE_MM
        ]
    refs = [*job["頼った値"], *draft["凡例"], *value["断面の記録"], *shape.get("符号段の柱面", ()),
            *((crossing or {}).get("頼った値", ()))]
    if kind is None:
        refs.extend(candidate["記録"] for candidate in draft["候補"])
    if kind == "柱" and crossing:
        position, state, source, reason, deps, offset_q = _position_column(
            draft["番号"], job, shape, crossing, draft["寸法線"], answers, draft["切り出し_紙pt"], source,
        )
        value.update(position)
        refs.extend(deps)
        if offset_q:
            q = offset_q
            questions.append(q)
    value.setdefault("位置_mm", list(shape["芯_mm"]) if state == "確定" else None)
    row = record(
        draft["番号"],
        q8_view.EXCLUDED_TARGET if kind == q8_view.NOT_SUPPORT else "交点の支え",
        value,
        state,
        source,
        reason,
        job,
        box=draft["範囲_紙pt"],
        real_box=shape["bbox_mm"],
        refs=refs,
        question=q["番号"] if q else None,
        decisions=("D15", "D16", "D50", "D54", "D59", "D73"),
    )
    if draft["試行"]:
        attempts = draft["試行"]
        row["AI の試行"] = attempts
        answer = attempts[-1]["答え"]
        row["AI の答え"] = (
            {k: v for k, v in answer.items() if k not in ("送信回数", "提供元の試行")}
            if isinstance(answer, dict)
            else answer
        )
        row["AI の問い"] = {
            "番号": attempts[0]["番号"],
            "状態": "閉じた" if source == "AI:Q8" else "人の確認待ち",
        }
        if not row["問いの番号"]:
            row["問いの番号"] = attempts[0]["番号"]
    if repair := draft.get("復元の答え"):
        row["問いの番号"] = repair["問い"]
        row["差し替え"] = {"前の値": repair["前の値"], "時刻": schedules._now()}
    elif kind == MANUAL:
        _manual_record(row, draft, manual_choice, questions, answers)
    elif source == "人":
        row["差し替え"] = {
            "前の値": {"種類": draft["種類"], "断面の候補": draft["候補"]},
            "時刻": schedules._now(),
        }
    return row, questions


def _manual_record(row, draft, prior, questions, answers):
    job = draft["図"]
    number = f"{row['番号']}-manual"
    crop = {
        "頁": job["頁番号"],
        "bbox_紙pt": draft["切り出し_紙pt"],
        "輪郭_紙pt": [job["紙面に戻す"](p) for p in draft["形"]["外周_mm"]],
    }
    render = job.get("切り出しの画像")
    if render:
        crop["画像_png"] = render(job["頁番号"], draft["切り出し_紙pt"])
    proof = {
        "場所": {"図番": job["頁"], "切り出し": crop, "通り": row["値"]["通り"]},
        "手": "5-2",
        "試した道": [
            {
                "道": "通常",
                "札": draft["札"],
                "凡例": draft["凡例"],
                "理由": "種類を確かめられない",
            },
            {
                "道": "代替",
                "断面の候補": draft["候補"],
                "AI の試行": draft["試行"],
                "理由": "種類と梁の両端を確かめられない",
            },
            {"道": "最後", "理由": "図を見た人が手拾いを選んだ"},
        ],
        "問いと答え": {"問いの番号": prior["番号"], "答え": prior["答え"]},
    }
    q = question(
        number,
        "5-2",
        job,
        "手拾いした数量と計算式を入力してください",
        "手拾いを指定した",
        form="I7",
        box=draft["切り出し_紙pt"],
    )
    q["受ける形"] = {"数量": "数", "単位": "単位", "根拠": {"図番": "図番", "計算式": "計算の式"}}
    answer = answers.get(q["番号"])
    value = {"数量": None}
    if isinstance(answer, dict):
        evidence = answer.get("根拠")
        if (
            lists._positive_number(answer.get("数量"))
            and answer.get("単位") in ("本", "mm", "㎡", "m³")
            and isinstance(evidence, dict)
            and evidence.get("図番") == job["頁"]
            and manual_quantity.png_crop(crop.get("画像_png"))
            and row["値"]["通り"]
            and manual_quantity.matches(evidence.get("計算式"), answer["数量"])
        ):
            q.update({"状態": "閉じた", "答え": answer})
            value = answer
        else:
            q["受けなかった答え"] = "数量、単位と、この図番の計算式を入力してください"
    row.update({"状態": "手拾い", "確かめ": "未", "手拾いの証明": proof, "問いの番号": q["番号"]})
    row["値"].update({"手拾い": value, "種類": None})
    questions.append(q)


def _group_supports(drafts, beams, answers, judge, *, map_questions=map):
    fitting = {d["番号"] for d in drafts if any(
        r["差_mm"] <= geometry.TOLERANCE_MM for r in d["候補"]
    )}
    cases = geometry.nearby_index([
        {"番号": d["番号"], "値": d["形"]} for d in drafts
        if len(d["交点"]) == 1 and (d["種類"] or d["番号"] in fitting)
    ])
    joined = defaultdict(list)
    for beam in beams:
        if not _verified_rails(beam):
            continue
        start, end = _fit_faces(beam, cases)
        if beam["状態"] == "確定" and len(start) == len(end) == 1 and start[0][0]["番号"] != end[0][0]["番号"]:
            for side in (start, end):
                joined[side[0][0]["番号"]].append(beam["番号"])
    pending = []
    for draft in drafts:
        number = draft["番号"]
        draft["両端を検算できる梁"] = joined[number]
        if draft["種類"]:
            condition = "図とリストで種類を判定できた"
        elif len(draft["交点"]) != 1:
            condition = "交点が一つに決まらない"
        elif f"Q-{number}" in answers:
            condition = "人の回答がある"
        elif not judge:
            condition = "判断する役が接続されていない"
        else:
            condition = "照会"
        draft["Q8 の照会条件"] = condition
        if condition == "照会":
            pending.append(draft)

    def ask(draft):
        return _q8(draft, judge)

    for draft, (answer, trace) in zip(pending, map_questions(ask, pending)):
        number = draft["番号"]
        draft["試行"] = trace
        if answer and answer["種類"] == q8_view.NOT_SUPPORT:
            draft["種類"], draft["出どころ"] = q8_view.NOT_SUPPORT, "AI:Q8"
        elif answer and answer["種類"] in SUPPORT_TYPES and joined[number]:
            draft["種類"], draft["出どころ"] = answer["種類"], "AI:Q8"
            draft["照合"] = [r for r in draft["候補"] if r["差_mm"] <= geometry.TOLERANCE_MM]
        elif answer:
            trace[-1]["検算"] = ("答えが不明" if answer["種類"] == "不明"
                                else "両端を検算できる梁がない")
            if verify := getattr(judge, "verify", None):
                verify(trace[-1], answer, "未" if answer["種類"] == "不明" else "通らない", trace[-1]["検算"])
    return [_support_record(d, answers) for d in drafts]


def _recheck_q8(rows, beams_by_scope, jobs, answers, foundation_members, judge=None):
    """棚と片寄りを確認してから、判断の根拠になった両端を確かめ直す。"""
    questions = []
    while any(row.get("AI の問い", {}).get("状態") == "閉じた" for row in rows):
        checked = [{**row, "値": dict(row["値"])} for row in [*rows, *foundation_members]]
        _foundation_chain(checked, jobs, answers)
        by_scope = defaultdict(list)
        for row in checked[:len(rows)]:
            if _joinable_support(row):
                by_scope[_scope_key(row["値"])].append(row)
        joined_rows = []
        for scope, candidates in by_scope.items():
            index = geometry.nearby_index(candidates)
            pedestals = s5_tag_beams.grid_pedestals(candidates)
            for beam in beams_by_scope.get(scope, ()):
                joined, _ = _join_beam(beam, index, jobs, answers, pedestals=pedestals)
                joined_rows.append(joined)
        _foundation_chain([*checked, *joined_rows], jobs, answers)
        verified = defaultdict(list)
        for joined in joined_rows:
            if joined["状態"] == "確定":
                for number in joined["値"]["両端の支え"].values():
                    verified[number].append(joined["番号"])
        rejected = [
            row for row in rows
            if row.get("AI の問い", {}).get("状態") == "閉じた" and row["番号"] not in verified
        ]
        if not rejected:
            for row in rows:
                if row.get("AI の問い", {}).get("状態") == "閉じた":
                    row["AI の試行"][-1]["採用の検算"] = {
                        "合う断面の記録": row["値"]["断面の記録"],
                        "両端を確かめた記録": verified[row["番号"]],
                    }
            break
        for row in rejected:
            value = row["値"]
            reason = "位置・棚・基礎の順を確認した後に、梁の両端の支えがそろわない"
            trial = row["AI の試行"][-1]
            trial["検算"] = reason
            if verify := getattr(judge, "verify", None):
                verify(trial, trial["答え"], "通らない", reason)
            q = _kind_question({"番号": row["番号"], "図": jobs[_scope_key(value)],
                                "候補": value["断面の候補"], "試行": row["AI の試行"],
                                "切り出し_紙pt": value["種類の確認範囲_紙pt"]})
            value.update({"種類": None, "断面の記録": [], "位置_mm": None})
            if "図面の外周_mm" in value:
                value["外周_mm"] = value["図面の外周_mm"]
                value["bbox_mm"] = planar.box_of(value["外周_mm"])
            value.pop("片寄り_mm", None)
            row.update({"状態": "不明", "出どころ": "線", "確かめ": "未",
                        "理由": reason, "問いの番号": q["番号"]})
            row["AI の問い"]["状態"] = "人の確認待ち"
            questions.append(q)
    return questions


def _end_measurement(rails, start, end):
    (a, first), (b, last) = start, end
    if a["番号"] == b["番号"]:
        return None
    vector = tuple(q - p for p, q in zip(*rails[0]))
    lengths = [
        planar.dot(tuple(y - x for x, y in zip(p, q)), vector) / math.hypot(*vector)
        for p, q in zip(first, last)
    ]
    if not all(n > 0 for n in lengths):
        return None
    return {
        "両端の支え": {"始端": a["番号"], "終端": b["番号"]},
        "支えの面_mm": {"始端": first, "終端": last},
        "内法の長さ_mm": round(sum(lengths) / len(lengths), 4),
        "面から面までの線_mm": list(zip(first, last)),
    }


def _pad_default_provisional(joined, rail, choices, pad_defaults):
    """梁の線が独立基礎の面で止まり同じ交点に基礎柱がある時、既定（基礎柱の面から面まで）の内法を仮で渡す。

    状態は「仮」のまま。独立基礎の面までの内法も並べて残し、どちらを採るかは人が選べる。
    """
    sides = ("始端", "終端")
    by_pad = [pad_defaults.get(i, choices[i][0] if len(choices[i]) == 1 else None) for i in (0, 1)]
    if not all(by_pad):
        return
    footing = [choices[i][0] if len(choices[i]) == 1 else None for i in (0, 1)]
    default_ends = [(by_pad[i][0], by_pad[i][1]) if i in pad_defaults else by_pad[i] for i in (0, 1)]
    taken = _end_measurement(rail, *default_ends)
    if not taken:
        return
    other = _end_measurement(rail, *footing) if all(footing) else None
    stopped = [sides[i] for i in sorted(pad_defaults)]
    joined.update({k: v for k, v in taken.items() if k in ("両端の支え", "支えの面_mm", "内法の長さ_mm")})
    joined["内法の長さは仮"] = "同じ通りの台の面までを既定の拾い方で採った。梁が独立基礎の面で止まるか台の面まで行くかは確認待ち"
    joined["端の面の拾い方"] = {
        "採った扱い": "基礎柱の面まで（既定）",
        "基礎柱の面までの内法_mm": taken["内法の長さ_mm"],
        "独立基礎の面までの内法_mm": other["内法の長さ_mm"] if other else None,
        "台のある端": stopped,
        "理由": "梁の線は独立基礎の面で止まる。同じ交点に基礎柱がある。既定は基礎梁を基礎柱の面から面まで拾う",
    }


def _join_beam(beam, candidates, jobs, answers, *, outside=None, elsewhere=None, incomplete=None,
               reach=geometry.GRID_REACH_MM, unresolved=None, pedestals=None):
    value = beam["値"]
    number = f"{beam['番号']}-S5-ends"
    job = jobs.get(_scope_key(value), {"頁": beam["根拠の位置"].get("頁")})
    box = (beam["根拠の位置"].get("紙の上の位置") or {}).get("bbox_pt")
    rail = _verified_rails(beam)
    start, end = _fit_faces(beam, candidates) if rail else ([], [])
    fitting = [row for row, _ in start + end]
    refs = [beam["番号"], *[row["番号"] for row in fitting]]
    if parent := value.get("第4段の仮スパン"):
        refs.append(parent)
    if value.get("支えで照合した札"):
        refs.append(value["断面の記録"])
        if value.get("区分の配置待ち"):
            refs.append(value["区分の配置待ち"])
        refs.extend(symbols._rail_record_number(job, n) for n in value["線の対"] if n in job.get("破線の根拠", {}))
    proposal = {"始端": [r["番号"] for r, _ in start], "終端": [r["番号"] for r, _ in end]}
    state, source = "仮", "検算"
    choices = [[(r, face) for r, face in side if r["状態"] == "確定"] for side in (start, end)]
    diagnostics = [
        _end_diagnostics(rail, i, hits, eligible, candidates, outside, elsewhere, incomplete, reach)
        for i, (hits, eligible) in enumerate(zip((start, end), choices))
    ]
    waiting = []
    if rail and unresolved:
        for i, hits in enumerate((start, end)):
            if hits:
                continue
            across = LineString([r[i] for r in rail])
            pending = unresolved(across, reach)
            if pending:
                waiting.extend(pending)
                diagnostics[i] = ("端の近くの支えの符号は位置が確認待ち", [r["番号"] for r in pending])
    pad_wait = []
    known_faces = True
    pad_defaults, pending_ends = {}, set()
    for i, hits in enumerate((start, end)):
        if hits and (pads := s5_tag_beams.pending_pedestals(hits, pedestals or {}, rail)):
            pad_wait.extend(pads)
            pending_ends.add(i)
            if chosen := s5_tag_beams.default_pad_face(pads, hits, rail, i):
                pad_defaults[i] = chosen
            known_faces &= all(p["番号"] in {r["番号"] for r, _ in hits} for p in pads)
            diagnostics[i] = ("同じ通りの台の種類・位置と梁の当たる面を確認", [p["番号"] for p in pads])
    waiting.extend(pad_wait)
    refs.extend(n for _, numbers in diagnostics for n in numbers)
    if ("土台" in job and not job["土台"]) or value.get("土台が確認待ち"):
        reason = "伏図の土台が確認待ち"
    elif pad_wait:
        reason = "同じ通りの台に梁が取り付く面を確認する"
        if pad_defaults:
            reason += "（既定の拾い方で台の面までの内法を仮で出した）"
    elif (value.get("支えで照合した札") or value.get("線の照合済み")) and value.get("区分の配置待ち"):
        reason = "両端の支持面を照合した。前段の区分の配置が確認待ち"
    elif beam["状態"] != "確定":
        reason = "上流の梁の線・符号が未確定"
    elif not rail:
        reason = "実寸の梁の線が未確定"
    elif not start or not end:
        reason = "梁の端に当たる支えの輪郭がない"
    elif not all(choices):
        reason = "梁の端に当たる支えの種類か位置が未確定"
    else:
        reason = "梁の両端に確定した支えを一つずつ結べない"
    joined = {
        **value,
        "両端の支え": {"始端": None, "終端": None},
        "端の候補": proposal,
        "端ごとの確認待ち": {at: why for at, (why, _) in zip(("始端", "終端"), diagnostics)},
        "端の周りの輪郭の記録": {at: ids for at, (_, ids) in zip(("始端", "終端"), diagnostics)},
        "上流の梁の状態": value.get("第4段での状態", beam["状態"]),
        "上流の梁の理由": value.get("第4段での理由", beam.get("理由")),
        "先に確かめる問い": list(dict.fromkeys(
            [*value.get("先に確かめる問い", ()),
             *(r["問いの番号"] for r in [beam, *fitting, *waiting] if r.get("問いの番号")),
             *(r["値"]["積算の種類の問い"] for r in pad_wait
               if r["値"].get("積算の種類の問い") and not r["値"].get("積算の種類"))]
        )),
        "支えの面_mm": None,
        "内法の長さ_mm": None,
    }
    q = None
    if rail and known_faces and len(start) == len(end) == len(choices[0]) == len(choices[1]) == 1:
        joined["支えの面の観測"] = _end_measurement(rail, choices[0][0], choices[1][0])
        if ((value.get("支えで照合した札") or value.get("線の照合済み"))
                and value.get("区分の配置待ち") and joined["支えの面の観測"]):
            # 区分の審査が済むまで状態は「仮」のまま、観測した面と内法を仮の値として下流へ渡す。
            joined.update({k: v for k, v in joined["支えの面の観測"].items()
                           if k in ("両端の支え", "支えの面_mm", "内法の長さ_mm")})
            joined["内法の長さは仮"] = "区分の配置が確認待ち"
    if rail and pad_defaults and pending_ends == set(pad_defaults):
        _pad_default_provisional(joined, rail, choices, pad_defaults)
    if pad_wait and not joined["先に確かめる問い"]:
        q = question(number, "5-4", job, "梁の二本の線が取り付く面を図で確かめてください",
                     reason, form="I2", box=box)
    if rail and beam["状態"] == "確定" and not pad_wait:
        if all(choices) and not len(start) == len(end) == len(choices[0]) == len(choices[1]) == 1:
            q = question(
                number,
                "5-4",
                job,
                "梁が当たる先に、確定した支えを選んでください",
                reason,
                choices=list(dict.fromkeys(r["番号"] for r in fitting)),
                box=box,
            )
            q["受ける形"] = {"始端": "支えの候補", "終端": "支えの候補"}
            selection = answers.get(q["番号"])
            if isinstance(selection, dict):
                selected = [
                    [(r, p) for r, p in side if r["番号"] == selection.get(which)]
                    for which, side in zip(("始端", "終端"), choices)
                ]
                if all(len(side) == 1 for side in selected):
                    choices, source = selected, "人"
                else:
                    q["受けなかった答え"] = "両端が当たる確定した支えを選んでください"
                    choices = [[], []]
            else:
                choices = [[], []]
        if len(choices[0]) == len(choices[1]) == 1:
            if ends := _end_measurement(rail, choices[0][0], choices[1][0]):
                joined.update(ends)
                state, reason = "確定", "二本の線を両端の支えの実際の面に結んだ"
                if q:
                    q.update({"状態": "閉じた", "答え": answers[q["番号"]]})
                detail = value.get("端部・中央の長さ") or {}
                if detail.get("端部") and detail.get("中央"):
                    end_length = detail.get("端部の長さ_mm")
                    revised = schedules._dimension_mm(lists.beam_parts(
                        detail["端部"], detail["中央"], clear_span_mm=ends["内法の長さ_mm"],
                        end_mm=end_length if detail.get("長さの出どころ") != "判断表の既定" else None,
                        middle_mm=detail.get("明記された中央の長さ_mm"),
                        detail_conflicts=detail.get("端部長さの候補_mm", ()),
                    ))
                    joined["端部・中央の長さ"] = revised
                    if revised["確かめ"] != "通った":
                        state, reason = "仮", "端部・中央の長さが支えの面から測った内法と合わない"
                        q = question(f"{number}-length", "5-4", job,
                                     "端部と中央の寸法を確かめてください", reason, form="I1", box=box)
        if state != "確定" and q is None and not joined["先に確かめる問い"]:
            q = question(
                number,
                "5-4",
                job,
                "梁の両端の支えを図で確かめてください",
                reason,
                form="I2",
                box=box,
            )
            q["戻って確かめる手"] = "5-1"
    row = record(
        number,
        "梁端と支えの照合",
        joined,
        state,
        source,
        reason,
        job,
        box=box,
        real_box=beam["根拠の位置"].get("bbox_mm"),
        refs=refs,
        question=q["番号"] if q else next(iter(joined["先に確かめる問い"]), None),
        decisions=("D5", "D9", "D16", "D45", "D73"),
    )
    row["辺ごとの接する物"] = [
        {
            "辺": joined["支えの面_mm"][at]
            if joined["支えの面_mm"]
            else [line[side] for line in rail]
            if rail
            else None,
            "接する物": joined["両端の支え"][at] or "不明",
        }
        for side, at in enumerate(("始端", "終端"))
    ]
    return row, q


def _foundation_part(row):
    if row["対象"] == "梁端と支えの照合":
        return "基礎梁"
    kind = row["値"].get("種類")
    return "杭頭" if kind == "杭" else kind


def _joinable_support(row):
    value = row["値"]
    kind = value["種類"]
    return kind != NON_MEMBER and (value.get("床の階") != "基礎"
                                  or kind is None or _foundation_part(row) in FOUNDATION_ORDER[:3])


def _bearing_slabs(jobs, sections):
    rows, questions = [], []
    for job in jobs.values():
        if job["床の階"] != "基礎":
            continue
        marks = [mark for mark in job["字"] if mark.get("種類") == "耐圧スラブ" or
                 re.fullmatch(r"FS\d+[A-Z0-9-]*", mark["符号"])]
        if not marks:
            continue
        lines = [LineString([s[:2], s[2:4]]) for _, s in job["線"] if not s[5] and s[:2] != s[2:4]]
        regions = list(polygonize(unary_union(lines))) if lines else []
        for mark in marks:
            point = mark.get("位置_mm")
            matches = [region for region in regions if region.covers(Point(point))] if point else []
            polygon = matches[0] if len(matches) == 1 else None
            hits = [row for row in schedules._section_hits(symbols._scope(job, mark), sections, mark["符号"], "スラブ")
                    if row["状態"] == "確定"]
            thicknesses = {schedules._dimension_mm(row["値"].get("断面") or {}).get("厚さ_mm") for row in hits}
            thickness = next(iter(thicknesses)) if len(thicknesses) == 1 else None
            value = {**_scope(job), "種類": "耐圧スラブ", "符号": mark["符号"],
                     "階識別子": _floor(job, "耐圧スラブ"), "厚さ_mm": thickness,
                     "外周_mm": list(polygon.exterior.coords)[:-1] if polygon is not None else None,
                     "原線": [i for i, s in job["線"] if polygon is not None and
                            polygon.boundary.intersection(LineString([s[:2], s[2:4]])).length > 0]}
            number = f"{mark['番号']}-S5-bearing-slab"
            ready = polygon is not None and lists._positive_number(thickness)
            reason = "閉じた輪郭とリストの厚さを照合した" if ready else "耐圧スラブの輪郭または厚さが未確定"
            q = None
            if not ready:
                q = question(number, "5-4", job, "耐圧スラブの輪郭とリストを確かめてください",
                             reason, form="I2", box=mark["bbox_紙pt"])
                questions.append(q)
            rows.append(record(
                number, "耐圧スラブの平面形", value, "確定" if ready else "仮", "線", reason, job,
                box=mark["bbox_紙pt"], real_box=list(polygon.bounds) if polygon is not None else mark["bbox_mm"],
                refs=[*job["頼った値"], *(r["番号"] for r in hits)], question=q["番号"] if q else None,
                decisions=("D16", "D45", "D67", "D73"),
            ))
    return rows, questions


def _foundation_chain(rows, jobs, answers):
    """杭頭から順に、その時点で確定した前の部材の面だけを接続へ渡す。"""
    result, questions, processed = [], [], defaultdict(list)
    for kind in FOUNDATION_ORDER:
        for row in rows:
            value = row["値"]
            if value.get("床の階") != "基礎" or _foundation_part(row) != kind:
                continue
            scope = _scope_key(value)
            outer = value.get("外周_mm")
            if not outer and value.get("面から面までの線_mm"):
                a, b = value["面から面までの線_mm"]
                outer = [a[0], a[1], b[1], b[0]]
            previous = processed[scope]
            needed = set(row["頼った値"]) | set(value.get("両端の支え", {}).values())
            hits = [
                (earlier, geometry.contact_edges(outer, face) if outer and face else [])
                for earlier, face in previous
                if earlier["番号"] in needed
                or outer
                and face
                and Polygon(outer).intersects(Polygon(face))
            ]
            joined = {
                "区分": kind,
                "順番": FOUNDATION_ORDER.index(kind) + 1,
                "部材": row["番号"],
                **({"外周_mm": outer, "厚さ_mm": value.get("厚さ_mm")} if kind == "耐圧スラブ" else {}),
                "接続": [
                    {
                        "部材": r["番号"],
                        "辺_mm": edges,
                        "接する長さ_mm": sum(LineString(edge).length for edge in edges),
                        **({
                            "控除する面": "耐圧スラブの側面",
                            "控除候補_mm2": value["厚さ_mm"] * sum(LineString(edge).length for edge in edges),
                            "控除の確かめ": "高さの台帳で実際に重なる高さを照合する",
                        } if kind == "耐圧スラブ" and lists._positive_number(value.get("厚さ_mm")) else {}),
                    }
                    for r, edges in hits
                    if r["状態"] == "確定"
                ],
            }
            missing = [r["番号"] for r, _ in hits if r["状態"] != "確定"]
            status = "仮" if missing or row["状態"] != "確定" else "確定"
            job = jobs.get(scope, {"頁": row["根拠の位置"]["頁"]})
            if missing:
                reason = "接続先の前の部材が未確定"
            elif status != "確定":
                reason = row["理由"]
            else:
                reason = "基礎の順番で前の部材の面を照合した"
            number = f"{row['番号']}-order"
            q = None
            if missing:
                q = question(
                    number,
                    "5-4",
                    job,
                    "先に確かめる基礎の部材を選んでください",
                    reason,
                    choices=missing,
                    box=value.get("bbox_紙pt"),
                )
                q["前の部材の問い"] = [r["問いの番号"] for r, _ in hits if r["番号"] in missing]
                _human(q, answers, set(missing))
                questions.append(q)
                row["状態"], row["確かめ"] = "仮", "未"
                if kind == "基礎梁":
                    row["理由"] = reason
                    row["問いの番号"] = q["番号"]
                    row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *missing]))
                    value["先に確かめる問い"] = list(dict.fromkeys(
                        [q["番号"], *value.get("先に確かめる問い", ())]
                    ))
                    value["面から面までの仮の長さ_mm"] = value["内法の長さ_mm"]
                    for key in ("内法の長さ_mm", "支えの面_mm", "面から面までの線_mm"):
                        value[key] = None
                    value["両端の支え"] = {"始端": None, "終端": None}
                    row["辺ごとの接する物"] = [
                        {**edge, "接する物": "不明"} for edge in row["辺ごとの接する物"]
                    ]
            result.append(
                record(
                    number,
                    "基礎の部材と接続順",
                    joined,
                    status,
                    "検算",
                    reason,
                    job,
                    real_box=row["根拠の位置"].get("bbox_mm"),
                    refs=list(dict.fromkeys([row["番号"], *row["頼った値"], *[r["番号"] for r, _ in hits]])),
                    question=q["番号"] if q else row["問いの番号"],
                    decisions=("D5", "D16", "D45", "D73"),
                )
            )
            processed[scope].append(({**row, "状態": status}, outer))
    return result, questions


def _shelves(shelves, rows, dimensions, answers):
    """先に読まれた値と、図・階・通りで結べる支えを照合する。"""
    amended, records, questions = [], [], []
    by_reference = {n for r in rows for n in r["頼った値"]}
    for row in dimensions:
        if row["対象"] in ("支えの輪郭の照合", "支え符号の交点待ち"):
            continue
        if row["番号"] not in by_reference:
            loc = row["根拠の位置"]
            shelf = s0.shelf_record(
                f"{row['番号']}-shelf",
                "未使用の寸法線",
                row["値"],
                "S5 5-3",
                "",
                "片寄りの寸法として使わなかった",
                row["理由"],
                loc["頁"],
                (loc.get("紙の上の位置") or {}).get("bbox_pt"),
                [row["番号"]],
                source="文字",
            )
            shelf["段"] = "S5"
            amended.append(shelf)
            records.append(shelf)
    for row in shelves:
        shelf = row.get("仮置き") or {}
        first = shelf.get("最初の読み")
        if not re.match(
            r"^(?:S5 )?5-[1-4](?:\D|$)", str(shelf.get("使う段の手") or "")
        ) or not isinstance(first, dict):
            amended.append(row)
            continue
        matches = [
            r
            for r in rows
            if first.get("図")
            and first["図"] == r["値"].get("図")
            and first.get("通り")
            and first["通り"] == r["値"].get("通り")
            and all(not first.get(k) or first[k] == r["値"].get(k) for k in ("棟", "階識別子"))
        ]
        keys = [k for k in ("種類", "断面_mm", "片寄り_mm", "向き_deg") if first.get(k) is not None]
        matched = [r for r in matches if keys and all(first[k] == r["値"].get(k) for k in keys)]
        agreed = len(matches) == len(matched) == 1 and matched[0]["状態"] == "確定"
        different = agreed and row["根拠の位置"]["頁"] != matched[0]["根拠の位置"]["頁"]
        location = row["根拠の位置"]
        job = {"頁": location["頁"], "頁番号": location.get("頁番号")}
        box = (location.get("紙の上の位置") or {}).get("bbox_pt")
        values = [{"記録": r["番号"], **{k: r["値"].get(k) for k in keys}} for r in matches]
        number = f"{row['番号']}-check-S5"
        q = None
        selected = None
        reason = "棚とこの手の読みを照合した" if agreed else "棚の読みと現在の支えを一つに結べない"
        if not agreed:
            q = question(
                number,
                "5-2",
                job,
                "棚の読みが指す支えを図で確かめてください",
                reason,
                choices=[r["番号"] for r in matches],
                box=box,
            )
            q["最初の読み"], q["後の読み"] = first, values
            submitted = answers.get(q["番号"])
            selected = next((
                r for r in matches if r["状態"] == "確定" and isinstance(submitted, dict)
                and keys and r["番号"] == submitted.get("選んだ")
                and submitted.get("確認した値") == {k: r["値"].get(k) for k in keys}
                and submitted.get("根拠の記録") in r["頼った値"]
                and submitted.get("根拠の位置") == r["根拠の位置"]
            ), None)
            if selected:
                q.update({"状態": "閉じた", "答え": submitted})
                agreed = True
                different = location["頁"] != selected["根拠の位置"]["頁"]
                reason = "人が棚の値と原図の支えを照合した"
                selected["差し替え"] = {"前の値": first, "時刻": schedules._now()}
                selected["問いの番号"] = q["番号"]
                selected["頼った値"].append(row["番号"])
            elif keys:
                for row_to_hold in matches:
                    if row_to_hold["状態"] == "確定":
                        row_to_hold.update(
                            {"状態": "仮", "確かめ": "未", "理由": reason, "問いの番号": q["番号"]}
                        )
                        row_to_hold["頼った値"].append(row["番号"])
            questions.append(q)
        checked = {
            **shelf,
            "後の読み": values,
            "出どころが別か": different,
            "行き先": "決まりに使った（D67）" if agreed and different
            else "参考として残した（同じ資料）" if agreed else "後回し（支えと照合）",
        }
        rejected = selected is not None and selected not in matched
        if selected is not None:
            checked["人の確認"] = q["番号"]
            checked["確認した記録"] = selected["番号"]
        if rejected:
            checked["行き先"] = "参考として残した（人が原図の支えを確かめ、棚の値を採らなかった）"
        elif agreed and different:
            checked["使用先の記録"] = [number]
        amended.append({**row, "仮置き": checked})
        records.append(
            record(
                number,
                "棚と支えの照合",
                checked,
                "確定" if agreed else "仮",
                "検算",
                reason,
                job,
                box=box,
                refs=[row["番号"], *[r["番号"] for r in matches]],
                question=q["番号"] if q else None,
                decisions=("D16", "D67"),
            )
        )
        records[-1]["手"] = "5-3"
    return amended, records, questions


def exit_gate(
    beams,
    records,
    questions,
    upstream,
    *,
    pending=None,
    ai_count=0,
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
):
    """5-門。未確定の数と、渡していた確定値の矛盾を分ける。"""
    short = Counter(pending or {})
    bad = Counter(upstream)
    open_count = sum(q["状態"] in ("開いている", "直す待ち") for q in questions)
    manual = [r for r in records if r["状態"] == "手拾い"]
    assumptions = sum(
        r["状態"] == "仮" and r["対象"] in ("交点の支え", "梁端と支えの照合", "基礎の部材と接続順")
        for r in records
    )
    facts = []
    support_by_id = {r["番号"]: r for r in records if r["対象"] == "交点の支え"}
    decided = observed = 0
    waiting = Counter()
    for row in beams:
        value = row["値"]
        if row["状態"] != "確定":
            waiting[row["理由"]] += 1
        observed += bool(value.get("支えの面の観測") or value.get("支えの面_mm"))
        ends = list(value["両端の支え"].values())
        supports = [support_by_id.get(n, {}) for n in ends]
        rails = value.get("線の端_mm")
        measured = None
        if rails and all(support.get("状態") == "確定" for support in supports):
            faces = [
                geometry.end_face(rails, support["値"]["外周_mm"], side)
                if support["値"].get("外周_mm") else None
                for side, support in enumerate(supports)
            ]
            if all(faces):
                start, stop = rails[0]
                direction = [(b - a) / math.dist(start, stop) for a, b in zip(start, stop)]
                measured = sum(
                    sum((end - start) * component for start, end, component in zip(a, b, direction))
                    for a, b in zip(*faces)
                ) / len(rails)
        known = (
            len(set(ends)) == 2
            and lists._positive_number(value["内法の長さ_mm"])
            and measured is not None
            and abs(measured - value["内法の長さ_mm"]) <= geometry.TOLERANCE_MM
        )
        decided += known and row["状態"] == "確定"
        if row["状態"] == "確定" and not known:
            facts.append(
                {
                    "行": row["番号"],
                    "数字": str(sum(bool(n) for n in ends)),
                    "合わない相手": "確定した梁の支えか内法の根拠が足りない",
                }
            )
    for row in manual:
        proof = row.get("手拾いの証明") or {}
        if (
            not all(proof.get(k) for k in s0.HAND_PICK_PROOF)
            or not (proof.get("場所") or {}).get("切り出し")
            or not (proof.get("場所") or {}).get("通り")
            or len(proof.get("試した道", [])) < 3
        ):
            facts.append(
                {
                    "行": row["番号"],
                    "数字": str(len(proof)),
                    "合わない相手": "手拾いの証明が足りない",
                }
            )
    bad.update(f["合わない相手"] for f in facts)
    count = len(beams)
    ratio = decided / count if count else 0
    if not count:
        short["出口を測れる梁の記録なし"] += 1
    elif ratio < min_ratio:
        short["両端の支えが未確定の梁"] += count - decided
    short.update(waiting)
    if assumptions + open_count + len(manual) > max_open:
        short["仮・確認待ち・手拾い"] += assumptions + open_count + len(manual)
    gate = {
        **gates.outcome(bad, short),
        EXIT: [decided, count],
        "両端の面を観測した梁": [observed, count],
        "梁の確認待ちの内訳": dict(waiting),
        "決まった割合": ratio,
        "AI に聞いた回数": ai_count,
        "手拾い": len(manual),
        "仮": assumptions,
        "開いた問い": open_count,
        "原因の記録": [f["行"] for f in facts],
    }
    gate["管理の問い"] = gates.management_question("Q-S5-gate", "S5", "支えと梁の両端", gate)
    return gate, facts


def _review(reviewer, table, gate, facts, answers):
    if reviewer is None:
        return None, [], 0
    spec = ai_roles.spec("Q12")
    request = {
        "型": "Q12",
        "番号": "Q12-S5",
        "役": spec["role"],
        "問い": spec["prompt"].replace("{段の名前}", "支え"),
        "表": table,
        "門の数": gate,
        "検算": [{**fact, "確かめ済み": True} for fact in facts],
    }
    from .question_receipt import review_findings

    answer, attempts = gates.review_attempts(reviewer, request)
    findings = getattr(answer, "findings", None)
    if findings is None:
        findings = review_findings("S5", answer, request["検算"])
    items, questions = [], []
    for i, finding in enumerate(findings, 1):
        issue, verdict = finding["指摘"], finding["確かめ"]
        if verdict != "未":
            items.append({**issue, "確かめ": verdict, "検算": finding["検算"]})
            continue
        q = question(
            f"S5-review-{i}",
            "5-門",
            {},
            "審査の指摘を図と記録で確かめてください",
            issue["理由"],
            form="I6",
            choices=gates.I6_CHOICES,
        )
        q["受ける形"] = {"選んだ": list(gates.I6_CHOICES), "理由": "空は受けない"}
        questions.append(q)
        items.append({**issue, "確かめ": "未", "問いの番号": q["番号"]})
    failure = answer.get("失敗")
    failure_question = None
    if failure:
        failure_question = gates.review_failure_question(request["番号"], "S5", "5-門", "支え", failure)
        questions.append(failure_question)
    for q in questions:
        gates.take_review_answer(q, answers)
    state = "不明" if failure else "仮" if gates.count_pending_reviews(questions) else "確定"
    row = record(
        "S5-review",
        "支えの出口の審査",
        items,
        state,
        "AI:Q12",
        failure or "審査の指摘とプログラムの検算を照合した",
        {},
        refs=[r["行"] for r in table],
        question=failure_question["番号"] if failure_question else request["番号"],
        decisions=("D6", "D16", "D38", "D54"),
    )
    row.update({"AI の答え": attempts[-1], "AI の試行": attempts})
    return row, questions, len(attempts)


def _replay(records, chosen):
    by_input = defaultdict(set)
    for row in records:
        for dep in row["頼った値"]:
            if row["番号"] != "S5-gate":
                by_input[dep].add(row["番号"])
    result = []
    for row in chosen:
        start = row["番号"]
        queued, affected = [start], {start}
        while queued:
            next_ids = by_input[queued.pop()] - affected
            affected.update(next_ids)
            queued.extend(next_ids)
        result.append(
            {"根拠の記録": start, "流し直す記録": sorted(affected), "続き": "5-3・5-4 と接する部材"}
        )
    return result


def _bundle_questions(records, questions):
    """同じ頁と理由の問いを一つにし、回答の番号と差し替え先を残す。"""
    affected = defaultdict(list)
    for row in records:
        if row.get("問いの番号"):
            affected[row["問いの番号"]].append(row)
    groups = defaultdict(list)
    for q in questions:
        page = (q.get("見せる図") or {}).get("頁")
        if page is not None and q["状態"] == "開いている":
            groups[(page, q["理由"])].append(q)
        else:
            groups[(q["番号"],)].append(q)
    result = []
    for key, entries in groups.items():
        if len(entries) == 1 or len(key) == 1:
            result.extend(entries)
            continue
        page, reason = key
        token = hashlib.sha256(reason.encode()).hexdigest()[:16]
        first = entries[0]
        group = question(f"S5-{page}-review-{token}", first["手"], {"頁番号": page},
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


def _valid_crossings(basis):
    expected = {tuple(sorted(r["通り"].items())): r for r in foundation.support_grid(basis)}
    saved = basis["交点"]
    if not isinstance(saved, list) or len(saved) != len(expected):
        return False
    found = set()
    for item in saved:
        try:
            key = tuple(sorted(item["通り"].items()))
            reference = expected[key]
            if key in found or any(
                tuple(item[name]) != reference[name] for name in ("位置_mm", "位置_紙pt")
            ):
                return False
            found.add(key)
        except (KeyError, TypeError):
            return False
    return True


def run_stage(
    truth,
    page_roles,
    base,
    list_result,
    symbol_result,
    raw_pages,
    *,
    shelves=None,
    answers=None,
    judge=None,
    reviewer=None,
    prior_records=(),
    fill_meanings=(),
    foundation_members=(),
    previous_gate=None,
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
    workers=symbols.WORKERS,
    crop_image=None,
    grid_reach_mm=geometry.GRID_REACH_MM,
    min_side_mm=geometry.MIN_SIDE_MM,
    remeasure=None,
    parts=None,
):
    """S5 の入口。土台が保留の図では梁候補の記録だけを引き継ぐ。"""
    answers = answers or {}
    sections = list_result.get("断面", [])
    fill_meanings = [*base.get("支えの凡例", ()), *fill_meanings]
    source_rows = _beam_sources(symbol_result)
    carried_manual = [s0.complete_record(dict(r))[0] for r in source_rows if r["状態"] == "手拾い"]
    incoming = [r for r in source_rows if r["状態"] != "手拾い"]
    batches, pending, upstream, _ = symbols._plans(
        truth, page_roles, base, raw_pages, dict(schedules._known_symbols(sections))
    )
    for output in (base, list_result, symbol_result):
        gate = output.get("gate") or {}
        if gate.get("門") == gates.STOP:
            for why, count in gate.get("上流がずれる原因") or [("前段の門が止まっている", 1)]:
                upstream[why] = max(upstream[why], count)
    seen = {key: [] for key in (_scope_key(r["値"]) for r in incoming)}
    for row in incoming:
        seen[_scope_key(row["値"])].append(row)
    jobs = {_scope_key(job): job for batch in batches for job in batch["図別"]}
    column_proofs = [
        r for r in symbol_result.get("records", ())
        if r["対象"] == "柱の輪郭の根拠" and r["状態"] == "確定"
    ]
    for job in jobs.values():
        job["切り出しの画像"] = crop_image
        basis = job["土台"]
        if basis and "交点" in basis and not _valid_crossings(basis):
            upstream["保存した交点と図の原点・軸の向きが一致しない"] += 1
    links_by_scope = defaultdict(list)
    for link in list_result.get("照合", ()):
        links_by_scope[_scope_key(link["値"])].append(link)
    support_rows, excluded_rows, dimension_rows, questions = [], [], [], []
    if not upstream:

        def read(job):
            key = _scope_key(job)
            beams = seen.get(key, [])
            local_sections = [row for row in sections if row["状態"] == "確定" and _support_section_kind(job, row["値"])]
            local_links = [r for r in links_by_scope[key] if r["値"].get("柱の階") == job["柱の階"]]
            local_meanings = [row for row in fill_meanings if row.get("状態") == "確定"
                              and row["値"].get("図") in (None, job["図"])
                              and row["値"].get("棟") in (None, job["棟"])]
            column_ids = {f"{mark['番号']}-face" for mark in job["字"] if mark["種類"] == "柱"}
            local_proofs = [row for row in column_proofs if row["番号"] in column_ids]

            def calculate():
                drafts, dims, incomplete, issues = _support_drafts(
                    job, raw_pages[job["頁番号"]], local_sections, local_meanings,
                    grid_reach_mm=grid_reach_mm, min_side_mm=min_side_mm, column_proofs=local_proofs, beams=beams, answers=answers, links=local_links,
                )
                checked = _group_supports(drafts, beams, answers, judge, map_questions=questions_pool.map)
                ids = {q["番号"] for q in issues}
                ids.update(q["番号"] for _, questions in checked for q in questions)
                ids.update(f"Q-{draft['番号']}" for draft in drafts if f"Q-{draft['番号']}" in answers)
                return [checked, dims, incomplete, issues], ids

            if parts is None:
                return calculate()[0]
            refs = [*job["頼った値"], *(r["番号"] for r in [*local_sections, *local_meanings, *local_proofs, *beams, *local_links])]
            shape = {k: v for k, v in job.items() if k not in ("紙面に戻す", "切り出しの画像")}
            return parts.calculate(f"{job['番号']}:支え", refs,
                                   [shape, local_sections, local_meanings, local_proofs, beams, local_links], calculate)

        def collect(result):
            for pairs, dimensions, incomplete, issues in result:
                dimension_rows.extend(dimensions)
                support_rows.extend(incomplete)
                questions.extend(issues)
                for row, issues in pairs:
                    if row["値"]["種類"] == q8_view.NOT_SUPPORT:
                        excluded_rows.append(row)
                    else:
                        support_rows.append(row)
                    questions.extend(issues)

        with ThreadPoolExecutor(max_workers=max(1, workers)) as questions_pool:
            collect(read(job) for job in jobs.values() if job["床の階"] == "基礎")
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                collect(pool.map(read, (job for job in jobs.values() if job["床の階"] != "基礎")))
    tag_waiting = [r for r in dimension_rows if r["対象"] == "支え符号の交点待ち"]
    questions.extend(s5_tag_questions.classify_pedestals([*support_rows, *tag_waiting], jobs, answers, sections=sections))
    carried, evidence, issues = _shelves(
        symbol_result.get("棚", ()) if shelves is None else shelves,
        support_rows,
        dimension_rows,
        answers,
    )
    questions.extend(issues)
    if not upstream:
        questions.extend(_recheck_q8(support_rows, seen, jobs, answers, foundation_members, judge))
        _foundation_chain(
            [*support_rows, *({**row, "値": dict(row["値"])} for row in foundation_members)], jobs, answers
        )
    indices = {}
    beam_rows = []
    supports_by_scope = defaultdict(list)
    for row in support_rows:
        if _joinable_support(row):
            supports_by_scope[_scope_key(row["値"])].append(row)
    pads_by_scope = defaultdict(list)
    outside_by_scope = defaultdict(list)
    unresolved_by_scope = defaultdict(list)
    incomplete_by_scope = defaultdict(list)
    for row in support_rows:
        value = row["値"]
        if value.get("種類") == "基礎の上の台":
            pads_by_scope[_scope_key(value)].append(row)
        if value.get("交点") and not value.get("位置_mm"):
            unresolved_by_scope[_scope_key(value)].append({**row, "値": {"交点_mm": value["交点"]["位置_mm"]}})
        if row["対象"] == "支えの輪郭の観測" and not row["値"].get("支えの候補外"):
            incomplete_by_scope[_scope_key(row["値"])].append(row)
    for row in dimension_rows:
        if row["対象"] == "支えの交点探索の候補外":
            outside_by_scope[_scope_key(row["値"])].append(row)
    reserved = defaultdict(list)
    for row in symbol_result.get("records", ()):
        if not isinstance(row.get("値"), dict):
            continue
        if row["対象"] in ("部材の線ではない対", "手拾いの範囲") or row["値"].get("種類") == "壁":
            reserved[_scope_key(row["値"])].append(row)
    for key, beams in seen.items():
        indices[key] = geometry.nearby_index(supports_by_scope[key])
        unresolved = geometry.nearby_index(unresolved_by_scope[key], field="交点_mm", shape_type=Point)
        outside = geometry.nearby_index(outside_by_scope[key])
        incomplete = geometry.nearby_index(incomplete_by_scope[key], field="輪郭候補_mm", shape_type=LineString)
        elsewhere = geometry.nearby_index([row for scope, rows in supports_by_scope.items()
                                           if scope != key and scope[0] == key[0] for row in rows])
        pedestals = s5_tag_beams.grid_pedestals(pads_by_scope[key])
        unverified = s5_tag_beams.unverified_tag_rows(beams, symbol_result.get("符号", ()))
        resolved = (s5_tag_beams.supported_marks(jobs[key], beams, supports_by_scope[key], sections, reserved[key],
                                                 tags=[tag for tags in unverified.values() for tag in tags])
                    if not upstream and key in jobs else {})
        for beam in beams:
            sources = ([{**beam, "状態": "仮"}] if upstream else
                       s5_tag_beams.matched_sources(beam, unverified.get(beam["番号"]), resolved))
            for source in sources:
                row, q = _join_beam(source, indices[key], jobs, answers, outside=outside,
                                    elsewhere=elsewhere, incomplete=incomplete, reach=grid_reach_mm,
                                    unresolved=unresolved, pedestals=pedestals)
                beam_rows.append(row)
                if q:
                    questions.append(q)

    slab_rows, issues = _bearing_slabs(jobs, sections) if not upstream else ([], [])
    questions.extend(issues)
    ordered, issues = (
        _foundation_chain(
            [*support_rows, *beam_rows, *slab_rows,
             *({**row, "値": dict(row["値"])} for row in foundation_members)], jobs, answers
        )
        if not upstream
        else ([], [])
    )
    questions.extend(issues)
    candidates = [*support_rows, *excluded_rows]
    records = [*dimension_rows, *candidates, *beam_rows, *slab_rows, *ordered, *evidence, *carried_manual]
    question_items = sum(q["状態"] == "開いている" for q in questions)
    questions = _bundle_questions(records, questions)
    ai_count = sum(ai_roles.attempt_count(r.get("AI の試行", [])) for r in candidates)
    pending.update(r["理由"] for r in support_rows if r["状態"] != "確定")
    pending["交点探索の候補外"] += sum(r["対象"] == "支えの交点探索の候補外" for r in dimension_rows)
    pending.update(r["理由"] for r in ordered if r["状態"] != "確定")
    options = {"pending": pending, "min_ratio": min_ratio, "max_open": max_open}
    gate, facts = exit_gate(beam_rows, records, questions, upstream, ai_count=ai_count, **options)
    table = [
        {
            "行": r["番号"],
            "段": r.get("段"),
            "状態": r["状態"],
            "根拠の位置": r.get("根拠の位置"),
            "頼った値": r.get("頼った値"),
            "値": r["値"]
            if r["番号"].endswith("-gate")
            else {
                k: r["値"].get(k)
                for k in ("種類", "断面_mm", "片寄り_mm", "内法の長さ_mm", "両端の支え", "区分")
            },
        }
        for r in [*prior_records, *records]
        if r.get("番号") and r.get("状態") and isinstance(r.get("値"), dict)
    ]
    review, issues, calls = _review(reviewer, table, gate, facts, answers)
    questions.extend(issues)
    if review:
        records.append(review)
    if not review:
        pending["審査の回答が未測定"] += 1
    pending["審査の確認待ち"] += gates.count_pending_reviews(issues)
    gate, facts = exit_gate(
        beam_rows, records, questions, upstream, ai_count=ai_count + calls, **options
    )
    gate.update(
        {"審査": review["状態"] if review else "未測定", "支え": len(support_rows), "図": len(jobs),
         "Q8 の呼び出し回数": sum(ai_roles.attempt_count(
             [attempt for attempt in r.get("AI の試行", ()) if attempt["型"] == "Q8"]
         ) for r in candidates),
         "AI が支えではないと判断した数": len(excluded_rows),
         "束ねる前の開いた確認項目": question_items,
         "Q8 の照会条件": dict(Counter(r["値"]["Q8 の照会条件"] for r in candidates
                                    if r["値"].get("Q8 の照会条件")))}
    )
    q = gates.accept_management(
        gate, previous_gate, answers, records=[*prior_records, *records], facts=facts, remeasure=remeasure
    )
    if q:
        questions.append(q)
        if gate["管理の問い"]:
            gate["管理の問い"] = q
    refs = [r["番号"] for r in records]
    if symbol_result.get("gate"):
        refs.append("S4-gate")
    records.append(
        record(
            "S5-gate",
            "支えの出口の門",
            gate,
            {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]],
            "検算",
            gate["門"],
            {},
            refs=refs,
            question=q["番号"] if q else None,
            decisions=("D6", "D16", "D55", "D71"),
        )
    )
    changed = [r for r in candidates if r["出どころ"] in ("人", "AI:Q8")]
    return {
        "gate": gate,
        "records": records,
        "questions": questions,
        "支え": support_rows,
        "梁": beam_rows,
        "基礎": ordered,
        "基礎の順番": list(FOUNDATION_ORDER),
        "棚": carried,
        "検算": facts,
        "流し直し": _replay([*prior_records, *records], changed),
        "帳票の段別測定": list(symbol_result.get("帳票の段別測定", []))
        + gates.internal_report(records),
    }
