"""符号の文字から始まり、線の対を一意に指す引出線を確かめる。"""

import math
from collections import Counter, defaultdict

from shapely import STRtree, box as spatial_box

from . import s4_geometry as geometry


def _distance_to_box(point, box):
    x, y = point
    left, top, right, bottom = box
    return math.hypot(max(left - x, 0, x - right), max(top - y, 0, y - bottom))


def _touches_edge(point, span, tolerance):
    along = geometry.dot(point, span["向き"])
    across = geometry.dot(point, geometry.normal(span["向き"]))
    for edge, side in zip(span["線の端_mm"], span["両側"]):
        low, high = sorted(geometry.dot(p, span["向き"]) for p in edge)
        if math.hypot(max(low - along, 0, along - high), across - side) <= tolerance:
            return True
    return False


class LeaderStrokes:
    def __init__(self, lines, spans):
        self.spans = spans
        self.locations = STRtree([spatial_box(*geometry.box_of(p for edge in s["線の端_mm"] for p in edge))
                                  for s in spans])
        self.ends = {}
        self.at = defaultdict(list)
        for index, (_, stroke) in enumerate(lines):
            start, stop = tuple(stroke[:2]), tuple(stroke[2:4])
            if not stroke[5] and start != stop:
                self.ends[index] = start, stop
                self.at[start].append(index)
                self.at[stop].append(index)
        self.sources = [source for source, _ in lines]
        self.styles = [tuple(stroke[4:]) for _, stroke in lines]
        self.duplicates = Counter(frozenset(ends) for ends in self.ends.values())

    def _direction(self, index):
        a, b = self.ends[index]
        return b[0] - a[0], b[1] - a[1]

    def trace(self, mark, marks, *, start_fraction, diagnostic_em, tip_tolerance):
        box = mark["bbox_mm"]
        if not box:
            return
        short_side = min(box[2] - box[0], box[3] - box[1])
        near = short_side * start_fraction
        diagnostic = mark["文字の大きさ_mm"] * diagnostic_em
        candidates = []
        for index, ends in self.ends.items():
            first, second = (_distance_to_box(p, box) for p in ends)
            if min(first, second) > diagnostic or first == second:
                continue
            start, tip = ends if first < second else ends[::-1]
            if max(first, second) <= near:
                continue
            if min(first, second) > near:
                # 離れた短線が先端だけで候補に触れる旧経路も、棄却を記録する。
                if math.dist(start, tip) <= diagnostic:
                    candidates.append((index, start, tip, "始点が符号の文字箱につながらない"))
                continue
            reason = None
            if self.duplicates[frozenset(ends)] > 1:
                reason = "同じ位置に重なる原線"
            elif any(other["番号"] != mark["番号"] and other["bbox_mm"] and
                     _distance_to_box(start, other["bbox_mm"]) <= near for other in marks):
                reason = "始点が複数の符号の文字箱に掛かる"
            candidates.append((index, start, tip, reason))

        found = []
        for index, start, tip, reason in candidates:
            path = [index]
            previous = start
            targets = []
            while True:
                theta = geometry.angle((tip[0] - previous[0], tip[1] - previous[1]))
                x, y = tip
                pad = tip_tolerance
                nearby = self.locations.query(spatial_box(x - pad, y - pad, x + pad, y + pad))
                targets = [
                    span for span in (self.spans[j] for j in sorted(nearby))
                    if not span["線の番号"].intersection(path)
                    and geometry.difference(theta, geometry.angle(span["向き"])) > geometry.ANGLE_TOLERANCE_DEG
                    and _touches_edge(tip, span, tip_tolerance)
                    and not _touches_edge(start, span, tip_tolerance)
                ]
                continuation = [
                    i for i in self.at[tip] if i not in path and self.styles[i] == self.styles[index]
                ]
                if reason or targets or not continuation:
                    break
                if len(continuation) != 1:
                    reason = "途中の原線が分岐し指示先を決められない"
                    break
                next_index, = continuation
                ends = self.ends[next_index]
                if self.duplicates[frozenset(ends)] > 1:
                    reason = "途中の原線が同じ位置に重なる"
                    break
                previous, tip = tip, ends[1] if tip == ends[0] else ends[0]
                path.append(next_index)
            if not reason and targets and any(
                geometry.difference(theta, geometry.angle(self._direction(i))) <= geometry.ANGLE_TOLERANCE_DEG
                for i in continuation
            ):
                reason = "先端から同じ向きの原線が続く"
            if not reason and len(targets) != 1:
                reason = "先端が複数の対に届く" if targets else "先端が対の側線に届かない"
            found.append((path, start, tip, theta, targets, reason))

        unique = sum(reason is None or reason == "先端が複数の対に届く"
                     for _, _, _, _, _, reason in found) == 1
        for path, start, tip, theta, targets, reason in found:
            if not unique and reason is None:
                reason = "一つの符号から複数の引出線が出ている"
            evidence = {
                "原線": self.sources[path[0]], "たどった原線": [self.sources[i] for i in path],
                "始点_mm": start, "先端_mm": tip, "向き_deg": theta, "採用": reason is None,
                "理由": reason or "文字箱からたどった先端が一つの対の側線に届く",
            }
            for span in targets:
                span.setdefault("引出線の根拠", {}).setdefault(mark["番号"], []).append(evidence)
                if reason is None:
                    span["引出線"].add(mark["番号"])
                    span.setdefault("引出線の原線", {})[mark["番号"]] = path
            if not targets and _distance_to_box(start, box) <= near:
                yield evidence
