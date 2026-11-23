"""見張り「高さの無い柱の下の基礎柱」（2026-11-24・決定 16・反省の台帳 46・描き方の知識 51）。

鉄骨造の基礎伏図は、柱の位置に鉄骨の柱の記号（「C1」）と、その下の基礎柱の台（「FP1」・750×750 など）を重ねて描く。
取込の読みは柱を台の寸法・高さ 0 で読み（伏図に柱の高さは書かれない）、高さ 0 の柱は数量に入らない（未計算の候補）。
人が鉄骨の柱として外すと、基準の基礎柱（第4編第1章第2節(2)「基礎柱は、独立基礎上面から基礎梁上面まで」）も一緒に消えた
（照合用の小さな案件で 20 か所・基礎柱 22.75㎡ が印なしで不足）。RC の柱でも、基礎伏図の柱が高さ 0 なら、伏図から分かる
のは基礎柱の区間だけ。

見張り: 高さ 0 の柱のうち、平面で基礎梁に接し、その下に独立基礎が重なる柱を、階ごとに 1 つの問いにする（量は基礎柱の
周長 × 高さ。柱に当たる基礎梁の面が逆に減るので、合計の変わりはこれ以下）。
答え「直す」（推奨）: 見張りの直す口（api/watch.py・部材の更新の決まった道・取り消せる）で、柱の天端を接する基礎梁の
一番高い上面にし、高さを独立基礎の上面までにする（柱の答えの既定「一番高い天端」と同じ）。直した柱は読取確認で確かめ
直す。上に RC の柱が立つなら、読取確認で柱の高さと天端を入れる（答え「RC の柱」は片付けない）。
独立基礎の無い柱（べた基礎・布基礎）は基礎柱の下端が決まらないので直さず、本数を確かめた項目に出す。
見張りは数量の列を書き換えない。顧客・案件の符号や座標に合わせた閾値は持たない（決定 2）。
"""
from __future__ import annotations

from collections import defaultdict
from .core import Option, Suspicion, fingerprint_of

KIND = "column_stubs"
LABEL = "高さの無い柱の下の基礎柱"
KEY_PREFIX = f"{KIND}:"
MAX_LISTED = 8
# 直した基礎柱の帳票の行（部位区分）。既定で基礎部（2026-11-24 翔さん決定 04:1x・問 C-009 の 2）。部材表で地上部へ戻せる
FOUNDATION_LOCATION = "FOUNDATION"
# 高さ 0 の柱（lowest_columns.ZERO_HEIGHT_M と同じ・未計算の候補）
ZERO_HEIGHT_M = 0.0015
REACH_M = 0.00225           # 平面で「接する」幅（calculation_constants.CONTACT_REACH_M と同じ値）
_CITE = "（基準 第4編第1章第2節(2)「基礎柱は、独立基礎上面から基礎梁上面まで」）"


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _rect(member: dict) -> tuple[float, float, float, float] | None:
    w, d = _number(member.get("width")), _number(member.get("depth"))
    x, y = _number(member.get("pos_x")), _number(member.get("pos_y"))
    if not w or not d or w <= 0 or d <= 0 or x is None or y is None:
        return None
    return x - w / 2, x + w / 2, y - d / 2, y + d / 2


def _touches(rect, b, reach: float) -> bool:
    x0, x1, y0, y1 = rect
    return b.x0 <= x1 + reach and b.x1 >= x0 - reach and b.y0 <= y1 + reach and b.y1 >= y0 - reach


def _overlaps(rect, b, reach: float) -> bool:
    x0, x1, y0, y1 = rect
    return min(x1, b.x1) - max(x0, b.x0) > reach and min(y1, b.y1) - max(y0, b.y0) > reach


def _level(value: float) -> str:
    return f"{value * 1000:+.0f}"


