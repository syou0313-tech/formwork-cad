"""見張り「最下階の床より下の梁」（2026-11-23・優先表 C5・決定 15 の追記）。AI を使わない（費用 0）。数量の列は書き換えない。

大梁・小梁（種類 GIR・BEM）は、部材の種類で区分が地上部になる（`formwork_classification_service`）。けれども 1 階の床を
下から受ける梁（天端が最下階の床の高さ以下）は、基礎梁と同じ高さの床下にあり、元請の内訳では基礎部に入っていることがある。
区分は単価が変わる値なので、ソフトは決めずに、量を付けて聞く。

基準の条文で決まらないこと（2026-11-23 に公共建築数量積算基準 令和5年改定の全文で確かめた）:
- 基準に「基礎部」「地上部」の区分の定めは無い（全文に語が 0 件。第 92 回に本文の写し mlit-std.txt で確かめ直した）。躯体の区分（第4編第1章第2節）は基礎・柱・梁・床板・壁…で、
  (1) 基礎は独立基礎・布基礎・基礎梁・底盤。基礎梁は「基礎間、基礎梁間又は柱間をつなぐ横架材の内法部分」、小梁は
  「大梁に接する横架材の内法部分」。床下の梁がどちらに当たるかは、端が何に接するかと、基礎部の範囲の決め方による。
- 端が何に接するかをこの見張りは判定しない（端の判定は接続の見張りの側。既定を変えるかは問 C-007）。
- だから既定は今のまま（部材の種類で決める＝地上部）にし、案件ごとに人が部材の区分を変えられる（部材表の一括編集。変えると
  確定の印が立ち、取込の作り直しでも戻らない）。答え「基礎部に数える」は片付けない（区分を変えて対象が無くなると消える）。

決め方（建物の名前・符号・座標に合わせない）:
- 最下階の床の高さ = 地上部の柱・壁が立つ階のうち、一番低い階の高さ（基礎梁・基礎・底盤だけの階は数えない）。
  「大梁・小梁のある一番低い階」にしない（床下の梁が無い普通の建物では 2 階の梁の階になり、2 階の梁を全部床下と
  取り違える）。柱・壁が 1 本も無い案件は、床の高さが決まらないので流さない（推し量らない）。
- 基礎梁・基礎・ピット（FGB・FND・PIT）が 1 つも無い案件は流さない（問いの前提の「基礎梁と同じ床下」が無い。
  基礎が無いこと自体は別の見張りの役目）。
- その高さ＋届く幅（column_end_tolerance_m）以下に天端がある大梁・小梁で、区分が地上部の物を数える（人が基礎部・設備基礎に
  した物は数えない）。量は最後の計算の採用値（計算前・固定で値の無い部材は「量の分からない本数」として別に出す）。
- 数えすぎの恐れの側（over_*）に地上部の量として出し、不足の側（low_m2・high_m2）は持たない（区分を移しても合計は
  変わらない。基礎部が同じだけ少ない恐れは本文に書く）。
"""
from __future__ import annotations

from collections import Counter
from .core import Option, Suspicion, amount_number, fingerprint_of
from .floor_coverage import Box

KIND = "underfloor_beams"
LABEL = "最下階の床より下の梁"
BEAM_TYPES = ("GIR", "BEM")
VERTICAL_TYPES = ("COL", "WAL")
FOUNDATION_TYPES = ("FGB", "FND", "PIT")
ABOVE_GROUND = "ABOVE_GROUND"
MAX_LISTED = 8
_CITE = "（基準 第4編第1章第2節(1)3)・(3)2)。基準に基礎部・地上部の語は無い）"


