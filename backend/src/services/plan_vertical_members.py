"""伏図の柱・壁が、どの階のものか（2026-11-11・計画の追記 2 の確認 2-3）。

伏図の描き方は 2 通りある。図面の描き方で変わる扱いなので、案件の設定で選べるようにし、選ぶ必要のある所は
ソフトが先に入れる（翔さん 2026-11-11「選択しないといけない部分はオートで記入する物とする」）。

  above … その階の床から上に立つ柱・壁を描く（製品の今までの扱い）
  below … その階の床を支える、1 つ下の階の柱・壁を描く（見下げ図）

どちらの描き方かは、「その階から始まる柱」（柱リストで、その階にあって 1 つ下の階に無い符号）が
どの伏図に描かれているかで分かる。その階の伏図に描かれていれば above、1 つ上の階の伏図にだけ描かれていれば below。
「下の階にあってその階に無い符号」がその階の伏図にあることは、証拠にしない: above の図面でも、下の階で終わる柱は
その階の伏図に枠だけで描かれ、読取はそれも柱として数えることがある（2026-11-11 に実務の構造図で確認。
この図面は above で、2 階伏図の C3・C5 は枠だけの柱だった。朝の時点では below と読み違えていた）。

案件の設定 `plan_vertical_members`:
  auto（既定・未設定）… above として登録する。一括取込の最後に、柱リストの階と伏図から読んだ柱の符号を突き合わせ、
                        決め手があれば候補（値・票・理由）を `plan_vertical_members_suggested` に残して知らせる
  above / below       … 人が選んだ扱い
候補は部材を動かさない。取込の案内画面が、次の取込の初期値として候補を入れて理由を示し、人が確かめて選ぶ
（実際の図面で「下の階」の描き方を確かめられていない間は、自動で動かさない。2026-11-11）。

below の実現は「登録の後で動かす」。取込そのもの（位置の基準の柱・座標の解決・置き換えの範囲）は今までどおり
その頁の階で行い、座標が決まった後に、その頁から読んだ未確認の柱・壁だけを 1 つ下の階へ移す:
  - 高さ: 階の高さの差から入れていた部材は、下の階の階高（その頁の階の床 − 下の階の床）へ入れ直す
  - 高さの基準: 「階の床から立ち上がる」は下の階の床が基準になる（中心の高さを入れ直す）
  - 柱の断面: 下の階の断面を符号表から引き直す。下の階の断面が無ければ入れない（他階の断面を流用しない）
  - 一番下の伏図の柱・壁は、下の階が無いのでその階のまま。すぐ上の伏図から移ってきた柱・壁が同じ位置に
    重なる時は、重ねて作らない（移ってきた方を消し、件数を返す）。ただし別の読取範囲は基準点が異なり得るため残す
人が確認した部材・数量を固定した部材は動かさない。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, MemberSchedule
from src.services.import_value_contract import with_import_contract
from src.services.value_contract import VALUE_CONTRACT_KEY
from src.services.member_schedule_service import (
    FLOOR_SCOPE_COMMON, MemberScheduleService, normalize_floor_scope, normalize_symbol,
)

logger = logging.getLogger(__name__)

SETTING_KEY = "plan_vertical_members"
SUGGESTION_KEY = "plan_vertical_members_suggested"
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
# 自動の判定に要る証拠の数と、反対の票に対する倍率（1 件の読み違いで決めない）。
# 票は「始まる階と符号の組」で数える（同じ符号の柱が 12 本あっても 1 票。断面リストの 1 行の読み違いで
# 建物全体の柱を動かさないため）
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


def suggested_value(settings: dict | None) -> str | None:
    """一括取込が残した候補（above / below）。無ければ None。"""
    suggested = (settings or {}).get(SUGGESTION_KEY)
    value = suggested.get("value") if isinstance(suggested, dict) else None
    return value if value in (ABOVE, BELOW) else None


def effective(settings: dict | None) -> str:
    """実際に使う扱い（above / below）。人が「下の階」を選んだ時だけ below。候補だけでは動かさない。"""
    return BELOW if setting_value(settings) == BELOW else ABOVE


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
    every = [str(item) for item in (votes.get("examples") or [])]
    text_ = "・".join(every[:_EXAMPLES])
    if len(every) > _EXAMPLES:
        text_ += f" ほか {len(every) - _EXAMPLES} 件"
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
    """「その階から始まる柱」が、どの伏図に描かれているかを数える（AI は使わない）。

    柱リストで、階 N にあって 1 つ下の階 L に無い符号（N と L の両方が柱リストにある時だけ）について:
      N の伏図に描かれている                         → above に 1 票（その伏図は、その階から上の柱を描いている）
      N の伏図に無く、1 つ上の階 U の伏図に描かれている → below に 1 票（U の伏図が、N の階の柱を描いている）
    N の伏図を取り込んでいない符号は数えない。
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
    votes: dict[str, Any] = {"below": 0, "above": 0, "examples": [], "floors": 0}
    if len(symbols_by_scope) < 2:
        return votes
    members = (await db.execute(
        select(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id, Member.type == "COL",
               Member.source_page.is_not(None), Member.is_deleted.is_not(True))
    )).scalars().all()
    # 伏図の階 → その伏図に描かれていた柱の符号 → 本数
    drawn: dict[UUID, dict[str, int]] = {}
    for member in members:
        symbol = normalize_symbol(member.name or "")
        plan_floor_id = _plan_floor_id(member)
        if symbol and plan_floor_id in by_id:
            counts = drawn.setdefault(plan_floor_id, {})
            counts[symbol] = counts.get(symbol, 0) + 1
    seen_floors = set()
    for index, floor in enumerate(floors):
        lower = _lower_floor(floors, floor.id)
        if lower is None or floor.id not in drawn:
            continue
        here, below = normalize_floor_scope(floor.name), normalize_floor_scope(lower.name)
        if here not in symbols_by_scope or below not in symbols_by_scope:
            continue
        upper = next((f for f in floors[index + 1:] if f.elevation is not None and floor.elevation is not None
                      and f.elevation > floor.elevation), None)
        for symbol in sorted(symbols_by_scope[here] - symbols_by_scope[below]):
            on_this_plan = drawn[floor.id].get(symbol, 0)
            on_upper_plan = drawn.get(upper.id, {}).get(symbol, 0) if upper is not None else 0
            if on_this_plan:
                votes[ABOVE] += 1
                votes["examples"].append(
                    f"{symbol}（柱リストで {floor.name} から始まる）は {floor.name} の伏図に {on_this_plan} 本あります")
            elif on_upper_plan:
                votes[BELOW] += 1
                votes["examples"].append(
                    f"{symbol}（柱リストで {floor.name} から始まる）は {floor.name} の伏図に無く、"
                    f"{upper.name} の伏図に {on_upper_plan} 本あります")
            else:
                continue
            seen_floors.add(floor.id)
    votes["floors"] = len(seen_floors)
    return votes


