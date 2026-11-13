"""梁と床板の上下の見張り（2026-11-13・反省の台帳 12）。

梁の天端が、平面で重なる床板の下端より下に離れている所を疑いにする（梁の天端を直した後に限らない）。

- 浮いた床板: 平面で重なる梁が、すべて床板の下端より下にある床板。つながった浮いた床板（区画）ごとに
  「この区画の床板も下がりますか」と聞く。答えは「梁の天端に合わせて下げる」「その他の値（天端を入れる）」
  「このまま」。推奨は付けない（床板の天端は図面の網掛けの凡例で描かれることが多く、文字で読めない＝人が図面を見て
  決める。描き方の知識 18）。直すのは答えた時だけ（見張りの「直す」→ 部材の更新の決まった道。取り消せる。
  watches/fixes.py・api/watch.py）。区画の境の床板（ほかの梁が受けている床板）は下げない。
- 床板を受けていない梁: 平面で重なる床板のすべてより下にある梁で、浮いた床板に接していない物（床板はほかの梁が
  受けている）。聞くだけ（梁の天端か、床板の開口かを読取確認で確かめる）。
- 梁の天端の「直す」が床板を浮かせる時は、その数を梁の天端の疑いに出す（`after_moves`・beam_tops が使う）。

見張りは数量の列を書き換えない。AI を使わない。立体の箱でなく部材の入力（中心・寸法）の箱で比べる（直した直後は、
立体が作り直しの前のことがある）。
2026-11-13 岐阜薬科大学: 2 階伏図の【 】の梁（2FL-500）を直した後、上の床板（凡例の実線の斜線＝2FL-500）が
2FL-10 のままで、床板の底 +108.73㎡・梁の側面 約 71㎡ を数えすぎた（反省の台帳 12）。
"""
from __future__ import annotations

import unicodedata
from typing import Any

from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box

KIND = "slab_tops"
CONVENTION = 18   # 描き方の知識の番号（床板の天端は網掛けの凡例で描かれ、文字で読めない）
LABEL = "梁と床板の上下"
SLAB_TYPES = ("SLB", "SLA")          # 底面が型枠になる床板（土間は地面が受けるので見ない）
BEAM_TYPES = ("GIR", "BEM", "FGB")
TYPE_LABELS = {"GIR": "大梁", "BEM": "小梁", "FGB": "基礎梁", "SLB": "床板", "SLA": "床板"}
GAP_TOLERANCE_M = 0.01     # 梁の天端が床板の下端からこれより下なら、上下に離れている
MAX_DROP_M = 1.5           # 床板の下端からこれより下の梁は、ほかの階の梁とみなす
EDGE_TOLERANCE_M = 0.002   # 平面で接している（重なりが無い）とみなす幅
MIN_RUN_M = 0.1            # 梁が床板の下（または縁）を通る長さの下限
GRID_M = 5.0               # 近くの梁を探す升目の大きさ
MAX_LISTED = 8


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _mm(value_m: float) -> str:
    mm = round(value_m * 1000)
    return f"{'+' if mm > 0 else '-' if mm < 0 else '±'}{abs(mm):,}"


def level_text(floor: dict | None, rel_m: float) -> str:
    """階の床からの高さの書き方（「2F」の -0.5 → 「2FL-500」・名前が階の形でなければ「基礎の床から -500」）"""
    name = _norm((floor or {}).get("name")).upper().replace(" ", "")
    if name.endswith("F") and len(name) <= 4:
        return f"{name}L{_mm(rel_m)}"
    return f"{_norm((floor or {}).get('name')) or '階'}の床から {_mm(rel_m)}"


def _relation(slab: Box, beam: Box) -> str | None:
    """床板と梁の関係: "contact"（梁が床板を受ける）・"below"（梁が床板の下端より下に離れている）・None（関係なし）"""
    ox = min(slab.x1, beam.x1) - max(slab.x0, beam.x0)
    oy = min(slab.y1, beam.y1) - max(slab.y0, beam.y0)
    # 梁の長い向きに床板の下（縁）を通る長さで見る（梁の端が床板の角や縁に触れるだけの所は数えない）
    run, cross = (ox, oy) if beam.x1 - beam.x0 >= beam.y1 - beam.y0 else (oy, ox)
    if run < MIN_RUN_M or cross < -EDGE_TOLERANCE_M:
        return None
    if beam.z1 >= slab.z0 - GAP_TOLERANCE_M and beam.z0 <= slab.z1 + GAP_TOLERANCE_M:
        return "contact"
    if slab.z0 - MAX_DROP_M <= beam.z1 < slab.z0 - GAP_TOLERANCE_M:
        return "below"
    return None


