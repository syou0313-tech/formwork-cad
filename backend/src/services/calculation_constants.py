"""
建築数量積算基準 - 定数定義モジュール

spatial_calculation_service_v2.py から抽出した定数・Enum・dataclass群。
変更時は数値の意味と根拠（建築数量積算基準の条項）を必ず確認すること。
"""

from dataclasses import dataclass
from enum import Enum
from math import isfinite


# =============================================================================
# 建築数量積算基準 - 定数定義
# =============================================================================

class CalculationMode(Enum):
    """
    積算モード定義

    STANDARD: 実装済みの基準規則と案件設定による積算
    NET: 控除下限を適用しない形状計算（施工面全体の実測値ではない）
    DIFF: 差分分析（収益性予測用）
    """
    STANDARD = "standard"
    NET = "net"
    DIFF = "diff"


# 公共建築数量積算基準 閾値
SMALL_OPENING_THRESHOLD = 0.5      # m² - 0.5m²以下の開口は控除しない


def resolve_small_opening_threshold(settings) -> float:
    """小開口の控除下限（m²）を案件設定から解決する（S9・2026-08-07）

    Project.settings.small_opening_threshold_m2。未設定・不正値は既定 0.5
    A式・B式の両方がこの1関数を通る＝閾値の二重定義を作らない。
    """
    raw = (settings or {}).get("small_opening_threshold_m2")
    if raw is None:
        return SMALL_OPENING_THRESHOLD
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return SMALL_OPENING_THRESHOLD
    if isinstance(raw, bool) or not isfinite(value) or value < 0:
        return SMALL_OPENING_THRESHOLD
    return value


def opening_deduction_area(width, height, area=None) -> float:
    """開口1件の控除面積（m²）。area 列（円形は π/4·d²）を SSoT に、
    無ければ従来どおり width×height（既存データはこちら＝数値不変）"""
    if area is not None:
        return float(area)
    return float(width or 0) * float(height or 0)
CONNECTION_THRESHOLD = 1.0          # m² - 1.0m²以下の接続部は控除しない
# 接続（接している）かを見る時に、面を外へ押し出す長さ（m）。立体の座標は 0.5mm の格子にそろえてある
# （spatial_queries.generated_solid_sql）ので、格子の半分にすると、ぴったり接する面（0）と 0.5mm の重なり・
# すき間を取り違えない（2026-11-12・計画の追記 7 の確認 H）。1mm だった時は、相手が面を 0.5mm 越えて重なる時に
# 接続を拾わず、重なった相手の薄い部分の面と同じ位置の型枠を 2 回数えていた（岐阜薬科大学の照合）。
# 幾何 B（spatial_queries）が使う。積算式 A（estimation_service）は座標を格子にそろえずに見るので、この値では
# 0 と 0.5mm を分けられない。A は B の種類では比べるための値なので、2026-11-12 の時点では 1mm のまま（第 2 版の一覧）。
CONTACT_PROBE_M = 0.00025
# 接しているとみなすすき間（m）。AI が読んだ位置の誤差で、本当は接している部材の間に 0.5〜2mm のすき間ができる
# （岐阜薬科大学の照合。梁の端が隣の梁・床板に接していないとして型枠に数えられ、28 部材で 7.12㎡ 多かった・
# 2026-11-13 計画の追記 10）。建物で意図して空けるすき間（構造スリット・エキスパンションジョイント）は 20mm 以上
# なので、2mm 以下は接している。接続の決まり（1.0㎡ の判定・梁と床板・小口）は変えない。幾何 B は「面の外側
# CONTACT_PROBE_M から CONTACT_REACH_M までの区間に相手がいるか」で見る（格子の半分の余裕で、2.0mm を拾い 2.5mm を
# 拾わない）。積算式 A（estimation_service）は比べるための値なので使わない（CONTACT_PROBE_M の説明と同じ）。
CONTACT_GAP_M = 0.002
CONTACT_REACH_M = round(CONTACT_GAP_M + CONTACT_PROBE_M, 6)   # 2.25mm（SQL に書く値なので 2 進の端数を落とす）

