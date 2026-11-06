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
    # Phase 1: 基礎・地中（最優先）
    'FND': 1,   # 基礎
    'FGB': 1,   # 地中梁
    'PIT': 1,   # ピット・人通口・釜場
    # Phase 2: 柱
    'COL': 2,   # 柱
    # Phase 3: 梁
    'GIR': 3,   # 大梁
    'BEM': 3,   # 小梁
    # Phase 4: 壁
    'WAL': 4,   # 壁
    'HRW': 4,   # 手摺壁・腰壁
    # Phase 5: スラブ・土間
    'SLA': 5,   # スラブ（旧表記）
    'SLB': 5,   # スラブ
    'DOM': 5,   # 土間
    # Phase 6: 屋上・外部
    'PAR': 6,   # パラペット
    'EVE': 6,   # 庇
    # Phase 7: 階段
    'STR': 7,   # 階段
    # Phase 8: 開口（控除用）
    'OPN': 8,   # 壁開口・スラブ開口
    # Phase 9: その他
    'RWL': 9,   # 予備
    'OTH': 10,  # その他・ゴミデータ候補
}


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