def underfloor_beams(members: list[dict], floors: list[dict], boxes: list[Box], tolerance_m: float
                     ) -> tuple[list[Suspicion], list[dict]]:
    """最下階の床より下にある、地上部の大梁・小梁を 1 つの質問にする（案件に 1 つ）と、確かめた項目"""
    elevation = {str(f["id"]): float(f.get("elevation") or 0.0) for f in floors}
    names = {str(f["id"]): str(f.get("name") or "階") for f in floors}
    by_id = {str(m.get("id")): m for m in members}
    def above_ground(b: Box) -> bool:
        return str(by_id.get(b.id, {}).get("location_type") or ABOVE_GROUND) == ABOVE_GROUND

    beams = [b for b in boxes if b.type in BEAM_TYPES and b.floor_id in elevation]
    if not beams:
        return [], [dict(watch=KIND, label=LABEL, target="案件", result="skipped", detail="大梁・小梁がありません")]
    if not any(b.type in FOUNDATION_TYPES for b in boxes):
        return [], [dict(watch=KIND, label=LABEL, target="案件", result="skipped",
                         detail="基礎梁・基礎が無く、床下の梁と比べる基礎部がありません")]
    standing = {b.floor_id for b in boxes if b.type in VERTICAL_TYPES and b.floor_id in elevation and above_ground(b)}
    if not standing:
        return [], [dict(watch=KIND, label=LABEL, target="案件", result="skipped",
                         detail="地上部の柱・壁が無く、最下階の床の高さが決まりません")]
    lowest_id = min(standing, key=lambda fid: (elevation[fid], names[fid], fid))
    level = elevation[lowest_id]
    floor_name = names[lowest_id]
    under = sorted((b for b in beams if b.z1 <= level + tolerance_m and above_ground(b)),
                   key=lambda b: (b.floor_id, b.y0, b.x0, b.id))
    target = f"{floor_name}の床（高さ {level:+.3f}m）より下"
    if not under:
        checks = [dict(watch=KIND, label=LABEL, target=target, result="ok",
                       detail="天端が最下階の床の高さ以下で、地上部に数えている大梁・小梁はありません")]
        return [], checks
    known = [b for b in under if b.adopted is not None]
    unknown = len(under) - len(known)
    area = round(sum(b.adopted or 0.0 for b in known), 2)
    by_name: dict[str, float] = {}
    count_by_name: Counter = Counter()
    for b in under:
        name = str(by_id.get(b.id, {}).get("name") or b.type)
        count_by_name[name] += 1
        by_name[name] = by_name.get(name, 0.0) + (b.adopted or 0.0)
    details = tuple(f"{name} {count_by_name[name]} 本・{amount_number(by_name[name])}㎡"
                    for name in sorted(by_name, key=lambda n: (-by_name[n], n))[:MAX_LISTED])
    if len(by_name) > MAX_LISTED:
        details += (f"ほか {len(by_name) - MAX_LISTED} 種類",)
    unknown_text = f"（ほかに量の分からない梁 {unknown} 本＝計算前か、手で固定した部材）" if unknown else ""
    key = f"{KIND}:{lowest_id}"
    suspicion = Suspicion(
        key=key, kind=KIND,
        title=f"最下階の床より下の梁を地上部に数えています（{floor_name}・{len(under)} 本・{amount_number(area)}㎡）",
        location={"floors": [floor_name], "floor_id": lowest_id, "level_m": level},
        evidence=(f"{floor_name}の床（高さ {level:+.3f}m）より下に天端がある大梁・小梁 {len(under)} 本"
                  f"（型枠 {amount_number(area)}㎡{unknown_text}）を、部材の種類のとおり地上部に数えています。\n"
                  "基準では、基礎梁間をつなぐ横架材は基礎梁（基礎）、大梁に接する横架材は小梁です。端が基礎梁に接する梁は"
                  "基礎部に数える数え方になります。基礎部に移すと、地上部がこの量だけ減り、"
                  "基礎部が同じだけ増えます（合計の型枠は変わりません）。\n"
                  "区分は単価が変わるので、ソフトは決めません" + _CITE),
        low_m2=None, high_m2=None, handling="ask",
        over_low_m2=0.0, over_high_m2=area,
        over_note="地上部に数えている床下の梁（基礎部に数えるなら、基礎部が同じだけ少ない）",
        amount_note=f"区分の移し替え 約{amount_number(area)}㎡（合計は変わらない）",
        question=("この梁は基礎部と地上部のどちらに数えますか。基礎部に数える時は、部材表でこの梁を選んで区分を「基礎部」に"
                  "変えてください（変えると、この質問は消えます）"),
        options=(Option("foundation", "基礎部に数える（部材表で区分を変える）", resolves=False),
                 Option("above_ground", "地上部のまま（部材の種類のとおり）", resolves=True)),
        recommended=None, details=details,
        fingerprint=fingerprint_of([KIND, lowest_id, round(level, 3),
                                    [(b.id, round(b.z1, 3)) for b in under]]))
    checks = [dict(watch=KIND, label=LABEL, target=target, result="suspect",
                   detail=f"地上部に数えている梁 {len(under)} 本・{area:,.2f}㎡" + (f"・量の分からない {unknown} 本" if unknown else ""))]
    return [suspicion], checks

