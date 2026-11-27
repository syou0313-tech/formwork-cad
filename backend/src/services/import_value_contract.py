"""取込の時に、部材の値を値の契約へ写す（2026-11-28・読取のハーネス 段 1 の (2)・作業指示書 W4）。

図面の読取の 2 系統（符号の一覧を使う読み・従来の読み）は、どちらも import_pipeline_service の部材の登録を通る。
そこで、縦・横・高さ・天端の高さの 4 つを、値の契約（services/value_contract.py）の形で部材の properties の
`value_contract` に置く。保存の形（列・ai_extracted）は変えず、数量の列も書き換えない（計算の入口で使うのは段 1 の (3)）。

決まり
- 状態は出どころの部品（services/value_sources.py の member_sources・contract_of）と同じ判定で決める。取込の時は
  人の記録が無いので、画面の「値の出どころ」が取込の直後に示す状態と同じになる（写しを持たない）
- 根拠の欠けは gaps に残して受ける（strict=False）。strict にすると、断面リストの頁だけ・文だけの記載まで「不明」になり、
  段 1 の (3) で計算から外れて、決めた変わってよい範囲（黙って 0 だった天端）を超えるため。頁の絶対の画素の枠が
  読みから来るようになる段 2 で strict へ寄せる
- 採用しなかった読み（同じ項目に読んだ別の値）は候補に全部残す（計画 第 3 節「候補を全部残す」）
- 同じ取込の中で後の段が値を書き換える時（柱と壁を下の階へ移す段・plan_vertical_members）は、その段が契約を作り直す
- 契約は取込の時の値の記録。人が後で列の値を直しても書き換えない。使う側は、契約の値と今の列の値が同じ時だけ
  契約の状態を使い、違えば出どころの部品で今の値を判定する
"""
from __future__ import annotations

from typing import Any, Mapping

from src.services.value_contract import (
    CONTRACT_VERSION, MAX_ITEMS, VALUE_CONTRACT_KEY, Candidate, ContractValue, readable_source,
)
from src.services.value_sources import (
    DIMENSIONS, Records, _number, _same, contract_of, member_sources, member_view, reading_fields,
)


def _other_readings(row: Mapping[str, Any], field: str, contract: ContractValue) -> list[Candidate]:
    """同じ項目に読んだ、採用の値・今の候補と違う値（天端の高さは読みの項目の意味が違うので見ない）"""
    if field == "level":
        return []
    evidence = (row.get("ai") or {}).get("input_evidence") or {}
    placement = evidence.get("placement") if isinstance(evidence.get("placement"), dict) else {}
    names = reading_fields(str(row.get("type")), field, placement.get("direction"))
    seen = [candidate.value for candidate in contract.candidates] + ([contract.value] if contract.known else [])
    # 部材のほかの寸法に採った読み（壁の厚さ・向きの無い梁の幅）は、この項目の読みではない
    adopted = [row.get(other) for other in DIMENSIONS if other != field]
    found: list[Candidate] = []
    readings = evidence.get("field_readings")
    for item in readings if isinstance(readings, list) else []:
        if not isinstance(item, dict) or item.get("field") not in names:
            continue
        value = _number(item.get("canonical_value"))
        if value is None or any(_same(value, other) for other in [*seen, *adopted]):
            continue
        seen.append(value)
        box = item.get("bbox_2d")
        box = dict(zip(("left", "top", "right", "bottom"), box), space="page_ratio") \
            if isinstance(box, list) and len(box) == 4 else None
        text = item.get("source_text")
        source = readable_source({"drawing_id": row.get("source_drawing_id"), "page": row.get("source_page"), "box": box,
                                  "text": text[:1024] if isinstance(text, str) and text.strip() else None})
        found.append(Candidate(value=value, source=source, note=f"採用しなかった読み（{item['field']}）"))
    return found


def import_contract(member: Any) -> dict[str, Any]:
    """部材 1 つ（ORM か dict）の、取込の時の値の契約 {version, fields: {項目: 契約}}"""
    row = member_view(member)
    fields: dict[str, Any] = {}
    for field, item in member_sources(row, Records()).items():
        contract = contract_of(row, field, item)
        others = _other_readings(row, field, contract)
        if others:
            merged = [*contract.candidates, *others]
            contract.dropped_candidates += max(0, len(merged) - MAX_ITEMS)
            contract.candidates = merged[:MAX_ITEMS]
        fields[field] = contract.model_dump(mode="json", exclude_defaults=True)
    return {"version": CONTRACT_VERSION, "fields": fields}


def with_import_contract(member: Any) -> dict[str, Any]:
    """部材の properties に、取込の時の値の契約を足した物（ほかの鍵はそのまま）"""
    properties = member.get("properties") if isinstance(member, Mapping) else getattr(member, "properties", None)
    return {**(properties if isinstance(properties, dict) else {}), VALUE_CONTRACT_KEY: import_contract(member)}


def stored_contract(properties: Any, field: str) -> ContractValue | None:
    """保存した契約の 1 項目（無い・壊れている時は None。使う側は今の列の値と比べてから使う）"""
    saved = properties.get(VALUE_CONTRACT_KEY) if isinstance(properties, dict) else None
    raw = (saved.get("fields") or {}).get(field) if isinstance(saved, dict) and saved.get("version") == CONTRACT_VERSION else None
    if not isinstance(raw, dict):
        return None
    try:
        return ContractValue.model_validate(raw)
    except ValueError:
        return None
