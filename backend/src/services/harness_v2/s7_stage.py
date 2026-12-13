"""S7。前段の記録から高さを照合し、確定値と確認待ちを次の段へ渡す。"""

from __future__ import annotations

import hashlib
import re
from copy import copy
from collections import Counter, defaultdict
from dataclasses import replace

from shapely.geometry import LineString
from shapely.ops import unary_union

from . import s6_geometry as geometry
from . import gates, s0_intake, s2_levels, s3_stage, s4_stage, s6_stage, s7_floors, s7_foundation, s7_gate, s7_heights, s7_sources
from .question_payload import Crop, answer_schema, is_unknown, shape_problem
from .s7_heights import ABSOLUTE, BOTTOM, TOP, difference, fields, finite, make_record, record_refs, usable
from .s7_inputs import NumericAnswers

DIVISIONS = ("基礎", "柱", "梁", "床", "壁", "階段", "その他")
READ_STEPS = ("7-2", "7-4")
REVIEW_STEPS = ("7-5", "7-門")
COLUMN_TYPES = {"柱", "基礎柱", "柱脚"}


def question_port(ai, *, floor_step_prompt=False):
    """既存の質問の台帳につなぐ。せい・段差の採否は高さの段で決める。"""
    def ask(question):
        return ai.submit(question, native=True).result().ai_question["答え"]

    # 台帳側が、型が違う答えの問い直しを既に行う。
    ask.checks_shape = True
    ask.floor_step_prompt = floor_step_prompt
    return ask


def _building(row):
    return fields(row).get("棟") or s2_levels.WHOLE


def _floor(row, key="階識別子"):
    v = fields(row)
    name = v.get(key)
    if key == "階識別子" and not name:
        name = v.get("床の階")
    return s2_levels.floor_identifier(name)


def _next_known_floor(lower, ordered):
    if lower not in ordered[:-1]:
        return None
    upper = ordered[ordered.index(lower) + 1]
    low, high = map(s2_levels.floor_key, (lower, upper))
    adjacent = high - low == 1 or (low, high) == (-1, 1)
    to_roof = upper == "RFL" and low >= 1
    return upper if adjacent or to_roof else None


