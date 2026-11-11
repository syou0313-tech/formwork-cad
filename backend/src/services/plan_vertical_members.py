"""伏図の柱・壁が、どの階のものか（2026-11-11・計画の追記 2 の確認 2-3）。

伏図の描き方は 2 通りある。図面の描き方で変わる扱いなので、案件の設定で選べるようにし、選ぶ必要のある所は
ソフトが先に入れる（翔さん 2026-11-11「選択しないといけない部分はオートで記入する物とする」）。

  above … その階の床から上に立つ柱・壁を描く（製品の今までの扱い）
  below … その階の床を支える、1 つ下の階の柱・壁を描く（見下げ図）

実務の構造図（伏図 6 枚）は below だった。2 階伏図に、柱リストで 1 階にしか無い柱（C3・C5）が描かれていて、
above のまま登録すると 1 階ぶんずれ、その階の断面が柱リストに無い柱 9 本に断面が入らなかった（実測）。

案件の設定 `plan_vertical_members`:
  auto（既定）… 柱リストの階と、伏図から読んだ柱の符号を突き合わせて決める。決め手が無ければ above のまま
  above / below … 人が選んだ扱い（自動の判定より優先）
自動で決めた結果は `plan_vertical_members_decided`（値・票・理由）に残し、後の取込も同じ扱いにする。

below の実現は「登録の後で動かす」。取込そのもの（位置の基準の柱・座標の解決・置き換えの範囲）は今までどおり
その頁の階で行い、座標が決まった後に、その頁から読んだ未確認の柱・壁だけを 1 つ下の階へ移す:
  - 高さ: 階の高さの差から入れていた部材は、下の階の階高（その頁の階の床 − 下の階の床）へ入れ直す
  - 高さの基準: 「階の床から立ち上がる」は下の階の床が基準になる（中心の高さを入れ直す）
  - 柱の断面: 下の階の断面を符号表から引き直す。下の階の断面が無ければ入れない（他階の断面を流用しない）
  - 一番下の伏図の柱・壁は、下の階が無いのでその階のまま。すぐ上の伏図から移ってきた柱・壁が同じ位置に
    重なる時は、重ねて作らない（移ってきた方を消し、件数を返す）
人が確認した部材・数量を固定した部材は動かさない。
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, MemberSchedule
from src.services.member_schedule_service import (
    FLOOR_SCOPE_COMMON, MemberScheduleService, normalize_floor_scope, normalize_symbol,
)

logger = logging.getLogger(__name__)

SETTING_KEY = "plan_vertical_members"
DECISION_KEY = "plan_vertical_members_decided"
AUTO, ABOVE, BELOW = "auto", "above", "below"
CHOICES = (AUTO, ABOVE, BELOW)
LABELS = {
    AUTO: "自動で判定する（柱リストの階と突き合わせる）",
    ABOVE: "その階の床から上に立つ柱・壁",
    BELOW: "1 つ下の階の柱・壁（その階の床を支える）",
}
SETTING_ERROR = "伏図の柱・壁の階は「自動で判定」「その階の床から上」「下の階」のいずれかを選択してください"
# 動かす部材の種類（伏図に描かれる立上りのうち、階をまたいで床を支えるもの）
VERTICAL_TYPES = ("COL", "WAL")
# 自動の判定に要る食い違いの数と、反対の票に対する倍率（1 件の読み違いで決めない）
MIN_VOTES = 2
MAJORITY = 2.0
# 同じ位置とみなす中心の距離（m）。同じ通り芯の交点の柱・同じ線上の壁
SAME_PLACE_M = 0.3
_EXAMPLES = 5

_UNCONFIRMED = (
    "COALESCE(m.is_deleted, false) = false"
    " AND COALESCE(m.is_locked, false) = false"
    " AND COALESCE(m.is_locked_by_approval, false) = false"
    " AND COALESCE(m.is_confirmed, false) = false"
    " AND COALESCE(m.properties->>'human_modified', 'false') <> 'true'"
)


def setting_value(settings: dict | None) -> str:
    """案件の設定の値。未設定・不正な値は auto（既定）として読む。"""
    value = (settings or {}).get(SETTING_KEY)
    return value if value in CHOICES else AUTO


def decided_value(settings: dict | None) -> str | None:
    decided = (settings or {}).get(DECISION_KEY)
    value = decided.get("value") if isinstance(decided, dict) else None
    return value if value in (ABOVE, BELOW) else None


def effective(settings: dict | None) -> str:
    """実際に使う扱い（above / below）。人の選択 ＞ 自動で決めた結果 ＞ above。"""
    value = setting_value(settings)
    if value in (ABOVE, BELOW):
        return value
    return decided_value(settings) or ABOVE


def decide(votes: dict) -> str | None:
    """票から扱いを決める。決め手が無ければ None（＝今の扱いを変えない）。"""
    below, above = int(votes.get("below") or 0), int(votes.get("above") or 0)
    if below >= MIN_VOTES and below >= above * MAJORITY:
        return BELOW
    if above >= MIN_VOTES and above >= below * MAJORITY:
        return ABOVE
    return None


def reason_text(votes: dict) -> str:
    """判定の理由（人に見せる文）。例を先頭の数件だけ並べる。"""
    examples = [str(item) for item in (votes.get("examples") or [])[:_EXAMPLES]]
    text_ = "・".join(examples)
    more = int(votes.get("below") or 0) + int(votes.get("above") or 0) - len(examples)
    if more > 0:
        text_ += f" ほか {more} 件"
    return text_


async def project_settings(db: AsyncSession, project_id: UUID) -> dict:
    row = (await db.execute(text("SELECT settings FROM projects WHERE id = :pid"), {"pid": project_id})).first()
    return dict(row.settings or {}) if row else {}


async def _floors(db: AsyncSession, project_id: UUID) -> list[Any]:
    return list((await db.execute(
        select(Floor).where(Floor.project_id == project_id).order_by(Floor.elevation, Floor.name)
    )).scalars().all())


def _lower_floor(floors: list[Any], floor_id: UUID):
    """高さが 1 つ下の階。無ければ None（同じ高さの階は下の階にしない）。"""
    current = next((f for f in floors if f.id == floor_id), None)
    if current is None:
        return None
    below = [f for f in floors if f.elevation is not None and current.elevation is not None
             and f.elevation < current.elevation]
    return max(below, key=lambda f: f.elevation) if below else None


def _plan_floor_id(member) -> UUID:
    """その部材を読んだ伏図の階（移した後は ai_extracted.plan_floor_id に残っている）。"""
    stored = (member.ai_extracted or {}).get("plan_floor_id")
    try:
        return UUID(str(stored)) if stored else member.floor_id
    except (TypeError, ValueError):
        return member.floor_id


async def collect_votes(db: AsyncSession, project_id: UUID) -> dict:
    """柱リストの階と、伏図から読んだ柱の符号の食い違いを数える（AI は使わない）。

    数えるのは、伏図の階 N と 1 つ下の階 L の両方が柱リストにある時だけ（片方が表に無い時は、無いことが
    証拠にならない。例: 柱リストに基礎階の行が無い建物の 1 階伏図）。
      L にあって N に無い符号 → below に 1 票（その伏図は下の階の柱を描いている）
      N にあって L に無い符号 → above に 1 票
    """
    floors = await _floors(db, project_id)
    by_id = {f.id: f for f in floors}
    rows = (await db.execute(
        select(MemberSchedule.floor_scope, MemberSchedule.symbol)
        .where(MemberSchedule.project_id == project_id, MemberSchedule.member_type == "COL")
    )).all()
    symbols_by_scope: dict[str, set[str]] = {}
    for scope, symbol in rows:
        if scope != FLOOR_SCOPE_COMMON:
            symbols_by_scope.setdefault(scope, set()).add(symbol)
    votes: dict[str, Any] = {"below": 0, "above": 0, "examples": [], "pages": 0}
    if len(symbols_by_scope) < 2:
        return votes
    members = (await db.execute(
        select(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id, Member.type == "COL",
               Member.source_page.is_not(None), Member.is_deleted.is_not(True))
    )).scalars().all()
    seen: dict[tuple[str, str, str], int] = {}
    pages = set()
    for member in members:
        plan_floor = by_id.get(_plan_floor_id(member))
        lower = _lower_floor(floors, plan_floor.id) if plan_floor else None
        symbol = normalize_symbol(member.name or "")
        if plan_floor is None or lower is None or not symbol:
            continue
        here, below = normalize_floor_scope(plan_floor.name), normalize_floor_scope(lower.name)
        if here not in symbols_by_scope or below not in symbols_by_scope:
            continue
        in_here, in_below = symbol in symbols_by_scope[here], symbol in symbols_by_scope[below]
        if in_here == in_below:
            continue
        side = BELOW if in_below else ABOVE
        votes[side] += 1
        pages.add((str(member.source_drawing_id), member.source_page))
        seen[(side, plan_floor.name, symbol)] = seen.get((side, plan_floor.name, symbol), 0) + 1
    for (side, floor_name, symbol), count in sorted(seen.items(), key=lambda item: (-item[1], item[0])):
        lower = _lower_floor(floors, next(f.id for f in floors if f.name == floor_name))
        where = (f"柱リストで {lower.name} にあり {floor_name} にありません" if side == BELOW
                 else f"柱リストで {floor_name} にあり {lower.name} にありません")
        votes["examples"].append(f"{floor_name} の伏図の {symbol}（{count} 本）は{where}")
    votes["pages"] = len(pages)
    return votes


async def move_page_verticals_below(
    db: AsyncSession, project_id: UUID, drawing_id: UUID | None, page: int | None,
) -> dict:
    """その頁から読んだ未確認の柱・壁を、1 つ下の階の部材にする（commit はしない）。

    戻り値: moved（移した数）・kept_lowest（下の階が無く、その階のまま）・duplicates_removed（同じ位置に
    既にあり、重ねて作らなかった数）・unresolved_sections（下の階の断面が符号表に無い柱の数）。
    """
    from src.services.import_pipeline_service import ImportPipelineService

    summary = {"moved": 0, "kept_lowest": 0, "duplicates_removed": 0, "unresolved_sections": 0,
               "from_floors": [], "to_floors": []}
    floors = await _floors(db, project_id)
    members = (await db.execute(text(f"""
        SELECT m.id FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND m.type = ANY(:types)
          AND m.source_page IS NOT DISTINCT FROM :page
          AND m.source_drawing_id IS NOT DISTINCT FROM CAST(:drawing AS uuid)
          AND m.source_page IS NOT NULL
          AND COALESCE(m.ai_extracted->>'plan_vertical', '') = ''
          AND {_UNCONFIRMED}
        ORDER BY m.id
    """), {"pid": project_id, "types": list(VERTICAL_TYPES), "page": page,
           "drawing": str(drawing_id) if drawing_id else None})).scalars().all()
    if not members:
        return summary
    rows = (await db.execute(select(Member).where(Member.id.in_(members)))).scalars().all()
    by_floor: dict[UUID, list[Any]] = {}
    for member in rows:
        by_floor.setdefault(member.floor_id, []).append(member)

    for floor_id, group in by_floor.items():
        page_floor = next((f for f in floors if f.id == floor_id), None)
        lower = _lower_floor(floors, floor_id)
        if page_floor is None:
            continue
        if lower is None:
            # 一番下の伏図: 下の階が無い。その階の部材のまま残し、扱いを記録する
            for member in group:
                member.ai_extracted = {**(member.ai_extracted or {}), "plan_vertical": "lowest",
                                       "plan_floor_id": str(page_floor.id), "plan_floor_name": page_floor.name}
            summary["kept_lowest"] += len(group)
            await db.flush()
            # すぐ上の伏図を先に取り込んでいた時は、移ってきた柱・壁が既にある。重ねて作らない
            removed = await _remove_duplicates(db, page_floor.id, [m.id for m in group])
            summary["duplicates_removed"] += len(removed)
            summary["kept_lowest"] -= len(removed)
            continue
        storey = float(page_floor.elevation) - float(lower.elevation)
        lower_scope = normalize_floor_scope(lower.name)
        # 柱の断面は、下の階の断面を符号表から引き直す（伏図で読んだ値に戻してから）
        columns = [m for m in group if m.type == "COL"]
        lookups = [{"type": "COL", "name": m.name, "width": None, "depth": None, "height": None,
                    "confidence": (m.ai_extracted or {}).get("confidence")} for m in columns]
        if lookups:
            lookups, _, schedule_rows = await MemberScheduleService.apply_to_members(
                db, project_id, lookups, floor_scope=lower_scope)
        else:
            schedule_rows = 0
        section_by_id = {m.id: item for m, item in zip(columns, lookups)}
        unresolved_ids: set[UUID] = set()

        for member in group:
            extracted = dict(member.ai_extracted or {})
            evidence = extracted.get("input_evidence") if isinstance(extracted.get("input_evidence"), dict) else {}
            height = float(member.height or 0.0)
            if extracted.get("height_source") in ("floor_elevation", "missing") and storey > 0:
                height = storey
                extracted["height_source"] = "floor_elevation"
            center, level_source = ImportPipelineService._resolve_member_level(evidence, height)
            if level_source == "unresolved":
                center = float(member.pos_z or 0.0)
            reason = member.review_reason
            section = section_by_id.get(member.id)
            if section is not None and schedule_rows:
                status = section.get("_schedule_status")
                if status == "matched":
                    member.width = float(section.get("width") or 0.0)
                    member.depth = float(section.get("depth") or 0.0)
                    reason = "原図と照合し、寸法・位置・高さの基準と適用範囲を確認してください"
                elif status in ("unresolved_floor", "missing", "steel"):
                    # 他の階の断面を流用しない。入っていた（伏図の階の）断面も外す
                    member.width, member.depth = 0.0, 0.0
                    if status == "steel":
                        reason = f"符号表では、{lower_scope} のこの符号は鉄骨の部材です。型枠の対象かを確認してください"
                    if status == "unresolved_floor":
                        unresolved_ids.add(member.id)
                        reason = (
                            f"符号表に {lower_scope} の断面が無い符号です"
                            f"（他階: {'・'.join(section.get('_schedule_other_scopes') or [])}）。"
                            "他階の断面は流用していません。断面を確認してください")
                extracted.update({
                    "schedule_symbol": section.get("_schedule_symbol"),
                    "schedule_scope": section.get("_schedule_scope"),
                    "schedule_scope_source": section.get("_schedule_scope_source"),
                    "schedule_status": status,
                    "schedule_evidence": section.get("_schedule_evidence"),
                    "schedule_floor_requested": lower_scope,
                })
            derived = dict(extracted.get("derived") or {})
            derived.update({"width": member.width, "depth": member.depth, "height": height, "pos_z": center})
            extracted.update({
                "derived": derived, "level_source": level_source,
                "plan_vertical": BELOW, "plan_floor_id": str(page_floor.id), "plan_floor_name": page_floor.name,
            })
            member.floor_id = lower.id
            member.height = height
            member.pos_z = center
            member.needs_review = True
            member.review_reason = (reason or "")[:255] or None
            member.ai_extracted = extracted
            summary["moved"] += 1
        summary["from_floors"].append(page_floor.name)
        summary["to_floors"].append(lower.name)
        await db.flush()
        removed = await _remove_duplicates(db, lower.id, [m.id for m in group])
        summary["duplicates_removed"] += len(removed)
        summary["moved"] -= len(removed)
        # 断面の入らなかった柱は、重なりで消した分を除いて数える
        summary["unresolved_sections"] += len(unresolved_ids - set(removed))
    return summary


async def _remove_duplicates(db: AsyncSession, floor_id: UUID, moved_ids: list[UUID]) -> list[UUID]:
    """移ってきた柱・壁のうち、同じ階の同じ位置に、その階の柱・壁が既にあるものを消す。

    一番下の伏図と、そのすぐ上の伏図は、同じ柱・壁（一番下の階のもの）を両方に描く。先にあった方を残す。
    同じ位置の判定: 種類が同じで、中心の距離が SAME_PLACE_M 以内。壁は向き（長い辺の方向）も同じこと。
    「その階の柱・壁」に数えるのは、人が作った・確認した部材と、この扱いで置き場所が決まった部材
    （一番下の伏図のまま＝lowest／上の頁から移ってきた＝below）。別の扱い（above）で取り込んだまま
    動かしていない AI の部材は、その階のものと決まっていないので、重なりの相手にしない。
    """
    if not moved_ids:
        return []
    doomed = (await db.execute(text("""
        SELECT DISTINCT n.id FROM members n
        JOIN members o ON o.floor_id = n.floor_id AND o.type = n.type AND o.id <> n.id
        WHERE n.id = ANY(:moved) AND n.floor_id = :fid
          AND NOT (o.id = ANY(:moved))
          AND COALESCE(o.is_deleted, false) = false
          AND NOT (o.source_page IS NOT NULL
                   AND COALESCE(o.ai_extracted->>'plan_vertical', '') = ''
                   AND COALESCE(o.is_confirmed, false) = false)
          AND sqrt(power(o.pos_x - n.pos_x, 2) + power(o.pos_y - n.pos_y, 2)) <= :near
          AND (n.type <> 'WAL'
               OR (COALESCE(o.width, 0) >= COALESCE(o.depth, 0)) = (COALESCE(n.width, 0) >= COALESCE(n.depth, 0)))
    """), {"moved": moved_ids, "fid": floor_id, "near": SAME_PLACE_M})).scalars().all()
    if doomed:
        await db.execute(text("""
            DELETE FROM members m USING floors f
            WHERE m.floor_id = f.id AND f.id = :fid AND m.id = ANY(:ids)
        """), {"fid": floor_id, "ids": list(doomed)})
    return list(doomed)


async def apply_after_page(
    db: AsyncSession, project_id: UUID, drawing_id: UUID | None, page: int | None,
) -> dict | None:
    """1 頁の取込の後（座標の解決の後）に呼ぶ。扱いが below と決まっている案件だけ、その頁の柱・壁を移す。"""
    if effective(await project_settings(db, project_id)) != BELOW:
        return None
    return await move_page_verticals_below(db, project_id, drawing_id, page)


async def decide_for_project(db: AsyncSession, project_id: UUID) -> dict | None:
    """一括取込の最後（立体計算の前）に呼ぶ。設定が auto の案件で、扱いを決めて残し、必要なら部材を移す。

    戻り値（何もしなかった時は None）: value・reason・votes・moved など。呼び出し側が利用者への知らせにする。
    人が above / below を選んでいる案件では何もしない（below は頁ごとに apply_after_page が済ませている）。
    """
    settings = await project_settings(db, project_id)
    if setting_value(settings) != AUTO:
        return None
    votes = await collect_votes(db, project_id)
    decision = decide(votes)
    previous = decided_value(settings)
    if decision is None or decision == previous:
        return None
    result: dict[str, Any] = {"value": decision, "previous": previous, "votes": votes,
                              "reason": reason_text(votes)}
    if decision == ABOVE and previous == BELOW:
        # 既に下の階へ移した部材を、自動で上へ戻すことはしない（人が決める）。食い違いだけを知らせる
        result["conflict"] = True
        return result
    record = {"value": decision, "below_votes": votes["below"], "above_votes": votes["above"],
              "reason": result["reason"], "decided_at": datetime.now(timezone.utc).isoformat()}
    await db.execute(text("""
        UPDATE projects SET settings = COALESCE(settings, '{}'::jsonb) || CAST(:patch AS jsonb)
        WHERE id = :pid
    """), {"pid": project_id, "patch": json.dumps({DECISION_KEY: record}, ensure_ascii=False)})
    if decision == BELOW:
        pages = (await db.execute(text(f"""
            SELECT DISTINCT m.source_drawing_id, m.source_page FROM members m JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = :pid AND m.type = ANY(:types) AND m.source_page IS NOT NULL
              AND COALESCE(m.ai_extracted->>'plan_vertical', '') = ''
              AND {_UNCONFIRMED}
        """), {"pid": project_id, "types": list(VERTICAL_TYPES)})).all()
        totals = {"moved": 0, "kept_lowest": 0, "duplicates_removed": 0, "unresolved_sections": 0}
        # 下の階から順に（一番下の伏図の柱・壁を先に「その階のまま」と決めてから、上の頁の部材を移す）
        floors = await _floors(db, project_id)
        order = {f.id: index for index, f in enumerate(floors)}
        page_floor = {}
        for drawing, page in pages:
            floor_id = (await db.execute(text(f"""
                SELECT m.floor_id FROM members m JOIN floors f ON f.id = m.floor_id
                WHERE f.project_id = :pid AND m.type = ANY(:types)
                  AND m.source_page = :page AND m.source_drawing_id IS NOT DISTINCT FROM :drawing
                  AND COALESCE(m.ai_extracted->>'plan_vertical', '') = '' AND {_UNCONFIRMED}
                LIMIT 1
            """), {"pid": project_id, "types": list(VERTICAL_TYPES), "page": page, "drawing": drawing})).scalar()
            page_floor[(drawing, page)] = order.get(floor_id, math.inf)
        for drawing, page in sorted(pages, key=lambda item: page_floor[(item[0], item[1])]):
            moved = await move_page_verticals_below(db, project_id, drawing, page)
            for key in totals:
                totals[key] += moved[key]
        result.update(totals)
    return result
