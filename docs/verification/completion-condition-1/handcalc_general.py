#!/usr/bin/env python3
"""型枠面積の独立の手計算（完成の条件 1 の照合用。製品のコードを import しない・写さない）。

入力: members の生の列（type, name, width, depth, height, pos_x, pos_y, pos_z, elevation, bottom_face_policy）
      を JSON の配列で（公開 DB から読むだけで取り出したもの。顧客のデータなのでリポジトリの外に置く）。
規則: 公共建築数量積算基準（令和5年改定）第4編第2章第2節の条文と、承認済みの判断（docs/formwork_calculation_explanation.md の 2.2〜2.3b）。

  区分の順序（2)）
    ラーメン構造: 独立基礎 → 基礎梁 → 柱 → 底盤 → 大梁 → 小梁 → 床板 → 壁
                  （基礎柱は底盤の厚みを通る。底盤は柱の分を欠除しない (1)4)①）
    壁式構造    : 独立基礎 → 基礎梁 → 柱 → 底盤 → 壁 → 大梁 → 小梁 → 床板
                  （壁は「基礎上面から」。柱は壁式構造の区分に無いので、入力された時は基礎のあと・壁の前。
                    基礎柱は底盤の厚みを通るので、底盤は柱のあと）
                  （第1章第2節: 壁式構造の小梁は「壁又は壁梁に接する横架材の内法部分」、
                    床板は「壁、壁梁等に接する水平材の内法部分」。壁は基礎上面からの垂直材）
    基礎梁と柱の取り合い（案件の設定・既定は柱を通す）: 基礎柱は「独立基礎上面から基礎梁上面まで」で基礎梁の高さを
    通り、基礎梁は「基礎間、基礎梁間又は柱間をつなぐ横架材の内法部分」（第1章第2節）なので、柱を基礎梁のさきの部分に
    する（独立基礎のあと）。--fgb-column beam_through は基礎梁を先にする（2026-11-11 までの扱い）。
    底盤＝底面の扱いが「底盤」（'base'）の床板（基礎の区分 (1)4)）。「計上しない」（'exclude'）は底面を外すだけで
    順序は床板のまま。同じ種類どうしは東西に長いものが先
    （設定で南北が先）、次に南、西、下。空間の 1 点は、その点を含む箱のうち順序が最も早い部材のもの（内法）。
  測る面
    柱 側面 4 面／梁 側面 2 面＋底面＋空いた端／壁 側面 2 面＋空いた端／床板 底面だけ（外周の厚みは拾わない）
    基礎梁 側面 2 面＋空いた端（(1)3)②「側面の面積」）。独立基礎・設備基礎（FND）側面 4 面（(1)1)②・2026-11-22）。底面は、底面の扱いが「計上する」（'include'）の時だけ
    底盤と「計上しない」の床板 底面を拾わない（底盤は傾斜部分だけ＝箱なので 0）。上面は拾わない。
  面の格子
    面を全部材の境界で格子に切り、格子ごとに内側の点と外側の点を見る。
    内側の点の持ち主が自分でない格子は拾わない（さきの部分に切られた面）。
    床板の底面のうち柱に切られた所は、その柱との接続として 1.0㎡ 判定に入れる（判断 3: 1.0㎡ 以下なら足し戻す）。
  接続（通則(2)2)）。2026-11-12 に読みを 1 つに決めた（README）:
    床板の底面のうち、梁・基礎（壁式構造では壁）と重なる範囲は、相手の入力の形で常に除く
      （判断 3「梁・基礎と重なる範囲は常に底面から除きます」。柱の中でも梁の形の中なら除く）。
    さきの部分の面で面積によらず引く接続（梁の側面×床板、同一幅の柱と梁、基礎梁×底盤、
      壁式構造の壁の側面×床板）は、あとの部分が実際に接している所（外側の点の持ち主が相手）だけを引く。
      基礎梁の側面×床板は、梁と床板と同じ（2026-11-07 の判断「基礎梁と床板は梁と床板と同じ扱い」）。
      柱を通す時は、同一幅の柱と基礎梁も「同一幅の柱と梁等」として面積によらず引く。
      同一幅は、梁の側面が柱の側面と同じ平面にそろう時（2026-11-21 の読み 7。幅が同じで面がずれた梁は 1.0㎡ の判定）。
      壁式構造の壁と床板の接続は、底盤には当てない（底盤は床板ではない。1.0㎡ の判定）。
    これ以外の接続は、1 か所＝測る面×相手の部材とし、相手の入力の形（箱）で測った面積が 1.0㎡ を超えたら
      その範囲を引く（部材の順序に関係なく判定）。引く範囲は和集合（重なりは一度だけ）。
      1.0㎡ の判定は、接続の面積を 0.01㎡ に四捨五入して行う（2026-11-12 の読み 6。11-07 からの製品の決まり）。
    床板の底面と柱の接続の面積は、梁・基礎（壁式構造では壁）と重なる範囲（常に除く範囲）を除いた底面で測る
      （2026-11-12 の読み 5。梁の上は床板の底面の型枠ではないので、柱が欠くのは残りの底面だけ）。
    端（梁・壁の小口）: 何かに接している所は面積によらず拾わず、空いている所だけ拾う。
    階段は相手にしない（壁 (5)2)）。
  測る桁: 寸法・階の高さは 1mm、位置（部材の中心）は 0.5mm（README の判断。基準 第1編 2(6)2) と第4編第2章第2節
    1(1)1) の「断面寸法は小数点以下第 3 位まで」。図面の寸法は mm なので、図面どおりの入力は変わらない）。
    --precision exact は入力の値のまま測る（比較用）。
  読取の誤差のすき間（2026-11-13・計画の追記 10）: 面と相手の間が 2mm 以下なら接している（AI が読んだ位置の誤差。
    建物で意図して空けるすき間は 20mm 以上）。外側の点は、相手の箱を面の側へ 2mm 広げた箱で見る（--gap-mm。0 で前の読み）。
    接続の決まり（面積によらず引く・1.0㎡ の判定・端）は変えない。
  丸め: 部材ごとに 0.01㎡（四捨五入）。
  差し込み（T の取り合い・2026-11-14 v18・壁打ちの決め 2・3）: 先の部材 A が後の部材 B の元の外形の中で終わり、B がその両側へ
    続く取り合い（梁・基礎梁・壁 GIR・BEM・FGB・WAL の組・種類の違う組も）。基準の読み: 接続の 1 か所は部材と部材の取り合い 1 つ、
    面積は取り付く側の断面が相手の面に当たる面積。取り付く側は相手の面までの内法で測る。
    (i) A の面のうち、B の元の外形の中にある所は数えない（面積によらず・相手との接続の中）。A の端が B の反対の面から
        2mm の中に出ている時は、その出た所（小口を含む）も B の外形の中とみなす（B の側面と同じ面を二重に数えない）。
    (ii) B の面のうち A に切られた所（切り欠き）は、面ごとの取り合いの面積が 1.0㎡ 以下なら足し戻し、超えれば引いたまま。
    見分け: A の長さの向きの端の 1 つが B の外形の中（2mm の幅を含む）にあり、もう 1 つは外。B の長さの向きで B が A の両側へ
    2mm を超えて出ている。長さの向きが直交。高さの向きに重なる。十字・L・平行・斜めは今のまま。--tjunction off で前の読み。

  開口（2026-11-19・段A の測り。基準 第4編第2章第2節 1(2)4) と第1章第2節の壁「開口部を除く」）:
    入力の行の openings（[{offset_x, offset_z, width, height, shape, diameter}]）を壁だけが読む。1 か所当たりの見付面積
    （幅×高さ・mm の寸法で測る）が 0.5㎡ 以下（--opening-min-m2）の開口は差し引かない（壁の面のまま）。超える開口は、壁の
    厚さを貫く空きの箱として、壁の側面・端の面から両面とも除く。見込部分（開口の内側の面）は計測しない（箱の面ではないので
    もともと数えない）。空きの箱の中の点は壁の中ではない（ほかの部材から見ても接していない。例: 腰壁の上の梁の底面）。
    位置: offset_x は壁の長さの向きの座標の小さい端から、offset_z は壁の下端から（製品は図形の頂点の順で基準の端が決まる
    ので、全幅でない開口が切られた所や接続に掛かる時は位置の読みが食い違い得る＝不一致として棚に出る）。
    空きの箱の面が壁の外形の面と同じ所では、空きを 2mm（--gap-mm）外へ広げる（すき間で接するとみなす読みと揃える）。
    円形の開口・壁でない部材の開口は手計算の対象外（期待値を出さない）。--opening-min-m2 0 以下で前の読み（開口を読まない）。
  階の中間にある壁付きの梁の上面（2026-11-28・通則(2)5)「…階の中間にある壁付きの梁の上面は、その部分の上面型枠を
  計測・計算の対象とする」。製品の wall_carried_beam_top と同じ読みを、箱と 10 進の数で別に書く）:
    大梁・小梁の上面の矩形から、同じ高さの上面で交わる梁のうち順序が先の梁の矩形を除いた所を「その梁の上面」とする。
    上面のすぐ上（上面 + 0 の点を含む高さの範囲）にある壁がその上面と平面で重なる時だけ数える。ただし、上面が
    どれかの階の床の高さ（入力の行の階の高さ）から --wall-top-band（既定 0.15m）の内なら床の梁、上面の高さが床板・
    土間の厚さの範囲にあってその床板が平面で 2mm（--gap-mm）以内に接するなら床の打ち上がりで、数えない。
    数える面積 = その梁の上面 − 上面のすぐ上にある部材（開口・その他・特殊型枠を除く）の矩形の和集合。
    --wall-top-band off で前の読み（上面は拾わない）。
使い方: python3 -I handcalc_general.py <rows.json> <out.json> [--structure rahmen|wall] [--order ew_first|ns_first]
                                        [--fgb-column column_through|beam_through]
                                        [--types WAL,SLB,...] [--samefloor] [--precision mm|exact]
削除済みの部材（is_deleted）は相手にも数える対象にもしない。
"""
import argparse
import json
from decimal import ROUND_HALF_UP, Decimal as D