def _number_tag(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _crop(row, sides=()):
    v = fields(row)
    loc = (row or {}).get("根拠の位置") or {}
    page = v.get("頁番号") or loc.get("頁番号") or loc.get("頁")
    match = re.fullmatch(r"p?([1-9][0-9]*)", str(page))
    bounds = s7_sources.box(v.get("範囲_紙pt") or (loc.get("紙の上の位置") or {}).get("bbox_pt"))
    by_side = v.get("両側の対象_紙pt")
    marks = tuple(s7_sources.box(by_side.get(n)) for n in sides) if sides and isinstance(by_side, dict) else (
        s7_sources.box(v.get("対象_紙pt")),
    )
    if match and bounds and marks and all(s7_sources.contains(bounds, mark) for mark in marks):
        return Crop(int(match[1]), bounds, marks)
    return None


def _floor_reading(row):
    v = fields(row)
    return row if v.get("高さの種類") in ("コンクリート天端", "仕上げ") and finite(v.get(ABSOLUTE)) else None


def _height_mark(row):
    return row if any(isinstance(fields(row).get(k), str) and fields(row)[k] for k in ("天端", "下端")) else None


def _edge_key(zone, points):
    if not isinstance(points, (tuple, list)) or len(points) != 2 or not all(
        isinstance(point, (list, tuple)) and len(point) == 2 and all(finite(n) for n in point)
        for point in points
    ) or tuple(points[0]) == tuple(points[1]):
        return None
    return (_building(zone), _floor(zone), *sorted(map(tuple, points)))


def _explicit_edges(zones, extra, by_id):
    found = {row["番号"]: row for row in extra}
    for zone in zones:
        for number in fields(zone).get("辺の記録") or ():
            if number in by_id:
                found[number] = by_id[number]
    return list(found.values())


def _merge_explicit_edges(edges):
    """同じ実寸辺を二重に数えない。確定記録どうしの食い違いは門に返す。"""
    groups = defaultdict(list)
    for edge in edges:
        v = fields(edge)
        key = _edge_key(edge, v.get("辺"))
        zones = tuple(sorted(set(v.get("両側の区画") or ())))
        groups[(*key, zones) if key and key[1] and len(zones) == 2 else (edge["番号"],)].append(edge)
    merged, conflicts = [], []
    for group in groups.values():
        chosen = max(group, key=lambda edge: edge["状態"] == "確定")
        if len(group) == 1:
            merged.append(chosen)
            continue
        refs = list(dict.fromkeys(n for edge in group for n in (edge["番号"], *edge.get("頼った値", ()))))
        evidence = _edge_observations(fields(chosen)["両側の区画"], [fields(r) for r in group])
        chosen = {**chosen, "値": {**fields(chosen), **evidence}}
        contacts = {fields(edge).get("接する物") for edge in group if edge["状態"] == "確定"}
        if len(contacts) > 1:
            conflicts.append({"番号": chosen["番号"], "理由": "同じ床の辺の確定した接続が食い違う",
                              "頼った値": refs})
            chosen = {**chosen, "状態": "仮", "値": {**fields(chosen), "接する物": "不明"}}
        if evidence.get("辺の食い違い"):
            chosen["状態"] = "仮"
        merged.append({**chosen, "頼った値": [n for n in refs if n != chosen["番号"]]})
    return merged, conflicts


def _edge_observations(zones, observations):
    result = {}
    conflicts = {key: values for v in observations for key, values in v.get("辺の食い違い", {}).items()}
    candidates = sorted({n for v in observations for n in v.get("高さ断面の候補", ())})
    if candidates:
        result["高さ断面の候補"] = candidates
    marks = {v["段差の記号あり"] for v in observations if type(v.get("段差の記号あり")) is bool}
    if marks:
        result["段差の記号あり"] = True in marks
        if len(marks) > 1:
            conflicts["段差の記号あり"] = sorted(marks)
    for key in ("高さ断面の記録", "段差の記録"):
        refs = sorted({v[key] for v in observations if isinstance(v.get(key), str)})
        if refs:
            result[key] = refs[0] if len(refs) == 1 else None
            if len(refs) > 1:
                conflicts[key] = refs
    heights_key = "両側の辺の天端_1階基準_mm"
    heights = defaultdict(set)
    for value in observations:
        samples = value.get(heights_key)
        ids = value.get("両側の区画") or ()
        if isinstance(samples, (list, tuple)) and len(ids) == len(samples):
            for number, height in zip(ids, samples):
                if finite(height):
                    heights[number].add(height)
    if heights:
        result[heights_key] = [next(iter(heights[n])) if len(heights[n]) == 1 else None for n in zones]
        differences = {n: sorted(heights[n]) for n in zones if len(heights[n]) > 1}
        if differences:
            conflicts[heights_key] = differences
    per_zone = defaultdict(set)
    for value in observations:
        for number, ends in (value.get("区画側の辺_mm") or {}).items():
            per_zone[number].add(tuple(sorted(map(tuple, ends))))
    if per_zone:
        result["区画側の辺_mm"] = {n: next(iter(edges)) for n, edges in per_zone.items() if len(edges) == 1}
        if differences := {n: sorted(edges) for n, edges in per_zone.items() if len(edges) > 1}:
            conflicts["区画側の辺_mm"] = differences
    if conflicts:
        result["辺の食い違い"] = conflicts
    return result


def _floor_edges(zones, explicit):
    """前段が結んだ共有辺を優先し、残りは棟・階と実寸の両端が同じ辺だけを照合する。"""
    by_id = {row["番号"]: row for row in zones}
    linked, paired, covered = set(), defaultdict(list), defaultdict(list)
    for edge in explicit:
        value = fields(edge)
        for number in value.get("両側の区画") or ():
            zone = by_id.get(number)
            if zone and (key := _edge_key(zone, value.get("辺"))):
                linked.add((number, key))
                alternative = (value.get("区画側の辺_mm") or {}).get(number)
                if _edge_key(zone, alternative):
                    covered[number].append(LineString(alternative))
    coverage = {num: unary_union(segments) for num, segments in covered.items()}
    for zone in zones:
        for value in zone.get("辺ごとの接する物") or ():
            key = _edge_key(zone, value.get("辺"))
            if (zone["番号"], key) in linked:
                continue
            if value.get("床の外縁") is True:
                paired[zone["番号"], len(paired)].append((zone, value))
                continue
            if key is None or key[1] is None:
                paired[zone["番号"], len(paired)].append((zone, value))
                continue
            remainder = coverage.get(zone["番号"])
            if remainder is None:
                paired[(*key, fields(zone).get("図"))].append((zone, value))
                continue
            for portion in geometry.parts(LineString(value["辺"]).difference(remainder), "LineString"):
                if portion.length > geometry.EPSILON_MM:
                    points = [list(portion.coords[0]), list(portion.coords[-1])]
                    edge_key = _edge_key(zone, points)
                    paired[(*edge_key, fields(zone).get("図"))].append((zone, {**value, "辺": points}))
    for key, sides in paired.items():
        zones_at_edge = list({r["番号"]: r for r, _ in sides}.values())
        first = zones_at_edge[0]
        labels = {v.get("接する物") for _, v in sides}
        contact = next(iter(labels)) if len(labels) == 1 else None
        point_data = sides[0][1].get("辺")
        shared = len(zones_at_edge) == len(sides) == 2 and len(key) == 5
        exterior = len(sides) == 1 and sides[0][1].get("床の外縁") is True
        ids = [r["番号"] for r in zones_at_edge]
        observations = _edge_observations(ids, [v for _, v in sides])
        edge = make_record(
            f"{first['番号']}-edge-{_number_tag(repr(key))}", "7-4", "床区画の辺",
            {**s7_heights.scope_values(first), "辺": point_data,
             "接する物": contact if shared and contact else "小口" if exterior else "不明",
             "床の外縁": exterior,
             "両側の区画": ids, **observations},
            "確定" if (exterior or shared and contact and contact != "不明") and not observations.get("辺の食い違い") else "仮",
            "線", ("D36",), "確定した外形に重なる床の辺" if exterior else "実寸で両側の区画の辺を照らした",
            anchor=first, refs=[*record_refs(zones_at_edge),
                                *(v["外形の記録"] for _, v in sides if v.get("外形の記録"))],
        )
        explicit.append(edge)
    return explicit


def _replay(records, changed):
    by_input = defaultdict(set)
    for row in records:
        for source in row["頼った値"]:
            by_input[source].add(row["番号"])
    result = []
    for row in changed:
        start = row["番号"]
        queue, affected = [start], {start}
        while queue:
            downstream = by_input[queue.pop()] - affected
            queue.extend(downstream)
            affected.update(downstream)
        result.append({"根拠の記録": start, "流し直す記録": sorted(affected),
                       "続き": "7-3・7-4・接する部材の側面"})
    return result


def _bundle_questions(questions, records):
    """頁と理由が同じ問いを束ね、各箇所の入力欄と差し替え先を残す。"""
    affected = defaultdict(list)
    for row in records:
        if row.get("問いの番号"):
            affected[row["問いの番号"]].append(row["番号"])
    grouped = defaultdict(list)
    for question in questions:
        key = (question.get("頁"), question["理由"], question["入力の型"])
        grouped[key].append({**question, "差し替える記録": question.get("差し替える記録", affected[question["番号"]])})
    result = []
    for key, items in grouped.items():
        first = items[0]
        if len(items) == 1:
            result.append(first)
        else:
            states = {q["状態"] for q in items}
            state = next((s for s in ("開いている", "直す待ち") if s in states), first["状態"])
            result.append({**first, "番号": f"S7-確認-{_number_tag(repr(key))}",
                           "対象": "同じ頁と理由の確認", "項目": items, "状態": state,
                           "受ける形": {"項目": "各箇所の番号で回答"}})
    return result


def _review_route(fact, index):
    refs, remaining = {}, list(fact["頼った値"])
    while remaining:
        number = remaining.pop()
        if number in refs or number not in index:
            continue
        row = refs[number] = index[number]
        remaining.extend(row.get("頼った値", ()))
    immediate = set(fact["頼った値"])
    candidates = [{"段": r["段"], "手": r["手"], "記録": r["番号"]}
                  for r in refs.values() if r["番号"] in immediate and r.get("段") and r.get("手")]
    primary = refs.get(fact["行"]) or {}
    local_steps = {"柱の面の間の長さ_mm": "6-1", "外形から柱・梁を除いた面積_mm2": "6-5",
                   "梁の支えの数": "5-4", s7_gate.EDGE: "7-4"}
    step = primary.get("手") or local_steps.get(fact["何"])
    return {"段": primary.get("段") if primary.get("手") else f"S{step[0]}" if step else None,
            "手": step, "原因の記録": fact["行"], "照らす記録": sorted(refs) or [fact["行"]],
            "原因の候補": candidates}


def _reread_disagrees(request, answer):
    return request.qid == "Q11" and isinstance(answer, dict) and any(
        answer.get(key) != request.previous.get(key) for key in ("天端", "下端", "せい")
    )


class _Stage:
    def __init__(self, base, list_result, support_result, shape_result, prior_records, reader, reviewer, answers,
                 previous_height_records=()):
        self.base = base.get("高さ") or {}
        self.index = {}
        for result in (base, list_result, support_result, shape_result):
            self.index.update((row["番号"], row) for row in result.get("records", ()))
        for result, keys in ((support_result, ("支え", "梁", "基礎")), (shape_result, ("支え", "梁", "床", "床の辺", "壁"))):
            for key in keys:
                self.index.update((row["番号"], row) for row in result.get(key, ()))
        self.index.update((row["番号"], row) for row in prior_records)
        self.levels = {building: s7_sources.level_records(building, book, self.index)
                       for building, book in self.base.items()}
        self.upstream_questions = {q["番号"]: q for q in base.get("questions", ())}
        self.evidence = defaultdict(list)
        for kind, rows in (("高さ記号の記録", shape_result.get("高さの記号", ())),
                           ("高さ断面の記録", shape_result.get("高さの断面", ())),
                           ("高さの記録", shape_result.get("区画の高さ", ())),
                           ("仕上げの記録", shape_result.get("床の仕上げ", ()))):
            for row in rows:
                self.index[row["番号"]] = row
                if target := fields(row).get("部材") or fields(row).get("区画"):
                    self.evidence[kind, target].append(row)
        self.sections = defaultdict(list)
        self.section_index = {row["番号"]: row for row in (
            *list_result.get("断面", ()), *list_result.get("既定の部材", ()),
            *(r for r in prior_records if r.get("対象") == "人が確かめた断面"),
        )}
        for row in self.section_index.values():
            if code := fields(row).get("符号"):
                self.sections[code].append(row)
        self.reader, self.reviewer, self.answers = reader, reviewer, answers
        self.numeric = NumericAnswers(answers, {r["番号"]: r for r in previous_height_records})
        self.records, self.questions, self.reviews, self.routes = [], [], [], {}
        self.missing, self.missing_parts, self.pending = Counter(), set(), Counter()
        self.reads = {step: Counter() for step in READ_STEPS}
        self.review_counts = {step: Counter() for step in REVIEW_STEPS}
        self.retries = 0

    def add_missing(self, row, *names):
        if names:
            self.missing_parts.add(row["番号"])
            self.missing.update(names)

    def add(self, row, question=None, replace_values=None):
        row, question, source = self.numeric.apply(row, question, replace_values)
        if source:
            self.records.append(source)
        v = fields(row)
        target = v.get("部材") or v.get("区画") or (row["番号"].removesuffix("-S7-step") if row["手"] == "7-4" else None)
        if target:
            self.add_missing({"番号": target}, *row.get("不足した欄", ()))
        if row["状態"] in ("不明", "仮", "手拾い"):
            self.pending[row["理由"]] += 1
        if question:
            self.questions.append(question)
        self.records.append(row)
        return row

    def cached(self, parts, kind, anchor, inputs, calculate, shelf_updates=None):
        if parts is None:
            return calculate(self, shelf_updates if shelf_updates is not None else {})
        dependencies = [n for n in [anchor["番号"], *anchor.get("頼った値", ())] if n in parts.records]
        called = False

        def produce():
            nonlocal called
            called = True
            isolated = copy(self)
            isolated.records, isolated.questions = [], []
            isolated.missing, isolated.missing_parts, isolated.pending = Counter(), set(), Counter()
            isolated.reads = {step: Counter() for step in READ_STEPS}
            isolated.numeric = NumericAnswers(self.answers, self.numeric.previous)
            isolated.retries = 0
            choices = {}
            row = calculate(isolated, choices)
            payload = {"行": row, "記録": isolated.records, "問い": isolated.questions,
                       "不足した欄": dict(isolated.missing), "不足した対象": sorted(isolated.missing_parts),
                       "後で詰める": dict(isolated.pending), "読み": isolated.reads,
                       "読み直し": isolated.retries, "差し替え": isolated.numeric.changed, "棚": choices}
            return payload, {question["番号"] for question in isolated.questions}

        result = parts.calculate(f"{kind}:{anchor['番号']}", dependencies,
                                 [anchor, inputs, self.reader is not None], produce)
        self.records.extend(result["記録"])
        self.questions.extend(result["問い"])
        self.missing.update(result["不足した欄"])
        self.missing_parts.update(result["不足した対象"])
        self.pending.update(result["後で詰める"])
        self.numeric.changed.extend(result["差し替え"])
        if shelf_updates is not None:
            shelf_updates.update(result["棚"])
        for step, counts in result["読み"].items():
            if called:
                self.reads[step].update(counts)
            elif counts:
                self.reads[step]["記録を再利用した回数"] += counts.get("条件を評価した回数", 0)
        if called:
            self.retries += result["読み直し"]
        return result["行"]

    def linked(self, row, field):
        number = fields(row).get(field)
        if isinstance(number, str):
            return self.index.get(number)
        targets = (row["番号"], fields(row).get("元の部材"))
        hits = {evidence["番号"]: evidence for target in targets for evidence in self.evidence[field, target]
                if s7_sources.scope(evidence) == s7_sources.scope(row)}
        return next(iter(hits.values())) if len(hits) == 1 else None

    def section(self, beam, *, at_end=False):
        value = fields(beam)
        explicit = value.get("断面の記録") or value.get("既定の断面")
        if at_end and not explicit:
            explicit = (value.get("上の階の柱へ渡す断面") or {}).get("断面の記録")
        section = None
        if explicit:
            refs = (explicit,) if isinstance(explicit, str) else explicit
            selected = [self.section_index[n] for n in dict.fromkeys(refs) if n in self.section_index]
            section = selected[0] if len(selected) == 1 else None
        else:
            direct = [self.section_index[n] for n in beam.get("頼った値", ()) if n in self.section_index]
            direct = [row for row in direct if not fields(row).get("符号") or fields(row)["符号"] == value.get("符号")]
            symbol = value.get("符号")
            pool = self.sections.get(symbol, ())
            kind = value.get("種類")
            hits = direct if len(direct) == 1 else s3_stage._section_hits(
                value, pool, symbol, kind if kind in ("大梁", "小梁") else "梁",
            )
            section = hits[0] if len(hits) == 1 else None
        part = value.get("適用断面の部位") or "断面"
        if at_end and s7_heights.section_depth(section, part="端部") is not None:
            part = "端部"
        return section, part

    def bases(self, row):
        return self.levels.get(_building(row), {})

    def default_top(self, beam, bases, floor_heights):
        building = _building(beam)
        tag = re.sub(r"[^0-9A-Za-z]+", "", building) or "all"
        note = self.index.get(f"S2-height-{tag}-beam-top")
        value = fields(note)
        if (note or {}).get("状態") not in ("確定", "仮"):
            return None
        if value.get("既定") == "FL":
            datum = bases.get(_floor(beam))
            top = usable(fields(datum).get(ABSOLUTE), datum)
            offset = value.get("床からの高さ_mm")
        elif value.get("既定") == s2_levels.BEAM_TOP_DEFAULT:
            datum = floor_heights.get(fields(beam).get("対応する床区画"))
            if not datum or (_building(datum), _floor(datum)) != (building, _floor(beam)):
                return None
            top, offset = usable(fields(datum).get(TOP), datum), 0
        else:
            return None
        if top is None or not finite(offset):
            return None
        return self.add(make_record(f"{beam['番号']}-S7-default", "7-2", "梁天端の既定",
                                    {ABSOLUTE: difference(top, -offset)}, "仮", "注記", ("D30", "D9"),
                                    "高さの台帳の既定の天端を仮に使う", anchor=note, refs=record_refs([note, datum])))

    def use_default(self, row, beam, bases, depth, floor_heights):
        default = self.default_top(beam, bases, floor_heights)
        if default is None:
            return
        top = fields(default)[ABSOLUTE]
        value, datum = s7_heights.end_values(beam, bases, top, difference(top, depth), depth, depth,
                                             "高さ台帳の既定とリスト")
        row["値"].update(value)
        row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *record_refs([default, datum]), *default["頼った値"]]))

    def read_condition(self, step, *, needed, crop, basis=True, depth=True):
        counts = self.reads[step]
        counts["条件を評価した回数"] += 1
        reason = next((reason for ok, reason in (
            (needed, "通常の道で処理"), (basis, "高さの基準が確認待ち"), (crop is not None, "断面の切り出しと対象の印が不足"),
            (depth, "リストのせいが確認待ち"), (self.reader is not None, "読む役が未接続"),
            (step != "7-4" or getattr(self.reader, "floor_step_prompt", True), "床の段差の指示文が未接続"),
        ) if not ok), None)
        if reason:
            counts[reason] += 1
        return reason is None

    def ask_read(self, request):
        if request.qid == "Q11":
            self.retries += 1
        else:
            self.reads[request.step]["呼んだ回数"] += 1
        return self.reader(request)

    def beam_height(self, beam, floor_heights, shelves=(), shelf_updates=None):
        value = fields(beam)
        bases, (section, part) = self.bases(beam), self.section(beam)
        depth = s7_heights.section_depth(section, part=part)
        mark = _height_mark(self.linked(beam, "高さ記号の記録")) or _height_mark(beam)
        detail = self.linked(beam, "高さ断面の記録")
        crop = _crop(detail)
        marker_base = fields(mark).get("高さの基準") or fields(detail).get("高さの基準")
        basis_source = detail if marker_base and not fields(mark).get("高さの基準") else None
        row, q = s7_heights.member_height(beam, section, mark, bases, part=part, marker_base=marker_base,
                                         basis_source=basis_source)
        route = fields(row).get("戻す手")
        missing = []
        if route == "2-10b":
            missing.append("S2 階・記号に対応する基準の高さ_1階基準_mm")
        if depth is None:
            missing.append("S3 適用するリストのせい_mm")
        if mark is None:
            missing.append("S6 梁に対応する高さ記号")
        needs_read = route == "7-2"
        if needs_read and crop is None:
            missing.append("S6 梁を示した断面の切り出し_紙pt")
        can_read = self.read_condition("7-2", needed=needs_read, crop=crop, basis=route != "2-10b",
                                       depth=depth is not None)
        if route == "2-10b":
            candidates = [self.index[n] for n in fields(row)["基準の記録"] if n in self.index]
            tag = re.sub(r"[^0-9A-Za-z]+", "", _building(beam)) or "all"
            if any(s2_levels.floor_identifier(name) for name in fields(row)["不足する高さの基準"]):
                if pending := self.index.get(f"S2-height-{tag}-floors"):
                    candidates.append(pending)
            upstream = [r for r in candidates if r["状態"] == "不明"]
            open_questions = list(dict.fromkeys(r["問いの番号"] for r in upstream if r.get("問いの番号")
                                   and self.upstream_questions.get(r["問いの番号"], {}).get("状態") != "閉じた"))
            refs = list(dict.fromkeys([*row["頼った値"], *record_refs(upstream)]))
            row.update({"頼った値": refs, "問いの番号": next(iter(open_questions), None)})
            row["値"].update({"上流の問い": open_questions, "試した道": [
                {"記録": r["番号"], "道": fields(r)["道"]} for r in upstream if fields(r).get("道")
            ]})
            if upstream and not open_questions:
                q = s7_heights.confirmation(beam, "7-1", row["理由"], fields_to_enter=(ABSOLUTE,), refs=refs)
                row["問いの番号"] = q["番号"]
        elif can_read:
            provisional = row
            request = s7_heights.section_request(
                beam, section, crops=[crop], evidence=[detail], part=part,
                literal={k: fields(detail)[k] for k in ("天端", "下端") if isinstance(fields(detail).get(k), str)},
            )
            trials = []
            while request:
                answer = self.ask_read(request)
                different = _reread_disagrees(request, answer)
                result = s7_heights.accept_section(
                    request, None if different else answer, beam, section, bases,
                    part=part, marker_base=marker_base, basis_source=basis_source,
                    retried_shape=request.qid == "Q11" or getattr(self.reader, "checks_shape", False), attempts=trials,
                )
                if different:
                    reason = "元の答えと読み直しが食い違う"
                    result["試行"][-1].update({"答え": answer, "検算": reason})
                    result["記録"].update({"AI の答え": answer, "理由": reason})
                    result["問い"]["理由"] = reason
                trials, request = result["試行"], result["次"]
            row, q = result["記録"], result["問い"]
            if q and fields(row)[TOP] is None and fields(provisional).get("せいの出し方") == "リストから補った":
                row["値"].update({k: v for k, v in fields(provisional).items() if k != "戻す手"})
                row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *provisional["頼った値"]]))
            if q and fields(row)[TOP] is None:
                self.use_default(row, beam, bases, depth, floor_heights)
                q["頼った値"] = row["頼った値"]
                if fields(row)[TOP] is not None:
                    q["候補"] = [{k: fields(row)[k] for k in (TOP, BOTTOM)}]
                    q["対象ごとの候補"][beam["番号"]] = q["候補"]
        elif needs_read:
            reason = "断面の切り出しと対象の印が不足" if crop is None else (
                "リストのせいが決まらない" if depth is None else "読む役が未接続")
            if depth is not None:
                if fields(row)[TOP] is None:
                    self.use_default(row, beam, bases, depth, floor_heights)
                row["状態"] = "仮"
            refs = list(dict.fromkeys([*row["頼った値"], *record_refs([detail])]))
            row.update({"理由": reason, "頼った値": refs, "確かめ": "未"})
            candidates = {key: fields(row)[key] for key in (TOP, BOTTOM) if fields(row)[key] is not None}
            q = s7_heights.confirmation(beam, "7-1", reason, fields_to_enter=(TOP, BOTTOM),
                                        refs=refs, candidates=[candidates] if candidates else ())
            row["問いの番号"] = q["番号"]
        row["値"]["部材"] = beam["番号"]
        if missing and row["状態"] != "確定":
            row["不足した欄"] = missing
        for shelf in shelves:
            datum = fields(row).get("天端の床からの高さ_mm")
            first = shelf["仮置き"]["最初の読み"]
            options = [s2_levels.norm(text) for text in first.get("括弧の文字", ()) if isinstance(text, str)]
            signed = [token for token in options if re.fullmatch(r"[+-][0-9][0-9,]*(?:\.[0-9]+)?", token)]
            location = (shelf.get("根拠の位置") or {}).get("頁")
            read_at = ((mark or detail or {}).get("根拠の位置") or {}).get("頁")
            independent = bool(location and read_at and location != read_at)
            if len(signed) == 1 and finite(datum) and independent:
                comparison = "一致" if float(signed[0].replace(",", "")) == datum else "食い違い"
            else:
                comparison = "照合待ち"
            saved = {**shelf["仮置き"], "出どころが別か": independent,
                     "後の読み": {"記録番号": row["番号"], "天端の床からの高さ_mm": datum, "照合": comparison},
                     "行き先": "後回し（7-1、原図の意味と高さを確認）", "使用先の記録": []}
            shelf_updates[shelf["番号"]] = {**shelf, "仮置き": saved}
            if comparison in ("一致", "食い違い"):
                row["頼った値"].append(shelf["番号"])
            if comparison == "食い違い":
                reason = "符号の括弧と断面の天端が食い違う。原図を確認する"
                row.update({"状態": "仮", "確かめ": "未", "理由": reason})
                q = s7_heights.confirmation(beam, "7-1", reason, fields_to_enter=(TOP, BOTTOM),
                                            refs=row["頼った値"])
                row["問いの番号"] = q["番号"]

        def replace_values(values, source):
            if route == "2-10b":
                return None
            original = fields(row)
            top, bottom = (values.get(key, original[key]) for key in (TOP, BOTTOM))
            listed = values.get("リストのせい_mm", depth)
            if (not all(finite(n) for n in (top, bottom, listed)) or listed <= 0
                    or difference(top, bottom) != listed or depth is not None and depth != listed):
                return None
            value, datum = s7_heights.end_values(beam, bases, top, bottom, listed, listed, "人が確かめた両端")
            if usable(fields(datum).get(ABSOLUTE), datum) is None:
                return None
            state = "確定" if s7_heights.confirmed([beam, datum, section if depth is not None else source]) else "仮"
            return {**row, "値": {**value, "部材": beam["番号"]}, "状態": state, "確かめ": "通った",
                    "出どころ": "人の答え", "理由": "人が確かめた高さとリストのせいを照らした", "不足した欄": []}

        final = self.add(row, q, replace_values)
        if final["状態"] == "確定":
            for shelf in shelves:
                saved = shelf_updates[shelf["番号"]]["仮置き"]
                comparison = saved["後の読み"]
                if (comparison["照合"] == "一致" and comparison["天端の床からの高さ_mm"]
                        == fields(final).get("天端の床からの高さ_mm") and shelf["番号"] in final["頼った値"]):
                    saved.update({"行き先": "数量に使った（梁天端を別の図と照合）", "使用先の記録": [final["番号"]]})
        return final

    def column_scope(self, column, candidates):
        v = fields(column)
        bases = self.bases(column)
        lower_name = _floor(column, "柱の階") or _floor(column)
        upper_name = _floor(column, "床の階")
        order = sorted((name for name in bases if s2_levels.floor_key(name) is not None), key=s2_levels.floor_key)
        adjacent = _next_known_floor(lower_name, order)
        upper_name = adjacent if upper_name in (None, lower_name, adjacent) else None
        lower, upper = bases.get(lower_name), bases.get(upper_name)
        aliases = {column["番号"], v.get("元の部材")}
        upper_beams = {row["番号"]: row for alias in aliases if alias
                       for row in candidates.get((_building(column), upper_name, alias), ())}
        return lower_name, upper_name, lower, upper, upper_beams

    def column_height(self, column, candidates):
        missing = []
        if not fields(column).get("種類"):
            reason = "支えの種類が未確認"
            missing = "S5 支えの種類"
            row = make_record(
                f"{column['番号']}-S7-support", "7-3", "種類が未確認の支え",
                {**s7_heights.scope_values(column), "部材": column["番号"], "柱の高さ_mm": None},
                "不明", "線", ("D10", "D71"), reason, anchor=column, refs=[column["番号"]],
                question=column.get("問いの番号"),
            )
            row["不足した欄"] = [missing]
            return self.add(row)
        lower_name, upper_name, lower, upper, upper_beams = self.column_scope(column, candidates)
        if any(usable(fields(datum).get(ABSOLUTE), datum) is None for datum in (lower, upper)):
            missing.append("S2 柱の上下階の高さ_1階基準_mm")
        matched = [(row, *self.section(row, at_end=True)) for row in upper_beams.values()]
        matched = [(row, sec, part) for row, sec, part in matched
                   if s7_heights.section_depth(sec, part=part) is not None]
        # 端部・中央の部位指定を保ったまま、最大のせいを求める部品へ渡す。
        applicable = [{**sec, "値": {**fields(sec), "断面": fields(sec)[part]}} for _, sec, part in matched]
        if not upper_beams:
            missing.append("S5 同じ柱の上の梁端の接続番号")
        if not applicable:
            missing.append("S3 上の梁のせい_mm")
        section = applicable[0] if len(applicable) == len(upper_beams) == 1 else None
        alternatives = applicable if section is None else ()
        row, q = s7_heights.column_height(column, lower, upper, section, alternatives=alternatives)
        row["値"].update({"部材": column["番号"], "階識別子": lower_name,
                           "下の階識別子": lower_name, "上の階識別子": upper_name})
        row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *upper_beams]))
        if q:
            q["頼った値"] = row["頼った値"]
        if missing:
            row["不足した欄"] = missing
        def replace_values(values, _source):
            names = ("階高_mm", "上の梁のせい_mm")
            storey, depth = (values.get(name, fields(row).get(name)) for name in names)
            if not all(s7_heights.positive(n) for n in (storey, depth)) or storey <= depth:
                return None
            if finite(fields(row).get("階高_mm")) and s7_heights.confirmed([lower, upper]) and storey != fields(row)["階高_mm"]:
                return None
            state = "確定" if upper_name and column["状態"] == "確定" else "仮"
            measured = difference(storey, depth)
            origin = fields(row).get("床の高さ_1階基準_mm")
            return {**row, "値": {**fields(row), **dict(zip(names, (storey, depth))),
                                  "柱の高さ_mm": measured,
                                  "天端の床からの高さ_mm": measured if origin is not None else None,
                                  TOP: difference(origin, -measured) if origin is not None else None},
                    "状態": state, "出どころ": "人の答え", "確かめ": "通った",
                    "理由": "人が確かめた階高と梁のせいの差",
                    "不足した欄": [] if upper_name else ["S2 柱の上下階の高さ_1階基準_mm"]}

        return self.add(row, q, replace_values)

    def floor_height(self, zone, edge_coverage_missing, candidates, shelf_updates):
        bases = self.bases(zone)
        datum = bases.get(_floor(zone))
        linked = self.linked(zone, "高さの記録")
        if linked and fields(zone).get("高さの種類") and fields(linked).get("高さの種類") is None:
            linked = {**linked, "値": {**fields(linked), "高さの種類": fields(zone)["高さの種類"]}}
        reading = _floor_reading(linked) or _floor_reading(zone)
        typed = [r for r in candidates if _floor_reading(r) and fields(r).get("区画") == zone["番号"]]
        if reading is None and len(typed) == 1:
            reading = typed[0]
        if reading:
            shelf_updates.update((r["番号"], s7_sources.compare_shelf(r, reading))
                                 for r in candidates if r.get("仮置き"))
        finish = self.linked(zone, "仕上げの記録")
        if finish is None and finite(fields(zone).get(s7_floors.FINISH_THICKNESS)):
            finish = zone
        missing = []
        if datum is None:
            missing.append("S2 床の階の高さ_1階基準_mm")
        if not s7_heights.positive(fields(zone).get("厚さ_mm")):
            missing.append("S6 床の厚さ_mm")
        if reading is None:
            missing.append("S6 区画に対応する高さと高さの種類")
        if fields(reading).get("高さの種類") == "仕上げ" and not finite(fields(finish).get(s7_floors.FINISH_THICKNESS)):
            missing.append("S6 区画の仕上げの厚さ_mm")
        if edge_coverage_missing:
            missing.append("S6 床区画の共有辺と接する物")
        row, q = s7_floors.floor_height(zone, reading, floor_datum=datum, finish=finish)
        if candidates:
            row["値"]["高さの候補"] = record_refs(candidates)
            row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *record_refs(candidates)]))
            if q:
                q["頼った値"] = row["頼った値"]
        if missing:
            row["不足した欄"] = missing
        def replace_values(values, source):
            finish_mm = values.get(s7_floors.FINISH_THICKNESS)
            thick_mm = values.get("厚さ_mm")
            if finish_mm is not None and finish_mm < 0 or thick_mm is not None and thick_mm <= 0:
                return None
            if ABSOLUTE in values and not _valid_floor_datum(zone, bases, values[ABSOLUTE]):
                return None
            new_zone = zone if thick_mm is None else {**zone, "値": {**fields(zone), "厚さ_mm": thick_mm}}
            new_finish = finish if finish_mm is None else source
            new_datum = datum if ABSOLUTE not in values else source
            new_reading = reading if TOP not in values else {
                **source, "値": {ABSOLUTE: values[TOP], "高さの種類": "コンクリート天端"},
            }
            fixed, open_question = s7_floors.floor_height(new_zone, new_reading, floor_datum=new_datum, finish=new_finish)
            if open_question:
                return None
            fixed["値"] = {**fields(row), **fields(fixed)}
            fixed["頼った値"] = list(dict.fromkeys([*row["頼った値"], *fixed["頼った値"]]))
            fixed["不足した欄"] = [name for name in missing if name == "S6 床区画の共有辺と接する物"]
            return fixed

        correction, number = _floor_correction(zone, row)
        if q is None and number in self.answers:
            q = correction
        final = self.add(row, q, replace_values)
        if final["状態"] == "確定" and reading:
            result = fields(final)
            original_height = result.get(s7_floors.FINISH_LEVEL) if fields(reading).get("高さの種類") == "仕上げ" else result.get(TOP)
            for candidate in candidates:
                if saved_row := shelf_updates.get(candidate["番号"]):
                    saved = saved_row["仮置き"]
                    comparison = saved["後の読み"]
                    if (comparison["照合"] == "一致" and comparison[ABSOLUTE] == original_height
                            and reading["番号"] in final["頼った値"]):
                        saved.update({"行き先": "数量に使った（区画の高さを照合）", "使用先の記録": [final["番号"]]})
        return final

    def _step_from_reply(self, edge, answer, listed):
        if is_unknown("Q10", answer):
            return None, None
        v, bases = fields(edge), self.bases(edge)
        top, bottom = (s7_heights.height_in_mm(answer[k], bases, floor=_floor(edge),
                                               marker_base=v.get("高さの基準")) for k in ("天端", "下端"))
        stated = answer["せい"]
        if top is not None and bottom is not None:
            if v.get("断面の両側の高さの種類") != "コンクリート天端":
                return None, None
            seen = v.get("断面の両側の高さの根拠") or {}
            written = [s7_heights.height_in_mm(item.get("高さの文字"), bases, floor=_floor(edge))
                       for item in seen.values()]
            if written and (None in written or sorted(written) != sorted([top, bottom])):
                return None, "断面のコンクリート天端の原文と合わない"
            gap = abs(difference(top, bottom))
            if stated is not None and stated != gap:
                return None, "天端と下端の差が答えた段差と合わない"
        elif answer["天端"] is None and answer["下端"] is None and stated is not None:
            gap = stated
        else:
            return None, "段差の両側の基準が決まらない"
        if listed is not None and gap != listed:
            return None, "断面の答えが記録した段差と合わない"
        return gap, None

    def read_step(self, edge, detail, crop):
        request = s7_heights.section_request(edge, None, crops=[crop], evidence=[detail], step="7-4")
        request = replace(request, shown={**request.shown, "読む寸法": "床に記載された段差または両側の天端差",
                                          "高さの種類": "コンクリート天端",
                                          "両側の区画": fields(edge).get("両側の区画"),
                                          "両側の対象_紙pt": list(crop.marks)})
        listed = usable(fields(detail).get("段差_mm"), detail)
        trials = []
        while True:
            answer = self.ask_read(request)
            problem = shape_problem(request, answer, answer_schema("Q10"))
            trials.append(s7_heights.answer_attempt(request, answer, problem))
            if problem and len(trials) == 1 and not getattr(self.reader, "checks_shape", False):
                continue
            if not problem and _reread_disagrees(request, answer):
                gap, mismatch = None, "元の答えと読み直しが食い違う"
            else:
                reference = {**edge, "値": {**fields(edge), "断面の両側の高さの種類":
                                           fields(detail).get("両側の高さの種類"),
                                           "断面の両側の高さの根拠": fields(detail).get("両側の高さの根拠")}}
                gap, mismatch = self._step_from_reply(reference, answer, listed) if not problem else (None, None)
            if mismatch and request.qid != "Q11":
                trials[-1]["検算"] = mismatch
                request = request.for_reread(answer)
                continue
            break
        trials[-1]["検算"] = mismatch or problem or ("通った" if gap is not None and listed == gap else "未")
        trials[-1]["採った"] = gap is not None
        if gap is None:
            return None, trials
        trace = make_record(f"{edge['番号']}-S7-section-step", "7-4", "断面で読んだ床の段差",
                            {"段差_mm": gap}, "確定" if listed == gap and detail["状態"] == "確定" else "仮",
                            f"AI:{request.qid}", ("D51", "D14"), "断面の段差を読んだ", anchor=detail,
                            refs=request.depends, question=request.number)
        return self.add(trace), trials

    def floor_edge(self, edge, floors, beams, step_min_mm):
        v = fields(edge)
        ids = list(dict.fromkeys(v.get("両側の区画") or ()))
        side_ids = v.get("梁の面ごとの床区画", ids)
        sides = [floors.get(n) for n in side_ids] if 0 < len(side_ids) <= 2 else []
        matched = [zone if zone and (_building(zone), _floor(zone)) == (_building(edge), _floor(edge))
                   else None for zone in sides]
        left, right = (matched + [None, None])[:2]
        contact = v.get("接する物")
        beam = beams.get(contact)
        if beam and (_building(beam), _floor(beam)) != (_building(edge), _floor(edge)):
            beam = None
        detail = self.linked(edge, "高さ断面の記録")
        crop = _crop(detail, ids)
        section = self.linked(edge, "段差の記録")
        row, q = s7_floors.floor_edge(edge, left, right, beam=beam,
                                      section_step=section, step_min_mm=step_min_mm)
        needed = fields(row).get("戻す手") == "7-2"
        missing = []
        if (left is None or right is None) and not v.get("床の外縁") and not v.get("片側だけに床がある"):
            missing.append("S6 辺の両側の区画番号")
        if needed and crop is None:
            missing.append("S6 段差を示した断面の切り出し_紙pt")
        if not contact or contact == "不明":
            missing.append("S6 辺に接する梁の番号または小口の印")
        ask = self.read_condition("7-4", needed=needed, crop=crop)
        trials = []
        if ask:
            section, trials = self.read_step(edge, detail, crop)
        if needed:
            row, q = s7_floors.floor_edge(edge, left, right, beam=beam, section_step=section,
                                          section_exhausted=True, step_min_mm=step_min_mm)
            if q is None and row["状態"] != "確定":
                q = s7_heights.confirmation(edge, "7-4", "断面で読んだ仮の段差を原図で確かめる",
                                            fields_to_enter=("段差_mm",), refs=row["頼った値"],
                                            candidates=[{"段差_mm": fields(row)["段差_mm"]}])
                row["問いの番号"] = q["番号"]
        if beam and left and right:
            # 異なる区画の両側を同じ梁に結んだ記録を面の後段へ残す。
            row["値"]["両側の区画"] = ids
        if trials:
            row.update({"AI の試行": trials, "AI の答え": trials[-1]["答え"],
                        "AI の問い": {"番号": trials[0]["番号"], "型": "Q10",
                                     "状態": "閉じた" if row["状態"] == "確定" else "人の確認待ち"}})
            if section:
                section.update({"AI の答え": trials[-1]["答え"], "AI の試行": trials})
            if detail["番号"] not in row["頼った値"]:
                row["頼った値"].append(detail["番号"])
        row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *edge.get("頼った値", ())]))
        if missing:
            row["不足した欄"] = missing

        if q:
            q["見直す区画"] = [{"区画": fields(floor).get("区画"), "高さの記録": floor["番号"],
                               "問いの番号": floor.get("問いの番号"), "入力の型": "I1",
                               "差し替える欄": [TOP, "厚さ_mm"], "根拠": floor["根拠の位置"]}
                              for floor in (left, right) if floor]
            for item, floor in zip(q["見直す区画"], (f for f in (left, right) if f)):
                if item["問いの番号"] or (zone := self.index.get(item["区画"])) is None:
                    continue
                correction, number = _floor_correction(zone, floor)
                correction.update({"番号": number, "見せる図": floor["根拠の位置"]})
                item["問いの番号"] = number
                if not any(old["番号"] == number for old in self.questions):
                    self.questions.append(correction)
            q["区画を直す場合"] = "該当する床区画の天端か厚さを確かめると、この辺を測り直します"
            if v.get("高さ断面の候補"):
                q["高さ断面の候補"] = v["高さ断面の候補"]
                q["頼った値"] = row["頼った値"]

        def replace_values(values, source):
            manual = values.get("段差_mm")
            if manual is None or manual < 0 or set(values) != {"段差_mm"} or fields(row).get("扱い") == "勾配":
                return None
            fixed, _ = s7_floors.floor_edge(edge, left, right, beam=beam, section_step=source,
                                             section_exhausted=True, step_min_mm=step_min_mm)
            if fixed["状態"] != "確定":
                return None
            return {**row, "値": fields(fixed), "状態": "確定", "確かめ": "通った",
                    "出どころ": "人の答え", "理由": "人が確かめた段差を使った", "不足した欄": []}

        return self.add(row, q, replace_values)

    def review(self, completed, *, gate=None, scope=None, skip=None):
        step = "7-門" if gate else "7-5"
        counts = self.review_counts[step]
        counts["条件を評価した回数"] += 1
        if skip:
            counts[skip] += 1
            return
        if self.reviewer is None:
            counts["審査役が未接続"] += 1
            self.pending["審査の回答が未測定"] += 1
            return
        number = f"Q12-S7-{_number_tag(repr(scope))}" if scope else "Q12-S7-gate"
        request = s7_gate.review_request(completed, gate=gate, number=number)
        for row in request.shown["表"]:
            building, floor, division = row["区分"]
            row.update({"棟": building, "階": floor, "区分": division})
            request.checks["sources"][row["行"]]["区分"] = division
        counts["呼んだ回数"] += 1
        result = s7_gate.accept_review(request, self.reviewer(request), human_answers=self.answers,
                                       final=getattr(self.reviewer, "checks_shape", False))
        if result["次"]:
            counts["呼んだ回数"] += 1
            result = s7_gate.accept_review(request, self.reviewer(request), human_answers=self.answers,
                                          final=True, attempts=result["試行"])
        row = result["記録"]
        self.reviews.append(self.add(row))
        self.questions.extend(result["questions"])
        for item in fields(row)["指摘"]:
            if item["確かめ"] == "通った":
                fact = item["検算"]
                self.routes[(fact["行"], fact["何"])] = _review_route(fact, self.index)

    def question_counts(self):
        def counts_by_step(values):
            totals = Counter({"条件を評価した回数": 0, "呼んだ回数": 0})
            for counts in values.values():
                totals.update(counts)
            return {**totals, **{step: {"条件を評価した回数": 0, "呼んだ回数": 0, **counts}
                                 for step, counts in values.items()}}
        return {"Q10": counts_by_step(self.reads), "Q11": {"呼んだ回数": self.retries},
                "Q12": counts_by_step(self.review_counts)}