def column_stubs(members: list[dict], floors: list[dict], boxes: list, reach: float = REACH_M
                 ) -> tuple[list[Suspicion], list[dict]]:
    """高さ 0 の柱で、基礎梁に接し独立基礎が重なる柱を、階ごとに 1 つの問いにする。→ (疑い, 確かめた項目)"""
    elevation = {str(f["id"]): float(_number(f.get("elevation")) or 0.0) for f in floors}
    names = {str(f["id"]): str(f.get("name") or "階") for f in floors}
    by_id = {str(m.get("id")): m for m in members}

    def kind_of(b) -> dict:
        return by_id.get(b.id) or {}

    beams = [b for b in boxes if b.type == "FGB"
             and (kind_of(b).get("watch_fill") or {}).get("part") != "upstand"]
    footings = [b for b in boxes if b.type == "FND"
                and str(kind_of(b).get("location_type") or "") != "EQUIPMENT_FOUNDATION"]
    stubs = [m for m in members if m.get("type") == "COL" and (_number(m.get("height")) or 0.0) <= ZERO_HEIGHT_M
             and str(m.get("floor_id")) in elevation]
    if not stubs:
        return [], [dict(watch=KIND, label=LABEL, target="案件", result="ok", detail="高さ 0 の柱はありません")]
    by_floor: dict[str, list[tuple[dict, float, float, float]]] = defaultdict(list)
    no_beam: dict[str, int] = defaultdict(int)
    no_footing: dict[str, int] = defaultdict(int)
    locked: dict[str, int] = defaultdict(int)
    for column in sorted(stubs, key=lambda m: (str(m.get("floor_id")), str(m.get("id")))):
        floor_id = str(column.get("floor_id"))
        rect = _rect(column)
        if rect is None:
            no_beam[floor_id] += 1      # 寸法・位置の無い柱は平面で比べられない
            continue
        touching = [b for b in beams if _touches(rect, b, reach)]
        if not touching:
            no_beam[floor_id] += 1
            continue
        top = max(b.z1 for b in touching)
        under = [b.z1 for b in footings if _overlaps(rect, b, reach) and b.z1 < top - reach]
        if not under:
            no_footing[floor_id] += 1
            continue
        if column.get("is_locked"):
            locked[floor_id] += 1
            continue
        bottom = max(under)
        x0, x1, y0, y1 = rect
        area = 2 * ((x1 - x0) + (y1 - y0)) * (top - bottom)
        by_floor[floor_id].append((column, top, bottom, area))

    suspicions, checks = [], []
    for floor_id in sorted(set(elevation) & (set(by_floor) | set(no_beam) | set(no_footing) | set(locked)),
                           key=lambda fid: (elevation[fid], names[fid], fid)):
        floor_name = names[floor_id]
        found = by_floor.get(floor_id) or []
        skipped = []
        if no_beam.get(floor_id):
            skipped.append(f"基礎梁に接しない柱 {no_beam[floor_id]} 本は聞きません（上の階の柱の読みの途中など）")
        if no_footing.get(floor_id):
            skipped.append(f"下に独立基礎が重ならない柱 {no_footing[floor_id]} 本は基礎柱の下端が決まらないので聞きません"
                           "（べた基礎・布基礎なら読取確認で高さを入れてください）")
        if locked.get(floor_id):
            skipped.append(f"数量を固定した柱 {locked[floor_id]} 本は直しません")
        if not found:
            checks.append(dict(watch=KIND, label=LABEL, target=floor_name, result="ok",
                               detail="高さ 0 の柱はありますが、基礎梁と独立基礎の間にありません。" + "・".join(skipped)))
            continue
        e = elevation[floor_id]
        high = round(sum(area for _c, _t, _b, area in found), 2)
        plan, by_size = [], defaultdict(int)
        for column, top, bottom, _area in found:
            name = str(column.get("name") or "")
            plan.append({"id": str(column.get("id")), "name": name, "floor_id": floor_id, "change": "column_base",
                         "to_location": FOUNDATION_LOCATION,
                         "from_height_m": round(float(_number(column.get("height")) or 0.0), 4),
                         "to_m": round(top - e, 4), "to_height_m": round(top - bottom, 4),
                         "because": f"接する基礎梁の上面（基礎柱は独立基礎の上面 {_level(bottom - e)} から）"})
            w, d = float(column["width"]), float(column["depth"])
            by_size[f"{name or '柱'} {w * 1000:.0f}×{d * 1000:.0f}・基礎梁の上面 {_level(top - e)}・"
                    f"独立基礎の上面 {_level(bottom - e)}（高さ {(top - bottom) * 1000:.0f}）"] += 1
        plan.sort(key=lambda item: item["id"])
        details = tuple(f"{text} {count} 本" for text, count in sorted(by_size.items(), key=lambda kv: (-kv[1], kv[0]))
                        [:MAX_LISTED])
        if len(by_size) > MAX_LISTED:
            details += (f"ほか {len(by_size) - MAX_LISTED} 種類",)
        details += tuple(skipped)
        evidence = "\n".join((
            f"高さ 0 の柱 {len(found)} 本が、基礎梁に接し、下に独立基礎が重なる所にあります。"
            "高さが 0 なので、今はどこにも数えていません（未計算の候補）。",
            "鉄骨の柱の下の基礎柱の台（伏図の「FP」など）や、基礎伏図に描いた柱は、伏図から分かるのが基礎柱の区間"
            f"（独立基礎の上面から基礎梁の上面まで）だけです。基礎柱として数えると、柱 計 {high:,.2f}㎡ です"
            "（柱に当たる基礎梁の面が逆に減るので、合計の変わりはこれ以下です）。",
            "「直す」で、柱の天端を接する基礎梁の一番高い上面に、高さを独立基礎の上面までにし、帳票の行（部位区分）を"
            "基礎部にします（地上部の行に出す現場は、直した後に部材表の部位区分で変えられます）。直すと要再計算になり、"
            "読取確認で確かめ直す印が付きます。直した記録から取り消せます（区分も戻ります）" + _CITE))
        suspicions.append(Suspicion(
            key=f"{KEY_PREFIX}{floor_id}", kind=KIND,
            title=f"高さ 0 の柱 {len(found)} 本の下に基礎柱の区間があります（{floor_name}）",
            location={"floors": [floor_name]}, evidence=evidence,
            low_m2=0.0, high_m2=high, handling="ask",
            question=("この柱は、基礎柱（独立基礎の上面から基礎梁の上面まで）として数えますか。"
                      "上が鉄骨の柱なら、RC の柱は基礎柱の区間だけです"),
            options=(Option("fix", "直す（基礎柱として基礎部の行に数える）", resolves=False),
                     Option("rc_column", "上に RC の柱が立つ（読取確認で柱の高さと天端を入れる）", resolves=False),
                     Option("none", "基礎柱は無い（数えない）", resolves=True,
                            condition="高さ 0 の柱の下の基礎柱は数えなかった")),
            recommended="fix", convention=51, details=details,
            fix={"count": len(plan), "members": plan},
            fingerprint=fingerprint_of([KIND, floor_id, [(item["id"], item["from_height_m"], item["to_m"],
                                                          item["to_height_m"]) for item in plan]]),
            ))
        checks.append(dict(watch=KIND, label=LABEL, target=floor_name, result="suspect",
                           detail=f"高さ 0 の柱の下の基礎柱 {len(found)} 本・柱 計 {high:,.2f}㎡"))
    return suspicions, checks
