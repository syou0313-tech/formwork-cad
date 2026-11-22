"""吹抜を覆う床板の見張り（2026-11-22・優先表 C5・条件 1）。AI を使わない（費用 0）。数量の列は書き換えない。

伏図の頁の「吹抜」の文字（図面の文字の記録の floor_cues の void）が、その階の床板の外形の内側にある時は、床板の形が
吹抜まで広がって読まれた恐れがある（吹抜に床板は無い）。階ごとに 1 つの質問にし、該当する床板と文字の数を示す。

- 文字の位置は、床の候補の見張りと同じ変換（その頁の梁の符号の文字と梁の平面の位置で求めた 1 次の変換・
  `floor_fill.floor_cue_points`）で平面へ戻す。変換が取れない頁に「吹抜」がある時は、確かめた項目に「位置を取れない」と残す。
- 床板の縁から ``INSET_M`` より内側にある文字だけを数える（縁の上の文字は隣の吹抜を指す書き方がある）。
- 吹抜の範囲（対角線の×）は読まないので、正しい床板の形は作らない。直すのは人（読取確認で床板の範囲を直す）。
  答え「直す」は片付けない（床板が文字を覆わなくなるまで残る）。「図面のとおり」は片付ける。
- 数えすぎの恐れの側: 下限 0〜上限は該当する床板の平面の面積（底の型枠。吹抜の分だけ多い恐れ）。不足の側は持たない。
岐阜の 3 階: AI が読んだ床板 S15A 1 枚（25.2m × 23.0m・型枠 536㎡）が、3〜4 階の吹抜（XA8〜XA5・YA5〜YA3）を覆っていた。
"""
from __future__ import annotations


from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box
from .floor_fill import _floor_pages, floor_cue_points

KIND = "void_slab"
LABEL = "吹抜を覆う床板"
SLAB_TYPES = ("SLB", "SLA")
VOID = "void"
INSET_M = 0.3    # 文字の中心が床板の縁からこれより内側にある時だけ「覆う」とする（m）


def void_slabs(members: list[dict], floors: list[dict], boxes: list[Box], records: dict[str, dict]
               ) -> tuple[list[Suspicion], list[dict]]:
    """階ごとの「吹抜を覆う床板」の質問と、確かめた項目"""
    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    names = {str(m.get("id")): str(m.get("name") or "") for m in members}
    for floor in sorted(floors, key=lambda f: float(f.get("elevation") or 0.0)):
        floor_id = str(floor["id"])
        floor_name = str(floor.get("name") or "階")
        slabs = [b for b in boxes if b.type in SLAB_TYPES and b.floor_id == floor_id]
        if not slabs:
            continue
        pages = _floor_pages(members, records, {floor_id})
        if not pages:
            continue
        page_fits, cue_points, _unplaced = floor_cue_points(members, pages)
        voids = [(x, y) for key, x, y in cue_points if key == VOID]
        unplaced = [page for page, entry, coef in page_fits if coef is None
                    and any(isinstance(m, list) and len(m) == 3 and m[0] == VOID for m in entry.get("floor_cues") or [])]
        page_text = "・".join(str(page) for _drawing, page, _entry in pages)
        if not voids and not unplaced:
            continue
        hits = []
        for slab in sorted(slabs, key=lambda b: (b.y0, b.x0, b.id)):
            inside = [(x, y) for x, y in voids if slab.x0 + INSET_M < x < slab.x1 - INSET_M
                      and slab.y0 + INSET_M < y < slab.y1 - INSET_M]
            if inside:
                hits.append((slab, inside))
        target = f"{floor_name}（{page_text} 頁）"
        unplaced_text = (f"・「吹抜」の位置を取れない頁 {'・'.join(str(p) for p in unplaced)}（梁の符号の文字で頁を合わせられない）"
                         if unplaced else "")
        if not hits:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped" if unplaced and not voids else "ok",
                               detail=f"「吹抜」の文字 {len(voids)} か所は、どの床板の中にも無い" + unplaced_text))
            continue
        area = sum((s.x1 - s.x0) * (s.y1 - s.y0) for s, _ in hits)
        details = tuple(f"{names.get(s.id) or s.type}（{s.x1 - s.x0:.2f}m × {s.y1 - s.y0:.2f}m・平面 {(s.x1 - s.x0) * (s.y1 - s.y0):,.1f}㎡・"
                        f"中心 x {(s.x0 + s.x1) / 2:.2f} y {(s.y0 + s.y1) / 2:.2f}）の中に「吹抜」{len(inside)} か所"
                        for s, inside in hits)
        key = f"{KIND}:{floor_id}"
        suspicions.append(Suspicion(
            key=key, kind=KIND, title=f"吹抜を覆う床板（{floor_name}・{len(hits)} 枚・平面 {area:,.0f}㎡）",
            location={"floors": [floor_name], "floor_id": floor_id, "level_m": float(floor.get("elevation") or 0.0),
                      "pages": [[drawing, page] for drawing, page, _entry in pages]},
            evidence=(f"{floor_name} の伏図（{page_text} 頁）の「吹抜」の文字が、床板 {len(hits)} 枚の内側にあります。吹抜に床板は"
                      "無いので、床板の範囲が吹抜まで広がって読まれた恐れがあります（答えるまでは、その床板の底を全部型枠に"
                      "数えています）。図面の吹抜の範囲（対角線の×）と床板の範囲を確かめてください。"),
            low_m2=None, high_m2=None, handling="ask",
            over_low_m2=0.0, over_high_m2=round(area, 1), over_note="吹抜を覆う床板の底（吹抜の範囲の分だけ多い恐れ）",
            question=("床板の範囲は図面のとおりですか。直す時は、読取確認で床板の範囲を吹抜の外に直してください"
                      "（直して床板が「吹抜」の文字を覆わなくなると、この質問は消えます）"),
            options=(Option("fix_shape", "床板の範囲を直す（読取確認で・吹抜を除く）", resolves=False),
                     Option("as_is", "図面のとおり（文字は床板の外の吹抜を指す・床板はこのまま）", resolves=True)),
            recommended=None, details=details,
            fingerprint=fingerprint_of([KIND, floor_id, [(s.id, round(s.x0, 2), round(s.y0, 2), round(s.x1, 2),
                                                         round(s.y1, 2), len(inside)) for s, inside in hits]])))
        checks.append(dict(watch=KIND, label=LABEL, target=target, result="suspect",
                           detail=f"「吹抜」の文字 {len(voids)} か所のうち、床板の内側 "
                                  f"{sum(len(i) for _, i in hits)} か所（床板 {len(hits)} 枚・平面 {area:,.1f}㎡）"
                                  + unplaced_text))
    return suspicions, checks
