"""Carry explicit limits of a quantity model through approval and exports."""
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