async def move_floor_verticals_below(db: AsyncSession, project_id: UUID, floor_id: UUID,
                                     *, member_ids: list[UUID] | None = None) -> dict:
    """その階の伏図から読んだ未確認の柱・壁を、1 つ下の階の部材にする（commit はしない）。

    対象は、その階にあって、まだ置き場所を決めていない、図面から読んだ柱・壁。取込時は新規登録分だけを扱う。
    図面の ID や頁の番号では選ばない（図面を保管しない取込は ID が無く、図面を上げ直すと ID が変わるため）。

    戻り値: moved（移した数）・kept_lowest（下の階が無く、その階のまま）・duplicates_removed（同じ位置に
    既にあり、重ねて作らなかった数）・unresolved_duplicates（読取範囲が異なり、残して確認する数）・
    unresolved_sections（下の階の断面が符号表に無い柱の数）。
    """
    from src.services.import_pipeline_service import ImportPipelineService

    summary = {"moved": 0, "kept_lowest": 0, "duplicates_removed": 0, "unresolved_sections": 0,
               "unresolved_duplicates": 0, "from_floors": [], "to_floors": []}
    floors = await _floors(db, project_id)
    members = (await db.execute(text(f"""
        SELECT m.id FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND m.floor_id = :fid AND m.type = ANY(:types)
          AND m.source_page IS NOT NULL
          AND (CAST(:ids AS uuid[]) IS NULL OR m.id = ANY(CAST(:ids AS uuid[])))
          AND COALESCE(m.ai_extracted->>'plan_vertical', '') = ''
          AND {_UNCONFIRMED}
        ORDER BY m.id FOR UPDATE OF m
    """), {"pid": project_id, "fid": floor_id, "types": list(VERTICAL_TYPES), "ids": member_ids})).scalars().all()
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
            removed, pending = await _remove_duplicates(db, page_floor.id, [m.id for m in group])
            summary["unresolved_duplicates"] += pending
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
                elif status in ("unresolved_floor", "steel"):
                    # 他の階の断面を流用しない。入っていた（伏図の階の）断面も外す。
                    # 符号表に符号そのものが無い柱（missing）は、伏図で読んだ断面のまま触らない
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
            if VALUE_CONTRACT_KEY in (member.properties or {}):
                # 取込の時の値の契約を、移した後の値と出どころで作り直す（読取のハーネス 段 1 の (2)）
                member.properties = with_import_contract(member)
            summary["moved"] += 1
        summary["from_floors"].append(page_floor.name)
        summary["to_floors"].append(lower.name)
        await db.flush()
        removed, pending = await _remove_duplicates(db, lower.id, [m.id for m in group])
        summary["unresolved_duplicates"] += pending
        summary["duplicates_removed"] += len(removed)
        summary["moved"] -= len(removed)
        # 断面の入らなかった柱は、重なりで消した分を除いて数える
        summary["unresolved_sections"] += len(unresolved_ids - set(removed))
    return summary