EPS = D("0.0000001")
Q6 = D("0.000001")
MM = D("0.001")
HALF_MM = D("0.0005")
ONE = D("1.0")
BEAMS = ("GIR", "BEM")
FOUND = ("FND", "FGB")
PRECISION = "mm"  # mm＝寸法・階の高さは 1mm、位置は 0.5mm で測る（README の判断）。exact＝入力の値のまま（比較用）
COLUMN_THROUGH = True  # 基礎梁と柱の取り合い: 柱を通す（既定）。False＝基礎梁を通す
GAP = D("0.002")  # 接しているとみなすすき間（読取の誤差・2026-11-13）。0 で前の読み（すき間は接していない）
TJUNCTION = True  # 差し込み（T の取り合い）を基準の内法で数える（2026-11-14 v18）。False＝前の読み
T_TYPES = ("GIR", "BEM", "FGB", "WAL")
OPENING_MIN = D("0.5")  # 1 か所当たり見付面積がこれ以下の開口は差し引かない。0 以下＝開口を読まない（前の読み）
WALL_TOP_BAND = D("0.15")  # 壁付きの梁の上面を数えない床の高さの帯（m）。None＝前の読み（上面は拾わない）
NOT_ON_TOP = ("OPN", "OTH", "MIZ", "KMB", "JTK", "YDS", "LAS", "UCH", "SUC")


