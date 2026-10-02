"""型枠計算結果データクラス（循環import回避のため独立モジュール化）"""
from dataclasses import dataclass


@dataclass
class FormworkResult:
    """型枠計算結果"""
    member_id: str
    member_name: str
    member_type: str
    gross_area: float       # 控除前の型枠面積
    deduction: float        # 控除面積
    net_area: float         # 有効型枠面積（= gross - deduction）
    concrete_volume: float  # コンクリート体積
    reasons: list           # 計算根拠
    has_error: bool = False             # S1-3: 計算エラーフラグ
    # 型枠区分（S1-B 追加・檀社長社内フォーマット用）
    formwork_type: str = "NORMAL"      # NORMAL / EXPOSED
    location_type: str = "ABOVE_GROUND"  # FOUNDATION / ABOVE_GROUND / EQUIPMENT_FOUNDATION
    bottom_formwork: dict | None = None
