"""数えすぎの恐れの側（2026-11-14・壁打ちの決め 2・反省の台帳 16）。

製品が聞いているのに答えていない質問のうち、答えるまでの数え方が型枠を多く数えている恐れのある物を、量つきで並べる。
見張りの「不足の見込み」（low_m2・high_m2）とは別の欄にし、1 つの数に足し引きしない。数量の列は変えない（純関数）。

並べる物:
- 底盤の可能性がある床板（積算準備の候補）: 答えるまでは床板として底面を型枠に数える。底盤なら底面は型枠ではない
  （基準 第 4 編第 2 章第 2 節 2（1）4）②「型枠の数量は、コンクリートの傾斜部分の面積とする」）。量は最後の計算の底面の型枠。
- 疑いのうち、数えすぎの側を持つ物（基礎梁と床板の間など・Suspicion.over_low_m2／over_high_m2）で、片付いていない物。
- 天端の質問（梁の天端・床板の天端の凡例・梁と床板の上下）は、答えで型枠が増えるか減るかが形によるので、今の
  「量の分からない疑い」のまま（ここには入れない。帳票の文で二重に数えない・壁打ちの決め 2）。
"""
from __future__ import annotations

from typing import Any

from .core import amount_number, amount_range

BASE_SLAB_KIND = "base_slab_candidates"
STALE_NOTE = "最後の計算の値（その後に部材や設定が変わったので、再計算すると変わり得る）"


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 1)


def summarize_overcount(rows: list[dict[str, Any]], candidates: list[dict[str, Any]],
                        *, stale: bool = False) -> dict[str, Any]:
    """数えすぎの恐れの側の項目と合計。

    rows: 見張りの summarize() の行（state・resolved・over_low_m2・over_high_m2 を使う）。
    candidates: 底盤の可能性がある床板（積算準備と同じ候補。人が底面の扱いを選んだ床板は入っていない）。
      各要素の bottom_m2 は最後の計算で数えた底面の型枠（None は分からない: 未計算・手で固定した部材など）。
    stale: 案件が要再計算の時。量は最後の計算の値として出し、その旨を添える（隠さない）。

    量が 0 の項目は出さない（文も出さない）。答えた質問・選んだ床板は入らない（答えると量が消える）。
    """
    items: list[dict[str, Any]] = []
    known = [c for c in candidates if c.get("bottom_m2") is not None]
    unknown = [c for c in candidates if c.get("bottom_m2") is None]
    base_area = sum(float(c["bottom_m2"]) for c in known)
    if base_area > 0.05 or unknown:
        # 量の分かる床板が 1 枚も無い時は、量を 0 にせず「分からない」のまま出す（未確認を 0 に置き換えない）
        counted = (f"底盤の可能性がある床板 {len(candidates)} 枚の底面 約{amount_number(base_area)}㎡ を型枠に数えています"
                   + (f"（ほか {len(unknown)} 枚は量が分かりません）" if unknown else "")) if known else (
                   f"底盤の可能性がある床板 {len(candidates)} 枚を、答えるまで床板として底面も型枠に数えますが、"
                   "底面の量が分かりません（未計算・手で固定した部材など）")
        items.append({
            "kind": BASE_SLAB_KIND, "title": "底盤の可能性がある床板（底面の扱いが未回答）",
            "count": len(candidates), "over_low_m2": 0.0 if known else None,
            "over_high_m2": _round(base_area) if known else None,
            "unknown_count": len(unknown), "over_note": "床板の底",
            "concrete_under_m3": None,
            "detail": counted + "。底盤なら底面は型枠ではありません（基準 第4編第2章第2節 2(1)4)②）",
            "members": [{"id": c.get("id"), "name": c.get("name"), "floor_name": c.get("floor_name"),
                         "bottom_m2": _round(c.get("bottom_m2"))} for c in candidates],
        })
    for row in rows:
        if row.get("resolved") or row.get("over_high_m2") is None or float(row["over_high_m2"]) <= 0.05:
            continue
        concrete = row.get("concrete_under_m3")
        items.append({
            "kind": row.get("kind"), "key": row.get("key"), "title": row.get("title"), "count": 1,
            "over_low_m2": _round(row.get("over_low_m2") or 0.0), "over_high_m2": _round(row["over_high_m2"]),
            "unknown_count": 0, "over_note": row.get("over_note"), "concrete_under_m3": _round(concrete),
            "detail": (f"{row.get('over_note') or '型枠'} 約{amount_range(row.get('over_low_m2'), row['over_high_m2'])}㎡ を、"
                       "答えるまで型枠に数えています"
                       + (f"（同じ答えでコンクリートが 約{amount_number(concrete)}m³ 足りない恐れ）" if concrete else "")),
        })
    numbered = [item for item in items if item["over_high_m2"] is not None]
    return {
        "items": items,
        "stale": bool(stale and items),
        "stale_note": STALE_NOTE if stale and items else None,
        "totals": {
            "count": len(items),
            "over_low_m2": _round(sum(item["over_low_m2"] or 0.0 for item in numbered)),
            "over_high_m2": _round(sum(item["over_high_m2"] for item in numbered)),
            "unknown": sum(item["unknown_count"] for item in items),
            "concrete_under_m3": _round(sum(item["concrete_under_m3"] or 0.0 for item in items)),
        },
    }


def overcount_sentence(overcount: dict[str, Any] | None) -> str | None:
    """帳票の未確定の文に足す 1 文（量が無ければ None）"""
    overcount = overcount or {}
    items = overcount.get("items") or []
    if not items:
        return None
    totals = overcount.get("totals") or {}
    parts = []
    numbers = amount_range(totals.get("over_low_m2"), totals.get("over_high_m2"))
    if numbers:
        parts.append(f"数えすぎの恐れ 約{numbers}㎡")
    if totals.get("unknown"):
        parts.append(f"量の分からない底盤の候補 {totals['unknown']}枚")
    if not parts:
        return None
    return "・".join(parts) + ("（最後の計算の値）" if overcount.get("stale") else "")


def overcount_premises(overcount: dict[str, Any] | None) -> list[str]:
    """前提のまとめ（積算の扱いの注記）に足す文。項目ごとに倒れる側と量"""
    overcount = overcount or {}
    lines = []
    for item in overcount.get("items") or []:
        lines.append("未回答の前提（数えすぎの恐れの側）：" + item["detail"]
                     + ("。" + STALE_NOTE if overcount.get("stale") and item.get("over_high_m2") is not None else ""))
    return lines