def q(v):
    return D(repr(float(v))).quantize(Q6, rounding=ROUND_HALF_UP)


def dim(v):
    """寸法・階の高さ。基準はコンクリートの断面寸法を小数点以下第 3 位（mm）まで測る（第4編第2章第2節 1(1)1)）"""
    value = q(v)
    return value.quantize(MM, rounding=ROUND_HALF_UP) if PRECISION == "mm" else value


def pos(v):
    """位置（部材の中心）。mm の寸法の部材の中心は 0.5mm 単位に乗る"""
    value = q(v)
    if PRECISION != "mm":
        return value
    return (value / HALF_MM).quantize(D("1"), rounding=ROUND_HALF_UP) * HALF_MM


def r2(v):
    return v.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def f(v):
    return format(v.normalize(), "f") if v != 0 else "0"


class Mem:
    def __init__(self, row):
        self.row = row
        self.id = row["id"]
        self.type = row["type"]
        self.name = row.get("name") or ""
        self.floor = row.get("floor_name")
        w, d, h = dim(row["width"] or 0), dim(row["depth"] or 0), dim(row["height"] or 0)
        self.w, self.d, self.h = w, d, h
        cx, cy = pos(row["pos_x"]), pos(row["pos_y"])
        cz = pos(row["pos_z"]) + dim(row["elevation"] or 0)
        self.lo = (cx - w / 2, cy - d / 2, cz - h / 2)
        self.hi = (cx + w / 2, cy + d / 2, cz + h / 2)
        self.valid = w > 0 and d > 0 and h > 0
        self.long_axis = 0 if w >= d else 1
        policy = row.get("bottom_face_policy")
        self.policy = policy
        # 底面の型枠を計上しない床板（人の「計上しない」と「底盤」）。底盤だけが区分の順序で基礎になる
        self.bottom_excluded = self.type in ("SLB", "SLA") and policy in ("exclude", "base")
        self.base = self.type in ("SLB", "SLA") and policy == "base"
        self.voids, self.openings, self.unsupported = [], [], None
        if OPENING_MIN > 0:
            self._read_openings(row.get("openings") or [])

    def _read_openings(self, openings):
        """開口を空きの箱にする（壁だけ。0.5㎡ 以下は空きにしない）"""
        if not openings:
            return
        if self.type != "WAL":
            self.unsupported = "壁でない部材の開口（手計算の対象外）"
            return
        la = self.long_axis
        for o in openings:
            if o.get("shape") == "circle" or o.get("diameter"):
                self.unsupported = "円形の開口（手計算の対象外）"
                return
            w, h = dim(o.get("width") or 0), dim(o.get("height") or 0)
            area = w * h
            deducted = area > OPENING_MIN
            self.openings.append({"width": f(w), "height": f(h), "area": f(area), "deducted": deducted})
            if not deducted or w <= 0 or h <= 0:
                continue
            lo, hi = list(self.lo), list(self.hi)
            lo[la] = self.lo[la] + dim(o.get("offset_x") or 0)
            hi[la] = lo[la] + w
            lo[2] = self.lo[2] + dim(o.get("offset_z") or 0)
            hi[2] = lo[2] + h
            for i in range(3):
                lo[i], hi[i] = max(lo[i], self.lo[i]), min(hi[i], self.hi[i])
            if any(hi[i] <= lo[i] for i in range(3)):
                continue
            # 外形の面と同じ所は 2mm 外へ広げる（reaches の広げた箱の中でも空きのまま）
            vlo = [lo[i] - GAP if lo[i] <= self.lo[i] else lo[i] for i in range(3)]
            vhi = [hi[i] + GAP if hi[i] >= self.hi[i] else hi[i] for i in range(3)]
            self.voids.append((lo, hi, vlo, vhi))

    def in_void(self, p):
        return any(all(vlo[i] < p[i] < vhi[i] for i in range(3)) for _, _, vlo, vhi in self.voids)

    def contains(self, p):
        return all(self.lo[i] < p[i] < self.hi[i] for i in range(3)) and not self.in_void(p)

    def reaches(self, p, axis, outward):
        """面の外側の点 p に届くか: この箱を、面の側（外向き outward の逆の側）へ GAP だけ広げた箱が p を含む。
        面と 2mm 以下のすき間で向き合う相手は、接している（読取の誤差）"""
        lo, hi = list(self.lo), list(self.hi)
        if outward > 0:
            lo[axis] -= GAP
        else:
            hi[axis] += GAP
        return all(lo[i] < p[i] < hi[i] for i in range(3)) and not self.in_void(p)

    def label(self):
        return f"{self.type}:{self.name}:{self.id[:8]}"