def _connected_beams(support_result, beams):
    latest = {}
    for beam in [*support_result.get("梁", ()), *beams]:
        v = fields(beam)
        if beam["状態"] != "確定" or not _floor(beam):
            continue
        ends = v.get("両端の接続")
        if ends is None and isinstance(v.get("両端の支え"), dict):
            ends = tuple(v["両端の支え"].values())
        ends = ends or ()
        if len(ends) != 2 or not all(ends) or ends[0] == ends[1]:
            continue
        latest[_beam_origin(beam)] = beam, ends
    candidates = defaultdict(list)
    for beam, ends in latest.values():
        for end in ends:
            candidates[(_building(beam), _floor(beam), end)].append(beam)
    return candidates


def _beam_origin(beam):
    return fields(beam).get("元の部材") or beam["番号"].removesuffix("-S6")


def _valid_floor_datum(zone, bases, height):
    name = _floor(zone)
    order = s2_levels.floor_key(name) if name else None
    if order is None or name == s2_levels.BASE and height != 0:
        return False
    return all((other < order and altitude < height) or (other > order and altitude > height)
               for key, datum in bases.items()
               if key != name and (other := s2_levels.floor_key(key)) is not None
               and (altitude := usable(fields(datum).get(ABSOLUTE), datum)) is not None)