async def _remove_duplicates(db: AsyncSession, floor_id: UUID, moved_ids: list[UUID]) -> tuple[list[UUID], int]:
    """移ってきた柱・壁のうち、同じ階の同じ位置に、その階の柱・壁が既にあるものを消す。

    一番下の伏図と、そのすぐ上の伏図は、同じ柱・壁（一番下の階のもの）を両方に描く。先にあった方を残す。
    同じ位置の判定: 種類が同じで、中心の距離が SAME_PLACE_M 以内。壁は向き（長い辺の方向）も同じこと。
    「その階の柱・壁」に数えるのは、人が作った・確認した部材と、この扱いで置き場所が決まった部材
    （一番下の伏図のまま＝lowest／上の頁から移ってきた＝below）。別の扱い（above）で取り込んだまま
    動かしていない AI の部材は、その階のものと決まっていないので、重なりの相手にしない。
    JWW の範囲指定が片方でもあれば、同じ出所・取込階と分かる時しか消さない。
    既存の相手が複数ある場合も、別の基準点の可能性があれば新しい部材を残し、1 件と数える。
    """
    if not moved_ids:
        return [], 0
    matches = (await db.execute(text("""
        SELECT n.id, bool_or(
            (n.ai_extracted #> '{jww_regions,0}' IS NOT NULL
             OR o.ai_extracted #> '{jww_regions,0}' IS NOT NULL)
            AND (
                NULLIF(n.ai_extracted->>'import_source_key', '') IS NULL
                OR n.ai_extracted->>'import_source_key' IS DISTINCT FROM o.ai_extracted->>'import_source_key'
                OR COALESCE(n.ai_extracted->>'import_floor_id', n.ai_extracted->>'plan_floor_id', n.floor_id::text)
                   IS DISTINCT FROM
                   COALESCE(o.ai_extracted->>'import_floor_id', o.ai_extracted->>'plan_floor_id', o.floor_id::text)
            )
        ) AS pending
        FROM members n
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
        GROUP BY n.id
    """), {"moved": moved_ids, "fid": floor_id, "near": SAME_PLACE_M})).all()
    doomed = [row.id for row in matches if not row.pending]
    if doomed:
        await db.execute(text("""
            DELETE FROM members m USING floors f
            WHERE m.floor_id = f.id AND f.id = :fid AND m.id = ANY(:ids)
        """), {"fid": floor_id, "ids": list(doomed)})
    return doomed, len(matches) - len(doomed)


ENDED_BELOW_REASON = (
    "柱リストでこの階に無い符号です。下の階で終わる柱（伏図では枠だけの柱）として外しました。"
    "この階にも柱がある場合は、復元して断面を入れてください"
)


