"""Carry explicit limits of a quantity model through approval and exports."""
import math

PARTITION_FORMWORK_NOTE = (
    "人工分割・体積のみ検算の部材です。型枠は人工切断面を含む可能性があり、"
    "実際に施工する面・接触控除を別途検算する必要があります"
)


STAIR_SIDE_NOT_COUNTED_NOTE = "階段の側板のせいが未入力のため、側板（ささら）は未計上です"
STAIR_LANDING_NOT_COUNTED_NOTE = "階段の踊り場の幅・奥行が未入力のため、踊り場は未計上です"


def _stair_notes(properties: dict) -> list[str]:
    """計算はするが面が欠けている階段を、未計上と分かるように帳票まで運ぶ（基準 (6)2)）。"""
    notes = []
    if not properties.get("side_depth"):
        notes.append(STAIR_SIDE_NOT_COUNTED_NOTE)
    if not (properties.get("landing_width") and properties.get("landing_depth")):
        notes.append(STAIR_LANDING_NOT_COUNTED_NOTE)
    return notes


def quantity_review_notes(properties, member_type=None) -> list[str]:
    if str(getattr(member_type, "value", member_type) or "") == "STR":
        return _stair_notes(properties if isinstance(properties, dict) else {})
    if not isinstance(properties, dict):
        return []
    if (properties.get("audit_artificial_partition") is True
            or properties.get("audit_volume_validation_only") is True
            or properties.get("quantity_validation") == "volume_only"):
        return [PARTITION_FORMWORK_NOTE]
    return []


def valid_quantity_value(value) -> bool:
    """数量として利用可能な有限・非負値。未保存とboolは数量ではない。"""
    try:
        return (value is not None and not isinstance(value, bool)
                and math.isfinite(float(value)) and float(value) >= 0)
    except (TypeError, ValueError, OverflowError):
        return False


def stored_quantity_errors(area, concrete_volume) -> list[str]:
    """保存欠損と実数量0を区別する。読取と凍結値の再計算応答で共用する。"""
    errors = []
    for value, missing, invalid in (
        (area, "保存された数量がありません", "保存された面積が不正です"),
        (concrete_volume, "保存された体積がありません", "保存された体積が不正です"),
    ):
        if value is None:
            errors.append(missing)
            continue
        if not valid_quantity_value(value):
            errors.append(invalid)
    return errors


# 同じ階に図面との対応が未解決の部材があるため、計算を見送った部材の文（estimation_service が保存する）
FLOOR_EVIDENCE_PENDING = ("同じ階の部材に原図との対応が未解決の入力があります。"
                          "接触・重複控除への影響を確定できないため、根拠確認後に再計算してください")
MEMBER_EVIDENCE_PENDING = "原図との対応根拠が未解決です: "
# 天端を読めないまま 0 で置いた部材（値の契約の「不明」・2026-11-28・読取のハーネスの段 1 の (3)）。その部材だけを計算から外す
# （同じ階のほかの部材は止めない。依存する部材だけに絞る作りは段 1 の (4)）。判定は value_sources.placed_zero_tops
UNKNOWN_TOP_PENDING = ("天端の高さが図面から読めていません（読めないまま 0 で置いた値は数量に使いません）。"
                       "読取確認で天端の高さを入れてください")


def skipped_for_unknown_top(row) -> bool:
    """天端が不明のために計算から外した部材か（読取確認で天端を入れて積算すれば入る）"""
    if row.get("is_locked") or row.get("is_locked_by_approval"):
        return False      # 凍結した部材は計算し直さない
    return (row.get("a_reason_type") == "error" and row.get("b_error_reason") is None   # 形の計算の失敗は部材の欄で直す
            and UNKNOWN_TOP_PENDING in (row.get("a_reason") or ""))


def skipped_for_evidence(row) -> bool:
    """図面との対応が未解決のために計算を見送った部材か（その部材自身の計算の失敗ではない。片付けて積算すれば入る）"""
    if row.get("is_locked") or row.get("is_locked_by_approval"):
        return False        # 凍結した部材は計算し直さない（片付けても入らない）
    reason = row.get("a_reason") or ""
    return (row.get("a_reason_type") == "error" and row.get("b_error_reason") is None
            and (FLOOR_EVIDENCE_PENDING in reason or MEMBER_EVIDENCE_PENDING in reason))


def calculation_row_errors(row) -> list[str]:
    """部材 1 つの計算の誤りと、保存値の欠け・不正（集計と積算準備が同じ判定を使う）。

    row は formwork_area（採用した面積）・concrete_volume・a_reason_type・a_reason・b_error_reason・
    is_locked・is_locked_by_approval を持つ辞書。ロック・承認済みの部材は、凍結した値を使うので計算の誤りを見ない。
    """
    errors = []
    if not (row.get("is_locked") or row.get("is_locked_by_approval")):
        if row.get("a_reason_type") == "error":
            errors.append(row.get("a_reason") or "部材の計算が失敗しています")
        if row.get("b_error_reason") is not None:
            errors.append(row["b_error_reason"] or "立体計算が失敗しています。入力形状を確認して再計算してください")
    errors.extend(stored_quantity_errors(row.get("formwork_area"), row.get("concrete_volume")))
    return errors


def evidence_quantity_errors(rows, statuses: dict) -> dict[str, list[str]]:
    """Unresolved geometry cannot contribute itself or certify dependent floor quantities.

    Saved contact/overlap deductions do not retain a complete dependency graph. Until
    the source correspondence is resolved, no member on that floor is a known subtotal.
    This is deliberately conservative; distance from a provisional position is not proof.
    """
    blocked_floors = set()
    errors = {}
    for row in rows:
        mid = str(row["id"])
        state = statuses[mid]
        if not state.get("quantity_blocking"):
            continue
        blocked_floors.add(str(row.get("floor_id")))
        pending = [issue["message"] for issue in state.get("evidence_review", {}).get("issues", [])
                   if not issue.get("resolved")]
        errors[mid] = [MEMBER_EVIDENCE_PENDING + " / ".join(pending)]
    for row in rows:
        mid = str(row["id"])
        if mid not in errors and str(row.get("floor_id")) in blocked_floors:
            errors[mid] = [FLOOR_EVIDENCE_PENDING]
    return errors
