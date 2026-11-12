"""代わりの経路の印の見張り（計画の追記 9 の段 3・2026-11-12）。

数量を出せたが、ふつうの経路でない部材を数と量で見せる（台帳 6: 代わりの計算方法を使ってはいけない時に使った）。
- 式で数えた部材: 幾何（3D の立体の差）で測る種類なのに、幾何の値が無く、積算式（A）で数えた部材（帳票の採用と同じ判定）
- 既定の高さで置いた部材: 取込が高さの基準を既定値・決まりの無い値で置き、人がまだ確かめていない部材
  （確定前の確認の「入力の確認」が止める。ここでは数と型枠の量をまとめて見せる）
- 床の外形の帯で測った接続: 梁と床板の接続を、床板の側に同じ面が無いので床の外形の帯で測った部材の数（計算の根拠の印）。
  正しい経路の 1 つ（計画の追記 7）なので疑いにせず、確かめた項目に数を出す
どれも数量は変えない。知らせるだけ（答えなければ、数え方を見積条件の文にする）。
"""
from __future__ import annotations

from typing import Any

from .core import Option, Suspicion, fingerprint_of

LABEL = "代わりの経路の印"
MAX_LISTED = 10
ASSUMED_LEVEL_CODES = ("level.assumed", "level.special", "level.center")


def _names(rows: list[dict]) -> str:
    shown = "・".join(sorted({str(r.get("name") or r.get("type") or "") for r in rows})[:MAX_LISTED])
    return shown + (f" ほか" if len({str(r.get("name") or "") for r in rows}) > MAX_LISTED else "")


def _area(rows: list[dict]) -> float:
    return sum(float(r.get("adopted") or 0.0) for r in rows)


def assumed_level(member: dict) -> bool:
    """高さの基準が既定値・決まりの無い値のままで、人がまだ確かめていない部材（入力の確認と同じ判定を使う）"""
    from src.services.member_evidence_review import evidence_issues

    if not member.get("ai_extracted"):
        return False
    try:
        issues = evidence_issues(member)
    except Exception:  # noqa: BLE001 — 記録の形が壊れた部材は入力の確認が別に止める
        return False
    return any(i.get("code") in ASSUMED_LEVEL_CODES and not i.get("resolved") for i in issues)


def fallback_marks(members: list[dict], reason_marks: dict[str, dict[str, Any]]) -> tuple[list[Suspicion], list[dict]]:
    """members: 見張りの部材の行（adopted_source・ai_extracted・properties を含む）。
    reason_marks: 部材ごとの最新の幾何の根拠の印 {"marked": 印の版がある, "outline_band": 外形の帯で測った接続がある}
    """
    from src.services.calculation_constants import HYBRID_B_TYPES

    suspicions: list[Suspicion] = []
    checks: list[dict] = []

    # 積算式の値がある部材だけ（どちらの値も無い部材は「計算の前」。代わりの経路ではない）
    formula = [m for m in members if m.get("type") in HYBRID_B_TYPES and m.get("adopted_source") == "estimation_a"
               and not m.get("is_locked") and m.get("adopted") is not None]
    if formula:
        area = _area(formula)
        suspicions.append(Suspicion(
            key="fallback_formula", kind="fallback_formula", title=f"幾何で測れず、積算式で数えた部材 {len(formula)} 個",
            location={}, evidence=f"立体の差で測る種類の部材 {len(formula)} 個（型枠 約 {area:,.1f}㎡）に幾何の値が無く、"
                                  f"積算式で数えた: {_names(formula)}",
            low_m2=None, high_m2=None, handling="notify",
            question="再計算で幾何の値が出るかを確かめてください（出ない部材は確定前の確認に出ます）",
            options=(Option("as_is", "このまま（積算式の値で数える）", resolves=True,
                            condition=f"幾何で測れなかった部材 {len(formula)} 個（型枠 約 {area:,.1f}㎡）は、積算式で数えた"),
                     Option("recalc", "再計算して確かめる", resolves=False)),
            recommended="as_is", fingerprint=fingerprint_of(["fallback_formula", sorted(str(m["id"]) for m in formula)])))
        checks.append(dict(watch="fallback_formula", label=LABEL, target="積算式で数えた部材", result="suspect",
                           detail=f"{len(formula)} 個・型枠 約 {area:,.1f}㎡"))
    else:
        checks.append(dict(watch="fallback_formula", label=LABEL, target="積算式で数えた部材", result="ok",
                           detail="立体の差で測る部材は、すべて幾何の値で数えた"))

    assumed = [m for m in members if assumed_level(m)]
    if assumed:
        area = _area(assumed)
        suspicions.append(Suspicion(
            key="fallback_level", kind="fallback_level", title=f"既定の高さで置いた部材 {len(assumed)} 個",
            location={}, evidence=f"取込が高さの基準を既定値（階の床から立ち上がる・天端は階の床の高さ）や決まりの無い値で置き、"
                                  f"まだ確かめていない部材 {len(assumed)} 個（型枠 約 {area:,.1f}㎡）: {_names(assumed)}",
            low_m2=None, high_m2=None, handling="notify",
            question="読取確認で高さを確かめてください（確定前の確認の「入力の確認」が止めます）",
            options=(Option("as_is", "このまま（既定の高さで数える）", resolves=True,
                            condition=f"高さを確かめていない部材 {len(assumed)} 個（型枠 約 {area:,.1f}㎡）は、既定の高さで数えた"),
                     Option("review", "読取確認で高さを確かめる", resolves=False)),
            recommended="as_is", fingerprint=fingerprint_of(["fallback_level", sorted(str(m["id"]) for m in assumed)])))
        checks.append(dict(watch="fallback_level", label=LABEL, target="既定の高さの部材", result="suspect",
                           detail=f"{len(assumed)} 個・型枠 約 {area:,.1f}㎡"))
    else:
        checks.append(dict(watch="fallback_level", label=LABEL, target="既定の高さの部材", result="ok",
                           detail="既定の高さのまま確かめていない部材は無い"))

    marked = [mid for mid, mark in reason_marks.items() if mark.get("marked")]
    band = [mid for mid, mark in reason_marks.items() if mark.get("outline_band")]
    if not reason_marks:
        checks.append(dict(watch="fallback_band", label=LABEL, target="床の外形の帯で測った接続", result="skipped",
                           detail="幾何の計算の根拠が無い（計算の前）"))
    elif not marked:
        checks.append(dict(watch="fallback_band", label=LABEL, target="床の外形の帯で測った接続", result="skipped",
                           detail="計算が印を付ける前の版（再計算すると数える）"))
    else:
        checks.append(dict(watch="fallback_band", label=LABEL, target="床の外形の帯で測った接続", result="ok",
                           detail=(f"梁と床板の接続を床の外形の帯で測った部材 {len(band)} 個（床板の側に同じ面が無い入力の、"
                                   "決まった測り方）" if band else "床の外形の帯で測った接続は無い")
                                  + (f"。印の無い前の計算の部材 {len(reason_marks) - len(marked)} 個"
                                     if len(marked) < len(reason_marks) else "")))
    return suspicions, checks