# 帳票に印字する小口の扱い。案件ごとの選択は廃止した（基準 第4編第2章第2節 (3)2)、(4)2)、(5)2)）。
# 帳票は calculation_rule_notes(settings) を通して、案件の積算の設定と一緒に印字する。
EDGE_FACE_RULE_NOTE = "小口: 公共建築数量積算基準による。床板は底面のみ、梁・壁は接続していない端のみ計上"
FINISH_TOLERANCE = 0.05             # m  - 0.05m以下の仕上げ凹凸は無視

# 法線ベクトル判定閾値
NORMAL_THRESHOLD_VERTICAL = 0.9     # |nz| > 0.9 で水平面と判定
NORMAL_THRESHOLD_HORIZONTAL = 0.1   # |nz| < 0.1 で垂直面と判定

# Phase 9: 自動スナップ閾値（Human-in-the-Loop設計）
# これらの閾値未満のずれは自動修正し、警告を出さない
AUTO_SNAP_COLUMN_TO_WALL_MM = 30    # mm - 柱が壁からはみ出している場合のスナップ閾値
AUTO_SNAP_BEAM_TO_COLUMN_MM = 50    # mm - 梁端が柱中心からずれている場合のスナップ閾値
AUTO_SNAP_OVERLAP_TOLERANCE_MM = 10 # mm - 部材間の許容重複量（これ以下なら調整）

# Phase 9: 角度スナップ閾値（PostGIS誤差回避）
ANGLE_SNAP_TOLERANCE_DEG = 0.1      # 度 - 89.9〜90.1度を90度に補正

# Phase 9: 微小部材フィルタ（ゴミ掃除）
MIN_CROSS_SECTION_AREA_MM2 = 100    # mm² - これ未満の断面積は自動削除
MIN_DIMENSION_MM = 10               # mm - 幅または奥行がこれ未満なら自動削除
MIN_SHORTEST_EDGE_MM = 5            # mm - 最短辺がこれ未満なら自動削除

# Phase 9: アスペクト比による部材分類（確信度0.25〜0.80時に適用）
ASPECT_RATIO_COLUMN_MAX = 1.5       # 1:1〜1:1.5は柱(COL)に分類
ASPECT_RATIO_WALL_MIN = 3.0         # 1:3以上は壁(WAL)に分類


# Priority Definition (Lower number = Higher priority)
# 翔理論: 19エージェント完全対応版
# 優先度は「高優先=先に計算する」を意味し、Boolean減算時に残す側を決定
PRIORITY_MAP = {
    # 公共建築数量積算基準 第4編第2章第2節 2)「躯体の区分の順序」。数の小さい方が「さきの部分」で、
    # あとの部分から重なりを引く（内法で測る）。
    'FND': 1,   # 独立基礎
    'FGB': 2,   # 基礎梁
    'PIT': 2,   # ピット・人通口・釜場（基礎梁とは引き合わない）
    'COL': 3,   # 柱
    'GIR': 4,   # 大梁
    'BEM': 5,   # 小梁（内法は大梁まで）
    'SLA': 6,   # スラブ（旧表記）
    'SLB': 6,   # 床板（底盤の印のものは BSE）
    'DOM': 6,   # 土間
    'WAL': 7,   # 壁（床板に接する内法）
    'HRW': 7,   # 手摺壁・腰壁
    # 第1章第2節「…壁、階段及びその他」。庇・パラペットは「その他」で階段のあと（2026-11-28 に
    # パラペット・庇 → 階段 の逆順を直した）。階段の箱は面の接触の相手にしない（spatial_queries の面の接触）
    'STR': 8,   # 階段
    'PAR': 9,   # パラペット（その他）
    'EVE': 9,   # 庇（その他）
    'OPN': 10,  # 壁開口・スラブ開口（部材間の引き算の対象外）
    'RWL': 11,  # 予備
    'OTH': 12,  # その他・ゴミデータ候補
}