def rank(m, structure):
    if COLUMN_THROUGH and m.type == "COL":
        return D("0.5")  # 柱を通す: 独立基礎のあと・基礎梁より先（ほかの種類との先後は変わらない）
    # 底盤は基礎の区分（(1)4)）。基礎柱は「独立基礎上面から基礎梁上面まで」で底盤の厚みを通り、底盤は柱の分を
    # 欠除しない（(1)4)①）ので柱のあと。梁・床板より先。壁式構造の壁は「基礎上面から」（第1章第2節(5)）なので壁より先
    if structure == "wall":
        if m.base:
            return D("2.75")
        table = {"FND": 0, "FGB": 1, "COL": D("2.5"), "WAL": 3, "GIR": 5, "BEM": 6, "SLB": 7, "SLA": 7}
    else:
        if m.base:
            return D("3.5")
        table = {"FND": 0, "FGB": 1, "COL": 3, "GIR": 4, "BEM": 5, "SLB": 6, "SLA": 6, "WAL": 7}
    return table.get(m.type, 99)


def order_key(m, structure, same_type_order):
    axis_flag = m.long_axis if same_type_order == "ew_first" else 1 - m.long_axis
    return (rank(m, structure), axis_flag, m.lo[1], m.lo[0], m.lo[2], m.id)


def faces_of(m):
    """(軸, lo/hi, 種類) の一覧。種類は side・bottom・end"""
    if m.type == "COL":
        return [(0, "lo", "side"), (0, "hi", "side"), (1, "lo", "side"), (1, "hi", "side")]
    if m.type in BEAMS:
        la = m.long_axis
        sa = 1 - la
        return [(sa, "lo", "side"), (sa, "hi", "side"), (2, "lo", "bottom"), (la, "lo", "end"), (la, "hi", "end")]
    if m.type == "WAL":
        la = m.long_axis
        ta = 1 - la
        return [(ta, "lo", "side"), (ta, "hi", "side"), (la, "lo", "end"), (la, "hi", "end")]
    if m.type in ("SLB", "SLA"):
        return [] if m.bottom_excluded else [(2, "lo", "bottom")]
    if m.type == "FGB":
        la = m.long_axis
        sa = 1 - la
        bottom = [(2, "lo", "bottom")] if m.policy == "include" else []
        return [(sa, "lo", "side"), (sa, "hi", "side")] + bottom + [(la, "lo", "end"), (la, "hi", "end")]
    if m.type == "FND":
        # 独立基礎・設備基礎（2026-11-22 第 75 回）: (1)1)②「型枠の数量は、コンクリートの側面の面積とする」。
        # 上面・底面は拾わない（傾斜した上面は箱の入力では表せない）
        return [(0, "lo", "side"), (0, "hi", "side"), (1, "lo", "side"), (1, "hi", "side")]
    raise ValueError(f"この手計算は {m.type} を扱わない")


def always(m, kind, o, structure, axis):
    """面積によらず引く接続か（通則(2)2) の前段）"""
    if o is None:
        return False
    if (m.type in BEAMS or m.type == "FGB") and kind == "side" and o.type == "SLB" and not o.base:
        return True  # 梁と床板（梁がさき）。基礎梁と床板も同じ（11-07）。底盤は床板ではないので大梁・小梁は 1.0㎡ の判定
    if m.type == "SLB" and kind == "bottom" and (o.type in BEAMS or o.type in FOUND):
        return True  # 床板＝梁等に接する内法。梁・基礎の上は底面にならない
    if m.type == "COL" and kind == "side" and (o.type in BEAMS or (COLUMN_THROUGH and o.type == "FGB")):
        u = 1 - axis  # 柱の面の水平方向
        # 同一幅の柱と梁: 梁の側面が柱の側面と同じ平面にそろう（読み 7・2026-11-21）。幅が同じでも
        # 面がずれた梁は、柱の面の一部にしか当たらないので「これ以外の接続」（1.0㎡ の判定）
        return o.lo[u] == m.lo[u] and o.hi[u] == m.hi[u]
    if m.type == "FGB" and kind == "side" and o.base:
        return True  # 基礎梁等と底盤
    if structure == "wall":
        # 底盤は床板ではないので当てない（1.0㎡ の判定）
        if m.type == "WAL" and kind == "side" and o.type == "SLB" and not o.base:
            return True  # 壁式構造における壁と床板（壁がさき）
        if m.type == "SLB" and kind == "bottom" and o.type == "WAL" and not m.base:
            return True  # 壁式構造の床板＝壁に接する内法
    return False


