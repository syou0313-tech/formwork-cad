"""確定の判断を既定にする: 記号 FS・耐圧スラブの床板を、人の答えを待たずに底盤として扱う（2026-11-30・決定 27・板 T-D0）。

判断表（docs/ESTIMATOR_RULES.md）の「確定」の 3 行:
  ER-DRW-18 記号 FS・「耐圧版」「基礎スラブ」の床板は底盤として扱う（土間と取り違えない）
  ER-BAS-01 底盤の型枠は傾斜部分だけ（底面は拾わない）＝基準 第4編第2章第2節 2(1)4)②
  ER-FBM-03 基礎梁の側面のうち底盤が接する所は面積によらず引く＝基準 第4編第2章第2節 1 通則(2)2)
底盤の扱い（底面を数えない・区分の順序で基礎の底盤として先に計る）は、人が「底盤として扱う」を選んだ時と同じ
`bottom_face_policy='base'`（calculation_constants.BASE_SLAB_POLICY）で効く。計算の式と読み手は変えない。

決め:
- 当てるのは底面の扱いが「自動」（NULL）の床板（SLB・SLA）だけ。人が選んだ扱い（計上する・計上しない・底盤）は変えない。
  手で固定した部材・承認済みの案件は変えない。土間（DOM）は種類が違うので対象外。名前に「土間」を含む床板も外す。
- 手がかりは名前の記号だけ: 記号が FS で始まる（FS の次が英字でない。FS65A・FS45・FS-1）／「耐圧」「底盤」「基礎スラブ」を含む。
  途中に FS を含むだけ（OFS1 など）・手がかりの無い基礎の床板は、今までどおり積算準備の「底盤の可能性」で人に確かめる。
- 既定を当てた床板の properties に、値の契約の形で出どころを残す（状態は導出・規則は判断表の行・元は名前の記号）。
  画面からは書けない（member_input_review.human_properties が守る）。人が底面の扱いを変えると、出どころは外れる（api/members.py）。
- 既定のまま名前から手がかりが消えた床板（名前を直した等）は「自動」へ戻す（出どころも外す）。
- 当てるのは計算の前（取込の計算 run_full_pipeline の最初と、再計算の処理担当の最初）。取引は閉じない（呼び手が確定する）。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import BASE_SLAB_POLICY, BASE_SLAB_TYPES
from src.services.value_contract import ContractValue, DerivedInput

# 部材の properties の鍵（画面からは書けない・member_change_rules と member_input_review に同じ名前）
BASE_SLAB_DEFAULT_KEY = "bottom_face_policy_default"
BASE_SLAB_DEFAULT_RULE = "ER-DRW-18"
BASE_SLAB_DEFAULT_RULES = ("ER-DRW-18", "ER-BAS-01", "ER-FBM-03")
APPROVED_STATUS = "approved"           # api/deps.APPROVED_STATUS と同じ値（service から api を読まない）

_FS_SYMBOL = re.compile(r"^FS(?![A-Z])")
_BASE_WORDS = ("耐圧", "底盤", "基礎スラブ")
_GROUND_SLAB_WORD = "土間"


def base_slab_marker(name: str | None) -> str | None:
    """名前から底盤と分かる手がかり（記号 FS・耐圧・底盤・基礎スラブ）。無ければ None。全角・小文字もそろえて比べる"""
    normalized = unicodedata.normalize("NFKC", name or "").strip().upper()
    if not normalized or _GROUND_SLAB_WORD in normalized:
        return None
    if _FS_SYMBOL.match(normalized):
        return "FS"
    return next((word for word in _BASE_WORDS if word in normalized), None)


def default_record(name: str, marker: str) -> dict[str, Any]:
    """既定の出どころ（値の契約の形・状態は導出）"""
    value = ContractValue(
        field="bottom_face_policy", unit="text", state="derived", value=BASE_SLAB_POLICY,
        rule=BASE_SLAB_DEFAULT_RULE,
        derived_from=[DerivedInput(name="name", value=name, text=f"記号・名前の「{marker}」")],
    )
    return {**value.model_dump(mode="json"), "rules": list(BASE_SLAB_DEFAULT_RULES), "marker": marker}


def is_rule_default(policy: str | None, properties: Any) -> bool:
    """底盤が既定で当たっている（人が選んだのではない）"""
    saved = properties.get(BASE_SLAB_DEFAULT_KEY) if isinstance(properties, dict) else None
    return policy == BASE_SLAB_POLICY and isinstance(saved, dict) and saved.get("value") == BASE_SLAB_POLICY


def without_default(properties: Any) -> Any:
    """出どころを外した properties（人が底面の扱いを選んだ時）。外す物が無ければ元のまま（同じ物）を返す。
    出どころしか無かった時は空の {}（偽の値なので ``or`` で元へ戻さない）"""
    if isinstance(properties, dict) and BASE_SLAB_DEFAULT_KEY in properties:
        return {k: v for k, v in properties.items() if k != BASE_SLAB_DEFAULT_KEY}
    return properties


def plan_defaults(rows: list[dict]) -> dict[str, list]:
    """部材の行（id・type・name・policy・properties・locked）から、当てる床板と戻す床板を決める（DB を読まない）"""
    apply, revert = [], []
    for row in rows:
        if row.get("locked") or row.get("type") not in BASE_SLAB_TYPES:
            continue
        marker = base_slab_marker(row.get("name"))
        if row.get("policy") is None and marker:
            apply.append((row["id"], marker))
        elif is_rule_default(row.get("policy"), row.get("properties")) and not marker:
            revert.append(row["id"])
    return {"apply": apply, "revert": revert}


async def apply_base_slab_defaults(db: AsyncSession, project_id: UUID | str) -> dict[str, Any]:
    """案件の床板に底盤の既定を当てる（変えたら flush。取引は閉じない）。戻り値は数の要約（``changed`` が真なら部材を変えた）"""
    from src.db.models import Floor, Member, Project

    pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
    project = (await db.execute(select(Project.settings).where(Project.id == pid))).one_or_none()
    if project is None:
        return {"status": "no_project", "changed": False, "defaulted": 0, "reverted": 0}
    if (project.settings or {}).get("status") == APPROVED_STATUS:
        return {"status": "approved", "changed": False, "defaulted": 0, "reverted": 0}
    members = (await db.execute(
        select(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == pid, Member.type.in_(BASE_SLAB_TYPES),
               func.coalesce(Member.is_deleted, False).is_(False))
        .with_for_update(of=Member))).scalars().all()
    by_id = {str(m.id): m for m in members}
    plan = plan_defaults([{
        "id": str(m.id), "type": m.type, "name": m.name, "policy": m.bottom_face_policy,
        "properties": m.properties, "locked": bool(m.is_locked) or bool(m.is_locked_by_approval),
    } for m in members])
    for member_id, marker in plan["apply"]:
        member = by_id[member_id]
        member.bottom_face_policy = BASE_SLAB_POLICY
        member.properties = {**(member.properties if isinstance(member.properties, dict) else {}),
                             BASE_SLAB_DEFAULT_KEY: default_record(member.name, marker)}
    for member_id in plan["revert"]:
        member = by_id[member_id]
        member.bottom_face_policy = None
        member.properties = without_default(member.properties)
    changed = bool(plan["apply"] or plan["revert"])
    if changed:
        await db.flush()
    return {"status": "ok", "changed": changed, "defaulted": len(plan["apply"]), "reverted": len(plan["revert"]),
            "rule": BASE_SLAB_DEFAULT_RULE}


def default_reasons(marker: str | None) -> list[str]:
    """積算準備の 1 行に出す理由（使う人の言葉）"""
    sign = f"記号・名前に「{marker}」があります" if marker else "記号・名前から底盤と分かります"
    return [f"{sign}。耐圧盤・基礎スラブは底盤として扱い、底面を型枠に数えず、接する基礎梁の側面から盤の厚みの分を引いています",
            "床板（底面も型枠）として数える時は「計上する」を選んでください"]