# 同じ種類どうしにも順序を付ける部材。重なった所は先の部材に属し、あとの部材から引く。
# 梁（2026-11-07）に加え、壁・手摺壁・床板・土間も同じ扱いにした（2026-11-11）。
#   基準 第4編第2章第2節 4)「互いに接続する壁の部分は、原則としてさきに計測・計算した部分に属する」
#   （布基礎・基礎梁等もこれに準ずる）。重なりを両方の部材で数えない。
# どちらが先かの定めは基準に無いので判断: 既定は東西方向に長い部材が先、次に南の位置、西の位置、
# 最後に部材の ID の順（入力の順で数量が変わらないようにする）。案件の設定 same_type_order で
# 南北方向に長い部材を先にできる（resolve_same_type_order）。
# 種類が違う同じ順位の組（壁×手摺壁、床板×土間など）は順序を付けず、確定前の確認に出す。
SAME_TYPE_ORDERED_TYPES = ('FGB', 'GIR', 'BEM', 'SLA', 'SLB', 'DOM', 'WAL', 'HRW', 'BSE')

# 底盤（2026-11-12・計画の追記 6）。床板 SLB・SLA の底面の扱いに「底盤」（bottom_face_policy='base'。
# 積算準備の「底盤として扱う」）を選んだものは、区分の順序の上で基礎の区分の底盤として計る:
#   基準 第4編第2章第2節 2)「各部分の計測・計算は、第１章第２節の躯体の区分の順序に従い」、
#   第1章第2節(1)4) 底盤（基礎スラブ）は基礎。壁式構造の壁は「基礎上面から屋上床板上面までの垂直材」
#   （第1章第2節(5)・第2章第2節 3)）なので、底盤に食い込んだ壁の箱の所は底盤のもの。
# 「計上しない」（'exclude'）は底面の型枠を外すだけで、順序は床板のまま（取込は地盤の上の床すべて
# ＝土間・耐圧盤・基礎スラブを区別せずに付けるので、土間を基礎の順序にしない）。
# 底盤の底面も計上しない（(1)4)② 型枠は傾斜部分だけ）。壁式構造の「壁と床板の接続」は底盤に当てない
# （底盤は床板ではない。1.0㎡ の判定）。そのほかの面の規則は部材の種類 SLB・SLA のまま。
BASE_SLAB_ORDER_KIND = 'BSE'
BASE_SLAB_TYPES = ('SLB', 'SLA')
BASE_SLAB_POLICY = 'base'
# 底面の型枠を計上しない底面の扱い（人の「計上しない」と「底盤」）
BOTTOM_FACE_EXCLUDED_POLICIES = ('exclude', BASE_SLAB_POLICY)


def base_slab_policy_error(member_type, bottom_face_policy):
    """「底盤」（'base'）は床板（SLB・SLA）だけに選べる（2026-11-12）。違反なら利用者向けの文、なければ None。

    梁などに付くと底面の型枠を外してしまう。API の部材の作成・部分更新・一括変更・旧い全体更新が、この 1 つで判定する。
    """
    kind = str(getattr(member_type, "value", member_type))
    if bottom_face_policy == BASE_SLAB_POLICY and kind not in BASE_SLAB_TYPES:
        return "「底盤」は床板（SLB・SLA）だけに選べます"
    return None


def member_order_kind(member_type, bottom_face_policy):
    """区分の順序に使う区分。底盤の印の床板は 'BSE'、ほかは部材の種類のまま（2026-11-12）。

    SQL 側は spatial_queries.member_order_kind_sql（試験で全組を照合）。土間（DOM）は底面を数えない
    種類で、底盤の対象ではない（種類のまま）。
    """
    if member_type in BASE_SLAB_TYPES and bottom_face_policy == BASE_SLAB_POLICY:
        return BASE_SLAB_ORDER_KIND
    return member_type

# 同じ種類の部材が交わる所の順序（案件設定 same_type_order）
SAME_TYPE_ORDER_EAST_WEST_FIRST = "ew_first"
SAME_TYPE_ORDER_NORTH_SOUTH_FIRST = "ns_first"
SAME_TYPE_ORDERS = (SAME_TYPE_ORDER_EAST_WEST_FIRST, SAME_TYPE_ORDER_NORTH_SOUTH_FIRST)