def _division_scopes(grouped, base):
    by_scope = defaultdict(list)
    floors = defaultdict(set, {
        building: {s2_levels.floor_identifier(n) for n in book.get("階", ())}
        for building, book in base.items()
    })
    for division, rows in grouped.items():
        for row in rows:
            building, floor = _building(row), _floor(row) if division != "基礎" else None
            floors[building]
            if division != "基礎":
                floors[building].add(floor)
            by_scope[building, floor, division].append(row)
    for building, names in sorted(floors.items()) or [(s2_levels.WHOLE, set())]:
        foundation = (building, None, "基礎")
        yield foundation, by_scope[foundation]
        for floor in sorted(names or {None}, key=lambda n: s2_levels.floor_key(n) if n else float("inf")):
            for division in DIVISIONS[1:]:
                scope = (building, floor, division)
                yield scope, by_scope[scope]


def _scoped_status(results):
    status = defaultdict(list)
    for result in results:
        for row in result.get("区分の進み", ()):
            status[(*s7_sources.scope({}, row), row.get("区分"))].append(row.get("状態"))
    symbols = results[0]
    if symbols.get("区分の進み"):
        return status
    by_id = {row["番号"]: row for row in symbols.get("符号", ())}
    for row in symbols.get("records", ()):
        if row["対象"] != "階と区分の作業順":
            continue
        value = fields(row)
        buildings = {fields(by_id[n]).get("棟") for n in row.get("頼った値", ()) if n in by_id}
        building = value.get("棟") or (next(iter(buildings)) if len(buildings) == 1 else None)
        if building:
            floor = s2_levels.floor_identifier(value.get("床の階"))
            for category in value.get("区分", ()):
                status[(building, floor, category["区分"])].append(category["状態"])
    return status


