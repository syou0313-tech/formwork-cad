"""断面リストの頁が無い図面で、同じ頁の従来の読取から符号ごとの断面を仮に取る（板 T-X1 の (2)・ER-DRW-45）。

小さな建物の構造図は断面リスト（符号表）の頁が無く、断面は伏図の札・脇の断面の図に書かれる（描き方の知識 49・56）。
符号の一覧を使う読取（両端・支えをコードで決める）は断面を符号表から入れるので、符号表が無いと断面が空になる。
そこで、同じ頁を従来の読取（AI が頁全体から部材と寸法を答える）でも読み、その寸法を符号ごとにまとめて、
符号の一覧を使う読取の部材の空いた寸法へ「仮」として渡す。

- 渡すのは、同じ符号・同じ系統（梁・柱・独立基礎）の部材の読みが、その項目で全部同じ値の時だけ（1 mm 以内）。
  割れた項目は渡さず、割れとして記録する（どちらかを選ばない）。
- 壁・床板は渡さない（平面の長さと厚さが同じ項目に入り、符号ごとの 1 つの値にならない）。
- 渡した部材には出どころ（同じ頁の従来の読取・読んだ本数）と仮の印を残し、確からしさを下げる。人の確かめに回す。
"""
from __future__ import annotations

import math
from typing import Any

from src.services.member_schedule_service import normalize_symbol

# 系統ごとに渡す項目（単位 m）。梁は b（width）・D（depth と height）、柱は断面、独立基礎は平面の寸法と厚さ
FAMILY_OF = {"GIR": "beam", "BEM": "beam", "FGB": "beam", "COL": "column", "FND": "footing"}
FIELDS = {"beam": ("width", "depth", "height"), "column": ("width", "depth"),
          "footing": ("width", "depth", "height")}
SAME_MM = 0.001       # 同じ値とみなす差（m）
MAX_LISTED = 50


def _value(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value > 0 else None


def sections_by_symbol(members: list[dict[str, Any]]) -> tuple[dict[tuple[str, str], dict[str, Any]], list[dict[str, Any]]]:
    """従来の読取の部材 → ({(正規化した符号, 系統): {"fields": {項目: 値}, "count": 本数}}, 割れの一覧)"""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for member in members or []:
        family = FAMILY_OF.get(str(member.get("type") or "").upper())
        name = str(member.get("name") or "").strip()
        if family is None or not name:
            continue
        grouped.setdefault((normalize_symbol(name), family), []).append(member)
    sections: dict[tuple[str, str], dict[str, Any]] = {}
    splits: list[dict[str, Any]] = []
    for key, group in grouped.items():
        fields: dict[str, float] = {}
        for field in FIELDS[key[1]]:
            values = [v for v in (_value(m.get(field)) for m in group) if v is not None]
            if not values:
                continue
            if max(values) - min(values) > SAME_MM:
                # 人に見せる符号は図面の綴りのまま（正規化した鍵ではなく、最初に読んだ部材の符号）
                splits.append({"symbol": str(group[0].get("name")).strip(), "field": field,
                               "values": sorted({round(v, 3) for v in values})[:10]})
                continue
            fields[field] = round(values[0], 3)
        if fields:
            sections[key] = {"fields": fields, "count": len(group)}
    return sections, splits


def fill_sections(members: list[dict[str, Any]], sections: dict[tuple[str, str], dict[str, Any]],
                  splits: list[dict[str, Any]]) -> dict[str, Any]:
    """符号の一覧を使う読取の部材の空いた寸法へ、符号ごとの断面を仮に入れる。戻り値は取込の記録に残す件数"""
    filled_members = 0
    symbols: set[str] = set()
    for member in members or []:
        family = FAMILY_OF.get(str(member.get("type") or "").upper())
        name = str(member.get("name") or "").strip()
        section = sections.get((normalize_symbol(name), family)) if family and name else None
        if section is None:
            continue
        put = [field for field in section["fields"] if _value(member.get(field)) is None]
        if not put:
            continue
        for field in put:
            member[field] = section["fields"][field]
        evidence = member.setdefault("input_evidence", {})
        evidence["section_from_plan_reading"] = {
            "provisional": True, "fields": put, "read_count": section["count"],
            "source": "同じ頁の従来の読取（断面リストの頁が無い）"}
        member["confidence"] = min(float(member.get("confidence") or 0.5), 0.5)
        filled_members += 1
        symbols.add(name)
    return {"members": filled_members, "symbols": sorted(symbols)[:MAX_LISTED],
            "symbols_count": len(symbols), "read_symbols": len(sections),
            "splits": splits[:MAX_LISTED], "splits_count": len(splits)}