def resolve_same_type_order(settings) -> str:
    """同じ種類の部材が交わる所で、どちらの向きの部材を先に計るか（2026-11-11）

    Project.settings.same_type_order。'ew_first'（東西方向に長い部材が先・既定）か
    'ns_first'（南北方向に長い部材が先）。未設定・不正値は既定。
    全件計算・バッチ・個別の再試行・編集直後の形状・体積の根拠・確定前の確認が
    この 1 関数を通る（順序の二重定義を作らない）。
    """
    raw = (settings or {}).get("same_type_order")
    return raw if raw in SAME_TYPE_ORDERS else SAME_TYPE_ORDER_EAST_WEST_FIRST


def resolve_cross_floor(settings) -> bool:
    """別の階に登録した部材との重なり・接続を判定するか（2026-11-11）

    Project.settings.cross_floor_contacts。既定は判定する（True）。基準に階で区切る定めは無く、
    立体は絶対座標なので、高さの違う階の部材とも重なり・接続を見る。
    False（真偽値の偽）だけが従来の「同じ階の部材だけ」に戻す。それ以外の値は既定。
    高さ（elevation）が同じ階どうしは、この設定によらず互いに相手にしない（spatial_queries）。
    """
    raw = (settings or {}).get("cross_floor_contacts")
    return raw if isinstance(raw, bool) else True


# 構造の種類（案件設定 structure_type・2026-11-11）
#   基準 第4編第1章第2節「躯体は、積算上一般に基礎、柱、梁、床板、壁、階段及びその他の各部分に区分する。
#   ただし、壁式構造の場合は、基礎、壁（壁梁を含む）、小梁、床板、階段及びその他の各部分に区分」。
#   壁式構造では区分の順序（＝さきの部分）が 基礎 → 壁 → 小梁 → 床板 → 階段 に変わり、
#   通則(2)2)「壁式構造における壁と床板の接続部」は面積によらず「さきの部分」（壁）で引く。
STRUCTURE_TYPE_RAHMEN = "rahmen"
STRUCTURE_TYPE_WALL = "wall"
STRUCTURE_TYPES = (STRUCTURE_TYPE_RAHMEN, STRUCTURE_TYPE_WALL)


def resolve_structure_type(settings) -> str:
    """構造の種類（2026-11-11）。'rahmen'（ラーメン構造・既定）か 'wall'（壁式構造）。

    Project.settings.structure_type。未設定・不正値は既定。積算式 A・幾何 B・確定前の確認・
    積算準備・帳票がこの 1 関数を通る。
    """
    raw = (settings or {}).get("structure_type")
    return raw if isinstance(raw, str) and raw in STRUCTURE_TYPES else STRUCTURE_TYPE_RAHMEN


# 基礎梁と柱の取り合い（案件設定 foundation_beam_column・2026-11-11）
#   基準 第4編第1章第2節: 基礎梁＝「基礎間、基礎梁間又は柱間をつなぐ横架材の内法部分」、
#   基礎柱＝「独立基礎上面から基礎梁上面まで」。柱が基礎梁の高さを通り、基礎梁は柱の面から面までの
#   内法になる＝取り合いは柱に属する（既定 column_through）。
#   beam_through は 2026-11-11 までの製品の扱い（基礎梁が先で、柱を基礎梁で切る）。
FOUNDATION_BEAM_COLUMN_THROUGH = "column_through"
FOUNDATION_BEAM_BEAM_THROUGH = "beam_through"
FOUNDATION_BEAM_COLUMN_CHOICES = (FOUNDATION_BEAM_COLUMN_THROUGH, FOUNDATION_BEAM_BEAM_THROUGH)
# column_through で順序が入れ替わる種類の組（さきの部分, あとの部分）。区分の順位（基礎梁 2・柱 3）に
# かかわらず、柱が基礎梁の「さきの部分」になる。ほかの組（ピットと柱など）の順序は変えない。
COLUMN_THROUGH_ORDER = ('COL', 'FGB')