def is_insertion(a, b, keyf):
    """a（先）が b（後）の元の外形の中で終わり、b が a の両側へ続く差し込みか（2026-11-14 v18）"""
    if a.type not in T_TYPES or b.type not in T_TYPES or a is b or not keyf(a) < keyf(b):
        return False
    la, lb = a.long_axis, b.long_axis
    if la == lb:
        return False   # 平行（重なり）は差し込みでない
    # 高さの向き（2）と、a の長さの向きでも b の長さの向きでもない向きで重なる
    other = [i for i in range(3) if i not in (la, lb)][0]
    if not (a.lo[other] < b.hi[other] and a.hi[other] > b.lo[other]):
        return False
    inside_lo = b.lo[la] - GAP <= a.lo[la] <= b.hi[la] + GAP
    inside_hi = b.lo[la] - GAP <= a.hi[la] <= b.hi[la] + GAP
    if inside_lo == inside_hi:
        return False   # 両端とも中（a が b の中に入りきる）か、両端とも外（十字・離れている）
    # 外の端は b の外へ出ている（2mm を超えて）
    if inside_lo and not a.hi[la] > b.hi[la] + GAP:
        return False
    if inside_hi and not a.lo[la] < b.lo[la] - GAP:
        return False
    # b は a の両側へ 2mm を超えて続く（L 字・端の取り合いは差し込みでない）
    return b.lo[lb] < a.lo[lb] - GAP and b.hi[lb] > a.hi[lb] + GAP


def insertions(members, keyf):
    """差し込みの組: (A の id → 差し込む先の B の一覧, B の id → 差し込んでくる A の一覧)"""
    into, attached = {}, {}
    if not TJUNCTION:
        return into, attached
    for a in members:
        if a.type not in T_TYPES:
            continue
        for b in members:
            if b is a or b.type not in T_TYPES:
                continue
            if not (a.lo[0] <= b.hi[0] + GAP and a.hi[0] >= b.lo[0] - GAP and a.lo[1] <= b.hi[1] + GAP
                    and a.hi[1] >= b.lo[1] - GAP and a.lo[2] < b.hi[2] and a.hi[2] > b.lo[2]):
                continue
            if is_insertion(a, b, keyf):
                # (i) の「B の元の外形の中」は、A の端がある向き（B の反対の面の側）だけ 2mm の幅を足す: A の端が B の反対の
                # 面から 2mm の中に出ている時、その小口は B の側面（数えてある）と同じ面なので、A の面として二重に数えない
                # （壁打ちの指摘 11-14 07:2x・試験 8 の 1.9mm は芯まで入る形と同じ 7.38）
                la = a.long_axis
                lo, hi = list(b.lo), list(b.hi)
                if b.lo[la] - GAP <= a.lo[la] <= b.hi[la] + GAP:
                    lo[la] -= GAP   # A は + の向きから入り、- の側（B の lo の面）に端がある
                else:
                    hi[la] += GAP
                into.setdefault(a.id, []).append((b, lo, hi))
                attached.setdefault(b.id, []).append(a)
    return into, attached


