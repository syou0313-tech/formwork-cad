"""壁の区間と、区間の周りの部材の箱を作る（決まり先行方式の段A の A-1・2026-11-19）。

答えの棚の道具 `docs/verification/answer-shelf/wall_build_check.py` が持っていた処理を製品へ移した物
（同じ処理を 2 か所に持たない・学びの決まり 3）。棚の道具はこの関数を呼ぶ。
計画: `docs/plans/2026-11-19-rules-first-plan.md` の段A。壁を作る関数は `wall_answer_build.build_wall_from_answer`。

この模組は DB に触れない（呼ぶ側が部材・階・根拠の行を普通の値の辞書で渡す）。数量は変えない。
座標はすべて図の座標（m）。部材の位置 pos は箱の中心（`estimation_service._member_box` と同じ）で、階の高さを足して
絶対座標の箱にする。

処理の決め（棚の道具で 2026-11-18〜19 に決めた物をそのまま）:
- 柱は、最下階の柱の決め（根拠の行 lowest_column の最新）で下端を延ばす（積算式 A の `_column_with_decided_bottom`）。
- 区間の階の柱は、階の中ほど（その階と次の階の高さの中間）をまたぐ物だけ（上下の階の柱を端の柱に数えない）。
- 横の部材（床板・梁・基礎梁・基礎・立上り）は、上端が中ほど以下を「下」、下端が中ほど以上を「上」にする。
  中ほどをまたぐ物は渡さず数を残す。
- 階の中（``within``）: 下・上をその階の中に面がある物に絞る（`members_in_story`・境は `story_bounds`）。外した数を残す。
- 柱の足元（``stand``）: 一番低い階より上の階の柱を、同じ階の中の足元の天端まで下げる（`stand_columns_on_feet`）。
- 腰壁面の帯（帯の place が wall_face で、頁の注記に腰壁面の距離がある時）: その通りの柱と壁の向きに走る梁を
  腰壁面まで増打ちした物として延ばしてから探す（`thicken_to_wall_face`・描き方の知識 32）。見張り「床の埋め」で作った
  立上り（properties.watch_fill.part="upstand"）は注記の「柱梁」ではないので延ばさない。
- 区間の両端と通り芯の位置は、製品の通り（取込の対応 `page_frames` の model_x・model_y）だけから取る。
  名前が無ければ作らず ``no_model_grid`` として聞く（人が測った通りで埋めない）。
- 壁の厚さの中心は帯の中心（頁の位置 → 取込の対応の当てはめで図の座標）。厚さは符号表の窓（無ければ帯の幅）。
"""
from __future__ import annotations

import collections
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from src.services.calculation_constants import SMALL_OPENING_THRESHOLD
from src.services.wall_answer_build import (Box, WallAnswer, WallSection, build_wall_from_answer, end_column_spans,
                                          members_in_story, stand_columns_on_feet, story_bounds, thicken_to_wall_face)

COLUMN_TYPES = ("COL",)
WALL_TYPES = ("WAL",)
LEVEL_TYPES = ("SLB", "GIR", "BEM", "FGB", "FND", "UPS")   # 壁の上下の面になる横の部材
UPSTAND_TYPE = "UPS"   # 見張り「床の埋め」の直しで作った立上り（部材の種類は FGB・properties.watch_fill.part="upstand"）
BEAM_TYPES = ("GIR", "BEM", "FGB")                      # 注記「外周部の柱梁は、腰壁面まで増打ち」の梁

Typed = tuple[str, Box]


def is_upstand(properties: Any) -> bool:
    """見張り「床の埋め」の直しで作った立上り（基礎梁の天端から床板の下まで・名前「増打ち」）か"""
    fill = properties.get("watch_fill") if isinstance(properties, Mapping) else None
    return isinstance(fill, Mapping) and fill.get("part") == "upstand"