def resolve_foundation_beam_column(settings) -> str:
    """基礎梁と柱の取り合い（2026-11-11）。'column_through'（柱を通す・既定）か 'beam_through'。

    Project.settings.foundation_beam_column。未設定・不正値は既定。
    """
    raw = (settings or {}).get("foundation_beam_column")
    return (raw if isinstance(raw, str) and raw in FOUNDATION_BEAM_COLUMN_CHOICES
            else FOUNDATION_BEAM_COLUMN_THROUGH)


# 最下階の柱と基礎柱（2026-11-14・翔さんの承認・基準 第4編第1章第2節(2)）。Project.settings.lowest_column_bottom。
# 決め方は services/lowest_column.py。既定は基準どおり（最下階の柱は基礎梁上面から＋基礎柱を数える）
LOWEST_COLUMN_STANDARD = "standard"
LOWEST_COLUMN_BEAM_TOP = "beam_top"
LOWEST_COLUMN_FLOOR = "floor"
LOWEST_COLUMN_CHOICES = (LOWEST_COLUMN_STANDARD, LOWEST_COLUMN_BEAM_TOP, LOWEST_COLUMN_FLOOR)


def resolve_lowest_column_bottom(settings) -> str:
    """最下階の柱と基礎柱の数え方（未設定・不正値は基準どおり）"""
    raw = (settings or {}).get("lowest_column_bottom")
    return raw if isinstance(raw, str) and raw in LOWEST_COLUMN_CHOICES else LOWEST_COLUMN_STANDARD


# 土間と基礎梁の取り合い（2026-11-24・翔さん決定 04:1x「仕様で数字が変わる選び方は製品の中で案件ごとに聞く」・問 C-008）。
# Project.settings.slab_beam_contact。既定は基準どおり（基礎梁がさきの部分・土間があとの部分で、基礎梁の側面のうち
# 土間が接する所は接続部として引く。通則(2)2)「梁と床板」）。土間を基礎梁の後に打つ（後打ち）現場で、その所に型枠が
# 要る時は "keep"（引かない）を選ぶ。効くのは基礎梁（FGB）の面に土間が接する所だけ。土間とみなすのは、種類 DOM・
# 底面を「計上しない」にした床板・取込で地盤の上と読んだ床板（底面の扱いが未設定）。底盤（'base'）は基礎なので当てない。
SLAB_BEAM_CONTACT_DEDUCT = "deduct"
SLAB_BEAM_CONTACT_KEEP = "keep"
SLAB_BEAM_CONTACT_CHOICES = (SLAB_BEAM_CONTACT_DEDUCT, SLAB_BEAM_CONTACT_KEEP)


def resolve_slab_beam_contact(settings) -> str:
    """土間が接する基礎梁の側面を引くか（未設定・不正値は基準どおり 'deduct'）"""
    raw = (settings or {}).get("slab_beam_contact")
    return raw if isinstance(raw, str) and raw in SLAB_BEAM_CONTACT_CHOICES else SLAB_BEAM_CONTACT_DEDUCT


def geometry_option_params(settings) -> dict:
    """幾何計算の SQL に渡す案件設定（バインド変数 ns_first・cross_floor・wall_structure・column_through）"""
    return {
        "ns_first": resolve_same_type_order(settings) == SAME_TYPE_ORDER_NORTH_SOUTH_FIRST,
        "cross_floor": resolve_cross_floor(settings),
        "wall_structure": resolve_structure_type(settings) == STRUCTURE_TYPE_WALL,
        "column_through": resolve_foundation_beam_column(settings) == FOUNDATION_BEAM_COLUMN_THROUGH,
    }

# あとの部分でも引かない組（あとの部分, さきの部分）。
# 基準 (4)1) と (1)4)①「柱との取り合い部分の床板（底盤）の欠除はないものとする」。
NO_SUBTRACTION_PAIRS = frozenset({('SLA', 'COL'), ('SLB', 'COL'), ('DOM', 'COL'), ('BSE', 'COL')})