def _floor_correction(zone, record):
    q = s7_heights.confirmation(zone, "7-2", "断面と照合した床の天端と厚さを訂正する",
                                fields_to_enter=(TOP, "厚さ_mm"), refs=record["頼った値"])
    return q, NumericAnswers.number(q["番号"], record["番号"])


def _add_review_material(grouped, symbol_result, shape_result):
    for symbol in symbol_result.get("符号", ()):
        v = fields(symbol)
        division = v.get("区分") or s4_stage._category(v.get("種類"))
        grouped[division if division in grouped else "その他"].append(symbol)
    owner_rows = {r["番号"]: (division, r) for division, rows in grouped.items() for r in rows}
    for shape in shape_result.get("支え", ()):
        original = fields(shape).get("元の部材")
        if original in owner_rows and original in shape.get("頼った値", ()):
            owner_rows[shape["番号"]] = owner_rows[original]
    for entry in shape_result.get("records", ()):
        if entry.get("手") != "6-9b":
            continue
        value = fields(entry)
        number = value.get("部材")
        if number in owner_rows and number in entry.get("頼った値", ()):
            division, source = owner_rows[number]
            grouped[division].append({**entry, "値": {**value, **s7_heights.scope_values(source),
                                                       "部材の元記録": source["番号"]}})
    deck = {r["番号"]: (division, r) for division in ("床", "壁") for r in grouped[division]}
    doors = {r["番号"]: r for r in shape_result.get("建具", ())}
    assigned = set()
    for opening in shape_result.get("開口", ()):
        v = fields(opening)
        owner = deck.get(v.get("床") or v.get("壁"))
        division, source = owner or ("壁" if v.get("壁") or opening["対象"] == "壁の開口" else "床", opening)
        scope = s7_heights.scope_values(source)
        grouped[division].append({**opening, "値": {**v, **scope}})
        matches = [n for n in opening.get("頼った値", ()) if n in doors]
        assigned.update(matches)
        grouped[division].extend({**doors[n], "値": {**fields(doors[n]), **scope}} for n in matches)
    grouped["その他"].extend(door for number, door in doors.items() if number not in assigned)


