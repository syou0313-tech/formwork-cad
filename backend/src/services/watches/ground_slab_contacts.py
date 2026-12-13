"""土間の下端と基礎梁の天端を断面で確かめる（描き方53、反省52）。

土間の高さを伏図の梁の括弧書きから推測すると、本来は梁の上に載る土間で
梁の側面を引きすぎることがある。正しい高さはここで決めない。
幾何計算の採用値に裏付けのある側面控除だけを影響の目安にする。
入力の外接箱だけで拾った候補、控除の重なりや上限の補正を分離できない面は量を不明とする。
"""
from __future__ import annotations

from collections import defaultdict
from math import fsum, isfinite

from shapely import STRtree, box

from src.services.calculation_constants import (
    CONTACT_REACH_M, SLAB_BEAM_CONTACT_KEEP, resolve_cross_floor, resolve_slab_beam_contact,
)

from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box, boxes_from
from .slab_tops import MIN_RUN_M

KIND = "ground_slab_contacts"
LABEL = "土間の下端と基礎梁の天端"


def _ground(m: dict) -> bool:
    """後打ちの設定が効く相手と同じ範囲（LATE_SLAB_CONDITION_SQL）。名前で決めない。"""
    policy, ground = m.get("bottom_face_policy"), m.get("on_ground")
    return m.get("type") == "DOM" or (
        m.get("type") in ("SLB", "SLA")
        and (policy == "exclude" or policy is None and (ground is True or ground == "true"))
    )


def _finite(v) -> bool:
    return type(v) in (int, float) and isfinite(v)


def _side(plane: str | None) -> bool | None:
    """面の通し番号に方向の意味はない。計算の平面の法線が水平な面だけを見る。"""
    fields = str(plane or "").split(":")
    if len(fields) == 3 and fields[0] in ("x", "y", "z"):
        try:
            if isfinite(float(fields[1])) and abs(float(fields[2])) == 1:
                return fields[0] != "z"
        except ValueError:
            return None
    if len(fields) != 5 or fields[0] != "n":
        return None
    try:
        x, y, z, distance = map(float, fields[1:])
    except ValueError:
        return None
    if not all(map(isfinite, (x, y, z, distance))) or abs(x * x + y * y + z * z - 1) > .003:
        return None
    return z == 0


def _safe_faces(reason: dict) -> set[int]:
    """計算の明細と総控除を照合し、土間分を独立して数えられる面を返す。

    spatial_calculation_service_v2 は同一梁・同一面の控除範囲を合併してから面の上限を適用する。
    重複の補正が梁全体にあっても、控除行が1件だけの面には重複が生じない。一方、面の上限が
    働いた梁はどの面が原因か分からないので足さない。丸め幅は各明細・重複の3桁、総控除の2桁。
    """
    total, overlap = reason.get("contact_deduction"), reason.get("overlap_removed_amount")
    if (reason.get("clamped_faces") != 0 or reason.get("undetermined_contacts") != 0
            or not _finite(total) or total <= 0 or not _finite(overlap) or overlap < 0):
        return set()
    areas = defaultdict(list)
    for c in reason["contacts"]:
        if c.get("deducted") is False:
            continue
        face, area = c.get("face_idx"), c.get("contact_area")
        if (c.get("deducted") is not True or type(face) is not int or face < 1
                or not _finite(area) or area < 0):
            return set()
        areas[face].append(area)
    parts = [a for values in areas.values() for a in values]
    precision = .0005 * (len(parts) + 1) + 1e-9
    if abs(fsum(parts) - overlap - total) > .005 + precision:
        return set()
    if not overlap:
        return set(areas)
    # どの面でも最大の1行は合併後に必ず残る。
    possible = fsum(fsum(values) - max(values) for values in areas.values())
    if not possible or overlap > possible + precision:
        return set()
    return {face for face, values in areas.items() if len(values) == 1}


def _amounts(contacts: list[dict], safe: set[int], slab: Box):
    """同じ土間の別々の面にも、個別に量の裏付けがあるものと再確認が要るものが混ざる。"""
    known, uncertain = [], []
    seen = set()
    for c in contacts:
        face = c.get("face_idx")
        if type(face) is not int or face in seen:
            yield None, contacts
            return
        seen.add(face)
        if (face in safe and _side(c.get("contact_plane")) is True and c.get("deducted") is True
                and c.get("undetermined") is False and c.get("other_type") == slab.type and c["contact_area"] > 0
                and c.get("deduction_rule") in ("mlit_beam_slab_first", None)):
            known.append(c)
        else:
            uncertain.append(c)
    if known:
        yield round(fsum(c["contact_area"] for c in known), 3), known
    if uncertain or not contacts:
        yield None, uncertain