def measure(m, members, keyf, structure, tees=({}, {})):
    total = D(0)
    steps = []
    into, attached = tees[0].get(m.id, []), tees[1].get(m.id, [])
    for axis, side, kind in faces_of(m):
        u, v = [i for i in range(3) if i != axis]
        plane = m.lo[axis] if side == "lo" else m.hi[axis]
        inward = EPS if side == "lo" else -EPS
        outward = -1 if side == "lo" else 1
        # 面の外側 GAP 以内に届く相手も候補（読取の誤差のすき間）
        near = [o for o in members if o is not m
                and o.lo[u] < m.hi[u] and o.hi[u] > m.lo[u] and o.lo[v] < m.hi[v] and o.hi[v] > m.lo[v]
                and o.lo[axis] <= plane + EPS + GAP and o.hi[axis] >= plane - EPS - GAP]

        def cuts(i):
            s = {m.lo[i], m.hi[i]}
            for o in near + [m]:
                bounds = [o.lo[i], o.hi[i]] + [c for lo, hi, _, _ in o.voids for c in (lo[i], hi[i])]
                for c in bounds:
                    if m.lo[i] < c < m.hi[i]:
                        s.add(c)
            return sorted(s)

        us, vs = cuts(u), cuts(v)
        cells = []
        for a0, a1 in zip(us, us[1:]):
            for b0, b1 in zip(vs, vs[1:]):
                p_in, p_out = [None] * 3, [None] * 3
                p_in[u] = p_out[u] = (a0 + a1) / 2
                p_in[v] = p_out[v] = (b0 + b1) / 2
                p_in[axis] = plane + inward
                p_out[axis] = plane - inward
                if m.in_void(p_in):
                    cells.append({"area": (a1 - a0) * (b1 - b0), "opening": True})
                    continue
                inside = [o for o in near if o.contains(p_in)] + [m]
                owner_in = min(inside, key=keyf)
                # 柱が無かったとしたら誰の面か（柱に切られた床板の底面を足し戻すのは、その床板の分だけ。
                # 床板どうしが重なる所を両方に足し戻さない）
                owner_wo_col = min((o for o in inside if o.type != "COL" or o is m), key=keyf)
                outside = [o for o in near if o.type != "STR" and o.reaches(p_out, axis, outward)]
                owner_out = min(outside, key=keyf) if outside else None
                # 床板の底面: 梁・基礎（壁式構造では壁）と重なる範囲は、相手の入力の形で常に除く（判断 3 の文）
                slab_always = (m.type == "SLB" and kind == "bottom" and any(
                    always(m, kind, o, structure, axis) for o in inside[:-1] + outside))
                # 差し込み（v18）: (i) 自分が差し込む側で、内側の点が相手の元の外形の中 → 数えない。
                # (ii) 自分が差し込まれる側で、差し込んだ部材に切られた所 → 切り欠き（取り合いの面積で判定）
                inside_through = next((b for b, lo, hi in into if all(lo[i] < p_in[i] < hi[i] for i in range(3))), None)
                notch_by = owner_in if (owner_in is not m and owner_in in attached) else None
                cells.append({"area": (a1 - a0) * (b1 - b0), "own": owner_in, "out": outside, "owner_out": owner_out,
                              "slab_always": slab_always, "own_wo_col": owner_wo_col,
                              "inside_through": inside_through, "notch_by": notch_by})
        gross = sum((c["area"] for c in cells), D(0))
        opening_area = sum((c["area"] for c in cells if c.get("opening")), D(0))
        cells = [c for c in cells if not c.get("opening")]
        cut, contact, counted = {}, {}, D(0)
        notch = {}
        for c in cells:
            if c["notch_by"] is not None:
                notch[c["notch_by"]] = notch.get(c["notch_by"], D(0)) + c["area"]
        # 1.0㎡ 判定の面積（相手の入力の形で測る。面積によらず引く相手は判定に入れない）
        for c in cells:
            c["col_cut"] = False
            if c["inside_through"] is not None or c["notch_by"] is not None:
                continue
            if c["own"] is not m:
                if m.type == "SLB" and kind == "bottom" and c["own"].type == "COL" and c["own_wo_col"] is m:
                    c["col_cut"] = True
                    if not c["slab_always"]:  # 読み 5: 常に除く範囲は柱の接続の面積に入れない
                        contact[c["own"]] = contact.get(c["own"], D(0)) + c["area"]
                continue
            if kind == "end":
                continue
            for o in c["out"]:
                if not always(m, kind, o, structure, axis):
                    contact[o] = contact.get(o, D(0)) + c["area"]
        removed_always, removed_contact, free_end, touching_end = D(0), D(0), D(0), D(0)
        inside_through_area, notch_added, notch_removed = D(0), D(0), D(0)
        for c in cells:
            if c["inside_through"] is not None:
                inside_through_area += c["area"]   # (i) 相手の元の外形の中の面は数えない
                continue
            if c["notch_by"] is not None:
                if r2(notch[c["notch_by"]]) <= ONE:
                    notch_added += c["area"]          # (ii) 1.0㎡ 以下の取り合いは足し戻す
                    counted += c["area"]
                else:
                    notch_removed += c["area"]
                continue
            if c["slab_always"]:
                removed_always += c["area"]
                continue
            if c["own"] is not m:
                if c["col_cut"]:
                    if r2(contact.get(c["own"], D(0))) <= ONE:
                        counted += c["area"]  # 柱に切られた底面を足し戻す（判断 3）
                    continue
                # 柱の所でも、柱が無ければ先の床板などの面になる所は、その部材に切られた所として数える
                cutter = c["own_wo_col"] if (c["own"].type == "COL" and c["own_wo_col"] is not m) else c["own"]
                cut[cutter.label()] = cut.get(cutter.label(), D(0)) + c["area"]
                continue
            if kind == "end":
                if c["out"]:
                    touching_end += c["area"]
                else:
                    free_end += c["area"]
                    counted += c["area"]
                continue
            if always(m, kind, c["owner_out"], structure, axis):
                removed_always += c["area"]
                continue
            if any(r2(contact.get(o, D(0))) > ONE for o in c["out"] if not always(m, kind, o, structure, axis)):
                removed_contact += c["area"]
                continue
            counted += c["area"]
        step = {"face": f"{kind} {'xyz'[axis]}={f(plane)}", "gross": f(gross),
                "cut_by_earlier": {k: f(a) for k, a in cut.items()}, "counted": f(counted)}
        if opening_area:
            step["opening_not_counted"] = f(opening_area)
        if inside_through_area or notch:
            step["insertion"] = {"inside_through_not_counted": f(inside_through_area), "notch_added": f(notch_added),
                                 "notch_removed_gt1": f(notch_removed), "notch": {o.label(): f(a) for o, a in notch.items()}}
        if kind == "end":
            step.update({"touching_not_counted": f(touching_end), "free_counted": f(free_end)})
        else:
            step.update({"removed_always": f(removed_always), "removed_contact_gt1": f(removed_contact),
                         "contacts": {o.label(): f(a) for o, a in contact.items()}})
        steps.append(step)
        total += counted
    return total, steps


# 最下階の柱と基礎柱（2026-11-14・基準 第4編第1章第2節(2)）。案件の設定と同じ値: standard（基準どおり・既定）／
# beam_top（基礎柱は数えない）／floor（階の床から）／off（前の読み＝floor と同じ）。決め方は製品のコードを使わない
# 手計算の部品（docs/verification/2026-11-14-lowest-column/lowest_column_handcalc.py・壁打ちが 46 行を検算）
LOWEST_COLUMN = "standard"
_BASE_MARKERS = ("FS", "耐圧", "底盤", "基礎スラブ")