def _reviews_for_gate(reviews, questions):
    bundles = {item["番号"]: q["番号"] for q in questions for item in q.get("項目", ())}
    return [{**r, "値": {**fields(r), "開いた問い": [
        bundles.get(number, number) for number in fields(r)["開いた問い"]
    ]}} for r in reviews]


def _cleared_review(previous, revised):
    old = (previous or {}).get("審査で確かめた不一致", ())
    passed = {(fact["行"], fact["何"]) for fact in revised.get("審査で照らした数", ())
              if fact["合った"] and fact["止める"]}
    return bool(old) and all((fact["行"], fact["何"]) in passed for fact in old)


def _measurement(gate, members, questions, stage):
    return {
        "段": "S7", "門": gate["門"],
        "高さが決まった部材": [sum(row["状態"] == "確定" for row in members), len(members)],
        "決まらない理由": dict(Counter(r["理由"] for r in members if r["状態"] != "確定")),
        "不足した欄のある対象": len(stage.missing_parts),
        "不足した欄の件数": sum(stage.missing.values()),
        "不足した欄": dict(stage.missing),
        "人への問い": sum(q["状態"] in ("開いている", "直す待ち") for q in questions),
        "束ねる前の人への問い": sum(q["状態"] in ("開いている", "直す待ち")
                                   for group in questions for q in group.get("項目", (group,))),
        "質問の条件": stage.question_counts(),
        "出口の条件": {name: gate[name] for name in (s7_gate.DEPTH, s7_gate.EDGE)},
        "共有辺を数えられない区画": len(gate["共有辺を数えられない区画"]),
        "後で詰める": gate["後で詰める"],
    }