# 区分の順序の表（部材の種類と順序の区分・2026-11-12）。順序の比べ（減算・接続の先後・確定前の確認）は
# この表を使う。部材の種類の表 PRIORITY_MAP に、順序の区分の底盤（BSE）を柱のあと・大梁の前に足したもの。
# 基礎柱は底盤の厚みを通り（「独立基礎上面から基礎梁上面まで」）、底盤は柱を欠除しない（NO_SUBTRACTION_PAIRS）。
ORDER_KIND_PRIORITY_MAP = {**PRIORITY_MAP, BASE_SLAB_ORDER_KIND: 3.5}

# 壁式構造の区分の順序。ラーメン構造（PRIORITY_MAP）と違うのは壁・小梁・床板の並びだけ:
# 基礎（独立基礎・基礎梁・ピット）→ 柱 → 壁（壁梁を含む: WAL・HRW）→ 小梁（GIR・BEM。
# 壁の面から面まで）→ 床板（SLB・SLA・DOM。壁の内法）→ 階段 → その他（パラペット・庇等）。
# 柱は壁式構造の区分に無いが、入力された時はラーメン構造と同じく基礎のあと・壁の前に置く（判断）。
# 大梁（GIR）と小梁（BEM）の順は変えない（大梁を先にし、小梁が大梁に接する内法になる）。
# 底盤（BSE）はラーメン構造と同じく柱のあと（基礎柱は底盤を通る）・壁より先（壁は「基礎上面から」・2026-11-12）。
WALL_STRUCTURE_PRIORITY_MAP = {
    **ORDER_KIND_PRIORITY_MAP,
    'WAL': 4, 'HRW': 4,
    'GIR': 5,
    'BEM': 6,
    'SLA': 7, 'SLB': 7, 'DOM': 7,
}
# 壁式構造で「壁と床板の接続部」に当たる種類（通則(2)2)）
WALL_STRUCTURE_WALL_TYPES = ('WAL', 'HRW')
WALL_STRUCTURE_SLAB_TYPES = ('SLB', 'SLA', 'DOM')


def member_priority_map(settings) -> dict:
    """区分の順位（数の小さい方が「さきの部分」）。構造の種類で決まる。"""
    if resolve_structure_type(settings) == STRUCTURE_TYPE_WALL:
        return WALL_STRUCTURE_PRIORITY_MAP
    return ORDER_KIND_PRIORITY_MAP


def member_precedes(early: str, late: str, settings) -> bool:
    """種類 early が種類 late の「さきの部分」か（区分の順序と案件の設定）。

    SQL 側は spatial_queries.type_precedes_sql が同じ規則を作る（試験で全組を照合）。
    同じ種類どうしは False（順序は位置で決める: spatial_queries._same_type_order_key）。
    """
    if early == late:
        return False
    if resolve_foundation_beam_column(settings) == FOUNDATION_BEAM_COLUMN_THROUGH:
        if (early, late) == COLUMN_THROUGH_ORDER:
            return True
        if (late, early) == COLUMN_THROUGH_ORDER:
            return False
    ranks = member_priority_map(settings)
    return ranks.get(early, 99) < ranks.get(late, 99)


def member_cuts(early: str, late: str, settings) -> bool:
    """種類 early の部材が、重なる種類 late の部材から引かれるか（さきの部分で、引かない組でない）"""
    return member_precedes(early, late, settings) and (late, early) not in NO_SUBTRACTION_PAIRS


