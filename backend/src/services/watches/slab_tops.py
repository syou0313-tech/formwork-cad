"""梁と床板の上下の見張り（2026-11-13・反省の台帳 12）。

梁の天端が、平面で重なる床板の下端より下に離れている所を疑いにする（梁の天端を直した後に限らない）。
疑いには、下に離れた梁に載る床板をすべて出し、内訳を「梁がすべて下の床板 N 枚／一部の梁だけ下の床板 M 枚」で見せる
（つながった床板＝区画ごとに 1 つの質問。2026-11-13 壁打ちの決め）。

- 答え: 「梁がすべて下の床板だけ、梁の天端に合わせて下げる（N 枚）」「その他の値（N 枚の天端を入れて直す）」「このまま」。
  推奨は付けない（床板の天端は図面の網掛けの凡例で描かれ、文字で読めない＝人が図面を見て決める。描き方の知識 18）。
  直すのは答えた時だけ（見張りの「直す」→ 部材の更新の決まった道。取り消せる。watches/fixes.py・api/watch.py）
- 一部の梁だけ下の床板は、まとめて直さない（梁の形だけでは下がるかが決まらない。岐阜の 2 階で、下がった梁の割合で
  分けると外れる床板が出た）。読取確認で 1 枚ずつ直すか「このまま」と答えるまで、疑いに残す（黙って消さない）。
  直した床板は、梁と離れなくなるので疑いから外れる
- 梁がすべて下の床板が無い区画は、聞くだけ（読取確認か「このまま」）
- 梁の天端の「直す」が床板と離れる梁を作る時は、その数を梁の天端の疑いに出す（`after_moves`・beam_tops が使う）

見張りは数量の列を書き換えない。AI を使わない。立体の箱でなく部材の入力（中心・寸法）の箱で比べる（直した直後は、
立体が作り直しの前のことがある）。網掛けの凡例を読むのは次の段（1 階の床の段・壁打ちの決め）。
2026-11-13 岐阜薬科大学: 2 階伏図の【 】の梁（2FL-500）を直した後、上の床板（凡例の実線の斜線＝2FL-500）が
2FL-10 のままで、床板の底 +108.73㎡・梁の側面 約 71㎡ を数えすぎた（反省の台帳 12）。
"""
from __future__ import annotations

import unicodedata
from typing import Any

from .core import Option, Suspicion, fingerprint_of
from .expected_items import WALL_TYPES
from .floor_coverage import BEAM_TYPES, FORMWORK_SLAB_TYPES, Box

KIND = "slab_tops"
CONVENTION = 18   # 描き方の知識の番号（床板の天端は網掛けの凡例で描かれ、文字で読めない）
LABEL = "梁と床板の上下"
SLAB_TYPES = FORMWORK_SLAB_TYPES     # 底面が型枠になる床板（土間は地面が受けるので見ない）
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


def wall_supported(slabs: list[Box], walls: list[Box]) -> set[str]:
    """壁が受けている床板（壁の上端が床板の下端に届く）。壁の構造では、梁が 1 本下にあっても床板は浮いていない"""
    supported: set[str] = set()
    if not walls:
        return supported
    _by_slab, by_wall = relations(slabs, walls)
    wall_box = {w.id: w for w in walls}
    for wid, items in by_wall.items():
        # 下から届く壁だけ（上端が床板の天端より上へ出ない。上の階の床板の上に立つ壁は、床板を下から受けない）
        supported.update(slab.id for slab, relation in items
                         if relation == "contact" and wall_box[wid].z1 <= slab.z1 + GAP_TOLERANCE_M)
    return supported


def _split(by_slab: dict[str, list[tuple[Box, str]]], supported: set[str]) -> tuple[set[str], set[str]]:
    """(下に離れた梁に載る床板, そのうち梁がすべて下で壁も受けていない床板)"""
    touched = {sid for sid, items in by_slab.items() if any(relation == "below" for _b, relation in items)}
    floating = {sid for sid in touched if sid not in supported
                and all(relation == "below" for _b, relation in by_slab[sid])}
    return touched, floating


