"""床の網羅の見張り（計画の追記 9 の 2-2・2026-11-12）。

床の高さ（階の高さ）ごとに「床があるはずの範囲」を部材から作り、床板で覆われているかを比べる。
- 床があるはずの範囲: その高さに立つ柱（下の端がその高さ。通り抜ける柱は入れない）の格子のうち四隅に柱がある升目と、
  同じくその高さに立つ壁の芯の線で閉じた区画（`slab_bays.find_bays`。壁式構造・水槽）の和。立つ柱・壁が無い高さ
  （最上階の屋根）は、そこで上の端が終わる柱・壁を使う。建物の外（L 字の欠け・跳ね出し）は升目にならないので入らない。
- 覆う物: 天端がその高さの近くにある床板（SLB・SLA・DOM。底面の扱いが「計上しない」「底盤」のものも覆う側）と、
  取込で吹抜などとして飛ばした区画の面積（取込の記録があれば。位置は残していないので面積で足す・範囲を超えない）。
- 見込み: 覆われていない面積 ×（同じ建物のほかの高さの覆われ方の幅）×（ほかの高さの床板の面積に対する底面の型枠の
  割合の幅）。物差しは建物ごとに自分の数字で決まる（案件ごとの値を判定に書かない）。計算の前・比べる高さが無い時は既定値。
岐阜の照合（2026-11-12・台帳 1）では 1 階の床が柱の格子 4,082㎡ のうち 30㎡ しか無く、黙って合計を出していた。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shapely.geometry import box
from shapely.ops import unary_union

from src.services.calculation_constants import BOTTOM_FACE_EXCLUDED_POLICIES
from src.services.slab_bays import Segment, find_bays

from .core import Option, Suspicion, fingerprint_of

KIND = "floor_coverage"
LABEL = "床の網羅"
SLAB_TYPES = ("SLB", "SLA", "DOM")
FORMWORK_SLAB_TYPES = ("SLB", "SLA")  # 底面が型枠になる床板（土間は型枠でない）
BEAM_TYPES = ("GIR", "BEM", "FGB")    # 床を受ける横の部材（天端がその高さの近くにあれば「床があるはずの高さ」）
# 1 階の床を支える梁が基礎伏図に描かれる描き方（描き方の知識 13）を疑う、基礎梁の天端の深さ（m）
FOUNDATION_BEAM_DEPTH_M = 1.0


@dataclass(frozen=True)
class Box:
    """部材の外接の箱（実寸 m・絶対の高さ）。採用値は保存された型枠の値（無ければ None）"""
    id: str
    type: str
    floor_id: str
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float
    policy: str | None
    adopted: float | None

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def plan(self):
        return box(self.x0, self.y0, self.x1, self.y1)


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def boxes_from(members: list[dict], floors: list[dict]) -> list[Box]:
    """部材の行から外接の箱を作る。位置は部材の中心、高さは階の高さ（1mm に丸め・未設定は 0）＋部材の中心の高さ。
    寸法が無い・0 の部材は使わない"""
    elevation = {str(f["id"]): round(_number(f.get("elevation")) or 0.0, 3) for f in floors}
    out = []
    for m in members:
        w, d, h = (_number(m.get(k)) for k in ("width", "depth", "height"))
        x, y, z = (_number(m.get(k)) for k in ("pos_x", "pos_y", "pos_z"))
        if not (w and d and h and w > 0 and d > 0 and h > 0) or x is None or y is None:
            continue
        floor_id = str(m.get("floor_id"))
        cz = elevation.get(floor_id, 0.0) + (z or 0.0)
        out.append(Box(id=str(m["id"]), type=str(m.get("type") or ""), floor_id=floor_id,
                       x0=x - w / 2, x1=x + w / 2, y0=y - d / 2, y1=y + d / 2, z0=cz - h / 2, z1=cz + h / 2,
                       policy=m.get("bottom_face_policy"), adopted=_number(m.get("adopted"))))
    return out


def _cluster(values: list[float], tolerance: float) -> list[float]:
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] <= tolerance:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [sum(g) / len(g) for g in groups]


def _column_cells(columns: list[Box], tolerance: float) -> list:
    """柱の中心を通りにまとめ、四隅に柱がある升目を返す"""
    if len(columns) < 4:
        return []
    xs = _cluster([c.cx for c in columns], tolerance)
    ys = _cluster([c.cy for c in columns], tolerance)

    def nearest(values: list[float], value: float) -> int:
        return min(range(len(values)), key=lambda i: abs(values[i] - value))

    points = {(nearest(xs, c.cx), nearest(ys, c.cy)) for c in columns}
    return [box(xs[i], ys[j], xs[i + 1], ys[j + 1])
            for i in range(len(xs) - 1) for j in range(len(ys) - 1)
            if {(i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1)} <= points]


def _wall_bays(walls: list[Box], tolerance: float) -> list:
    """壁の芯の線で閉じた区画（壁式構造・水槽の床があるはずの範囲）"""
    segments = []
    for wall in walls:
        if wall.x1 - wall.x0 >= wall.y1 - wall.y0:
            segments.append(Segment("X", wall.cy, wall.x0, wall.x1))
        else:
            segments.append(Segment("Y", wall.cx, wall.y0, wall.y1))
    return [box(b.x0, b.y0, b.x1, b.y1) for b in find_bays(segments, tolerance=tolerance)]


def _standing_or_ending(items: list[Box], level: float, tolerance: float, below: float = 0.0,
                        not_standing: frozenset[str] = frozenset()) -> list[Box]:
    """その高さに立つもの（下の端がその高さ）。無ければ、その高さで終わるもの（上の端がその高さか、below だけ下）。
    not_standing の柱（基礎の上に立つ柱）は、下の端で「立つ」に数えない"""
    standing = [b for b in items if abs(b.z0 - level) <= tolerance and b.id not in not_standing]
    return standing or [b for b in items if level - below - tolerance <= b.z1 <= level + tolerance]


def _on_footing(column: Box, footings: list[Box], tolerance: float) -> bool:
    """柱が基礎（FND）の上に立つ（柱の下端が基礎の天端で、平面が重なる）。基礎の天端は床の高さではない"""
    return any(abs(f.z1 - column.z0) <= tolerance and f.plan.intersects(column.plan) for f in footings)


def measure_levels(members: list[dict], floors: list[dict], thresholds: dict[str, float],
                   explained: dict[str, float] | None = None) -> tuple[list[Box], list[dict]]:
    """床の高さごとの「床があるはずの範囲」（footprint・shapely の形）と、床板の覆い方。

    床の網羅と、有るはずの物（外周の長さ・屋上）が同じ範囲を使う。
    """
    t = thresholds
    tolerance = t["column_end_tolerance_m"]
    boxes = boxes_from(members, floors)
    names: dict[float, list[str]] = {}
    floor_ids: dict[float, list[str]] = {}
    for f in sorted(floors, key=lambda f: (round(_number(f.get("elevation")) or 0.0, 3), str(f.get("name")))):
        level = round(_number(f.get("elevation")) or 0.0, 3)
        names.setdefault(level, []).append(str(f.get("name")))
        floor_ids.setdefault(level, []).append(str(f.get("id")))
    # 比べる高さ: 階の高さに、柱の上端と下端の高さを足す（床板を階の上端に持つ案件＝1 つの階に柱とその上の床板を
    # 入れた案件でも、柱の上端の高さで比べる。基準の 157 部材の形・2026-11-12 の答えの棚で確かめた）。
    # ただし、階の高さの近く（床板を階の床とみなす幅の中）で終わる柱は、その階にまとめる（基礎の柱型の上端が 1 階の
    # 床の少し下で終わる形を、別の床の高さにしない）。基礎（FND）の上に立つ柱の下端は、基礎の天端なので床の高さに
    # しない（基礎だけの案件で、深さの違う基礎の天端をそれぞれ「床が足りない」としていた・2026-11-12 公開環境で確かめた）
    merge = t["slab_level_tolerance_m"]
    columns_all = [b for b in boxes if b.type == "COL"]
    footings = [b for b in boxes if b.type == "FND"]
    on_footing = frozenset(c.id for c in columns_all if _on_footing(c, footings, tolerance))
    floor_levels = list(names)
    for column in columns_all:
        ends = [round(column.z1, 3)] + ([] if column.id in on_footing else [round(column.z0, 3)])
        for end in ends:
            if all(abs(end - level) > merge for level in floor_levels) \
                    and all(abs(end - level) > tolerance for level in names):
                names[end], floor_ids[end] = [], []
    levels = sorted(names)
    slab_level: dict[str, float] = {}
    for slab in (b for b in boxes if b.type in SLAB_TYPES):
        near = [lv for lv in levels if abs(slab.z1 - lv) <= t["slab_level_tolerance_m"]]
        if near:
            slab_level[slab.id] = min(near, key=lambda lv: abs(slab.z1 - lv))

    measured = []
    for level in levels:
        # その高さに立つ柱・壁（下の端がその高さ）。立つものが無い高さ（最上階の屋根など）だけ、そこで終わるもの
        # （上の端がその高さ）を使う。下から上がってきて終わる柱まで足すと、低い屋根や外の庇の分まで「床があるはず」
        # になり、どの階も覆われ方が下がって比べにならない（岐阜の照合で確かめた・2026-11-12）
        columns = _standing_or_ending(columns_all, level, tolerance,
                                      below=merge if level in floor_levels else 0.0, not_standing=on_footing)
        walls = _standing_or_ending([b for b in boxes if b.type == "WAL"], level, tolerance)
        shapes = _column_cells(columns, t["grid_tolerance_m"]) + _wall_bays(walls, t["grid_tolerance_m"])
        footprint = unary_union(shapes) if shapes else None
        # 屋根の広がり（有るはずの物の屋上・外周に使う）: 立つ柱の範囲に、その高さで終わる柱の範囲を足す（塔屋の柱が
        # 立つ本屋根は、立つ柱だけだと塔屋の広さになる）。床の網羅の比べ方（立つ柱だけ）は変えない
        below_band = merge if level in floor_levels else 0.0
        ending = [c for c in columns_all if level - below_band - tolerance <= c.z1 <= level + tolerance]
        ending_cells = _column_cells(ending, t["grid_tolerance_m"])
        outline = unary_union(shapes + ending_cells) if (shapes or ending_cells) else None
        slabs = [b for b in boxes if slab_level.get(b.id) == level]
        area = footprint.area if footprint is not None else 0.0
        covered = (unary_union([s.plan for s in slabs]).intersection(footprint).area
                   if footprint is not None and slabs else 0.0)
        voided = sum((explained or {}).get(fid, 0.0) for fid in floor_ids[level])
        covered = min(area, covered + voided)
        formwork_area = sum(s.adopted for s in slabs if s.type in FORMWORK_SLAB_TYPES and s.adopted is not None
                            and s.policy not in BOTTOM_FACE_EXCLUDED_POLICIES)
        formwork_plan = sum((s.x1 - s.x0) * (s.y1 - s.y0) for s in slabs if s.type in FORMWORK_SLAB_TYPES
                            and s.adopted is not None and s.policy not in BOTTOM_FACE_EXCLUDED_POLICIES)
        # 床の部材（床板か、天端がその高さの近くにある梁・基礎梁）が 1 つも無い高さは「床があるはず」とみなさない
        # （1 つの階だけの模型の下端など。床の無い高さを疑いにしない＝気づきすぎの守り）
        floor_members = bool(slabs) or any(
            b.type in BEAM_TYPES and abs(b.z1 - level) <= t["slab_level_tolerance_m"] for b in boxes)
        # 床板か、基礎梁でない梁（大梁・小梁）がある高さ。基礎梁だけの高さは、建物に比べる床が無いと判断しない
        upper_members = bool(slabs) or any(
            b.type in ("GIR", "BEM") and abs(b.z1 - level) <= t["slab_level_tolerance_m"] for b in boxes)
        level_names = names[level] or sorted({str(next((f.get("name") for f in floors if str(f.get("id")) == s.floor_id), ""))
                                              for s in slabs} - {""})
        measured.append(dict(level=level, names=level_names or [f"高さ {level:.2f}m"], floor_ids=floor_ids[level],
                             area=area if floor_members else 0.0, covered=covered,
                             coverage=(covered / area) if area > 0 and floor_members else None,
                             columns=len(columns), walls=len(walls), floor_members=floor_members,
                             upper_members=upper_members,
                             ratio=(formwork_area / formwork_plan) if formwork_plan >= 1.0 else None,
                             lowest_standing=False, footprint=footprint, outline=outline, slabs=slabs))
    standing = [m for m in measured if m["area"] > 0]
    if standing:
        standing[0]["lowest_standing"] = True
    return boxes, measured


def floor_coverage(members: list[dict], floors: list[dict], thresholds: dict[str, float],
                   explained: dict[str, float] | None = None,
                   notes: dict[str, str] | None = None,
                   measured_levels: tuple[list[Box], list[dict]] | None = None) -> tuple[list[Suspicion], list[dict]]:
    """床の高さごとの疑いと、確かめた項目の一覧を返す。

    members: 部材の行（id・floor_id・type・width・depth・height・pos_x・pos_y・pos_z・bottom_face_policy・adopted）。
             削除済みは渡さない。
    floors:  階の行（id・name・elevation）。
    explained: 階ごとの、取込で吹抜などとして飛ばした区画の面積（覆う側に数える）。
    notes:   階ごとの、取込の記録の根拠の文（疑いの根拠に足す）。
    measured_levels: measure_levels の結果（同じ入力で先に測ってあれば渡す。有るはずの物と同じ範囲を使う）。
    """
    t = thresholds
    boxes, measured = measured_levels or measure_levels(members, floors, thresholds, explained)

    suspicions, checks = [], []
    for m in measured:
        target = f"{'・'.join(m['names'])}（高さ {m['level']:.2f}m）"
        if not m["floor_members"]:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                               detail="床の部材（床板・梁）が無い高さなので比べない"))
            continue
        if m["area"] <= 0 or m["coverage"] is None or m["area"] < t["flag_min_m2"]:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                               detail="柱・壁で囲まれた範囲が無いので比べない"))
            continue
        refs = sorted(min(r["coverage"], 1.0) for r in measured
                      if r is not m and r["area"] >= t["flag_min_m2"]
                      and r["coverage"] is not None and r["coverage"] >= t["reference_coverage_min"])
        if not refs and not m["upper_members"]:
            # 基礎だけの案件（基礎梁と柱型だけ・床板の無い建物）。床があるかは図面の範囲（見積の範囲）で決まり、
            # 建物の中に比べる床も無いので、既定の覆われ方と比べて疑いにしない（気づきすぎの守り）
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                               detail="基礎梁だけの高さで、建物に比べる床（床板のある高さ）が無いので比べない"))
            continue
        # 建物のふつうの覆われ方（ほかの高さの真ん中の値）。ほかの高さにも吹抜・階段・穴があるので、100% とは比べない
        typical = (refs[len(refs) // 2] if len(refs) % 2 else (refs[len(refs) // 2 - 1] + refs[len(refs) // 2]) / 2
                   ) if refs else t["coverage_low_default"]
        c_low = refs[0] if refs else t["coverage_low_default"]
        ratios = [r["ratio"] for r in measured if r is not m and r["ratio"] is not None
                  and r["coverage"] is not None and r["coverage"] >= t["reference_coverage_min"]]
        r_low = min(ratios) if ratios else t["formwork_ratio_low_default"]
        r_high = max(ratios) if ratios else t["formwork_ratio_high_default"]
        # 見込みの幅: 下限は、ほかの高さで最も少ない覆われ方まで床があるとした時。上限は、覆われていない範囲の全部
        # （足りない量はこれを超えない）
        missing_low = max(0.0, m["area"] * c_low - m["covered"])
        missing_high = max(0.0, m["area"] - m["covered"])
        coverage_text = (f"範囲 {m['area']:,.0f}㎡ のうち床板 {m['covered']:,.0f}㎡（{m['coverage']:.0%}）。"
                         + (f"ほかの高さは {refs[0]:.0%}〜{refs[-1]:.0%}（真ん中 {typical:.0%}）" if refs
                            else f"比べる高さが無いので既定の {typical:.0%} と比べた"))
        clearly_less = m["coverage"] < typical - t["flag_fraction"]
        if not clearly_less or m["area"] * typical - m["covered"] < t["flag_min_m2"]:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="ok", detail=coverage_text))
            continue
        name = "・".join(m["names"])
        foundation = m["lowest_standing"] and m["coverage"] < t["reference_coverage_min"] and any(
            b.type == "FGB" and m["level"] - FOUNDATION_BEAM_DEPTH_M <= b.z1 <= m["level"] + t["column_end_tolerance_m"]
            for b in boxes)
        low, high = missing_low * r_low, missing_high * r_high
        question = (f"{name}の床 約 {missing_high:,.0f}㎡（型枠 約 {low:,.0f}〜{high:,.0f}㎡）が部材になっていません。"
                    + (f"{name}の床を支える梁は、基礎伏図に描かれていますか（よくある描き方です）。" if foundation else "")
                    + "どう扱いますか")
        options = (
            Option("add", "床板を足す（取込で読み直すか、手で足す）", resolves=False),
            Option("void", "吹抜・穴などで床は無い（型枠は要らない）", resolves=True),
            Option("ground", "土間で型枠は要らない", resolves=True,
                   condition=f"{name}の床（約 {missing_high:,.0f}㎡）は土間として型枠に含めない"),
            Option("separate", "別途（この見積に含めない）", resolves=True,
                   condition=f"{name}の床の型枠（約 {low:,.0f}〜{high:,.0f}㎡）は別途"),
        )
        suspicions.append(Suspicion(
            key=f"{KIND}:{m['level']:.3f}", kind=KIND, title=f"{name}の床が足りない疑い",
            location={"floors": m["names"], "level_m": m["level"]},
            evidence=f"{coverage_text}。床板に対する底面の型枠の割合 {r_low:.2f}〜{r_high:.2f}"
                     f"{'（ほかの高さから）' if ratios else '（既定）'}"
                     + "".join(f"。{(notes or {})[fid]}" for fid in m["floor_ids"] if (notes or {}).get(fid)),
            low_m2=low, high_m2=high, handling="ask", question=question, options=options,
            recommended="add" if missing_high >= t["add_recommend_min_m2"] else "void",
            convention=13 if foundation else None,
            fingerprint=fingerprint_of([KIND, m["level"], round(m["area"], 1), round(m["covered"], 1)])))
        checks.append(dict(watch=KIND, label=LABEL, target=target, result="suspect", detail=coverage_text))
    return suspicions, checks