# 案件ごとの積算の設定（2026-11-11）。既定は基準どおり（基準に定めの無いものは判断した既定）。
# 積算準備（readiness）・帳票（calculation_rule_notes）・根拠（formwork_b の input_values）が同じ表を使う。
QUANTITY_OPTION_DEFAULTS = {
    "structure_type": STRUCTURE_TYPE_RAHMEN,
    "same_type_order": SAME_TYPE_ORDER_EAST_WEST_FIRST,
    "foundation_beam_column": FOUNDATION_BEAM_COLUMN_THROUGH,
    "cross_floor_contacts": True,
    "lowest_column_bottom": LOWEST_COLUMN_STANDARD,
    "slab_beam_contact": SLAB_BEAM_CONTACT_DEDUCT,
}
QUANTITY_OPTION_CHOICES = {
    "structure_type": STRUCTURE_TYPES,
    "same_type_order": SAME_TYPE_ORDERS,
    "foundation_beam_column": FOUNDATION_BEAM_COLUMN_CHOICES,
    "cross_floor_contacts": (True, False),
    "lowest_column_bottom": LOWEST_COLUMN_CHOICES,
    "slab_beam_contact": SLAB_BEAM_CONTACT_CHOICES,
}
QUANTITY_OPTION_TITLES = {
    "structure_type": "構造の種類",
    "same_type_order": "同じ種類の部材が交わる所",
    "foundation_beam_column": "基礎梁と柱の取り合い",
    "cross_floor_contacts": "別の階に登録した部材との重なり・接続",
    "lowest_column_bottom": "最下階の柱と基礎柱",
    "slab_beam_contact": "土間が接する基礎梁の側面",
}
QUANTITY_OPTION_LABELS = {
    "structure_type": {STRUCTURE_TYPE_RAHMEN: "ラーメン構造", STRUCTURE_TYPE_WALL: "壁式構造"},
    "same_type_order": {SAME_TYPE_ORDER_EAST_WEST_FIRST: "東西方向の部材を先に計る",
                        SAME_TYPE_ORDER_NORTH_SOUTH_FIRST: "南北方向の部材を先に計る"},
    "foundation_beam_column": {FOUNDATION_BEAM_COLUMN_THROUGH: "柱を通す（基礎梁は柱の面から面まで）",
                               FOUNDATION_BEAM_BEAM_THROUGH: "基礎梁を通す（柱を基礎梁で切る）"},
    "cross_floor_contacts": {True: "判定する", False: "判定しない（階ごとに独立）"},
    "lowest_column_bottom": {
        LOWEST_COLUMN_STANDARD: "最下階の柱は基礎梁上面から・基礎柱も数える",
        LOWEST_COLUMN_BEAM_TOP: "最下階の柱は基礎梁上面から・基礎柱は数えない",
        LOWEST_COLUMN_FLOOR: "柱は階の床から（基礎梁上面から延ばさない）",
    },
    "slab_beam_contact": {
        SLAB_BEAM_CONTACT_DEDUCT: "引く（土間は基礎梁と同時か先に打つ・接続部）",
        SLAB_BEAM_CONTACT_KEEP: "引かない（土間は基礎梁の後に打つ・後打ち）",
    },
}
# 不正値の 422 の文言（PUT /api/projects/{id}）
QUANTITY_OPTION_ERRORS = {
    "structure_type": "構造の種類は rahmen（ラーメン構造）か wall（壁式構造）を指定してください",
    "same_type_order": "同じ種類の部材が交わる所の順序は ew_first（東西方向が先）か ns_first（南北方向が先）を指定してください",
    "foundation_beam_column": "基礎梁と柱の取り合いは column_through（柱を通す）か beam_through（基礎梁を通す）を指定してください",
    "cross_floor_contacts": "別の階の部材との重なりの判定は true か false を指定してください",
    "lowest_column_bottom": ("最下階の柱と基礎柱は standard（基準どおり）・beam_top（基礎柱は数えない）・"
                             "floor（階の床から）のどれかを指定してください"),
    "slab_beam_contact": "土間が接する基礎梁の側面は deduct（引く）か keep（引かない・後打ち）を指定してください",
}


def resolve_calculation_options(settings) -> dict:
    """6 つの積算の設定の、計算に使う値（未設定・不正値は既定）"""
    return {
        "structure_type": resolve_structure_type(settings),
        "same_type_order": resolve_same_type_order(settings),
        "foundation_beam_column": resolve_foundation_beam_column(settings),
        "cross_floor_contacts": resolve_cross_floor(settings),
        "lowest_column_bottom": resolve_lowest_column_bottom(settings),
        "slab_beam_contact": resolve_slab_beam_contact(settings),
    }


