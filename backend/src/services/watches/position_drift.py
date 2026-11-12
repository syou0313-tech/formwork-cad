"""位置のずれの見張り（計画の追記 9 の段 3・2026-11-12）。

AI が読んだ位置が少しだけずれると、本当は接している部材の面と面の間にすき間ができ、接続として引かれずに
両方の面が型枠に数えられる（台帳 5: 岐阜で 0.5mm のずれから 5 部材の型枠を 2 回数えた）。計算は面を
CONTACT_PROBE_M（0.25mm）押し出して接続を測るので、それより狭いすき間は接続として扱われる。
この見張りは、それより広く 2mm 以下のすき間で向き合う部材の組を数え、向き合う面の面積（2 回数える恐れのある量）を
根拠に出す。数量の不足ではないので、見込みの幅は出さない（知らせるだけ）。
"""
from __future__ import annotations

from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box

KIND = "position_drift"
LABEL = "位置のずれ"
MIN_FACE_M = 0.01      # 向き合う面とみなす、ほかの 2 つの向きの重なりの最小（1cm）
MAX_LISTED = 10


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    """区間の重なりの長さ（負はすき間の幅）"""
    return min(a1, b1) - max(a0, b0)


def drifted_pairs(boxes: list[Box], probe: float, limit: float) -> list[dict]:
    """probe より広く limit 以下のすき間で向き合う部材の組（1 つの向きだけがすき間で、ほかの 2 つの向きは重なる）。

    平面の外接の箱を limit だけ広げた木（STRtree）で近い組だけを取り出す（2,000 部材でも 1 秒かからない）
    """
    from shapely import STRtree, box as shape_box

    if len(boxes) < 2:
        return []
    tree = STRtree([shape_box(b.x0 - limit, b.y0 - limit, b.x1 + limit, b.y1 + limit) for b in boxes])
    left, right = tree.query([shape_box(b.x0, b.y0, b.x1, b.y1) for b in boxes], predicate="intersects")
    pairs = []
    for i, j in zip(left.tolist(), right.tolist()):
        if i >= j:
            continue
        a, b = boxes[i], boxes[j]
        spans = (_overlap(a.x0, a.x1, b.x0, b.x1), _overlap(a.y0, a.y1, b.y0, b.y1),
                 _overlap(a.z0, a.z1, b.z0, b.z1))
        gaps = [axis for axis, value in enumerate(spans) if -limit <= value < -probe]
        faces = [value for value in spans if value >= MIN_FACE_M]
        if len(gaps) == 1 and len(faces) == 2:
            pairs.append(dict(a=a, b=b, axis="xyz"[gaps[0]], gap=-spans[gaps[0]], face=faces[0] * faces[1]))
    return pairs


def position_drift(boxes: list[Box], members: list[dict], thresholds: dict[str, float],
                   probe: float) -> tuple[list[Suspicion], list[dict]]:
    names = {str(m.get("id")): str(m.get("name") or m.get("type") or "") for m in members}
    limit = thresholds["drift_max_m"]
    if limit <= probe:
        # 人が区切りの値を計算の接続の幅以下にした時は、見つけようがない。「問題なし」と見せない
        return [], [dict(watch=KIND, label=LABEL, target="部材の組", result="skipped",
                         detail=f"区切りの値（{limit * 1000:.2f}mm）が計算の接続の幅（{probe * 1000:.2f}mm）以下なので比べない")]
    pairs = drifted_pairs(boxes, probe, limit)
    if not pairs:
        return [], [dict(watch=KIND, label=LABEL, target="部材の組", result="ok",
                         detail=f"{probe * 1000:.2f}mm より広く {limit * 1000:.0f}mm 以下のすき間で向き合う組は無い")]
    face = sum(p["face"] for p in pairs)
    listed = "・".join(f"{names.get(p['a'].id, '')}と{names.get(p['b'].id, '')}（{p['gap'] * 1000:.1f}mm）"
                       for p in sorted(pairs, key=lambda p: -p["face"])[:MAX_LISTED])
    more = f" ほか {len(pairs) - MAX_LISTED} 組" if len(pairs) > MAX_LISTED else ""
    suspicion = Suspicion(
        key=KIND, kind=KIND, title=f"位置が少しだけずれた部材の組 {len(pairs)} 組",
        location={}, evidence=(f"{probe * 1000:.2f}mm より広く {limit * 1000:.0f}mm 以下のすき間で向き合う部材の組が {len(pairs)} 組"
                               f"（向き合う面 約 {face:,.1f}㎡。接していれば引かれる面が、両方とも型枠に数えられている恐れ）: "
                               f"{listed}{more}"),
        low_m2=None, high_m2=None, handling="notify",
        question="読取確認で、図面の通り芯と部材の位置を確かめてください（AI の読んだ位置が少しずれていることがあります）",
        options=(Option("as_is", "このままでよい（図面でもすき間がある）", resolves=True,
                        condition=f"位置の {limit * 1000:.0f}mm 以下のすき間 {len(pairs)} 組（向き合う面 約 {face:,.1f}㎡）は、"
                                  "読取の位置のままで数えた"),
                 Option("fix", "読取確認で位置を直す", resolves=False)),
        recommended="as_is",
        # 組の中の順は部材の読み出しの順で変わるので、組ごとに並べてから指紋にする（答えが黙って古くならない）
        fingerprint=fingerprint_of([KIND, sorted(tuple(sorted((p["a"].id, p["b"].id))) for p in pairs)]))
    return [suspicion], [dict(watch=KIND, label=LABEL, target="部材の組", result="suspect",
                              detail=f"{len(pairs)} 組・向き合う面 約 {face:,.1f}㎡")]
