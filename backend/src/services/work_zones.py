"""工区（施工の範囲）で部材を切る（板 T-K0 の (4)(5)・決定 24・判断表 ER-SRC-25・2026-11-29）

型枠の業者が 2 社入る現場では、工区の境の通り芯（例: 岐阜の XA7）で「うちの工事」が決まる。積算士は最初に範囲を
決めてから拾う。ここは範囲の決めごと（案件の現場の決めごと `estimating_conventions` の鍵 `work_zone`）と、
保存された部材の数量から、工区ごとの小計を出す所（読むだけ・DB を書かない）。

  - 境は通り芯の名前と、それぞれの工区の側にある通り芯の名前で持つ（「XA7 より XA8 側が A 工区」）。座標の
    向き（正負）は図面の座標系で変わるので、名前どうしの座標の大小から決める。
  - 部材は平面の外形の箱（境に直交する向きの範囲）で 工区の中・もう一方・またぐ に分ける。2mm 以内の
    はみ出しは接するとみる（計算の根拠と同じ）。
  - またぐ部材の既定（仮）は「境で切って、境に直交する向きの長さで按分」。境の線の上に芯がある柱・梁は半分ずつ。
    取り決めは現場で違うので、人に確かめる（判断表 ER-SRC-25）。
  - 按分した数量は 1 つ目の工区の側を部材単位で丸め（面積 0.01㎡・体積 0.001m³）、もう一方は残り（部材の数量 −
    1 つ目の側）にする。だから両工区の合計は、工区を分けない時の総量と 1 桁もずれない。
  - 平面の外形が読めない部材は、どちらの工区とも言わず「位置が読めない」に数える（黙って落とさない）。

拾う工区を 1 つ選んだ時は、合計に入れる所（calculation_service・quantity_read_service・estimation_service）が
Selection の取り分を使う（範囲外は 0・またぐ部材は按分・位置が読めない部材は全部を仮で入れる）。
最初の 1 問は question_texts・question_state（質問の一覧の段 1 の先頭）。AI が工区の図を読むのは
reading/work_zone_figure.py。人が拾う工区を 1 つ選んだ後の取込は、伏図の符号のうち境の向こうの次の通り芯より先の物を
AI に聞かない（read_window・load_read_spec・判断表 ER-SRC-28）。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from src.services.grid_positions import Grids, project_lines
from src.utils.jis_round import jis_round

CONVENTION_KEY = "work_zone"
SELECT_BOTH = "both"
STRADDLE_PRORATE = "prorate_length"
STRADDLE_RULES = (STRADDLE_PRORATE,)
AXES = ("X", "Y")
TOUCH_M = 0.002
UNPLACED = "unplaced"
STRADDLE = "straddle"
_NAME_RE = re.compile(r"^[^\s]{1,40}$")


@dataclass(frozen=True)
class ZoneSpec:
    """工区の決めごと。axis は境の通り芯の向き（"X"＝X 通り＝x 座標が一定の線）、grid は境の通り芯の名前、
    zones は (工区の名前, その工区の側にある通り芯の名前) の 2 つ、selected は拾う工区の名前か "both"。"""
    axis: str
    grid: str
    zones: tuple[tuple[str, str], tuple[str, str]]
    selected: str = SELECT_BOTH
    straddle: str = STRADDLE_PRORATE

    def to_json(self) -> dict:
        return {"axis": self.axis, "grid": self.grid,
                "zones": [{"name": name, "toward": toward} for name, toward in self.zones],
                "selected": self.selected, "straddle": self.straddle}


@dataclass(frozen=True)
class Boundary:
    """1 つの階の境の座標と、1 つ目の工区がその座標より大きい側か（first_positive）"""
    coordinate: float
    first_positive: bool


def _text(value) -> str | None:
    return value.strip() if isinstance(value, str) and _NAME_RE.match(value.strip()) else None


def parse_spec(value: Any) -> tuple[ZoneSpec | None, list[str]]:
    """決めごとの値を読む。読めない所は理由の文を返す（黙って既定にしない）"""
    if not isinstance(value, Mapping):
        return None, ["工区の決めごとが辞書ではありません"]
    errors: list[str] = []
    axis = value.get("axis")
    if axis not in AXES:
        errors.append("境の通り芯の向き（X か Y）がありません")
    grid = _text(value.get("grid"))
    if grid is None:
        errors.append("境の通り芯の名前がありません")
    zones = value.get("zones")
    pairs: list[tuple[str, str]] = []
    if isinstance(zones, list) and len(zones) == 2:
        for zone in zones:
            name = _text(zone.get("name")) if isinstance(zone, Mapping) else None
            toward = _text(zone.get("toward")) if isinstance(zone, Mapping) else None
            if name is None or toward is None:
                errors.append("工区の名前と、その側にある通り芯の名前が要ります")
            else:
                pairs.append((name, toward))
    else:
        errors.append("工区は 2 つで書きます")
    if len(pairs) == 2:
        if pairs[0][0] == pairs[1][0] or pairs[0][0] == SELECT_BOTH or pairs[1][0] == SELECT_BOTH:
            errors.append("工区の名前が重なっています")
        if pairs[0][1] == pairs[1][1] or grid in (pairs[0][1], pairs[1][1]):
            errors.append("工区の側の通り芯は、境と違う 2 本にします")
    selected = value.get("selected", SELECT_BOTH)
    if selected != SELECT_BOTH and selected not in [name for name, _ in pairs]:
        errors.append("拾う工区が工区の名前にも「両方」にも当たりません")
    straddle = value.get("straddle", STRADDLE_PRORATE)
    if straddle not in STRADDLE_RULES:
        errors.append("境をまたぐ部材の扱いが分かりません")
    if errors:
        return None, errors
    return ZoneSpec(axis=axis, grid=grid, zones=(pairs[0], pairs[1]), selected=selected,
                    straddle=straddle), []


def _lines(grids: Grids, floor_id: str | None, axis: str) -> dict[str, float]:
    """その階の通り芯（無い名前は案件の通り芯の位置で補う）"""
    table = dict(project_lines(grids).get(axis) or {})
    table.update((grids.get(str(floor_id)) or {}).get(axis) or {})
    return table


def resolve_boundary(spec: ZoneSpec, grids: Grids, floor_id: str | None) -> tuple[Boundary | None, str | None]:
    """階の境の座標と向き。通り芯が無い・向きが決まらない時は理由を返す"""
    lines = _lines(grids, floor_id, spec.axis)
    coordinate = lines.get(spec.grid)
    if coordinate is None:
        return None, f"境の通り芯 {spec.grid} の位置が読めていません"
    sides = []
    for _, toward in spec.zones:
        value = lines.get(toward)
        if value is None:
            return None, f"工区の側の通り芯 {toward} の位置が読めていません"
        if abs(value - coordinate) <= TOUCH_M:
            return None, f"工区の側の通り芯 {toward} が境の通り芯 {spec.grid} と同じ位置です"
        sides.append(value > coordinate)
    if sides[0] == sides[1]:
        return None, f"工区の側の通り芯が 2 本とも {spec.grid} の同じ側にあります"
    return Boundary(coordinate=coordinate, first_positive=sides[0]), None


def first_share(low: float | None, high: float | None, boundary: Boundary) -> float | None:
    """部材の境に直交する向きの範囲 [low, high] のうち、1 つ目の工区の側にある割合（0〜1）。読めなければ None"""
    if low is None or high is None or not (math.isfinite(low) and math.isfinite(high)) or high < low:
        return None
    c = boundary.coordinate
    if low >= c - TOUCH_M:
        positive = 1.0
    elif high <= c + TOUCH_M:
        positive = 0.0
    else:
        positive = (high - c) / (high - low)
    return positive if boundary.first_positive else 1.0 - positive


_NUMBER_PAIR = re.compile(r"(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s+(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")


def wkt_box(wkt: str | None) -> tuple[float, float, float, float] | None:
    """平面の形（WKT）の外形の箱 (x0, x1, y0, y1)。読めなければ None"""
    if not isinstance(wkt, str) or not wkt.strip() or "EMPTY" in wkt.upper():
        return None
    pairs = [(float(a), float(b)) for a, b in _NUMBER_PAIR.findall(wkt)]
    if not pairs:
        return None
    xs, ys = zip(*pairs)
    return (min(xs), max(xs), min(ys), max(ys))


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def split_members(rows: Iterable[Mapping[str, Any]], spec: ZoneSpec, grids: Grids) -> dict:
    """部材ごとの工区と按分、工区ごとの小計。

    rows の 1 行: id・floor_id・floor_name・type・formwork_area（合計に入れる面積・部材単位で丸め済み）・
    concrete_volume・calculation_status（"calculated" | "provisional" | "excluded"）・box（平面の外形の箱
    (x0, x1, y0, y1) か None）。合計に入らない部材（excluded）は工区に分けても数量 0 で数える。
    """
    (first, _), (second, _) = spec.zones
    totals = {name: {"area_m2": 0.0, "volume_m3": 0.0, "members": 0, "inside_members": 0,
                     "share_area_m2": 0.0, "provisional_area_m2": 0.0}
              for name in (first, second)}
    both = {"area_m2": 0.0, "volume_m3": 0.0, "members": 0}
    straddle = {"members": 0, "area_m2": 0.0, "volume_m3": 0.0}
    unplaced = {"members": 0, "area_m2": 0.0, "volume_m3": 0.0, "reasons": {}}
    members: list[dict] = []
    boundaries: dict[str, tuple[Boundary | None, str | None]] = {}
    by_floor: dict[str, dict] = {}
    for row in rows:
        floor_id = str(row.get("floor_id"))
        if floor_id not in boundaries:
            boundaries[floor_id] = resolve_boundary(spec, grids, floor_id)
        boundary, reason = boundaries[floor_id]
        counted = row.get("calculation_status") != "excluded"
        area = jis_round(_number(row.get("formwork_area")) or 0.0, 2) if counted else 0.0
        volume = jis_round(_number(row.get("concrete_volume")) or 0.0, 3) if counted else 0.0
        both["area_m2"] += area
        both["volume_m3"] += volume
        both["members"] += 1
        box = row.get("box")
        axis_range = None
        if box is not None and len(box) == 4:
            axis_range = (box[0], box[1]) if spec.axis == "X" else (box[2], box[3])
        share = None if boundary is None or axis_range is None else first_share(
            _number(axis_range[0]), _number(axis_range[1]), boundary)
        floor = by_floor.setdefault(floor_id, {
            "floor_id": floor_id, "floor_name": row.get("floor_name") or "", "boundary": None,
            "boundary_reason": reason, first: 0.0, second: 0.0, STRADDLE: 0, UNPLACED: 0})
        if boundary is not None:
            floor["boundary"] = boundary.coordinate
        entry = {"id": str(row.get("id")), "floor_id": floor_id, "type": row.get("type"),
                 "area_m2": area, "volume_m3": volume}
        if share is None:
            unplaced["members"] += 1
            unplaced["area_m2"] += area
            unplaced["volume_m3"] += volume
            why = reason or "平面の位置が読めていません"
            unplaced["reasons"][why] = unplaced["reasons"].get(why, 0) + 1
            floor[UNPLACED] += 1
            members.append({**entry, "zone": UNPLACED, "share": None, "reason": why})
            continue
        first_area = jis_round(area * share, 2)
        first_volume = jis_round(volume * share, 3)
        parts = ((first, first_area, first_volume, share), (second, area - first_area, volume - first_volume, 1 - share))
        zone = first if share >= 1.0 else second if share <= 0.0 else STRADDLE
        if zone == STRADDLE:
            straddle["members"] += 1
            straddle["area_m2"] += area
            straddle["volume_m3"] += volume
            floor[STRADDLE] += 1
        for name, part_area, part_volume, part_share in parts:
            if part_share <= 0.0:
                continue
            bucket = totals[name]
            bucket["area_m2"] += part_area
            bucket["volume_m3"] += part_volume
            bucket["members"] += 1
            bucket["inside_members"] += zone == name
            if zone == STRADDLE:
                bucket["share_area_m2"] += part_area
            if row.get("calculation_status") == "provisional":
                bucket["provisional_area_m2"] += part_area
            floor[name] += part_area
        members.append({**entry, "zone": zone, "share": round(share, 6),
                        "first_area_m2": first_area, "second_area_m2": jis_round(area - first_area, 2)})

    def finish(bucket: dict) -> dict:
        return {key: (jis_round(value, 3) if key.startswith("volume") else jis_round(value, 2))
                if isinstance(value, float) else value for key, value in bucket.items()}

    zone_totals = {name: finish(bucket) for name, bucket in totals.items()}
    both_total = finish(both)
    placed_sum = jis_round(zone_totals[first]["area_m2"] + zone_totals[second]["area_m2"]
                           + unplaced["area_m2"], 2)
    selected_area = both_total["area_m2"] if spec.selected == SELECT_BOTH else zone_totals[spec.selected]["area_m2"]
    return {
        "spec": spec.to_json(),
        "both": both_total,
        "zones": [{"name": name, **zone_totals[name]} for name in (first, second)],
        "straddle": finish(straddle),
        "unplaced": {**finish({k: v for k, v in unplaced.items() if k != "reasons"}),
                     "reasons": unplaced["reasons"]},
        # 両工区＋位置が読めない部材の合計 − 工区を分けない総量（按分の丸めでずれないこと。0 のはず）
        "sum_minus_both_m2": jis_round(placed_sum - both_total["area_m2"], 2),
        "selected": spec.selected,
        # 拾う範囲の面積。位置が読めない部材があれば、片方の工区を選んだ時は確定にしない
        "selected_area_m2": selected_area,
        "selected_settled": spec.selected == SELECT_BOTH or unplaced["members"] == 0,
        "by_floor": [{**f, first: jis_round(f[first], 2), second: jis_round(f[second], 2)}
                     for f in by_floor.values()],
        "members": members,
    }


# --- 拾う工区を選んだ時の、部材ごとの取り分（板 T-K0 の (4) の 2 まとまり目・2026-11-29） ---
# 部材の数量（面積・体積）は工区に関係なく全部計算する（範囲外の部材も、範囲内の部材の取り合いの控除に効くため）。
# 合計に入れる所（calculation_service・quantity_read_service・estimation_service の集計）だけが、ここで決めた取り分を使う。
INSIDE = "inside"
OUTSIDE = "outside"
UNPLACED_REASON = ("工区の境に対する位置が読めないので、工区を決めずに部材の全部を合計に入れています"
                   "（仮・どちらの工区か確かめてください）")


def selected_part(area: float, volume: float, share_first: float, take_first: bool) -> tuple[float, float]:
    """按分した数量のうち、拾う工区の側（split_members と同じ丸め: 1 つ目の側を丸め、もう一方は残り）"""
    first_area = jis_round(area * share_first, 2)
    first_volume = jis_round(volume * share_first, 3)
    if take_first:
        return first_area, first_volume
    return jis_round(area - first_area, 2), jis_round(volume - first_volume, 3)


def selected_length(length: float, part: tuple[float, bool, float] | None) -> float:
    """壁の延長（補助の項目の母数）のうち、拾う工区の側。part は zone_parts_of の 1 件（またぐ部材だけ・無ければ全部）。
    面積と同じく 1 つ目の側を 0.01m で丸め、もう一方は残り（両工区の延長の和が分けない時とずれない）"""
    if part is None:
        return length
    share_first, take_first, _ = part
    first = jis_round(length * share_first, 2)
    return first if take_first else length - first


@dataclass(frozen=True)
class Selection:
    """拾う工区が 1 つに決まっている時の、部材ごとの 1 つ目の工区の側の割合（None は位置が読めない）"""
    spec: ZoneSpec
    shares: Mapping[str, float | None]
    reasons: Mapping[str, str]

    @property
    def take_first(self) -> bool:
        return self.spec.selected == self.spec.zones[0][0]

    def zone(self, member_id: str) -> str:
        """inside（拾う工区の中）・outside（もう一方）・straddle（またぐ）・unplaced（位置が読めない）"""
        if member_id not in self.shares or self.shares[member_id] is None:
            return UNPLACED
        selected = self.shares[member_id] if self.take_first else 1.0 - self.shares[member_id]
        return INSIDE if selected >= 1.0 else OUTSIDE if selected <= 0.0 else STRADDLE

    def fraction(self, member_id: str) -> float:
        """拾う工区の側の割合（位置が読めない部材は 1＝全部を入れる・仮）"""
        share = self.shares.get(member_id)
        if share is None:
            return 1.0
        return share if self.take_first else 1.0 - share

    def take(self, member_id: str, area: float, volume: float) -> tuple[float, float, str]:
        """合計に入れる (面積, 体積, 工区の扱い)"""
        zone = self.zone(member_id)
        if zone == OUTSIDE:
            return 0.0, 0.0, zone
        if zone == STRADDLE:
            return (*selected_part(area, volume, self.shares[member_id], self.take_first), zone)
        return area, volume, zone

    def detail_fields(self, member_id: str) -> dict:
        """部材の一覧の行に載せる工区の扱い（detail_zone_area・zone_parts_of が読む）"""
        return {"work_zone": self.zone(member_id), "zone_fraction": self.fraction(member_id),
                "zone_share_first": self.shares.get(member_id), "zone_take_first": self.take_first}

    def summary(self) -> dict:
        counts = {INSIDE: 0, OUTSIDE: 0, STRADDLE: 0, UNPLACED: 0}
        for member_id in self.shares:
            counts[self.zone(member_id)] += 1
        return {"selected": self.spec.selected, "spec": self.spec.to_json(), "counts": counts,
                "unplaced_reasons": dict(sorted(Counter(self.reasons.values()).items()))}


# --- 取込で AI に読ませる範囲（板 T-K0 の (4)・判断表 ER-SRC-28・2026-11-29） ---
# 人が拾う工区を 1 つ選んだ後の取込だけ、伏図の符号のうち「境の向こう側の次の通り芯」より先の物を AI に聞かない。
# 境の向こうの 1 スパンは読む（範囲の中の部材の接続部の控除と、境をまたぐ部材の按分の相手になる）。2 スパン目より先は
# 範囲の中の部材に直に接しないので数量が変わらない。読まなかった符号は取込の記録に件数を残す（黙って捨てない）。
READ_SPANS_BEYOND = 1          # 境の向こう側で読む通り芯の間の数（変える時はここ）
READ_EDGE_SLACK = 0.25         # 最後の通り芯の外へ、そのスパンの何割まで読むか（線に沿う梁の符号の文字は線から少し離れる）


def _grid_key(name: str) -> str:
    import unicodedata
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(name or ""))).upper()


@dataclass(frozen=True)
class ReadWindow:
    """1 頁の上で、AI に読ませる向き（axis）の画素の範囲。low / high の片方だけが決まる（もう片方は頁の端まで）"""
    axis: str
    low: float | None
    high: float | None
    zone: str
    boundary: str
    edge: str

    def keeps(self, pixel: float) -> bool:
        return (self.low is None or pixel >= self.low) and (self.high is None or pixel <= self.high)

    def to_json(self) -> dict:
        return {"zone": self.zone, "boundary": self.boundary, "edge": self.edge, "axis": self.axis,
                "spans_beyond": READ_SPANS_BEYOND}


def read_window(spec: ZoneSpec | None, lines: Iterable[tuple[str, float]],
                spans: int = READ_SPANS_BEYOND) -> tuple[ReadWindow | None, str | None]:
    """頁の通り芯（spec.axis の向きの (名前, 画素)）から、AI に読ませる範囲を決める。

    読む範囲を絞らない時は (None, 理由)。理由が None なのは、工区を分けない・両方を拾う時（いつもどおり）。
    向きは通り芯の名前どうしの画素の大小で決める（頁の上下・左右の向きに依らない）。境・工区の側の通り芯が頁に
    読めない頁、境の向こうに通り芯が spans 本ない頁は絞らない（全部を読む＝今までどおり）。"""
    if spec is None or spec.selected == SELECT_BOTH:
        return None, None
    lines = list(lines)
    pixels: dict[str, float] = {}
    for name, pixel in lines:
        if isinstance(pixel, (int, float)) and math.isfinite(pixel):
            pixels.setdefault(_grid_key(name), float(pixel))
    boundary = pixels.get(_grid_key(spec.grid))
    if boundary is None:
        return None, f"境の通り芯 {spec.grid} がこの頁に読めないので、全部を読みました"
    chosen = next(toward for name, toward in spec.zones if name == spec.selected)
    other = next(toward for name, toward in spec.zones if name != spec.selected)
    if _grid_key(chosen) in pixels and pixels[_grid_key(chosen)] != boundary:
        chosen_high = pixels[_grid_key(chosen)] > boundary
    elif _grid_key(other) in pixels and pixels[_grid_key(other)] != boundary:
        chosen_high = pixels[_grid_key(other)] < boundary
    else:
        return None, f"工区の側の通り芯 {chosen}・{other} がこの頁に読めないので、全部を読みました"
    beyond = sorted((p for p in set(pixels.values()) if (p < boundary if chosen_high else p > boundary)),
                    key=lambda p: abs(p - boundary))
    if len(beyond) <= spans:
        return None, f"境 {spec.grid} の向こうの通り芯が {spans} 本より少ないので、全部を読みました"
    edge, inner = beyond[spans - 1], (beyond[spans - 2] if spans >= 2 else boundary)
    slack = abs(edge - inner) * READ_EDGE_SLACK
    edge_name = next(name for name, _ in lines if _grid_key(name) in pixels and pixels[_grid_key(name)] == edge)
    window = ReadWindow(axis=spec.axis, low=edge - slack if chosen_high else None,
                        high=None if chosen_high else edge + slack,
                        zone=spec.selected, boundary=spec.grid, edge=str(edge_name))
    return window, None


async def load_read_spec(db, project_id) -> ZoneSpec | None:
    """取込で読む範囲を絞る決めごと。人が拾う工区を 1 つ選んだ時だけ（AI の読み・既定のまま・両方なら None）"""
    row = await load_row(db, project_id)
    if row is None or row.decided_by is None:
        return None
    spec, _ = parse_spec(row.value)
    return spec if spec is not None and spec.selected != SELECT_BOTH else None


def zone_parts_of(details: Iterable[Mapping[str, Any]]) -> dict[str, tuple[float, bool, float]]:
    """按分した部材の (1 つ目の工区の側の割合, 1 つ目の側を拾うか, 按分の前の面積)。面の区分（側面と底面）を
    按分の前の面積で分けてから、底面を同じ丸め（selected_part）で按分するのに使う（face_classes.FaceContext.parts）"""
    return {str(d["id"]): (float(d["zone_share_first"]), bool(d["zone_take_first"]), float(d["full_formwork_area"]))
            for d in details if d.get("work_zone") == STRADDLE}


def detail_zone_area(detail: Mapping[str, Any], area: float) -> float:
    """部材の一覧の行の面積を、拾う工区の側にする（またぐ部材だけ按分。ほかはそのまま）。
    基準の値以外の面積（正味の方式など）を、基準の側と同じ取り分にそろえるのに使う"""
    if detail.get("work_zone") != STRADDLE:
        return area
    return selected_part(area, 0.0, float(detail["zone_share_first"]), bool(detail["zone_take_first"]))[0]


def member_shares(rows: Iterable[Mapping[str, Any]], spec: ZoneSpec, grids: Grids
                  ) -> tuple[dict[str, float | None], dict[str, str]]:
    """部材ごとの 1 つ目の工区の側の割合（split_members と同じ判定）と、位置が読めない部材の理由。
    rows の 1 行: id・floor_id・box（平面の外形の箱か None）"""
    boundaries: dict[str, tuple[Boundary | None, str | None]] = {}
    shares: dict[str, float | None] = {}
    reasons: dict[str, str] = {}
    for row in rows:
        floor_id = str(row.get("floor_id"))
        if floor_id not in boundaries:
            boundaries[floor_id] = resolve_boundary(spec, grids, floor_id)
        boundary, reason = boundaries[floor_id]
        box = row.get("box")
        axis_range = None
        if box is not None and len(box) == 4:
            axis_range = (box[0], box[1]) if spec.axis == "X" else (box[2], box[3])
        share = None if boundary is None or axis_range is None else first_share(
            _number(axis_range[0]), _number(axis_range[1]), boundary)
        member_id = str(row.get("id"))
        shares[member_id] = share
        if share is None:
            reasons[member_id] = reason or "平面の位置が読めていません"
    return shares, reasons


async def load_selection(db, project_id) -> tuple[Selection | None, dict | None]:
    """拾う工区が 1 つに決まっていれば Selection。両方・決めごとが無い時は (None, None)。
    決めごとが読めない時は (None, {"errors": [...]})＝合計は両方のままで、確定にしない（黙って既定にしない）"""
    from sqlalchemy import text

    from src.services.grid_positions import load_grids

    row = await load_row(db, project_id)
    if row is None:
        return None, None
    spec, errors = parse_spec(row.value)
    # 人が画面で答えたか（decided_by あり）。答えるまでは AI の読み・既定の範囲＝仮で、帳票を確定にしない
    answered = spec is not None and row.decided_by is not None
    if spec is None:
        return None, {"selected": None, "errors": errors, "answered": False}
    labels = question_texts(spec)
    named = {"selected_label": labels["selected"], "straddle_label": labels["straddle"], "answered": answered}
    if spec.selected == SELECT_BOTH:
        return None, {"selected": SELECT_BOTH, "spec": spec.to_json(), "errors": [], **named}
    rows = [{"id": r.id, "floor_id": r.floor_id, "box": wkt_box(r.geometry_wkt)}
            for r in (await db.execute(text(
                "SELECT m.id, m.floor_id, ST_AsText(m.geometry) AS geometry_wkt FROM members m "
                "JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid "
                "AND COALESCE(m.is_deleted, false) = false"), {"pid": project_id})).fetchall()]
    shares, reasons = member_shares(rows, spec, await load_grids(db, project_id))
    selection = Selection(spec=spec, shares=shares, reasons=reasons)
    return selection, {**selection.summary(), "errors": [], **named}


# --- 取込の最初の 1 問（板 T-K0 の (3) の 3 まとまり目・決定 24 の例外・2026-11-29） ---
# 工区の決めごとがある現場だけで聞く（行が無い＝工区の図が無い現場では聞かない）。人が画面で答えるまで（decided_by が
# 無い＝AI の読み・既定のまま）は「答えが要る」。答えは同じ決めごとの行に残り、合計（Selection）に効く。
STRADDLE_LABELS = {STRADDLE_PRORATE: "境で切って、境に直交する長さで分ける（境の線の上の柱・梁は半分ずつ）"}
SELECT_BOTH_LABEL = "両方"


def zone_label(name: str) -> str:
    """画面と帳票の工区の呼び名（「A」→「A 工区」。名前に工区が入っていればそのまま）"""
    return name if "工区" in name else f"{name} 工区"


def selected_label(spec: ZoneSpec) -> str:
    if spec.selected == SELECT_BOTH:
        return f"{SELECT_BOTH_LABEL}（{'・'.join(zone_label(name) for name, _ in spec.zones)}）"
    toward = dict(spec.zones)[spec.selected]
    return f"{zone_label(spec.selected)}（境 {spec.grid} より {toward} 側）"


def question_texts(spec: ZoneSpec) -> dict:
    """使う人への問いの文（画面・質問の一覧で同じ文を使う）"""
    names = [name for name, _ in spec.zones]
    sides = "・".join(f"{zone_label(name)}は {spec.grid} より {toward} 側" for name, toward in spec.zones)
    return {
        "question": (f"この現場は {zone_label(names[0])}・{zone_label(names[1])}に分かれています（境は {spec.grid}・"
                     f"{sides}）。拾うのはどちらですか（{names[0]}・{names[1]}・{SELECT_BOTH_LABEL}）。"
                     "境の線の上の部材はどう扱いますか"),
        "selected": selected_label(spec),
        "straddle": STRADDLE_LABELS.get(spec.straddle, spec.straddle),
    }


def question_state(row) -> dict | None:
    """質問の一覧の 1 行の材料。row は現場の決めごとの行（無ければ None＝聞かない）"""
    if row is None:
        return None
    spec, errors = parse_spec(row.value)
    answered = spec is not None and row.decided_by is not None
    return {"answered": answered, "errors": errors,
            "texts": question_texts(spec) if spec is not None else None,
            "source": None if row.decided_by is not None else source_text(row.value)}


def source_text(value: Any) -> str | None:
    """AI が工区の図から読んだ仮の境の出どころの文（`reading/work_zone_figure.py` が書いた source。無ければ None）"""
    source = value.get("source") if isinstance(value, Mapping) else None
    if not isinstance(source, Mapping) or source.get("by") != "ai":
        return None
    text = f"AI が {source.get('filename') or '工区の資料'} の {source.get('page')} 頁の図から読んだ仮の境です"
    if source.get("evidence"):
        text += f"（見た所: {str(source['evidence'])[:120]}）"
    if source.get("candidates"):
        text += f"。ほかの頁に違う読みが {len(source['candidates'])} つあります"
    if source.get("on_line"):
        text += f"。図の境の線の上の部材の書き方: {str(source['on_line'])[:120]}"
    return text


# --- DB を読む所（読むだけ。sqlalchemy は呼ぶ時に読み込む＝上の関数は道具からも製品と同じ物を使える） ---

async def load_row(db, project_id):
    """案件の工区の決めごとの行（現場の決めごとの鍵 work_zone）。無ければ None"""
    from sqlalchemy import select

    from src.db.models import EstimatingConvention

    return (await db.execute(select(EstimatingConvention).where(
        EstimatingConvention.project_id == project_id, EstimatingConvention.scope == "project",
        EstimatingConvention.key == CONVENTION_KEY))).scalar_one_or_none()


async def load_question(db, project_id) -> dict | None:
    return question_state(await load_row(db, project_id))


async def load_spec(db, project_id) -> tuple[ZoneSpec | None, list[str], dict | None]:
    """案件の工区の決めごと。行が無ければ (None, [], None)＝工区を分けない"""
    row = await load_row(db, project_id)
    if row is None:
        return None, [], None
    spec, errors = parse_spec(row.value)
    return spec, errors, row.value


async def zone_report(db, project_id) -> dict:
    """工区ごとの小計（保存値を読むだけ・帳票の合計と同じ計算の読み出しを使う）"""
    from sqlalchemy import text

    from src.services.calculation_service import CalculationService
    from src.services.grid_positions import load_grids

    row = await load_row(db, project_id)
    state = question_state(row)
    raw = row.value if row is not None else None
    spec, errors = parse_spec(raw) if row is not None else (None, [])
    asked = {"answered": bool(state and state["answered"]), "texts": state["texts"] if state else None,
             "source": state["source"] if state else None}
    if spec is None:
        return {"configured": raw is not None, "spec": raw, "errors": errors, "split": None, **asked}
    # 小計は工区で切る前の全部の部材から作る（拾う工区を選んでいても、両工区の小計を見せる）
    calculation = await CalculationService.calculate_project_formwork(db, project_id, save_history=False,
                                                                      apply_work_zone=False)
    floors = {str(r.id): str(r.floor_id) for r in (await db.execute(text(
        "SELECT m.id, m.floor_id FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid"),
        {"pid": project_id})).fetchall()}
    rows = [{**detail, "floor_id": floors.get(str(detail.get("id"))),
             "box": wkt_box(detail.get("geometry_wkt"))} for detail in calculation.get("details") or []]
    split = split_members(rows, spec, await load_grids(db, project_id))
    split.pop("members")
    return {"configured": True, "spec": spec.to_json(), "errors": [], "split": split, **asked,
            "total_formwork_area": calculation.get("total_formwork_area"),
            "completion": calculation.get("completion")}


async def attach_report(db, project_id, report: dict) -> dict:
    """帳票を作る時だけ、工区ごとの小計（zone_report）を report["work_zone_report"] に足す（板 T-K0 の 4 まとまり目）。
    工区の決めごとが無い案件は足さない（今までの帳票と同じ）。小計が読めなくても帳票は出し、読めなかったことを刷る"""
    import logging

    if report.get("work_zone") is None:
        return report
    try:
        # DB の誤りでも同じ要求の後の読み出し（根拠・見張り）が止まらないよう、小さな区切り（savepoint）の中で読む
        async with db.begin_nested():
            report["work_zone_report"] = await zone_report(db, project_id)
    except Exception as exc:  # noqa: BLE001 — 小計が読めなくても帳票は出す（読めなかったことは別紙に刷る）
        logging.getLogger(__name__).exception("帳票に工区ごとの小計を足せませんでした: project=%s", project_id)
        report["work_zone_report"] = {"error": type(exc).__name__}
    return report