def _cells(item: Box) -> list[tuple[int, int]]:
    reach = EDGE_TOLERANCE_M
    xs = range(int((item.x0 - reach) // GRID_M), int((item.x1 + reach) // GRID_M) + 1)
    ys = range(int((item.y0 - reach) // GRID_M), int((item.y1 + reach) // GRID_M) + 1)
    return [(x, y) for x in xs for y in ys]


def relations(slabs: list[Box], beams: list[Box]) -> tuple[dict[str, list[tuple[Box, str]]], dict[str, list[tuple[Box, str]]]]:
    """床板ごとの (梁, 関係) と、梁ごとの (床板, 関係)"""
    grid: dict[tuple[int, int], list[Box]] = {}
    for beam in beams:
        for cell in _cells(beam):
            grid.setdefault(cell, []).append(beam)
    by_slab: dict[str, list[tuple[Box, str]]] = {s.id: [] for s in slabs}
    by_beam: dict[str, list[tuple[Box, str]]] = {b.id: [] for b in beams}
    for slab in slabs:
        seen: set[str] = set()
        for cell in _cells(slab):
            for beam in grid.get(cell, ()):
                if beam.id in seen:
                    continue
                seen.add(beam.id)
                relation = _relation(slab, beam)
                if relation is not None:
                    by_slab[slab.id].append((beam, relation))
                    by_beam[beam.id].append((slab, relation))
    return by_slab, by_beam


def _floating(by_slab: dict[str, list[tuple[Box, str]]]) -> set[str]:
    return {sid for sid, items in by_slab.items() if items and all(relation == "below" for _b, relation in items)}


def after_moves(boxes: list[Box], moves: dict[str, float]) -> dict[str, int]:
    """梁の天端を動かした後（moves: 梁の id → 新しい天端の絶対の高さ）に、新しく浮く床板と、床板を受けなくなる梁の数"""
    slabs = [b for b in boxes if b.type in SLAB_TYPES]
    beams = [b for b in boxes if b.type in BEAM_TYPES]
    moved = []
    for beam in beams:
        top = moves.get(beam.id)
        if top is None:
            moved.append(beam)
            continue
        depth = beam.z1 - beam.z0
        moved.append(Box(id=beam.id, type=beam.type, floor_id=beam.floor_id, x0=beam.x0, x1=beam.x1, y0=beam.y0,
                         y1=beam.y1, z0=top - depth, z1=top, policy=beam.policy, adopted=beam.adopted))
    before_slab, before_beam = relations(slabs, beams)
    after_slab, after_beam = relations(slabs, moved)
    floating = _floating(after_slab) - _floating(before_slab)
    lost = {bid for bid in moves if after_beam.get(bid) and all(r == "below" for _s, r in after_beam[bid])
            and any(r == "contact" for _s, r in before_beam.get(bid) or [])}
    return {"floating_slabs": len(floating), "separated_beams": len(lost)}


def _symbols(items: list[dict]) -> str:
    counts: dict[str, int] = {}
    for member in items:
        name = _norm(member.get("name")) or TYPE_LABELS.get(str(member.get("type")), "部材")
        counts[name] = counts.get(name, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    text = "・".join(f"{name} {count}" for name, count in ordered[:MAX_LISTED])
    return text + (f" ほか {len(ordered) - MAX_LISTED} 種類" if len(ordered) > MAX_LISTED else "")


def slab_tops(boxes: list[Box], members: list[dict], floors: list[dict]) -> tuple[list[Suspicion], list[dict]]:
    """梁と床板が上下に離れた所の疑い（浮いた床板の区画を聞いて直す・床板を受けていない梁を聞く）と確かめた項目"""
    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    by_id = {str(m["id"]): m for m in members}
    floor_by_id = {str(f["id"]): f for f in floors}
    elevation = {str(f["id"]): round(float(f.get("elevation") or 0.0), 3) for f in floors}
    slabs = [b for b in boxes if b.type in SLAB_TYPES]
    beams = [b for b in boxes if b.type in BEAM_TYPES]
    if not slabs or not beams:
        checks.append(dict(watch=KIND, label=LABEL, target="案件全体", result="skipped",
                           detail="床板か梁が無い（梁と床板の上下を比べられない）"))
        return suspicions, checks
    by_slab, by_beam = relations(slabs, beams)
    floating = _floating(by_slab)
    slab_box = {s.id: s for s in slabs}

    # 区画: 浮いた床板を、同じ梁に重なる・平面で接する床板どうしでつなぐ
    parent = {sid: sid for sid in floating}

    def find(sid: str) -> str:
        while parent[sid] != sid:
            parent[sid] = parent[parent[sid]]
            sid = parent[sid]
        return sid

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for items in by_beam.values():
        ids = sorted(s.id for s, _r in items if s.id in floating)
        for other in ids[1:]:
            union(ids[0], other)
    ordered = sorted(floating)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            sa, sb = slab_box[a], slab_box[b]
            if sa.floor_id == sb.floor_id and min(sa.x1, sb.x1) - max(sa.x0, sb.x0) >= -EDGE_TOLERANCE_M \
                    and min(sa.y1, sb.y1) - max(sa.y0, sb.y0) >= -EDGE_TOLERANCE_M:
                union(a, b)
    regions: dict[str, list[str]] = {}
    for sid in ordered:
        regions.setdefault(find(sid), []).append(sid)

    near_floating: set[str] = set()
    for root, ids in sorted(regions.items()):
        suspicions.append(_region_suspicion(ids, by_slab, by_beam, floating, slab_box, by_id, floor_by_id, elevation,
                                            near_floating))

    # 床板を受けていない梁（浮いた床板に接していない物）: 階ごとに聞く
    lonely: dict[str, list[str]] = {}
    for beam in beams:
        items = by_beam[beam.id]
        if items and all(r == "below" for _s, r in items) and beam.id not in near_floating:
            lonely.setdefault(beam.floor_id, []).append(beam.id)
    beam_box = {b.id: b for b in beams}
    for floor_id, ids in sorted(lonely.items()):
        suspicions.append(_lonely_suspicion(floor_id, sorted(ids), by_beam, beam_box, by_id, floor_by_id, elevation))

    for floor_id in sorted({s.floor_id for s in slabs}):
        floor = floor_by_id.get(floor_id) or {}
        own = [s for s in slabs if s.floor_id == floor_id]
        fl = sum(1 for s in own if s.id in floating)
        lb = len(lonely.get(floor_id, []))
        related = sum(1 for s in own if by_slab[s.id])
        checks.append(dict(
            watch=KIND, label=LABEL, target=str(floor.get("name") or "階"), result="suspect" if fl or lb else "ok",
            detail=f"床板 {len(own)} 枚（梁と重なる {related} 枚）"
                   + (f"・梁がすべて下に離れた床板 {fl} 枚" if fl else "")
                   + (f"・床板を受けていない梁 {lb} 本" if lb else "")
                   + ("" if fl or lb else "・梁の天端と床板の下端が離れた所は無い")))
    return suspicions, checks


def _region_suspicion(ids: list[str], by_slab, by_beam, floating: set[str], slab_box: dict[str, Box],
                      by_id: dict[str, dict], floor_by_id: dict[str, dict], elevation: dict[str, float],
                      near_floating: set[str]) -> Suspicion:
    floor_id = slab_box[ids[0]].floor_id
    floor = floor_by_id.get(floor_id) or {}
    plan: list[dict] = []
    beam_ids: set[str] = set()
    gaps: list[float] = []
    for sid in ids:
        slab = slab_box[sid]
        below = [beam for beam, relation in by_slab[sid] if relation == "below"]
        beam_ids.update(beam.id for beam in below)
        top_abs = max(beam.z1 for beam in below)                 # いちばん高い梁の天端に載せる
        gaps.extend(slab.z0 - beam.z1 for beam in below)
        own = elevation.get(slab.floor_id, 0.0)
        member = by_id.get(sid) or {}
        plan.append({"id": sid, "name": _norm(member.get("name")), "floor_id": slab.floor_id,
                     "from_m": round(slab.z1 - own, 4), "to_m": round(top_abs - own, 4),
                     "beam_tops": sorted({round(beam.z1 - own, 4) for beam in below})})
    near_floating.update(beam_ids)
    boundary = sorted({slab.id for bid in beam_ids for slab, relation in by_beam.get(bid) or []
                       if relation == "below" and slab.id not in floating})
    targets: dict[float, int] = {}
    for item in plan:
        targets[item["to_m"]] = targets.get(item["to_m"], 0) + 1
    target_text = "・".join(f"{level_text(floor, value)} {count} 枚" for value, count in sorted(targets.items(), reverse=True))
    mixed = [item for item in plan if len(item["beam_tops"]) > 1]
    for item in plan:
        item["because"] = f"床板の天端の質問の答え「梁の天端に合わせて下げる」（{level_text(floor, item['to_m'])}）"
        item["rule"] = level_text(floor, item["to_m"])
        item.pop("beam_tops")
    beams = [by_id.get(bid) or {"type": "GIR"} for bid in sorted(beam_ids)]
    slabs = [by_id.get(sid) or {"type": "SLB"} for sid in ids]
    froms = sorted({item["from_m"] for item in plan})
    details = [f"梁がすべて下に離れた床板 {len(ids)} 枚（{_symbols(slabs)}）: 天端 "
               f"{'・'.join(level_text(floor, value) for value in froms[:3])} → 梁の天端 {target_text}",
               f"下に離れた梁 {len(beam_ids)} 本（{_symbols(beams)}）・離れ {min(gaps):.2f}〜{max(gaps):.2f}m"]
    if boundary:
        details.append(f"区画の境の床板 {len(boundary)} 枚（ほかの梁が受けている。下げない）: "
                       f"{_symbols([by_id.get(sid) or {'type': 'SLB'} for sid in boundary])}")
    if mixed:
        details.append(f"まわりの梁の天端が 2 通り以上ある床板 {len(mixed)} 枚（いちばん高い梁に合わせる。違えば「その他の値」）")
    location = {"floor_id": floor_id, "floor": floor.get("name"),
                "x": [round(min(slab_box[s].x0 for s in ids), 3), round(max(slab_box[s].x1 for s in ids), 3)],
                "y": [round(min(slab_box[s].y0 for s in ids), 3), round(max(slab_box[s].y1 for s in ids), 3)]}
    plan.sort(key=lambda item: item["id"])
    return Suspicion(
        key=f"{KIND}:fix:{floor_id}:{ids[0]}", kind=KIND,
        title=f"梁と床板が上下に離れた区画（{floor.get('name') or '階'}・床板 {len(ids)} 枚）",
        location=location,
        evidence=f"床板 {len(ids)} 枚の下の梁が、すべて床板の下端より下にある（梁の天端だけが下がり、床板が元の高さで"
                 f"浮いている）。このままでは床板の底と梁の側面を数えすぎることがある。" + " ／ ".join(details[:2]),
        low_m2=None, high_m2=None, handling="ask",
        question="この区画の床板も下がりますか。図面の床板の天端（網掛けの凡例・「スラブ天端」の注記）を見て選んでください。"
                 "下げると床板の高さが変わり、要再計算になります（読取確認で確かめ直す印が付きます。直した記録から取り消せます）",
        options=(Option("fix", f"梁の天端に合わせて下げる（{target_text}）", resolves=False),
                 Option("fix_value", "その他の値（天端を入れて直す）", resolves=False),
                 Option("as_is", "このまま（床板は下がらない）", resolves=True)),
        recommended=None, details=tuple(details), convention=CONVENTION,
        fix={"count": len(plan), "members": plan, "value": True},
        fingerprint=fingerprint_of([KIND, "fix", [(p["id"], p["from_m"], p["to_m"]) for p in plan], boundary,
                                    sorted(beam_ids)]))


def _lonely_suspicion(floor_id: str, ids: list[str], by_beam, beam_box: dict[str, Box], by_id: dict[str, dict],
                      floor_by_id: dict[str, dict], elevation: dict[str, float]) -> Suspicion:
    floor = floor_by_id.get(floor_id) or {}
    own = elevation.get(floor_id, 0.0)
    beams = [by_id.get(bid) or {"type": "GIR"} for bid in ids]
    lines = []
    for bid in ids[:MAX_LISTED]:
        member = by_id.get(bid) or {}
        slabs = [slab for slab, _r in by_beam[bid]]
        nearest = min(slab.z0 for slab in slabs)     # いちばん近い（低い）床板の下端
        lines.append(f"{_norm(member.get('name')) or TYPE_LABELS.get(str(member.get('type')), '梁')}: 天端 "
                     f"{level_text(floor, beam_box[bid].z1 - own)}・上の床板の下端 {level_text(floor, nearest - own)}"
                     f"（床板 {len(slabs)} 枚）")
    if len(ids) > MAX_LISTED:
        lines.append(f"ほか {len(ids) - MAX_LISTED} 本")
    return Suspicion(
        key=f"{KIND}:ask:{floor_id}", kind=KIND,
        title=f"床板を受けていない梁 {len(ids)} 本（{floor.get('name') or '階'}）",
        location={"floor_id": floor_id, "floor": floor.get("name")},
        evidence=f"平面で重なる床板のすべてより下にある梁 {len(ids)} 本（{_symbols(beams)}）。床板はほかの梁が受けている。"
                 "梁の天端が違うか、床板に開口・段差があるかを確かめてください",
        low_m2=None, high_m2=None, handling="ask",
        question="読取確認で梁の天端と上の床板を確かめてください。図面どおりなら「このまま」を選んでください",
        options=(Option("review", "読取確認で確かめる", resolves=False),
                 Option("as_is", "このまま（図面どおり）", resolves=True)),
        recommended="review", details=tuple(lines), convention=CONVENTION,
        fingerprint=fingerprint_of([KIND, "ask", ids, [round(beam_box[bid].z1, 4) for bid in ids],
                                    [sorted(s.id for s, _r in by_beam[bid]) for bid in ids]]))