async def remove_columns_ending_below(
    db: AsyncSession, project_id: UUID, floor_id: UUID, member_ids: list[UUID],
) -> dict:
    """取り込んだ柱のうち、柱リストでその階に無い符号の柱を外す（削除の印を付ける。復元できる。commit はしない）。

    「その階の床から上」の描き方の伏図では、下の階で終わる柱が、その階の伏図に枠だけで描かれる。読取はそれも
    柱として数えることがある（実務の構造図: 2 階伏図の C3・C5、屋上伏図の全部の柱。2026-11-11）。その柱には
    その階の断面が無く、残すと「寸法の無い部材」として、その階の数量を止め続ける。

    外すのは、符号が柱リストの別の階にだけある柱（schedule_status = unresolved_floor）で、次のどちらかの時:
      - 柱リストに、その階の行がある（＝その階の柱は表に載っている。載っていない符号は、その階の柱ではない）
      - その階が、柱リストに行のあるどの階よりも上にある（最上階の伏図。上に立つ柱が無い）
    柱リストに行のある階より下の階（基礎階など）の柱は外さない（表に載っていないだけかもしれない）。
    「下の階」の描き方の案件では何もしない（その扱いでは、伏図の柱は下の階へ移して断面を引き直す）。
    戻り値: removed（外した数）・symbols（符号ごとの本数）。
    """
    summary: dict[str, Any] = {"removed": 0, "symbols": {}}
    if not member_ids or effective(await project_settings(db, project_id)) != ABOVE:
        return summary
    floors = await _floors(db, project_id)
    floor = next((f for f in floors if f.id == floor_id), None)
    scopes = set((await db.execute(
        select(MemberSchedule.floor_scope)
        .where(MemberSchedule.project_id == project_id, MemberSchedule.member_type == "COL")
    )).scalars().all()) - {FLOOR_SCOPE_COMMON}
    if floor is None or not scopes:
        return summary
    covered = [f for f in floors if normalize_floor_scope(f.name) in scopes and f.elevation is not None]
    listed_here = normalize_floor_scope(floor.name) in scopes
    above_all = bool(covered) and floor.elevation is not None and all(floor.elevation > f.elevation for f in covered)
    if not (listed_here or above_all):
        return summary
    rows = (await db.execute(text(f"""
        SELECT m.id, m.name FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND m.floor_id = :fid AND m.id = ANY(:ids) AND m.type = 'COL'
          AND m.ai_extracted->>'schedule_status' = 'unresolved_floor'
          AND {_UNCONFIRMED}
    """), {"pid": project_id, "fid": floor_id, "ids": member_ids})).all()
    if not rows:
        return summary
    await db.execute(text("""
        UPDATE members m
        SET is_deleted = TRUE, needs_review = TRUE, review_reason = :reason,
            ai_extracted = COALESCE(m.ai_extracted, '{}'::jsonb) || '{"ended_below": true}'::jsonb
        FROM floors f
        WHERE m.floor_id = f.id AND f.project_id = :pid AND m.id = ANY(:ids)
    """), {"pid": project_id, "ids": [row.id for row in rows], "reason": ENDED_BELOW_REASON})
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.name] = counts.get(row.name, 0) + 1
    summary.update({"removed": len(rows), "symbols": dict(sorted(counts.items()))})
    return summary


async def has_moved_members(db: AsyncSession, project_id: UUID) -> bool:
    """下の階へ移した柱・壁が案件にあるか（置き換えの取込が、持ち主を見て消す範囲を決めるのに使う）。"""
    return bool((await db.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM members m JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = :pid AND m.ai_extracted->>'plan_vertical' = 'below'
        )
    """), {"pid": project_id})).scalar())


async def suggest_for_project(db: AsyncSession, project_id: UUID) -> dict | None:
    """一括取込の最後に呼ぶ。設定が auto の案件で、伏図の柱・壁の階の候補を決めて残す（部材は動かさない）。

    戻り値（候補が無い・前回と同じ時は None）: value・reason・votes。呼び出し側が利用者への知らせにする。
    人が above / below を選んでいる案件では何もしない。
    """
    settings = await project_settings(db, project_id)
    if setting_value(settings) != AUTO:
        return None
    votes = await collect_votes(db, project_id)
    suggestion = decide(votes)
    if suggestion is None or suggestion == suggested_value(settings):
        return None
    reason = reason_text(votes)
    record = {"value": suggestion, "below_votes": votes["below"], "above_votes": votes["above"],
              "reason": reason, "suggested_at": datetime.now(timezone.utc).isoformat()}
    await db.execute(text("""
        UPDATE projects SET settings = COALESCE(settings, '{}'::jsonb) || CAST(:patch AS jsonb)
        WHERE id = :pid
    """), {"pid": project_id, "patch": json.dumps({SUGGESTION_KEY: record}, ensure_ascii=False)})
    return {"value": suggestion, "votes": votes, "reason": reason}
