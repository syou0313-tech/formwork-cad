"""Carry explicit limits of a quantity model through approval and exports."""
PARTITION_FORMWORK_NOTE = (
    "人工分割・体積のみ検算の部材です。型枠は人工切断面を含む可能性があり、"
    "実際に施工する面・接触控除を別途検算する必要があります"
)


def quantity_review_notes(properties) -> list[str]:
    if not isinstance(properties, dict):
        return []
    if (properties.get("audit_artificial_partition") is True
            or properties.get("audit_volume_validation_only") is True
            or properties.get("quantity_validation") == "volume_only"):
        return [PARTITION_FORMWORK_NOTE]
    return []