def _lowest_column_module():
    import importlib.util
    import sys
    from pathlib import Path

    name = "lowest_column_handcalc_for_general"
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().parents[1] / "2026-11-14-lowest-column" / "lowest_column_handcalc.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def apply_lowest_columns(mems, setting=None):
    """柱の箱の下端を、最下階の柱（基礎梁上面から）と基礎柱の決めで下げる（上げる時は「短くする」の答えだけ）。
    → {柱の id: (元の下端, 決めの下端)}。底盤の候補は製品の画面の決め（底面が未回答で、最も低い床板かつ下端 0.001 以下・名前に
    FS／耐圧／底盤／基礎スラブ・取込で地盤上）と同じ条件を、仕様の文から書いた"""
    import unicodedata

    setting = setting or LOWEST_COLUMN
    if setting == "off":
        return {}
    lc = _lowest_column_module()
    slabs = [m for m in mems if m.valid and m.type in ("SLB", "SLA")]
    lowest = min((m.lo[2] for m in slabs), default=None)
    boxes = []
    for m in mems:
        if not m.valid:
            continue
        props = m.row.get("properties") or {}
        if isinstance(props, str):
            props = json.loads(props) if props.strip() else {}
        props = props if isinstance(props, dict) else {}
        name = unicodedata.normalize("NFKC", m.name or "").upper()
        candidate = (m.type in ("SLB", "SLA") and m.policy is None and (
            (lowest is not None and m.lo[2] == lowest and m.lo[2] <= D("0.001"))
            or any(marker in name for marker in _BASE_MARKERS) or props.get("on_ground") is True))
        fill = props.get("watch_fill") if isinstance(props.get("watch_fill"), dict) else {}
        extra = {"floor": m.floor, "floor_elev": float(dim(m.row.get("elevation") or 0)), "policy": m.policy,
                 "candidate": candidate, "upstand": fill.get("part") == "upstand", "mem": m,
                 # 設備基礎（区分 EQUIPMENT_FOUNDATION・2026-11-22）は柱の下の基礎ではない
                 "equipment": m.row.get("location_type") == "EQUIPMENT_FOUNDATION"}
        boxes.append(lc.Box("FTG" if m.type == "FND" else m.type, m.name or m.id, float(m.lo[0]), float(m.hi[0]),
                            float(m.lo[1]), float(m.hi[1]), float(m.lo[2]), float(m.hi[2]), extra))
    columns = [b for b in boxes if b.kind == "COL"]
    if not columns:
        return {}
    others = [b for b in boxes if b.kind != "COL"]
    floors = lc.lowest_column_floors(columns)
    changed = {}
    for column in columns:
        placed = lc.place(column, columns, others, "highest", floors, setting)
        kiso = placed.get("kiso")
        bottom = kiso["bottom"] if kiso else placed["bottom"]
        if abs(bottom - column.z0) <= 1e-9:
            continue
        m = column.extra["mem"]
        new_lo = (D(str(bottom)) / D("0.0005")).quantize(D("1")) * D("0.0005")
        changed[m.id] = (m.lo[2], new_lo)
        m.lo = (m.lo[0], m.lo[1], new_lo)
        m.h = m.hi[2] - new_lo
    return changed


def _plan_overlap(a, b):
    """平面の矩形の重なり (x0, x1, y0, y1)。無ければ None"""
    x0, x1 = max(a.lo[0], b.lo[0]), min(a.hi[0], b.hi[0])
    y0, y1 = max(a.lo[1], b.lo[1]), min(a.hi[1], b.hi[1])
    return (x0, x1, y0, y1) if x1 - x0 > EPS and y1 - y0 > EPS else None


