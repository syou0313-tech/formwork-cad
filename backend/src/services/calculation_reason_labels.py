"""計算根拠の種類（calculation_reasons.calculation_type）の、画面に出す名前（2026-11-15・壁打ちの頼み）。

計算詳細の計算根拠は、種類の名前（formwork_b など）を英語のまま出していた。実務の人の言葉に置き換える。
名前の表はここだけに置き、API（計算根拠の一覧）が行ごとに type_label を返す。backend が書く種類に名前が無いと
試験（tests/test_calculation_reason_labels.py）が落ちる。
"""
from __future__ import annotations

REASON_TYPE_LABELS: dict[str, str] = {
    "formwork": "型枠（積算式）",
    "error": "計算の誤り（積算式）",
    "formwork_b": "型枠（形の計算）",
    "formwork_b_error": "計算の誤り（形の計算）",
    "geometry_volume_before_openings": "体積（開口を引く前）",
    "opening_deduction": "開口の控除",
    "lowest_column": "最下階の柱・基礎柱",
}


def reason_type_label(calculation_type: str | None) -> str:
    """画面に出す名前。表に無い種類は種類の名前のまま（黙って空にしない）"""
    if not calculation_type:
        return "（種類なし）"
    return REASON_TYPE_LABELS.get(calculation_type, calculation_type)