def _float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def column_shifts(reasons: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """最下階の柱の決め（根拠の行 lowest_column の最新）の「元の下端 − 決めた下端」（m）。柱の上端を保って下端だけを
    下げる長さ。行は {member_id, created_at（比べられる値）, input_values（辞書）}。値の読めない行・差 0 は入れない"""
    latest: dict[str, Mapping[str, Any]] = {}
    for row in reasons:
        member_id = row.get("member_id")
        if member_id and (member_id not in latest or row["created_at"] > latest[member_id]["created_at"]):
            latest[member_id] = row
    shifts: dict[str, float] = {}
    for member_id, row in latest.items():
        values = row.get("input_values") or {}
        original, bottom = _float(values.get("original_bottom")), _float(values.get("bottom"))
        if original is None or bottom is None:
            continue
        if abs(original - bottom) > 1e-6:
            shifts[member_id] = original - bottom
    return shifts


def member_boxes(members: Iterable[Mapping[str, Any]], elevations: Mapping[str, float],
                 shifts: Mapping[str, float] | None = None) -> tuple[list[Typed], dict[str, int]]:
    """外していない部材の絶対座標の箱 (種類, 箱)。立上りは種類を UPS にする。幅・奥行・高さ・位置の無い部材と、
    階の高さが分からない部材は箱にせず、種類ごとの数を返す（黙って捨てない）。
    部材は {id, type, floor_id, width, depth, height, pos_x, pos_y, pos_z, is_deleted, properties}"""
    shifts = shifts or {}
    boxes: list[Typed] = []
    skipped: collections.Counter[str] = collections.Counter()
    for m in members:
        if m.get("is_deleted"):
            continue
        values = [_float(m.get(k)) for k in ("width", "depth", "height", "pos_x", "pos_y", "pos_z")]
        values.append(_float(elevations.get(str(m.get("floor_id")))))
        if any(v is None for v in values) or min(v for v in values[:3] if v is not None) <= 0:
            skipped[m.get("type") or "?"] += 1
            continue
        w, d, h, x, y, z, e = (float(v) for v in values if v is not None)
        kind = UPSTAND_TYPE if is_upstand(m.get("properties")) else m["type"]
        shift = shifts.get(str(m.get("id")), 0.0) if m["type"] in COLUMN_TYPES else 0.0
        boxes.append((kind, Box(x - w / 2, x + w / 2, y - d / 2, y + d / 2,
                                z - h / 2 - shift + e, z + h / 2 + e)))
    return boxes, dict(skipped)


@dataclass
class StoryBoxes:
    """1 つの階の壁の区間を探す部材の箱"""
    elevation: float
    middle: float
    story_floor: float | None           # 1 つ下の階の高さ（一番低い階は None）
    columns: list[Box]
    walls: list[Box]
    below: list[Typed]                  # 階の中に絞った下（within の時）
    above: list[Typed]
    all_below: list[Typed]              # 絞る前の下・上（下が無い・上が無いの中身を見る時に使う）
    all_above: list[Typed]
    straddle: int                       # 階の中ほどをまたぐので下にも上にも渡さなかった横の部材の数
    dropped: dict[str, int] = field(default_factory=lambda: {"below": 0, "above": 0})
    stood: int = 0                      # 足元まで下げた柱の数

    def counts(self) -> dict[str, Any]:
        return {"stood": self.stood, "middle": self.middle, "below": len(self.below), "above": len(self.above),
                "straddle": self.straddle, "out_of_story": dict(self.dropped),
                "columns": len(self.columns), "walls": len(self.walls)}


def story_boxes(boxes: Iterable[Typed], floor_elevations: Iterable[float], elevation: float, *,
                within: bool = True, stand: bool = True) -> StoryBoxes:
    """階の高さ elevation の壁の区間を探す部材の箱を分ける（決めは模組の説明）。次の階が無ければ中ほどは 2.0m 上"""
    boxes = list(boxes)
    levels = sorted({float(e) for e in floor_elevations})
    later = [e for e in levels if e > elevation + 0.001]
    middle = (elevation + later[0]) / 2 if later else elevation + 2.0
    columns = [b for t, b in boxes if t in COLUMN_TYPES and b.z0 < middle < b.z1]
    walls = [b for t, b in boxes if t in WALL_TYPES]
    level = [(t, b) for t, b in boxes if t in LEVEL_TYPES]
    all_below = [(t, b) for t, b in level if b.z1 <= middle]
    all_above = [(t, b) for t, b in level if b.z0 >= middle]
    story_floor = max((e for e in levels if e < elevation - 0.001), default=None)
    below_typed, above_typed = all_below, all_above
    dropped = {"below": 0, "above": 0}
    if within:
        lower_bound, upper_bound = story_bounds(elevation, levels)
        kept_below, kept_above, dropped = members_in_story([b for _, b in all_below], [b for _, b in all_above],
                                                           story_floor=lower_bound, next_floor=upper_bound)
        below_ids, above_ids = {id(b) for b in kept_below}, {id(b) for b in kept_above}
        below_typed = [(t, b) for t, b in all_below if id(b) in below_ids]
        above_typed = [(t, b) for t, b in all_above if id(b) in above_ids]
    stood = 0
    if stand:
        columns, stood = stand_columns_on_feet(columns, [b for _, b in below_typed], story_floor=story_floor)
    return StoryBoxes(elevation=elevation, middle=middle, story_floor=story_floor, columns=columns, walls=walls,
                      below=below_typed, above=above_typed, all_below=all_below, all_above=all_above,
                      straddle=len(level) - len(all_below) - len(all_above), dropped=dropped, stood=stood)


def _fit(fit: Mapping[str, float], fraction: float) -> float:
    return fit["slope"] * fraction + fit["intercept"]


def _norm(name: str) -> str:
    return str(name).strip().upper()


def grid_position(frame: Mapping[str, Any], name: str) -> tuple[str | None, float | None]:
    """製品の通り（取込の対応の model_x・model_y）の名前の図の座標 (向き, m)。無ければ (None, None)"""
    for axis in ("x", "y"):
        named = {_norm(k): v for k, v in (frame.get(f"model_{axis}") or {}).items()}
        if _norm(name) in named and _float(named[_norm(name)]) is not None:
            return axis, float(named[_norm(name)])
    return None, None


def band_line(band: Mapping[str, Any], frame: Mapping[str, Any]) -> float | None:
    """帯の厚さの中心の図の座標（m）。帯の箱（頁に対する割合）の中心を取込の対応の当てはめで写す"""
    x0, y0, x1, y1 = band["box"]
    across = "y" if band["orient"] == "h" else "x"
    fit = frame.get(f"fit_{across}")
    if not fit:
        return None
    return _fit(fit, (y0 + y1) / 2 if across == "y" else (x0 + x1) / 2)


def wall_section(band: Mapping[str, Any], frame: Mapping[str, Any], *, line_name: str, start_name: str,
                 end_name: str, extent: Any = None, gap: float | None = None,
                 thickness_m: float | None = None) -> dict[str, Any]:
    """帯と区間の名前（壁の通り・両端の通り）から区間を作る。extent・gap は ``section_keys`` の鍵の帯の範囲と途切れ
    （袖壁の端の材料・段A の 6。無ければ区間に持たせない）。
    戻り値 {"section": WallSection | None, "code": None | "no_model_grid" | "no_fit" | "thickness_ambiguous",
    "grid_line": 通り芯の位置 | None, "thickness_source": "schedule" | "band_width"}。通り芯の位置は、壁の通りの名前が
    厚さの向きの通りの時だけ。帯の幅が壁リストの 2 つの厚さの中ほどで厚さを決めなかった帯（``thickness_choices``）は、
    帯の幅で埋めずに区間を作らない（"thickness_ambiguous"・聞く側。2026-11-21 C1 (1)）。
    thickness_m は人が答えた壁の厚さ（m）。あれば帯の幅・壁リストの厚さより優先し、"thickness_ambiguous" にしない
    （thickness_source "answer"・2026-11-22 C5）"""
    across = "y" if band["orient"] == "h" else "x"
    along = "x" if across == "y" else "y"
    thickness_mm = _float(band.get("thickness_mm"))
    thickness = (thickness_mm or _float(band.get("width_mm")) or 0.0) / 1000.0
    out: dict[str, Any] = {"section": None, "code": None, "grid_line": None,
                           "thickness_source": "schedule" if thickness_mm else "band_width"}
    if thickness_m is not None and thickness_m > 0:
        thickness, out["thickness_source"] = float(thickness_m), "answer"
    elif thickness_mm is None and band.get("thickness_choices"):
        out["code"], out["thickness_source"] = "thickness_ambiguous", None
        return out
    grid_axis, grid_m = grid_position(frame, line_name)
    if grid_axis == across:
        out["grid_line"] = grid_m
    line_m = band_line(band, frame)
    if line_m is None:
        out["code"] = "no_fit"
        return out
    ends = [grid_position(frame, n) for n in (start_name, end_name)]
    if any(axis != along for axis, _ in ends):
        out["code"] = "no_model_grid"
        return out
    band_from = band_to = None
    if isinstance(extent, (list, tuple)) and len(extent) == 2:
        band_from, band_to = _float(extent[0]), _float(extent[1])
    out["section"] = WallSection(axis="x" if band["orient"] == "h" else "y", line=line_m,
                                 start=ends[0][1], end=ends[1][1], thickness=thickness,  # type: ignore[arg-type]
                                 band_from=band_from, band_to=band_to, band_gap=_float(gap))
    return out


def grid_section(frame: Mapping[str, Any], *, line_name: str, start_name: str, end_name: str,
                 thickness_m: float) -> dict[str, Any]:
    """伏図に帯が無い区間を、製品の通り（取込の対応の model_x・model_y）だけで作る（2026-11-22 C5）。壁の厚さの中心は
    壁の通りの通り芯に置き、厚さは人の答え（thickness_m）。軸組図にだけ描かれた壁（垂壁など）を答えから作る道。
    戻り値は `wall_section` と同じ形 {"section", "code"（None | "no_model_grid"）, "grid_line", "thickness_source"}。
    壁の通りと両端の通りが製品の通りに無い・向きが合わない時は "no_model_grid"（区間を作らない）"""
    out: dict[str, Any] = {"section": None, "code": None, "grid_line": None, "thickness_source": "answer"}
    across, line_m = grid_position(frame, line_name)
    ends = [grid_position(frame, n) for n in (start_name, end_name)]
    along = "x" if across == "y" else "y"
    if (across is None or line_m is None or any(axis != along or at is None for axis, at in ends)
            or not thickness_m or thickness_m <= 0):
        out["code"] = "no_model_grid"
        return out
    start, end = float(ends[0][1]), float(ends[1][1])  # type: ignore[arg-type]
    if abs(end - start) <= 1e-9:
        out["code"] = "no_model_grid"
        return out
    out["grid_line"] = line_m
    # 壁の向き（axis）は走る向き: 厚さの向きが y（壁の通りが Y の通り）なら X の向きに走る壁
    out["section"] = WallSection(axis=along, line=line_m, start=start, end=end,  # type: ignore[arg-type]
                                 thickness=float(thickness_m))
    return out


def boxes_for_section(story: StoryBoxes, section: WallSection, *, place: str | None, grid_line: float | None,
                      face_mm: float | None, thicken_upstand: bool = False) -> dict[str, Any]:
    """区間の端の柱・下・上を探す箱。腰壁面の帯は、その通りの柱と壁の向きの梁を注記の腰壁面まで延ばす。
    戻り値 {"columns", "below", "above"（いずれも (種類, 箱) か箱）, "thickened": 延ばした数 | None}"""
    columns, below, above = story.columns, list(story.below), list(story.above)
    out: dict[str, Any] = {"columns": columns, "below": below, "above": above, "thickened": None}
    if place != "wall_face" or not face_mm or grid_line is None:
        return out
    face = face_mm / 1000.0
    out["columns"], n_cols = thicken_to_wall_face(columns, section, grid_line=grid_line, face=face)
    counts = {"columns": n_cols}
    beam_types = BEAM_TYPES + ((UPSTAND_TYPE,) if thicken_upstand else ())
    # 通り芯から寄って読まれた外周の梁も、区間の端のその通りの柱に重なれば延ばす（§26・2026-11-23 第 86 回）
    framing = end_column_spans(columns, section, grid_line=grid_line)
    for name, typed in (("below", below), ("above", above)):
        beam_typed = [(t, b) for t, b in typed if t in beam_types]
        beams, n = thicken_to_wall_face([b for _, b in beam_typed], section, grid_line=grid_line, face=face,
                                        along_only=True, framing=framing)
        counts[name] = n
        # そのうち通り芯をまたがない（寄って読まれた）梁の数（根拠。延ばした箱は探すためだけ）
        counts[f"{name}_off_line"] = sum(1 for (_, b), nb in zip(beam_typed, beams)
                                         if nb != b and not _crosses_line(b, section.axis, grid_line))
        # thicken_to_wall_face は渡した順に 1 本ずつ返す。延ばした箱にも種類を付けて残す
        out[name] = [(t, nb) for (t, _), nb in zip(beam_typed, beams)] + [(t, b) for t, b in typed
                                                                          if t not in beam_types]
    out["thickened"] = counts
    return out


def _crosses_line(box: Box, axis: str, line: float) -> bool:
    """箱が厚さの向きに通り芯の位置をまたぐか（区間の向き x なら Y の範囲で見る）"""
    lo, hi = (box.y0, box.y1) if axis == "x" else (box.x0, box.x1)
    return lo <= line <= hi


def build_section(story: StoryBoxes, section: WallSection, answer: WallAnswer, *, place: str | None,
                  grid_line: float | None, face_mm: float | None, thicken_upstand: bool = False,
                  opening_threshold: float = SMALL_OPENING_THRESHOLD) -> dict[str, Any]:
    """区間を答えで作る（`build_wall_from_answer` を、この階の箱と腰壁面の増打ちで呼ぶ）。
    戻り値は関数の結果に "used"（探した箱・`boxes_for_section` の戻り値）を足した物"""
    used = boxes_for_section(story, section, place=place, grid_line=grid_line, face_mm=face_mm,
                             thicken_upstand=thicken_upstand)
    got = build_wall_from_answer(section, answer, columns=used["columns"], below=[b for _, b in used["below"]],
                                 above=[b for _, b in used["above"]], walls=story.walls,
                                 floor_level=story.elevation, opening_threshold=opening_threshold)
    return {**got, "used": used}


def _merged_length(spans: list[tuple[float, float]], lo: float, hi: float) -> float:
    """区間 [lo, hi] の中で spans が覆う長さ（重なった分は 1 回だけ数える）"""
    cut = sorted((max(a, lo), min(b, hi)) for a, b in spans if min(b, hi) > max(a, lo))
    total, end = 0.0, -math.inf
    for a, b in cut:
        if b <= end:
            continue
        total += b - max(a, end)
        end = b
    return total


def _extent(spans: list[tuple[float, float]], lo: float, hi: float) -> tuple[list[float], float]:
    """区間 [lo, hi] で切った spans の覆う範囲 [始め, 終わり] と、つないだ範囲の間の一番広い途切れ（m・0.1mm）"""
    cut = sorted((max(a, lo), min(b, hi)) for a, b in spans if min(b, hi) > max(a, lo))
    first, end, gap = cut[0][0], cut[0][1], 0.0
    for a, b in cut[1:]:
        if a > end:
            gap = max(gap, a - end)
        end = max(end, b)
    return [round(first, 4), round(end, 4)], round(gap, 4)


def section_keys(bands: list[Mapping[str, Any]], frame: Mapping[str, Any], *, reach_m: float = 1.1,
                 min_share: float = 0.5) -> dict[str, Any]:
    """頁の帯から、製品の通りの名前で区間の鍵（壁の通り・両端の通り）を数え上げる（段A の A-2 の前段・2026-11-19）。

    帯の厚さの中心（`band_line`）を、厚さの向きの製品の通りのうち一番近い物に寄せる（reach_m より遠ければ寄せず
    off_grid に帯の番号を残す）。壁の向きの製品の通りを位置の順に並べ、隣り合う 2 本の間（1 区間）を、その通りに寄せた
    帯が長さの min_share 以上覆えば鍵にする（柱で切れた帯は足し、同じ所に重なる帯は 1 回だけ数える）。覆う割合が
    0 より大きく min_share 未満の区間は short に残す（黙って捨てない）。帯の壁の向きの両端は、取込の対応の当てはめで
    図の座標へ写す。人の答え・人が測った通りは使わない。

    戻り値 {"keys": [{"line", "start", "end"（start が位置の小さい側）, "share", "band"（一番長く覆う帯の番号）,
    "extent"（区間で切った帯の覆う範囲 [始め, 終わり]）, "gap"（帯の間の一番広い途切れ m）}],
    "short": [{"line", "start", "end", "share"}], "off_grid": [帯の番号], "code": None | "no_fit"}
    extent・gap は袖壁の端の材料（段A の 6・2026-11-19）"""
    out: dict[str, Any] = {"keys": [], "short": [], "off_grid": [], "code": None}
    if not frame.get("fit_x") or not frame.get("fit_y"):
        out["code"] = "no_fit"
        return out
    # (通りの名前, 帯の向き) → [(帯の番号, 壁の向きの始め, 終わり)]
    on_line: dict[tuple[str, str], list[tuple[int, float, float]]] = collections.defaultdict(list)
    for index, band in enumerate(bands):
        across = "y" if band["orient"] == "h" else "x"
        along = "x" if across == "y" else "y"
        grids = [(name, at) for name, at in ((n, _float(v)) for n, v in (frame.get(f"model_{across}") or {}).items())
                 if at is not None]
        line_m = band_line(band, frame)
        nearest = min(grids, key=lambda g: abs(g[1] - line_m)) if grids and line_m is not None else None
        if nearest is None or abs(nearest[1] - line_m) > reach_m + 1e-9:
            out["off_grid"].append(index)
            continue
        x0, y0, x1, y1 = band["box"]
        ends = sorted(_fit(frame[f"fit_{along}"], f) for f in ((x0, x1) if along == "x" else (y0, y1)))
        on_line[(nearest[0], band["orient"])].append((index, ends[0], ends[1]))
    for (line, orient), spans in on_line.items():
        along = "x" if orient == "h" else "y"
        grids = sorted(((n, at) for n, at in ((n, _float(v)) for n, v in (frame.get(f"model_{along}") or {}).items())
                        if at is not None), key=lambda g: g[1])
        for (start, lo), (end, hi) in zip(grids, grids[1:]):
            if hi - lo <= 1e-9:
                continue
            covered = _merged_length([(a, b) for _, a, b in spans], lo, hi)
            share = round(covered / (hi - lo), 3)
            if covered <= 1e-9:
                continue
            if covered < min_share * (hi - lo) - 1e-9:
                out["short"].append({"line": line, "start": start, "end": end, "share": share})
                continue
            main = max(spans, key=lambda s: _merged_length([(s[1], s[2])], lo, hi))
            extent, gap = _extent([(a, b) for _, a, b in spans], lo, hi)
            out["keys"].append({"line": line, "start": start, "end": end, "share": share, "band": main[0],
                                "extent": extent, "gap": gap, "_at": lo})
    for name in ("keys", "short"):
        out[name].sort(key=lambda k: (k["line"], k.get("_at", 0.0), k["start"]))
    for key in out["keys"]:
        key.pop("_at")
    return out