def calculation_rule_notes(settings) -> list[str]:
    """帳票に印字する積算の扱い（案件の設定ごとに 1 行と、小口の扱い）。

    既定値（基準どおり）か、案件で選んだ値かを必ず書く。値は計算と同じ resolve_* を通す。
    """
    notes = []
    for key, value in resolve_calculation_options(settings).items():
        default = QUANTITY_OPTION_DEFAULTS[key]
        label = QUANTITY_OPTION_LABELS[key][value]
        if value == default:
            notes.append(f"{QUANTITY_OPTION_TITLES[key]}: {label}（既定・基準どおり）")
        else:
            notes.append(f"{QUANTITY_OPTION_TITLES[key]}: {label}（案件の設定。既定は"
                         f"{QUANTITY_OPTION_LABELS[key][default]}）")
    notes.append(EDGE_FACE_RULE_NOTE)
    return notes


def calculation_settings_summary(settings) -> str:
    """積算の設定の 1 行の要約（積算準備の hint_ja）。既定と違う設定には「（変更）」を付ける"""
    parts = []
    for key, value in resolve_calculation_options(settings).items():
        mark = "" if value == QUANTITY_OPTION_DEFAULTS[key] else "（変更）"
        parts.append(f"{QUANTITY_OPTION_TITLES[key]}: {QUANTITY_OPTION_LABELS[key][value]}{mark}")
    return "／".join(parts)


# ハイブリッド読込（第1段・2026-06-11 改訂）で書込B(SFCGAL幾何)を採用する部材型ホワイトリスト。
# B の面モデル（垂直面＋GIR/BEM/SLA/SLB/FGB の底面・上面除外）が正しく機能する型のみ。
# 形状特異型は書込A(積算式)を採用する:
#   STR(階段=斜面/蹴上げ) / PIT(内面+底面) / RWL(擁壁=片面のみ) / EVE(庇=底面のみ)
#   特殊型枠7種(MIZ/KMB/JTK/YDS/LAS/UCH/SUC)は B が計算対象外
HYBRID_B_TYPES = ('COL', 'GIR', 'BEM', 'WAL', 'SLB', 'SLA', 'FND', 'FGB', 'PAR', 'HRW', 'DOM')


# 拾いの基準（projects.quantity_basis・2026-08-10 P0）の表示ラベル。
# 檀社長の業務構造:「組（元請）に出すのは設計図ベース／職人に渡すのは施工図ベース」。
# 帳票に必ず刷る＝この数字がどちらの図面から拾ったものかを、出し先が取り違えないため
QUANTITY_BASIS_LABELS = {
    "design": "設計図（構造寸法）ベース",
    "shop": "施工図ベース",
}


def quantity_basis_label(basis) -> str:
    """拾いの基準の表示ラベル。未知の値は隠さずそのまま見せる（沈黙を作らない）"""
    return QUANTITY_BASIS_LABELS.get(basis, f"不明（{basis}）")


# 開口（openings テーブル）を型枠数量へ反映する部材型（2026-08-01 段階1-4）。
# 積算A: estimation_service._calc_wall（両面控除）/ _calc_slab（底面1面控除）
# 幾何B: spatial_queries.SELECT_WALL_OPENINGS（小開口の加算戻し）
#        / SELECT_SLAB_OPENINGS（閾値超の底面控除）
# A・B の両系統がこの2型だけを見ている。増やすときは A/B を同時に直すこと
# （片方だけ増やすと採用値が系統によって食い違い、どちらが正なのか誰にも分からなくなる）。
# ここに無い型に開口が登録された場合は「黙って無視」ではなく、
# API が警告を返し、積算の根拠文にも反映していない事実を明記する。
OPENING_AWARE_TYPES = ('WAL', 'SLB')


@dataclass
class VerificationResult:
    """検証結果を格納するデータクラス"""
    is_valid: bool
    total_solid_volume: float
    total_net_volume: float
    volume_difference: float
    invalid_geometry_count: int
    messages: list[str]