def after_moves(boxes: list[Box], moves: dict[str, float]) -> dict[str, int]:
    """梁の天端を動かした後（moves: 梁の id → 新しい天端の絶対の高さ）に、新しく床板と上下に離れる梁の数と、
    新しく離れた梁に載る床板・梁がすべて下になる床板の数"""
    slabs = [b for b in boxes if b.type in SLAB_TYPES]
    beams = [b for b in boxes if b.type in BEAM_TYPES]
    supported = wall_supported(slabs, [b for b in boxes if b.type in WALL_TYPES])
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
    touched_before, floating_before = _split(before_slab, supported)
    touched_after, floating_after = _split(after_slab, supported)
    separated = {bid for bid in moves
                 if {s.id for s, r in after_beam.get(bid) or [] if r == "below"}
                 - {s.id for s, r in before_beam.get(bid) or [] if r == "below"}}
    return {"separated_beams": len(separated), "touched_slabs": len(touched_after - touched_before),
            "floating_slabs": len(floating_after - floating_before)}


def _gap_text(gaps: list[float]) -> str:
    """離れの幅（同じ値なら 1 つ「0.35m」・違えば「0.10〜0.35m」）"""
    low, high = f"{min(gaps):.2f}", f"{max(gaps):.2f}"
    return f"{low}m" if low == high else f"{low}〜{high}m"