def run_stage(base, list_result, support_result, shape_result, *, reader=None, reviewer=None,
              symbol_result=None, answers=None, previous_gate=None, prior_records=(), remeasure=None,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN,
              step_min_mm=s7_floors.STEP_MIN_MM, previous_height_records=(), parts=None):
    """S2・S3・S5・S6の保存形式を受け、部材と辺の高さの台帳を返す。"""
    stage = _Stage(base, list_result, support_result, shape_result, prior_records, reader, reviewer, answers or {}, previous_height_records)
    beam_sources = list(shape_result.get("梁", ()))
    represented = {_beam_origin(r) for r in beam_sources}
    beam_sources.extend(r for r in support_result.get("梁", ()) if r["番号"] not in represented)
    support_sources = list(shape_result.get("支え", ()))
    represented = {fields(r).get("元の部材") or r["番号"] for r in support_sources}
    supports = s6_stage.member_supports(support_result, shape_result)
    support_sources.extend(r for r in supports.get("支え", ()) if r["番号"] not in represented)
    column_sources = [r for r in support_sources if fields(r).get("種類") in COLUMN_TYPES or not fields(r).get("種類")]
    zones = [r for r in shape_result.get("床", ()) if r["対象"] not in
             ("床の面積の検算", "床の閉じない辺", "床の輪郭待ち")]
    explicit = _explicit_edges(zones, shape_result.get("床の辺", ()), stage.index)
    explicit, edge_conflicts = _merge_explicit_edges(explicit)
    explicit_ids = {r["番号"] for r in explicit}
    edge_sources = _floor_edges(zones, explicit)
    zone_ids = {zone["番号"] for zone in zones}
    linked_edge_zones = {n for edge in edge_sources if _edge_key(edge, fields(edge).get("辺"))
                         and len(set(fields(edge).get("両側の区画") or ()) & zone_ids) == 2
                         for n in fields(edge)["両側の区画"]}
    accepted_edges = {edge["番号"]: edge for edge in edge_sources if fields(edge).get("床の外縁") or
                      fields(edge).get("片側だけに床がある")}
    pending_edges = [edge for edge in edge_sources if edge["番号"] not in accepted_edges and
                     (not _edge_key(edge, fields(edge).get("辺"))
                      or fields(edge).get("接する物") in ("不明", None)
                      or len(set(fields(edge).get("両側の区画") or ()) & zone_ids) != 2)]
    edge_zone_ids = {n for edge in accepted_edges.values() for n in fields(edge).get("両側の区画", ())}
    missing_edge_zones = (zone_ids - linked_edge_zones - edge_zone_ids) | {
        n for edge in pending_edges for n in fields(edge).get("両側の区画", ()) if n in zone_ids}
    carried = shape_result.get("棚", support_result.get("棚", ()))
    floor_candidates = s7_sources.floor_candidates(zones, stage.base, carried, stage.index)
    shelf_updates = {}
    def measure_floor(zone):
        candidates = floor_candidates.get(zone["番号"], ())
        inputs = [stage.bases(zone), stage.linked(zone, "高さの記録"), stage.linked(zone, "仕上げの記録"), candidates,
                  zone["番号"] in missing_edge_zones]
        template = {"番号": f"{zone['番号']}-S7-floor", "頼った値": ()}
        _, number = _floor_correction(zone, template)
        inputs.append(stage.answers.get(number))
        return stage.cached(parts, "床の高さ", zone, inputs, lambda work, shelf: work.floor_height(
            zone, zone["番号"] in missing_edge_zones, candidates, shelf
        ), shelf_updates)

    floors = {zone["番号"]: measure_floor(zone) for zone in zones}
    beam_shelves = defaultdict(list)
    for shelf in carried:
        hint = shelf.get("仮置き") or {}
        if hint.get("使う段の手") == "7-1" and isinstance(hint.get("最初の読み"), dict):
            for reference in shelf.get("頼った値", ()):
                beam_shelves[reference].append(shelf)

    def find_shelves(beam):
        linked = [beam["番号"], *beam.get("頼った値", ())]
        if previous := stage.index.get(_beam_origin(beam)):
            linked.extend(previous.get("頼った値", ()))
        matches = {row["番号"]: row for n in linked for row in beam_shelves.get(n, ())}
        return [row for row in matches.values() if fields(beam).get("図") == row["仮置き"]["最初の読み"].get("図")]

    def measure_beam(beam):
        shelves = find_shelves(beam)
        value = fields(beam)
        tag = re.sub(r"[^0-9A-Za-z]+", "", _building(beam)) or "all"
        upstream_floors = stage.index.get(f"S2-height-{tag}-floors")
        inputs = [stage.bases(beam), stage.section(beam), stage.linked(beam, "高さ記号の記録"),
                  stage.linked(beam, "高さ断面の記録"), stage.index.get(f"S2-height-{tag}-beam-top"),
                  upstream_floors, stage.upstream_questions.get((upstream_floors or {}).get("問いの番号")),
                  floors.get(value.get("対応する床区画")), shelves]
        height = stage.cached(parts, "梁の高さ", beam, inputs,
                              lambda work, shelf: work.beam_height(beam, floors, shelves, shelf), shelf_updates)
        value = fields(height)
        top = value.get("天端の床からの高さ_mm")
        adjustments = fields(beam).get("梁端の天端の補正") or {}
        if finite(top) and adjustments:
            value["梁端の天端の床からの高さ_mm"] = {
                end: s7_heights.difference(top, -entry["補正_mm"]) for end, entry in adjustments.items()
            }
            height["頼った値"] = list(dict.fromkeys([*height["頼った値"], *(e["記録"] for e in adjustments.values())]))
        return height

    beam_heights = [measure_beam(beam) for beam in beam_sources]
    linked = {}
    for source, height in zip(beam_sources, beam_heights):
        linked[source["番号"]] = height
        linked[height["番号"]] = height
        linked.setdefault(_beam_origin(source), height)
    candidates = _connected_beams(support_result, beam_sources)
    def measure_column(column):
        lower_name, upper_name, lower, upper, upper_beams = stage.column_scope(column, candidates)
        inputs = [lower_name, upper_name, lower, upper,
                  [(row, stage.section(row, at_end=True)) for row in upper_beams.values()]]
        return stage.cached(parts, "柱の高さ", column, inputs,
                            lambda work, _: work.column_height(column, candidates))

    columns = [measure_column(column) for column in column_sources]
    foot_rows, foot_questions = s7_foundation.measure(support_sources, stage.answers)
    columns.extend(stage.add(row) for row in foot_rows)
    stage.questions.extend(foot_questions)
    # 自動で見つけた辺の番号も、後段から根拠としてたどれるように保存する。
    stage.records.extend(r for r in edge_sources if r["番号"] not in explicit_ids)
    def measure_edge(edge):
        value = fields(edge)
        inputs = [step_min_mm, [floors.get(n) for n in value.get("両側の区画", ())],
                  linked.get(value.get("接する物")), stage.linked(edge, "高さ断面の記録"),
                  stage.linked(edge, "段差の記録"), stage.bases(edge)]
        return stage.cached(parts, "床の辺の高さ", edge, inputs,
                            lambda work, _: work.floor_edge(edge, floors, linked, step_min_mm))

    edges = [measure_edge(edge) for edge in edge_sources]
    floor_heights = list(floors.values())
    members = [*beam_heights, *columns, *floor_heights]
    shape_records = shape_result.get("records", ())
    stage.index.update((r["番号"], r) for r in stage.records)
    grouped = {
        "基礎": [*support_result.get("基礎", ()), *[r for r in support_sources if fields(r).get("種類") == "基礎"]],
        "柱": [*column_sources, *columns],
        "梁": [*beam_sources, *beam_heights],
        "床": [*shape_result.get("床", ()), *floor_heights, *edges],
        "壁": list(shape_result.get("壁", ())),
        "階段": [r for r in shape_records if r.get("手") == "6-9"],
        "その他": [r for r in shape_records if r.get("手") == "6-9a"],
    }
    symbols = symbol_result or {}
    _add_review_material(grouped, symbols, shape_result)
    state_by_scope = _scoped_status((symbols, support_result, shape_result))
    stage.index.update((r["番号"], r) for rows in grouped.values() for r in rows)
    upstream = list(edge_conflicts)
    for key, source in (("S2", base), ("S3", list_result), ("S4", symbols), ("S5", support_result), ("S6", shape_result)):
        if (source.get("gate") or {}).get("門") == gates.STOP:
            upstream.append({"番号": f"{key}-gate", "理由": f"{key} の門が止まっている"})
    completed = {}
    pending_divisions, division_progress = [], []
    for scope, rows in _division_scopes(grouped, stage.base):
        building, floor, division = scope
        stage_progress = {}
        for name in ("S4", "S5", "S6", "S7"):
            relevant = [r for r in rows if r.get("段") == name or
                        (name == "S6" and r.get("段") not in ("S4", "S5", "S6", "S7"))]
            stage_progress[name] = {
                "状態": ("対象なし" if not relevant else "済" if all(r["状態"] == "確定" for r in relevant)
                       else "確認待ち"),
                "根拠": record_refs(relevant),
            }
        required = {
            "基礎": ("S5",), "柱": ("S5", "S6", "S7"), "梁": ("S5", "S6", "S7"),
            "床": ("S6", "S7"), "壁": ("S6",), "階段": ("S6",), "その他": ("S6",),
        }
        seeds = {r["番号"] for r in rows if r.get("段") == "S4" and r["状態"] == "確定"}
        if seeds:
            by_id = stage.index
            for name in required[division]:
                pending_refs = [r["番号"] for r in rows if r.get("段") == name]
                reached = set(pending_refs)
                while pending_refs:
                    current = by_id[pending_refs.pop()]
                    for ref in current.get("頼った値", ()):
                        if ref in by_id and ref not in reached:
                            reached.add(ref)
                            pending_refs.append(ref)
                if missing := sorted(seeds - reached):
                    stage_progress[name].update({"状態": "確認待ち", "形の記録が不足した部材": missing})
        if division == "基礎":
            foundations = {r["番号"] for r in rows if r.get("段") == "S5" and fields(r).get("種類") == "基礎"}
            ground_faces = {fields(r).get("部材の元記録") for r in rows if r.get("手") == "6-9b"}
            if missing_faces := sorted(foundations - ground_faces):
                stage_progress["S6"].update({"状態": "確認待ち", "面の記録が不足した部材": missing_faces})
        states = state_by_scope.get(scope, ())
        pending = (bool(upstream) or any(item["状態"] == "確認待ち" for item in stage_progress.values())
                   or any(state not in ("済", "確定", "対象なし") for state in states))
        if scope[2] == "床" and any("S6 床区画の共有辺と接する物" in r.get("不足した欄", ()) for r in rows):
            pending = True
        ready = bool(rows) and not pending
        status = "確認待ち" if pending else "済" if ready else "対象なし"
        progress = make_record(f"S7-division-{_number_tag(repr(scope))}", "7-5", "区分の進み",
                               {"棟": building, "階識別子": floor, "区分": division, "状態": status,
                                "段別": stage_progress}, "仮" if pending else "確定",
                               "検算", ("D16", "D38"), "区分の記録の状態を段別に照合",
                               refs=record_refs(rows))
        division_progress.append(progress)
        if pending:
            pending_divisions.append(scope)
        if ready:
            completed[scope] = rows
        skip = None if ready else "区分の確認待ち" if pending else "区分の対象なし"
        stage.review(completed, scope=scope, skip=skip)

    manual = {r["番号"]: r for result in (symbols, support_result, shape_result)
              for r in result.get("records", ()) if r["状態"] == "手拾い"}

    def gate_for(questions):
        row = s7_gate.exit_gate(
            beam_heights, edges, expected={s7_gate.DEPTH: beam_sources, s7_gate.EDGE: edge_sources},
            records=[*members, *(r for name in ("基礎", "壁", "階段", "その他") for r in grouped[name]), *manual.values()],
            questions=questions, reviews=_reviews_for_gate(stage.reviews, questions),
            upstream=upstream, unmeasured_zones=sorted(missing_edge_zones), pending_divisions=pending_divisions,
            min_ratio=min_ratio, max_open=max_open,
        )
        value = row["値"]
        value["接続が未確認の辺の区間"] = len(pending_edges)
        value["辺を未確認の床区画"] = len(missing_edge_zones)
        value["接続が未確認の辺の記録"] = [edge["番号"] for edge in pending_edges]
        value["原因の根拠"] = record_refs([{"番号": n} for conflict in upstream
                                       for n in conflict.get("頼った値", ())])
        value["審査で確かめた不一致"] = [
            {"行": number, "何": field, "原因の候補": route["原因の候補"]}
            for (number, field), route in stage.routes.items()
            if number in value["原因の記録"]
        ]
        return row

    interim = gate_for(_bundle_questions(stage.questions, stage.records))
    stage.review(completed, gate=interim)
    questions = _bundle_questions(stage.questions, stage.records)
    gate_row = gate_for(questions)
    gate = gate_row["値"]
    later = dict(gate["後で詰める"])
    later.update(stage.pending)
    gate["後で詰める"] = sorted(later.items(), key=lambda pair: (-pair[1], pair[0]))
    if gate["門"] == gates.GO and (not stage.reviews or stage.reviews[-1]["状態"] == "不明"):
        gate.update(gates.outcome({}, later))
        gate_row.update({"状態": "仮", "確かめ": "未"})
    revised = None

    def recalculate(start, caused):
        nonlocal revised
        findings = (previous_gate or gate).get("審査で確かめた不一致", ())
        sources = {entry["段"] for fact in findings for entry in fact["原因の候補"] if fact["行"] in caused}
        first = min(sources, key=lambda name: int(name.removeprefix("S"))) if sources else start
        result = remeasure(first, caused)
        if "保存済みの修正" in result:
            previous = previous_gate or {}
            comparison = {"審査で照らした数": [fact for rows in grouped.values() for r in rows
                                         for fact in s7_gate.review_comparisons(r)]}
            rows = {row["番号"]: row for row in (*edges, *beam_heights)}
            edge_check = all(n in rows and rows[n]["状態"] == "確定" and s7_gate._edge_passes(rows[n])
                             for n in (f"{n}-S7-step" for n in caused))
            if previous.get("審査で確かめた不一致") and not _cleared_review(previous, comparison):
                return {"保存済みの修正": {}}
            if previous.get("原因の根拠") and not edge_check:
                return {"保存済みの修正": {}}
            return result
        if "gate" in result:
            if _cleared_review(previous_gate or gate, result):
                revised = result
                return result["gate"]
            return gate
        return result

    management = gates.accept_management(gate, previous_gate, answers, records=[*stage.index.values(), *stage.records],
                                         remeasure=recalculate if remeasure is not None else None)
    if revised is not None and management and revised["gate"]["門"] in (gates.GO, gates.PROVISIONAL):
        management["状態"] = "閉じた"
        revised["questions"] = [*revised["questions"], management]
        return revised
    if management:
        questions.append(management)
        if gate["管理の問い"]:
            gate["管理の問い"] = management
    stage.records.extend([*division_progress, gate_row])
    measurement = _measurement(gate, members, questions, stage)
    gate.update({"審査": stage.reviews[-1]["状態"] if stage.reviews else "未測定",
                 "質問の条件": measurement["質問の条件"],
                 "高さが決まった部材": measurement["高さが決まった部材"],
                 "不足した欄": measurement["不足した欄"],
                 "決まらない理由": measurement["決まらない理由"]})
    changed = {r["番号"]: r for r in [*stage.numeric.changed, *(
        r for r in [*beam_heights, *edges] if r["状態"] == "確定" and r.get("AI の試行")
    )]}
    routes = list(stage.routes.values())
    routes.sort(key=lambda route: route["段"] or "")
    return {
        "gate": gate, "records": [s0_intake.complete_record(r)[0] for r in stage.records],
        "questions": questions, "梁の高さ": beam_heights, "柱の高さ": columns, "床の高さ": floor_heights,
        "床の辺": edges, "区分の進み": division_progress, "測定": measurement, "棚": [shelf_updates.get(r["番号"], r) for r in carried],
        "意味の辞書": [*shape_result.get("意味の辞書", ()),
                       *({**phrase, "根拠の記録": r["番号"]} for r in beam_heights
                         for phrase in r.get("意味の候補", ()))],
        "流し直し": _replay([r for r in stage.records if r is not gate_row], changed.values()),
        "戻す手": routes,
        "審査で照らした数": [fact for r in {r["番号"]: r for rows in grouped.values() for r in rows}.values()
                              for fact in s7_gate.review_comparisons(r)],
        "帳票の段別測定": [*shape_result.get("帳票の段別測定", ()), *gates.internal_report([gate_row])],
    }
