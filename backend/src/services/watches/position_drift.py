"""位置のずれの見張り（計画の追記 9 の段 3・2026-11-12。追記 10 で見る幅を変えた・2026-11-13）。

AI が読んだ位置が少しだけずれると、本当は接している部材の面と面の間にすき間ができる。計算（幾何 B）は、面の外側
CONTACT_REACH_M（2.25mm）までに相手がいれば接している（2mm 以下のすき間は読取の誤差・calculation_constants.CONTACT_GAP_M）
として数えるので、2mm 以下のすき間は疑いにしない。計算の根拠に「すき間を接続とみなした」の印（gap_mm）が残り、その数を
確かめた項目に出す（gap_contacts_check）。
この見張りは、それより広く drift_max_m（既定 10mm）以下のすき間で向き合う組を数える（計算は接続にしない。図面で接して
いるなら読取確認で位置を直す）。建物で意図して空けるすき間（構造スリット・エキスパンションジョイント）は 20mm 以上。
向き合う面の面積は根拠にも見込みにも使わない（台帳 10: 「向き合う面 約 117㎡」と出したが、接続として引かれるのは梁の端
などの一部で、効き目は 7.12㎡ だった）。数量の不足ではないので、見込みの幅は出さない（知らせるだけ）。
箱は、立体と同じ 0.5mm の格子にそろえてから比べる（計算が見るすき間と同じにする。そろえないと、読取で 0.2mm の
すき間が立体では 0.5mm になる組や、2.2mm が 2.0mm になる組を取り違える・台帳 10）。
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box

KIND = "position_drift"
LABEL = "位置のずれ"
MIN_FACE_M = 0.01      # 向き合う面とみなす、ほかの 2 つの向きの重なりの最小（1cm）
GRID_M = 0.0005        # 立体の座標の格子（spatial_queries.generated_solid_sql と同じ）
MAX_LISTED = 10
_GRID = Decimal("0.0005")
_MM = Decimal("0.001")


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    """区間の重なりの長さ（負はすき間の幅）"""
    return min(a1, b1) - max(a0, b0)


def _grid(value: float) -> float:
    """0.5mm の格子へ（PostGIS の ST_SnapToGrid と同じ、偶数への丸め）。4 桁で書き直す（立体の ST_AsText と同じ）"""
    return round(round(value / GRID_M) * GRID_M, 4)


def _decimal(value) -> Decimal:
    # PostgreSQL の float8 → numeric と同じく、いちばん短い 10 進の書き方から作る
    return Decimal(repr(float(value or 0.0)))


def _round(value: Decimal, quantum: Decimal) -> Decimal:
    """numeric の ROUND と同じ（0 から遠い方へ四捨五入）"""
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def snapped(box: Box, member: dict | None = None, elevation=None) -> tuple[float, ...]:
    """立体と同じ丸めの外形（x0, x1, y0, y1, z0, z1）。spatial_queries の GENERATE_POLYGONS と generated_solid_sql:
    平面は「中心 ± 1mm に丸めた寸法の半分」を 0.5mm の格子へ、高さは「中心を 0.5mm の格子へ（四捨五入）＋階の高さ（1mm）
    − 1mm に丸めた高さの半分」から 1mm に丸めた高さだけ上。部材の行が無い時は箱の端をそのまま格子へそろえる。
    寸法が mm の端数を持つ部材（例 5.3995m）は、立体と同じく丸めた形で比べる（2026-11-13 の試験で分かった）"""
    if member is None:
        return tuple(_grid(v) for v in (box.x0, box.x1, box.y0, box.y1, box.z0, box.z1))
    x, y = float(member.get("pos_x") or 0.0), float(member.get("pos_y") or 0.0)
    width, depth = float(_round(_decimal(member.get("width")), _MM)), float(_round(_decimal(member.get("depth")), _MM))
    height = max(_round(_decimal(member.get("height")), _MM), _MM)
    if elevation is None:
        elevation = (box.z0 + box.z1) / 2 - float(member.get("pos_z") or 0.0)
    bottom = (_round(_decimal(member.get("pos_z")) / _GRID, Decimal(1)) * _GRID
              + _round(_decimal(elevation), _MM) - height / 2)
    return (_grid(x - width / 2), _grid(x + width / 2), _grid(y - depth / 2), _grid(y + depth / 2),
            round(float(bottom), 4), round(float(bottom + height), 4))


def drifted_pairs(boxes: list[Box], reach: float, limit: float, members: list[dict] | None = None,
                  floors: list[dict] | None = None) -> list[dict]:
    """reach より広く limit 以下のすき間で向き合う部材の組（1 つの向きだけがすき間で、ほかの 2 つの向きは重なる）。
    members・floors があれば、立体と同じ丸めで比べる（snapped）。

    平面の外接の箱を limit だけ広げた木（STRtree）で近い組だけを取り出す（2,000 部材でも 1 秒かからない）
    """
    from shapely import STRtree, box as shape_box

    if len(boxes) < 2:
        return []
    rows = {str(m.get("id")): m for m in members or []}
    elevations = {str(f.get("id")): f.get("elevation") for f in floors or []}
    grid = [snapped(b, rows.get(b.id), elevations.get(b.floor_id) if floors is not None else None) for b in boxes]
    tree = STRtree([shape_box(g[0] - limit, g[2] - limit, g[1] + limit, g[3] + limit) for g in grid])
    left, right = tree.query([shape_box(g[0], g[2], g[1], g[3]) for g in grid], predicate="intersects")
    pairs = []
    for i, j in zip(left.tolist(), right.tolist()):
        if i >= j:
            continue
        a, b = grid[i], grid[j]
        spans = (_overlap(a[0], a[1], b[0], b[1]), _overlap(a[2], a[3], b[2], b[3]), _overlap(a[4], a[5], b[4], b[5]))
        gaps = [axis for axis, value in enumerate(spans) if -limit <= value < -reach]
        faces = [value for value in spans if value >= MIN_FACE_M]
        if len(gaps) == 1 and len(faces) == 2:
            pairs.append(dict(a=boxes[i], b=boxes[j], axis="xyz"[gaps[0]], gap=-spans[gaps[0]]))
    return pairs


def position_drift(boxes: list[Box], members: list[dict], thresholds: dict[str, float],
                   reach: float, floors: list[dict] | None = None) -> tuple[list[Suspicion], list[dict]]:
    """reach: 計算が接しているとみなす届く距離（calculation_constants.CONTACT_REACH_M）。floors: 階の行（高さの丸めに使う）"""
    names = {str(m.get("id")): str(m.get("name") or m.get("type") or "") for m in members}
    limit = thresholds["drift_max_m"]
    if limit <= reach:
        # 人が区切りの値を計算の届く距離以下にした時は、見つけようがない。「問題なし」と見せない
        return [], [dict(watch=KIND, label=LABEL, target="部材の組", result="skipped",
                         detail=f"区切りの値（{limit * 1000:.2f}mm）が計算の届く距離（{reach * 1000:.2f}mm）以下なので比べない")]
    pairs = drifted_pairs(boxes, reach, limit, members, floors)
    if not pairs:
        return [], [dict(watch=KIND, label=LABEL, target="部材の組", result="ok",
                         detail=f"{reach * 1000:.2f}mm より広く {limit * 1000:.0f}mm 以下のすき間で向き合う組は無い")]
    ordered = sorted(pairs, key=lambda p: (p["gap"], names.get(p["a"].id, ""), names.get(p["b"].id, "")))
    listed = "・".join(f"{names.get(p['a'].id, '')}と{names.get(p['b'].id, '')}（{p['gap'] * 1000:.1f}mm）"
                       for p in ordered[:MAX_LISTED])
    more = f" ほか {len(pairs) - MAX_LISTED} 組" if len(pairs) > MAX_LISTED else ""
    low, high = ordered[0]["gap"] * 1000, ordered[-1]["gap"] * 1000
    suspicion = Suspicion(
        key=KIND, kind=KIND, title=f"少しだけ離れて向き合う部材の組 {len(pairs)} 組",
        location={}, evidence=(f"{reach * 1000:.2f}mm より広く {limit * 1000:.0f}mm 以下のすき間（{low:.1f}〜{high:.1f}mm）で"
                               f"向き合う部材の組が {len(pairs)} 組。計算は接していないとして数える"
                               f"（2mm 以下のすき間は読取の誤差として接しているとみなす）: {listed}{more}"),
        low_m2=None, high_m2=None, handling="notify",
        question="図面で接している組なら、読取確認で部材の位置を直してください（AI の読んだ位置がずれていることがあります）",
        # 数え方の知らせは見積の範囲の条件ではないので、帳票の見積条件の文にしない（別紙「見張り」に出る）
        options=(Option("as_is", "このままでよい（図面でも離れている）", resolves=True),
                 Option("fix", "読取確認で位置を直す", resolves=False)),
        recommended="as_is",
        # 組の中の順は部材の読み出しの順で変わるので、組ごとに並べてから指紋にする（答えが黙って古くならない）
        fingerprint=fingerprint_of([KIND, sorted(tuple(sorted((p["a"].id, p["b"].id))) for p in pairs)]))
    return [suspicion], [dict(watch=KIND, label=LABEL, target="部材の組", result="suspect",
                              detail=f"{len(pairs)} 組（すき間 {low:.1f}〜{high:.1f}mm）")]


def gap_contacts_check(reason_marks: dict[str, dict]) -> dict:
    """2mm 以下のすき間を接続とみなした接続の数（計算の根拠の印 gap_mm から。数量は変えない）。
    reason_marks: 部材ごとの最新の幾何の根拠の印 {"gap_marked": すき間の印の版がある, "gap_contacts": 印の数}"""
    base = dict(watch="gap_contacts", label=LABEL, target="2mm 以下のすき間")
    if not reason_marks:
        return dict(base, result="skipped", detail="幾何の計算の根拠が無い（計算の前）")
    unmarked = [mid for mid, mark in reason_marks.items() if not mark.get("gap_marked")]
    if len(unmarked) == len(reason_marks):
        return dict(base, result="skipped", detail="計算がすき間の印を付ける前の版（再計算すると数える）")
    count = sum(int(mark.get("gap_contacts") or 0) for mark in reason_marks.values())
    members = sum(1 for mark in reason_marks.values() if mark.get("gap_contacts"))
    detail = (f"2mm 以下のすき間（AI が読んだ位置の誤差）を接続とみなした接続 {count} 件（{members} 部材）。"
              "計算の根拠に「すき間 ◯mm を接続とみなした」と残る" if count
              else "2mm 以下のすき間で接続とみなした接続は無い")
    if unmarked:
        detail += f"。印の無い前の計算の部材 {len(unmarked)} 個"
    return dict(base, result="ok", detail=detail)
