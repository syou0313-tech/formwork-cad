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

# 帳票に印字する小口の扱い。案件ごとの選択は廃止した（基準 第4編第2章第2節 (3)2)、(4)2)、(5)2)）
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
    'SLB': 6,   # 床板・底盤
    'DOM': 6,   # 土間
    'WAL': 7,   # 壁（床板に接する内法）
    'HRW': 7,   # 手摺壁・腰壁
    'PAR': 8,   # パラペット
    'EVE': 8,   # 庇
    'STR': 9,   # 階段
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
SAME_TYPE_ORDERED_TYPES = ('FGB', 'GIR', 'BEM', 'SLA', 'SLB', 'DOM', 'WAL', 'HRW')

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


def geometry_option_params(settings) -> dict:
    """幾何計算の SQL に渡す案件設定（バインド変数 ns_first・cross_floor）"""
    return {
        "ns_first": resolve_same_type_order(settings) == SAME_TYPE_ORDER_NORTH_SOUTH_FIRST,
        "cross_floor": resolve_cross_floor(settings),
    }

# あとの部分でも引かない組（あとの部分, さきの部分）。
# 基準 (4)1) と (1)4)①「柱との取り合い部分の床板（底盤）の欠除はないものとする」。
NO_SUBTRACTION_PAIRS = frozenset({('SLA', 'COL'), ('SLB', 'COL'), ('DOM', 'COL')})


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