def _side_candidates(beam: Box, slabs: list[Box], tree: STRtree):
    """未計算の時だけ、梁の長辺側に土間の外形が届く組を絞る。端だけは含めない。"""
    d = CONTACT_REACH_M
    for i in tree.query(box(beam.x0 - d, beam.y0 - d, beam.x1 + d, beam.y1 + d)):
        s = slabs[i]
        if beam.x1 - beam.x0 >= beam.y1 - beam.y0:
            run = min(beam.x1, s.x1) - max(beam.x0, s.x0)
            reaches = any(s.y0 - d <= y <= s.y1 + d for y in (beam.y0, beam.y1))
        else:
            run = min(beam.y1, s.y1) - max(beam.y0, s.y0)
            reaches = any(s.x0 - d <= x <= s.x1 + d for x in (beam.x0, beam.x1))
        if run >= MIN_RUN_M and reaches:
            yield s.id


def _matches(reason: dict, cross: bool) -> bool:
    options = reason.get("calculation_options")
    return (reason.get("member_type") == "FGB" and reason.get("mode") == "standard"
            and isinstance(options, dict) and options.get("slab_beam_contact") == "deduct"
            and options.get("cross_floor_contacts") is cross
            and isinstance(reason.get("contacts"), list) and all(isinstance(c, dict) for c in reason["contacts"]))


def _page(m: dict, drawings: dict) -> tuple[str, int | None]:
    did, page = str(m.get("source_drawing_id") or ""), m.get("source_page")
    count = drawings.get(did, {}).get("page_count")
    if type(page) is not int or page < 1 or (type(count) is int and page > count):
        page = None
    return did, page


def _mm(value: float) -> str:
    return f"{round(value * 1000, 1):g}"