def _symbols(items: list[dict]) -> str:
    counts: dict[str, int] = {}
    for member in items:
        name = _norm(member.get("name")) or TYPE_LABELS.get(str(member.get("type")), "部材")
        counts[name] = counts.get(name, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    text = "・".join(f"{name} {count}" for name, count in ordered[:MAX_LISTED])
    return text + (f" ほか {len(ordered) - MAX_LISTED} 種類" if len(ordered) > MAX_LISTED else "")


def slab_tops(boxes: list[Box], members: list[dict], floors: list[dict],
              answered_by_legend: set[str] | None = None) -> tuple[list[Suspicion], list[dict]]:
    """梁と床板が上下に離れた区画の疑い（梁がすべて下の床板は直せる・一部の梁だけ下の床板は 1 枚ずつ）と確かめた項目。
    answered_by_legend: 凡例が答えを持つ床板（図面の凡例で天端が決まる。床板の天端の凡例の見張りが聞く）は外す"""
    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    by_id = {str(m["id"]): m for m in members}
    floor_by_id = {str(f["id"]): f for f in floors}
    elevation = {str(f["id"]): round(float(f.get("elevation") or 0.0), 3) for f in floors}
    slabs = [b for b in boxes if b.type in SLAB_TYPES and b.id not in (answered_by_legend or set())]
    beams = [b for b in boxes if b.type in BEAM_TYPES]
    if not slabs or not beams:
        checks.append(dict(watch=KIND, label=LABEL, target="案件全体", result="skipped",
                           detail="床板か梁が無い（梁と床板の上下を比べられない）"))
        return suspicions, checks
    by_slab, _by_beam = relations(slabs, beams)
    touched, floating = _split(by_slab, wall_supported(slabs, [b for b in boxes if b.type in WALL_TYPES]))
    slab_box = {s.id: s for s in slabs}

    # 区画: 下に離れた梁に載る床板を、その梁と、接し合う下に離れた梁のつながりでまとめる
    # （梁がすべて下の床板を下げた後も、まわりに残る一部の梁だけ下の床板が 1 つの質問に残るように）
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    below_beams: dict[str, Box] = {}
    for sid in touched:
        for beam, relation in by_slab[sid]:
            if relation == "below":
                below_beams[beam.id] = beam
                union("s:" + sid, "b:" + beam.id)
    ordered = sorted(below_beams.values(), key=lambda b: b.id)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            # 平面で接し、上下にも重なる梁どうし（ほかの階の同じ位置の梁はつながない）
            if min(a.x1, b.x1) - max(a.x0, b.x0) >= -EDGE_TOLERANCE_M \
                    and min(a.y1, b.y1) - max(a.y0, b.y0) >= -EDGE_TOLERANCE_M \
                    and min(a.z1, b.z1) - max(a.z0, b.z0) >= -EDGE_TOLERANCE_M:
                union("b:" + a.id, "b:" + b.id)
    # 区画は床板の階ごと（同じ高さに別の階の記録の床板があっても、階の高さの基準を混ぜない）
    regions: dict[tuple[str, str], list[str]] = {}
    for sid in sorted(touched):
        regions.setdefault((find("s:" + sid), slab_box[sid].floor_id), []).append(sid)
    for _root, ids in sorted(regions.items()):
        suspicions.append(_region_suspicion(ids, by_slab, floating, slab_box, by_id, floor_by_id, elevation))

    for floor_id in sorted({s.floor_id for s in slabs}):
        floor = floor_by_id.get(floor_id) or {}
        own = [s for s in slabs if s.floor_id == floor_id]
        hit = sum(1 for s in own if s.id in touched)
        full = sum(1 for s in own if s.id in floating)
        related = sum(1 for s in own if by_slab[s.id])
        checks.append(dict(
            watch=KIND, label=LABEL, target=str(floor.get("name") or "階"), result="suspect" if hit else "ok",
            detail=f"床板 {len(own)} 枚（梁と重なる {related} 枚）"
                   + (f"・下に離れた梁に載る床板 {hit} 枚（梁がすべて下 {full} 枚・一部の梁だけ下 {hit - full} 枚）"
                      if hit else "・梁の天端と床板の下端が離れた所は無い")))
    return suspicions, checks


def _region_suspicion(ids: list[str], by_slab, floating: set[str], slab_box: dict[str, Box], by_id: dict[str, dict],
                      floor_by_id: dict[str, dict], elevation: dict[str, float]) -> Suspicion:
    floor_id = slab_box[ids[0]].floor_id
    floor = floor_by_id.get(floor_id) or {}
    own = elevation.get(floor_id, 0.0)
    full = [sid for sid in ids if sid in floating]
    some = [sid for sid in ids if sid not in floating]
    below_beams: dict[str, Box] = {}
    gaps: list[float] = []
    plan: list[dict] = []
    for sid in ids:
        slab = slab_box[sid]
        below = [beam for beam, relation in by_slab[sid] if relation == "below"]
        below_beams.update({beam.id: beam for beam in below})
        gaps.extend(slab.z0 - beam.z1 for beam in below)
        if sid in floating:
            top_abs = max(beam.z1 for beam in below)                 # いちばん高い梁の天端に載せる
            member = by_id.get(sid) or {}
            plan.append({"id": sid, "name": _norm(member.get("name")), "floor_id": slab.floor_id,
                         "from_m": round(slab.z1 - own, 4), "to_m": round(top_abs - own, 4),
                         "beam_tops": sorted({round(beam.z1 - own, 4) for beam in below})})
    targets: dict[float, int] = {}
    for item in plan:
        targets[item["to_m"]] = targets.get(item["to_m"], 0) + 1
    target_text = "・".join(f"{level_text(floor, value)} {count} 枚" for value, count in sorted(targets.items(), reverse=True))
    mixed = [item for item in plan if len(item["beam_tops"]) > 1]
    for item in plan:
        item["because"] = f"床板の天端の質問の答え「梁の天端に合わせて下げる」（{level_text(floor, item['to_m'])}）"
        item["rule"] = level_text(floor, item["to_m"])
        item.pop("beam_tops")
    plan.sort(key=lambda item: item["id"])

    def members_of(sids):
        return [by_id.get(sid) or {"type": "SLB"} for sid in sids]

    details = []
    if full:
        froms = sorted({item["from_m"] for item in plan})
        details.append(f"梁がすべて下の床板 {len(full)} 枚（{_symbols(members_of(full))}）: 天端 "
                       f"{'・'.join(level_text(floor, value) for value in froms[:3])} → 梁の天端 {target_text}")
    if some:
        details.append(f"一部の梁だけ下の床板 {len(some)} 枚（{_symbols(members_of(some))}）: 下がるかは図面の床板の天端で"
                       "決まる。読取確認で 1 枚ずつ直すか、図面どおりなら「このまま」")
    details.append(f"下に離れた梁 {len(below_beams)} 本（{_symbols([by_id.get(bid) or {'type': 'GIR'} for bid in sorted(below_beams)])}）"
                   f"・離れ {_gap_text(gaps)}")
    if mixed:
        details.append(f"まわりの梁の天端が 2 通り以上ある床板 {len(mixed)} 枚（いちばん高い梁に合わせる。低い梁とは離れたままなので、"
                       "直した後も「一部の梁だけ下」として残る。違えば「その他の値」か読取確認で）")
    location = {"floor_id": floor_id, "floor": floor.get("name"),
                "x": [round(min(slab_box[s].x0 for s in ids), 3), round(max(slab_box[s].x1 for s in ids), 3)],
                "y": [round(min(slab_box[s].y0 for s in ids), 3), round(max(slab_box[s].y1 for s in ids), 3)]}
    common: dict[str, Any] = dict(kind=KIND, title=f"梁と床板が上下に離れた区画（{floor.get('name') or '階'}・床板 {len(ids)} 枚）",
                  location=location, low_m2=None, high_m2=None, handling="ask", recommended=None,
                  details=tuple(details), convention=CONVENTION,
                  evidence=f"床板 {len(ids)} 枚が、床板の下端より下に離れた梁に載っている（梁がすべて下 {len(full)} 枚・"
                           f"一部の梁だけ下 {len(some)} 枚）。床板も下がる図面なら、床板の底と梁の側面を数えすぎる。"
                           + " ／ ".join(details[:2]),
                  fingerprint=fingerprint_of([KIND, [(p["id"], p["from_m"], p["to_m"]) for p in plan],
                                              [(sid, round(slab_box[sid].z1 - own, 4)) for sid in some],
                                              sorted((bid, round(beam.z1 - own, 4)) for bid, beam in below_beams.items())]))
    # 鍵は下に離れた梁で決める（一部の梁だけ下の床板を 1 枚ずつ直しても、残る梁が同じなら同じ鍵＝答えが「古い」になる）
    key = f"{KIND}:region:{floor_id}:{min(below_beams)}"
    if full:
        return Suspicion(
            key=key,
            question="この区画の床板も下がりますか。図面の床板の天端（網掛けの凡例・「スラブ天端」の注記）を見て選んでください。"
                     "「下げる」は梁がすべて下の床板だけを直します（読取確認で入れた天端も書き換えます。直した記録から"
                     "取り消せます）。一部の梁だけ下の床板は、読取確認で 1 枚ずつ直してください（直した床板は疑いから外れます）",
            options=(Option("fix", f"梁がすべて下の床板だけ、梁の天端に合わせて下げる（{target_text}）", resolves=False),
                     Option("fix_value", f"その他の値（梁がすべて下の床板 {len(full)} 枚の天端を入れて直す）", resolves=False),
                     Option("as_is", "このまま（床板は下がらない）", resolves=True)),
            fix={"count": len(plan), "members": plan, "value": True, "floor": floor.get("name")}, **common)
    return Suspicion(
        key=key,
        question="一部の梁だけが下に離れた床板です。図面の床板の天端を見て、下がる床板は読取確認で 1 枚ずつ直してください"
                 "（直した床板は疑いから外れます）。図面どおりなら「このまま」を選んでください",
        options=(Option("review", "読取確認で 1 枚ずつ直す", resolves=False),
                 Option("as_is", "このまま（図面どおり）", resolves=True)),
        **common)