def _union_area(rects):
    """矩形の和集合の面積（座標の格子で数える）"""
    xs = sorted({v for r in rects for v in r[:2]})
    ys = sorted({v for r in rects for v in r[2:]})
    total = D(0)
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            cx, cy = (xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2
            if any(r[0] < cx < r[1] and r[2] < cy < r[3] for r in rects):
                total += (xs[i + 1] - xs[i]) * (ys[j + 1] - ys[j])
    return total


def wall_top(m, members, levels, keyf):
    """階の中間にある壁付きの梁の上面（㎡）と記録。対象でなければ (0, None)"""
    if WALL_TOP_BAND is None or m.type not in BEAMS:
        return D(0), None
    top = m.hi[2]
    mine = (m.lo[0], m.hi[0], m.lo[1], m.hi[1])
    crossing = [r for o in members if o is not m and o.type in BEAMS and abs(o.hi[2] - top) <= EPS
                and keyf(o) < keyf(m) for r in [_plan_overlap(m, o)] if r]

    def outside_crossing(rect):
        """矩形のうち、先の梁との交わりの外にある面積が 0 でない"""
        return _union_area([rect] + crossing) - _union_area(crossing) > EPS

    above = lambda o: o.lo[2] <= top + EPS and o.hi[2] > top + EPS  # noqa: E731
    walls = [o for o in members if o is not m and o.type == "WAL" and above(o)
             for r in [_plan_overlap(m, o)] if r and outside_crossing(r)]
    if not walls:
        return D(0), None
    note = {"walls": sorted({w.label() for w in walls}), "top": f(top)}
    if any(abs(lv - top) <= WALL_TOP_BAND for lv in levels):
        return D(0), {**note, "not_counted": "階の床の高さの帯の内"}
    for o in members:
        if o.type in ("SLB", "SLA", "DOM") and o.lo[2] - EPS <= top <= o.hi[2] + EPS:
            gx = max(o.lo[0] - m.hi[0], m.lo[0] - o.hi[0], D(0))
            gy = max(o.lo[1] - m.hi[1], m.lo[1] - o.hi[1], D(0))
            if gx <= GAP + EPS and gy <= GAP + EPS:
                return D(0), {**note, "not_counted": f"床の打ち上がり（{o.label()}）"}
    cover = [r for o in members if o is not m and o.type not in NOT_ON_TOP and above(o)
             for r in [_plan_overlap(m, o)] if r]
    own = _union_area([mine] + crossing) - _union_area(crossing)  # 交わる梁の矩形は自分の矩形の内
    own_covered = _union_area(crossing + cover) - _union_area(crossing) if cover else D(0)
    area = max(own - own_covered, D(0))
    return area, {**note, "own_top": f(own), "covered": f(own_covered), "counted": f(area)}


def run(rows, structure="rahmen", same_type_order="ew_first", types=None, same_floor_only=False):
    by_project = {}
    for r in rows:
        by_project.setdefault(r.get("project_id"), []).append(r)
    levels = {}
    out = []
    for pid, prow in by_project.items():
        mems = [Mem(r) for r in prow if not r.get("is_deleted")]
        lowered = apply_lowest_columns(mems)
        levels.setdefault(pid, sorted({dim(r["elevation"] or 0) for r in prow}))
        valid = [m for m in mems if m.valid]
        keyf = lambda o: order_key(o, structure, same_type_order)  # noqa: E731
        tees = insertions(valid, keyf)
        for m in mems:
            if types and m.type not in types:
                continue
            rec = {"project_id": pid, "id": m.id, "type": m.type, "name": m.name, "floor": m.floor,
                   "box": {"x": [f(m.lo[0]), f(m.hi[0])], "y": [f(m.lo[1]), f(m.hi[1])], "z": [f(m.lo[2]), f(m.hi[2])]},
                   "base_slab": m.base}
            if m.id in lowered:
                rec["lowest_column"] = {"from_z": f(lowered[m.id][0]), "to_z": f(lowered[m.id][1])}
            if not m.valid:
                rec["status"] = "寸法 0 のため手計算の対象外"
                out.append(rec)
                continue
            if m.openings:
                rec["openings"] = m.openings
            if m.unsupported:
                rec["status"] = m.unsupported
                out.append(rec)
                continue
            pool = [o for o in valid if o.floor == m.floor] if same_floor_only else valid
            raw, steps = measure(m, pool, keyf, structure, tees)
            top_area, top_note = wall_top(m, pool, levels.get(pid, ()), keyf)
            if top_note:
                raw += top_area
                steps.append({"face": "top（階の中間にある壁付きの梁の上面・通則(2)5)）", **top_note})
            rec.update({"raw": f(raw), "expected": str(r2(raw)), "faces": steps})
            out.append(rec)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rows")
    ap.add_argument("out")
    ap.add_argument("--structure", default="rahmen", choices=("rahmen", "wall"))
    ap.add_argument("--order", default="ew_first", choices=("ew_first", "ns_first"))
    ap.add_argument("--types", default="")
    ap.add_argument("--samefloor", action="store_true")
    ap.add_argument("--precision", default="mm", choices=("mm", "exact"))
    ap.add_argument("--fgb-column", default="column_through", choices=("column_through", "beam_through"))
    ap.add_argument("--gap-mm", default="2", help="接しているとみなすすき間（mm）。0 で前の読み")
    ap.add_argument("--tjunction", default="on", choices=("on", "off"), help="差し込み（T の取り合い）を基準の内法で数える")
    ap.add_argument("--opening-min-m2", default="0.5",
                    help="1 か所当たり見付面積がこれ以下の開口は差し引かない（2026-11-19）。0 で前の読み（開口を読まない）")
    ap.add_argument("--lowest-column", default="standard", choices=("standard", "beam_top", "floor", "off"),
                    help="最下階の柱（基礎梁上面から）と基礎柱（2026-11-14）")
    ap.add_argument("--wall-top-band", default="0.15",
                    help="壁付きの梁の上面を数えない床の高さの帯（m・2026-11-28）。off で前の読み（上面は拾わない）")
    a = ap.parse_args()
    global PRECISION, COLUMN_THROUGH, GAP, TJUNCTION, LOWEST_COLUMN, OPENING_MIN, WALL_TOP_BAND
    WALL_TOP_BAND = None if a.wall_top_band == "off" else D(a.wall_top_band)
    LOWEST_COLUMN = a.lowest_column
    OPENING_MIN = D(a.opening_min_m2)
    PRECISION = a.precision
    COLUMN_THROUGH = a.fgb_column == "column_through"
    GAP = D(a.gap_mm) / 1000
    TJUNCTION = a.tjunction == "on"
    rows = json.load(open(a.rows))
    types = tuple(t for t in a.types.split(",") if t) or None
    res = run(rows, a.structure, a.order, types, a.samefloor)
    with open(a.out, "w") as fh:
        json.dump({"structure": a.structure, "order": a.order, "same_floor_only": a.samefloor,
                   "precision": a.precision, "fgb_column": a.fgb_column, "gap_mm": a.gap_mm, "tjunction": a.tjunction,
                   "lowest_column": a.lowest_column, "opening_min_m2": a.opening_min_m2,
                   "wall_top_band": a.wall_top_band, "members": res}, fh,
                  ensure_ascii=False, indent=1)
    print(a.out, len(res))


if __name__ == "__main__":
    main()