def ground_slab_contacts(members: list[dict], floors: list[dict], settings: dict, marks: dict | None, *,
                         stale: bool = False, drawings=(), exclude=frozenset()) -> tuple[list[Suspicion], list[dict]]:
    """土間と梁の原図・頁ごとに聞く。凡例や床の候補で扱う土間には重ねて聞かない。"""
    check = dict(watch=KIND, label=LABEL, target="基礎梁")
    if resolve_slab_beam_contact(settings) == SLAB_BEAM_CONTACT_KEEP:
        return [], [dict(check, result="skipped", detail="後打ちの土間が接する面を引かない設定です")]
    by_id = {str(m["id"]): m for m in members if m.get("id")}
    plans = {str(d["id"]): d for d in drawings}
    levels = {str(f["id"]): f for f in floors}
    cross = resolve_cross_floor(settings)
    candidates = [m for mid, m in by_id.items() if
                  (m.get("type") == "FGB" and not m.get("is_locked") and m.get("adopted_source") != "locked"
                   and not (isinstance(m.get("watch_fill"), dict) and m["watch_fill"].get("part") == "upstand"))
                  or (_ground(m) and mid not in exclude)]
    valid = [m for m in candidates if str(m.get("floor_id")) in levels and m.get("pos_z") is not None]
    boxes = boxes_from(valid, floors)
    skipped = len(candidates) - len(boxes)
    slabs = [b for b in boxes if b.type != "FGB"]
    beams = [b for b in boxes if b.type == "FGB"]
    if not slabs or not beams:
        return [], [dict(check, result="skipped", detail="寸法と位置がそろった土間と基礎梁の組がありません")]
    by_slab = {s.id: s for s in slabs}
    tree = STRtree([s.plan for s in slabs])
    groups = defaultdict(list)
    for beam in beams:
        m = by_id[beam.id]
        reason = ((marks or {}).get(beam.id) or {}).get("beam_reason")
        pairs = defaultdict(list)
        safe = set()
        if (not stale and m.get("adopted_source") == "geometry_b" and m.get("adopted") is not None
                and isinstance(reason, dict) and _matches(reason, cross)):
            safe = _safe_faces(reason)
            for c in reason["contacts"]:
                if ((c.get("deducted") is False and not c.get("undetermined"))
                        or c.get("deduction_rule") in ("mlit_edge_contact", "mlit_cut_face", "mlit_slab_on_beam_top",
                                                      "slab_after_beam_kept", "mlit_later_part")
                        or _side(c.get("contact_plane")) is False):
                    continue
                pairs[str(c.get("other_id"))].append(c)
        else:
            for sid in _side_candidates(beam, slabs, tree):
                pairs[sid] = []
        for sid, contacts in pairs.items():
            slab = by_slab.get(sid)
            if not slab or min(beam.z1, slab.z1) - max(beam.z0, slab.z0) <= .0005:
                continue  # 断面で梁の上に載るだけなら側面を引かない
            if beam.floor_id != slab.floor_id:
                heights = [round(float(levels[f].get("elevation") or 0), 3) for f in (beam.floor_id, slab.floor_id)]
                if not cross or heights[0] == heights[1]:
                    continue
            for area, faces in _amounts(contacts, safe, slab):
                groups[(sid, beam.floor_id, _page(m, plans), area is not None)].append((beam, area, faces))

    checks, suspicions = [], []
    if skipped:
        checks.append(dict(check, result="skipped", detail=f"寸法か位置が不明な {skipped} 部材は確認できません"))
    if not groups and not skipped:
        checks.append(dict(check, result="ok", detail="土間と基礎梁に側面控除を調べる組はありません"))
    for key, items in sorted(groups.items(), key=lambda pair: str(pair[0])):
        sid, floor_id, source, measured = key
        slab, floor = by_slab[sid], levels[floor_id]
        name = str(floor.get("name") or "階")
        base = round(float(floor.get("elevation") or 0), 3)
        slab_name = str(by_id[sid].get("name") or "土間")
        slab_label = slab_name if "土間" in slab_name else f"土間 {slab_name}"
        items.sort(key=lambda part: part[0].id)
        ids = [sid] + [beam.id for beam, _, _ in items]
        location = dict(floor_id=floor_id, floors=[name], member_ids=ids)
        sources = {p for p in (source, _page(by_id[sid], plans)) if p[0]}
        if len(sources) == 1:
            did, page = next(iter(sources))
            if did in plans and page:
                location.update(drawing_id=did, page=page, source_sha256=plans[did].get("content_sha256"))
        labels = [f"{plans.get(did, {}).get('filename') or '原図'} {str(page)+'頁' if page else '頁不明'}"
                  for did, page in sorted(sources, key=str)]
        source_text = "・".join(labels) or "原図の指定なし"
        details, basis = [], []
        for beam, area, contacts in items:
            faces = "・".join(str(i) for i in sorted({c["face_idx"] for c in contacts
                                                      if type(c.get("face_idx")) is int}))
            prefix = f"計算根拠の面 {faces}、" if faces else ""
            if area is not None:
                value = f"側面の控除対象 {area:,.3f}㎡"
            elif stale:
                value = "要再計算のため古い面積は使っていません"
            elif not contacts:
                value = "現在の幾何計算の明細を確認できません"
            else:
                value = "面の判定・控除の重なり・補正を含む明細を確認してください"
            details.append(f"{by_id[beam.id].get('name') or '基礎梁'}（{beam.id[:8]}） 天端 {_mm(beam.z1 - base)}mm、"
                           f"土間下端との差 {_mm(beam.z1 - slab.z0)}mm、{prefix}{value}")
            basis.append([beam, area, sorted(fingerprint_of(c) for c in contacts), by_id[beam.id].get("name")])
        upper = round(fsum(area for _, area, _ in items), 3) if measured else None
        note = (f"明細から単独で確認できる側面の控除対象は計 {upper:,.3f}㎡。"
                "高さが図面どおりなら、この確認による増加は0㎡です。土間が梁に載るだけなら、側面を引きすぎたおそれがあります。"
                if measured else "入力上は側面にかかる可能性があります。土間だけによる控除の量は不明です。")
        title = f"{name}の{slab_label} と基礎梁 {len(items)} 本の高さ" + ("" if measured else "（量は不明）")
        suspicions.append(Suspicion(
            key=f"{KIND}:{fingerprint_of(key)}", kind=KIND, title=title, location=location,
            evidence=(f"{source_text}。{name}の床を基準に、{slab_label}（{sid[:8]}）の上面 {_mm(slab.z1 - base)}mm"
                      f" − 厚さ {_mm(slab.z1 - slab.z0)}mm ＝ 下端 {_mm(slab.z0 - base)}mm。\n{note}"),
            low_m2=0.0 if measured else None, high_m2=upper, handling="ask", convention=53,
            amount_note=f"側面控除の影響の目安 0〜{upper:,.3f}㎡" if measured else None,
            question=("断面図で地盤と床の高さをそろえ、土間の上面から厚さを引いた下端と梁の天端を比べてください。"
                      "梁の上に載るだけなら側面は接しません。図面と入力は一致していますか。"
                      "違う場合は読取確認で高さや厚さを直して再計算してください。"),
            options=(Option("review", "高さと厚さを再確認する", resolves=False),
                     Option("as_is", "断面図と照合し、今の位置でよい", resolves=True)),
            details=tuple(details),
            fingerprint=fingerprint_of([KIND, key, slab, slab_name, name, base, stale, cross, basis,
                                        [(p, plans.get(p[0], {}).get("content_sha256"))
                                         for p in sorted(sources, key=str)]])))
        checks.append(dict(check, result="suspect", target=title, detail=f"{source_text}。{note}"))
    return suspicions, checks
