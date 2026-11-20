"""見張りを案件の DB から流す入口（読み取りだけ・AI を使わない・計画の追記 9）。

部材と階を軽い読み出しで取り、見張り（純関数）に渡し、人の答えを重ねて返す。数量の列は書き換えない。
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .beam_tops import beam_tops
from .core import summarize, thresholds_from
from .drawing_set import drawing_set
from .drawing_words import cue_pages, current_records, split_wall_stale, wall_materials
from .expected_items import expected_items
from .connectivity import connectivity
from .fallback_marks import fallback_marks
from .fixes import summaries as fix_summaries
from .floor_coverage import floor_coverage, measure_levels
from .floor_fill import floor_fill
from .import_discards import (
    FORMWORK_TYPES, discard_findings, omitted_entries, page_symbol_candidates, saved_entries, schedule_symbol,
)
from .lowest_columns import lowest_column_check, lowest_column_suspicions
from .off_grid_beams import off_grid_beams
from .overcount import summarize_overcount
from .pickup import pickup
from .position_drift import gap_contacts_check, position_drift
from .slab_legend import slab_legend
from .slab_tops import slab_tops
from .wall_answer_asks import wall_answer_ask_findings

_MEMBERS = text("""
    SELECT m.id::text AS id, m.floor_id::text AS floor_id, m.type, m.name, m.width, m.depth, m.height,
           m.pos_x, m.pos_y, m.pos_z, m.bottom_face_policy, m.is_locked,
           m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume,
           m.location_type::text AS location_type, m.side_class, m.bottom_class, m.formwork_type::text AS formwork_type,
           -- 拾いこぼしの見張り（2026-11-20）: 取込の読みを持つ部材か、壁の答えから作った壁か（人が答えた・入れた数字と分ける）
           (m.ai_extracted IS NOT NULL) AS from_reading, COALESCE(m.properties ? 'wall_answer', false) AS wall_answer,
           -- 既定の高さの疑いがある部材（取込が高さの基準を既定値で置いた印）だけ、入力の確認と同じ判定に要る記録を読む
           -- 印は input_evidence のほか、代わりの候補・伏図の読取・符号表の根拠にも入る（入力の確認と同じく全部を見る）
           CASE WHEN m.ai_extracted::text ~ 'level[.](assumed|special|center)'
                THEN jsonb_build_object(
                    'input_evidence', m.ai_extracted -> 'input_evidence',
                    'input_evidence_alternatives', m.ai_extracted -> 'input_evidence_alternatives',
                    'reading_observation', m.ai_extracted -> 'reading_observation',
                    'plan_read', m.ai_extracted -> 'plan_read',
                    'schedule_evidence', m.ai_extracted -> 'schedule_evidence') END AS ai_extracted,
           CASE WHEN m.ai_extracted::text ~ 'level[.](assumed|special|center)'
                THEN m.properties END AS properties,
           -- 計算が作った立体の外接の箱（位置のずれは計算と同じすき間で比べる・2026-11-13 計画の追記 10）
           ST_XMin(m.solid_geometry) AS solid_x0, ST_XMax(m.solid_geometry) AS solid_x1,
           ST_YMin(m.solid_geometry) AS solid_y0, ST_YMax(m.solid_geometry) AS solid_y1,
           ST_ZMin(m.solid_geometry) AS solid_z0, ST_ZMax(m.solid_geometry) AS solid_z1,
           -- 梁の天端の見張り（2026-11-13・括弧つきの梁）: 図面の頁と、取込が残した符号の文字の位置・読んだ高さ・人の確認
           m.source_drawing_id::text AS source_drawing_id, m.source_page,
           -- 見張りの床の候補で作った部材の印（2026-11-13・1 階の床の段）。作った床板を「梁と床板の上下」に重ねない
           m.properties -> 'watch_fill' AS watch_fill,
           CASE WHEN m.type::text IN ('GIR', 'BEM', 'FGB') AND m.source_drawing_id IS NOT NULL THEN jsonb_build_object(
               'label', COALESCE(m.ai_extracted #> '{plan_read,input_evidence,label}',
                                 m.ai_extracted #> '{input_evidence,raw_input_evidence,label}',
                                 m.ai_extracted #> '{input_evidence,label}'),
               'level', COALESCE(m.ai_extracted #> '{plan_read,input_evidence,level}',
                                 m.ai_extracted #> '{input_evidence,raw_input_evidence,level}'),
               'unresolved', COALESCE(m.ai_extracted #> '{plan_read,input_evidence,unresolved_fields}',
                                      m.ai_extracted #> '{input_evidence,raw_input_evidence,unresolved_fields}'),
               'review', m.properties -> 'input_review',
               -- 梁の芯と通り芯の離れ（2026-11-18・台帳 27）: 取込が残した通り芯の名前と、人が通り芯を指したか
               'placement', COALESCE(m.ai_extracted #> '{input_evidence,placement}',
                                     m.ai_extracted #> '{plan_read,input_evidence,placement}'),
               'on_grid', (m.grid_id_x IS NOT NULL OR m.grid_id_y IS NOT NULL)) END AS beam_reading
    FROM members m JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
""")
# 部材ごとの最新の幾何の根拠の印（代わりの経路の印・段 3）。印の版がある根拠だけが、外形の帯の印を持つ。
# 印の版 2 から、2mm 以下のすき間を接続とみなした印（gap_mm）を持つ（2026-11-13 計画の追記 10）
_REASON_MARKS = text("""
    SELECT DISTINCT ON (r.member_id) r.member_id::text AS member_id,
           -- 減算で部材ごと消えた部材の根拠（接続が無い）は、印が要らないので印ありとみる
           ((r.input_values ? 'marks_version') OR r.rule_applied = '減算による完全消滅') AS marked,
           (COALESCE(CASE WHEN jsonb_typeof(r.input_values -> 'marks_version') = 'number'
                          THEN (r.input_values ->> 'marks_version')::numeric END, 0) >= 2
            OR r.rule_applied = '減算による完全消滅') AS gap_marked,
           EXISTS (SELECT 1 FROM jsonb_array_elements(
                       CASE WHEN jsonb_typeof(r.input_values -> 'contacts') = 'array'
                            THEN r.input_values -> 'contacts' ELSE '[]'::jsonb END) c
                   WHERE c ->> 'outline_band' = 'true') AS outline_band,
           (SELECT count(*) FROM jsonb_array_elements(
                       CASE WHEN jsonb_typeof(r.input_values -> 'contacts') = 'array'
                            THEN r.input_values -> 'contacts' ELSE '[]'::jsonb END) c
                   WHERE c ? 'gap_mm') AS gap_contacts
    FROM calculation_reasons r
    JOIN members m ON m.id = r.member_id
    JOIN floors f ON f.id = m.floor_id
    -- 人が数量を固定した部材の根拠は書き直されない（再計算しても印が付かない）ので、印の数えに入れない
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false AND NOT COALESCE(m.is_locked, false)
      AND r.calculation_type = 'formwork_b'
    ORDER BY r.member_id, r.created_at DESC
""")
_FLOORS = text("SELECT id::text AS id, name, elevation FROM floors WHERE project_id = :pid")
_DRAWINGS = text("""
    SELECT id::text AS id, filename, page_count, content_sha256, page_roles
    FROM drawings WHERE project_id = :pid ORDER BY created_at, id
""")
_SCHEDULES = text("SELECT count(*) FROM member_schedules WHERE project_id = :pid")
# 符号の表の符号と種類（伏図に書かれて部材が 0 本の符号を、型枠の部材の種類だけで聞く・2026-11-14）
_SCHEDULE_TYPES = text("SELECT symbol, member_type FROM member_schedules WHERE project_id = :pid")
# 床板の符号の厚さ（床の候補の見張りが、伏図の注記の既定の符号から厚さを引く）
_SLAB_SCHEDULES = text("""
    SELECT symbol, member_type, width, height, depth, floor_scope
    FROM member_schedules WHERE project_id = :pid AND member_type = 'SLB'
""")
logger = logging.getLogger(__name__)


async def load_inputs(db: AsyncSession, project_id) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    # 採用値の決め方は帳票と同じ（quantity_read_service.adopt）。帳票の読み出しが見張りを呼ぶので、ここで読み込む
    from src.services.quantity_read_service import adopt

    members = []
    for row in (await db.execute(_MEMBERS, {"pid": project_id})).fetchall():
        area, _volume, source = adopt(row)
        members.append({**dict(row._mapping), "adopted": area, "adopted_source": source})
    floors = [dict(row._mapping) for row in (await db.execute(_FLOORS, {"pid": project_id})).fetchall()]
    return members, floors


async def run_watches(db: AsyncSession, project) -> dict[str, Any]:
    """案件の見張りの結果（疑い・確かめた項目・合計・見積条件の文）。

    見張りが失敗しても、積算準備・承認・帳票は止めない。失敗は error と確かめた項目に残す（黙って捨てない）
    """
    settings = project.settings or {}
    thresholds = thresholds_from(settings)
    members, floors = await load_inputs(db, project.id)
    try:
        from src.services.unplaced_labels import saved_dismissed

        drawings = [dict(row._mapping) for row in (await db.execute(_DRAWINGS, {"pid": project.id})).fetchall()]
        schedules = int((await db.execute(_SCHEDULES, {"pid": project.id})).scalar() or 0)

        discards = saved_entries(settings)
        records, unread, failed = current_records(drawings, settings)
        # 使う側の鮮度（2026-11-18 残作業 03 §4 の 1）: 壁の帯を読んだ時の材料（取込の対応・符号表）が今と違う図面は、
        # 見張りが使う写しから壁の帯を外す（古い帯で聞かない）。読む仕事と同じ材料・同じ鍵で比べる。DB の記録は変えない
        wall_stale_ids: list[str] = []
        if records:
            frames_by_drawing, wall_schedule = await wall_materials(db, project.id)
            records, wall_stale_ids = split_wall_stale(records, frames_by_drawing, wall_schedule)
        schedule_types: dict[str, str] = {}
        for row in (await db.execute(_SCHEDULE_TYPES, {"pid": project.id})).fetchall():
            key = schedule_symbol(row.symbol)
            if key and (key not in schedule_types or row.member_type in FORMWORK_TYPES):
                schedule_types[key] = str(row.member_type or "")
        page_symbols = page_symbol_candidates(drawings, records, floors, schedule_types)
        from src.services import plan_vertical_members

        found, discard_checks, explained, notes = discard_findings(
            discards, floors, members, saved_dismissed(settings), page_symbols,
            verticals_below=plan_vertical_members.effective(settings) == plan_vertical_members.BELOW,
            omitted=omitted_entries(settings))
        boxes, measured = measure_levels(members, floors, thresholds, explained)
        coverage, coverage_checks = floor_coverage(members, floors, thresholds, explained, notes, (boxes, measured))
        words_state = _words_state(drawings, records, unread, failed, wall_stale_ids)
        set_found, set_checks = drawing_set(drawings, floors, members, records, unread, schedules, boxes,
                                            thresholds["slab_level_tolerance_m"], discards)
        # 図面の文字で比べる物は、図面を 1 件でも読んでいれば、読んだ分で比べる（全部未読なら比べない）
        cues = cue_pages(records, drawings) if records else None
        expected, expected_checks = expected_items(boxes, measured, members, thresholds, cues, discards, settings)
        # 段 3: 位置のずれ・代わりの経路の印・つながり（知らせるだけが中心。数量は変えない）
        from src.services.calculation_constants import CONTACT_REACH_M

        drift, drift_checks = position_drift(boxes, members, thresholds, CONTACT_REACH_M)
        marks = {row.member_id: {"marked": bool(row.marked), "outline_band": bool(row.outline_band),
                                 "gap_marked": bool(row.gap_marked), "gap_contacts": int(row.gap_contacts or 0)}
                 for row in (await db.execute(_REASON_MARKS, {"pid": project.id})).fetchall()}
        # 2mm 以下のすき間は計算が接続として数える。その数を確かめた項目に出す（2026-11-13 計画の追記 10）
        drift_checks = drift_checks + [gap_contacts_check(marks)]
        fallback, fallback_checks = fallback_marks(members, marks)
        links, link_checks = connectivity(boxes, members, thresholds["column_end_tolerance_m"],
                                          thresholds["connectivity_min_span_m"])
        # 梁の芯と通り芯の離れ（2026-11-18・反省の台帳 27）: 両端が通りに付くのに芯が通り芯から外れた大梁・基礎梁を階ごとに聞く
        from src.services.grid_positions import load_grids

        off_grid, off_grid_checks = off_grid_beams(members, floors, await load_grids(db, project.id))
        # 梁の天端（2026-11-13・括弧つきの梁）: 伏図の注記の決まりと部材の天端を頁ごとに比べる（直す・聞く）。
        # 直すと床板を受けなくなる梁があれば、その数を出して推奨を外す（反省の台帳 12）
        tops, top_checks = beam_tops(drawings, records, members, floors, unread, boxes)
        # 床板の天端の凡例（2026-11-13・案 B）: 凡例の値と違う床板を「頁 × 凡例の値」で聞く。凡例が答えを持つ床板は
        # 次の「梁と床板の上下」から外す（二重に聞かない）
        legend_found, legend_checks, legend_slabs = slab_legend(drawings, records, members, floors, boxes)
        # 床の候補（2026-11-13・1 階の床の段）: 基礎梁で閉じた区画に床板を足す質問と、基礎梁と床板の間の質問
        slab_rows = [dict(row._mapping) for row in (await db.execute(_SLAB_SCHEDULES, {"pid": project.id})).fetchall()]
        fill_found, fill_checks, filled_slabs = floor_fill(members, floors, boxes, measured, drawings, records, slab_rows,
                                                           thresholds, settings, coverage)
        # 梁と床板の上下（2026-11-13・反省の台帳 12）: 梁がすべて下に離れた床板の区画を聞いて直す。凡例が答えを持つ
        # 床板と、床の候補で作った床板（基礎梁と床板の間の質問にまとめる）は外す
        slab_found, slab_checks = slab_tops(boxes, members, floors, legend_slabs | filled_slabs)
        # 最下階の柱・基礎柱（2026-11-14）: 置かれ方が決まらない柱と、答えで数量が変わる柱を「階 × 種類」で聞く
        from src.services.lowest_column_records import watch_groups

        column_groups = await watch_groups(db, project.id, settings)
        column_found = lowest_column_suspicions(column_groups)
        column_checks = [lowest_column_check(column_groups, sum(1 for m in members if m.get("type") == "COL"))]
        # 壁の答えから作れなかった区間（2026-11-19・段A の A-5）: 計算の前の処理が残した記録から、階 × 理由ごとに聞く
        wall_asks, wall_ask_checks = wall_answer_ask_findings(settings, floors)
        # 拾いこぼし（2026-11-19 23:xx 翔さん決定の 2）: 拾う物の一覧の数字を、読んだ・答え・既定・不明で部位 × 階に
        # 数え、飛ばした頁を役割ごとに数える。疑い（質問）は作らず、合計にも足さない（確かめた項目と result["pickup"]）
        pickup_result, pickup_checks = pickup(members, floors, drawings, records, settings)
        others = (coverage + found + set_found + expected + drift + fallback + links + off_grid + tops + legend_found
                  + column_found + wall_asks)
        all_checks = (coverage_checks + discard_checks + set_checks + expected_checks + drift_checks
                      + fallback_checks + link_checks + off_grid_checks + top_checks + legend_checks + fill_checks + slab_checks
                      + column_checks + wall_ask_checks + pickup_checks + words_state["checks"])
        # 床の網羅が「小さいので推奨（吹抜・穴）で進めた」高さでも、床の候補は隠さない（推奨を付けずに残す。岐阜で、
        # 床の候補を作った後の残りの手がかりの近くの 4 区画のうち 3 つが普通の床だった・2026-11-14）
        result = summarize(others + fill_found + slab_found, all_checks, settings, thresholds)
        result["words"] = {k: v for k, v in words_state.items() if k != "checks"}
        result["pickup"] = pickup_result
        result["fixes"] = fix_summaries(settings)
        # 数えすぎの恐れの側（2026-11-14・決め 2）: 底盤の可能性がある床板（積算準備と同じ候補）と、片付いていない疑いの
        # 数えすぎの側を、不足の見込みと別の欄に並べる。量は最後の計算の値（要再計算の時はその旨を添える）
        from src.services.base_slab_candidates import base_slab_candidates_with_bottoms

        candidates = await base_slab_candidates_with_bottoms(db, project.id)
        result["overcount"] = summarize_overcount(result["suspicions"], candidates,
                                                  stale=getattr(project, "calculation_stale_at", None) is not None)
        return result
    except Exception as exc:  # noqa: BLE001 — 見張りの不具合で業務の画面と帳票を止めない
        logger.exception("見張りを流せませんでした: project=%s", project.id)
        result = summarize([], [dict(watch="watch", label="見張り", target="案件全体", result="skipped",
                                     detail=f"見張りを流せませんでした（{type(exc).__name__}）。開発に知らせてください")],
                           settings, thresholds)
        result["error"] = type(exc).__name__
        result["fixes"] = fix_summaries(settings)
        result["overcount"] = summarize_overcount([], [])
        return result


def _words_state(drawings: list[dict], records: dict, unread: list[dict], failed: list[dict],
                 wall_stale_ids: list[str] | None = None) -> dict[str, Any]:
    """図面の文字の手がかりの読み具合（画面の「図面の文字を読む」の材料）。wall_stale は、壁の帯を読んだ時の材料が
    今と違う図面の数（見張りはその図面の壁の帯を使っていない。「図面の文字を読む」で読み直す・2026-11-18）"""
    unreadable = sum(len(r.get("unreadable") or []) for r in records.values())
    if not drawings:
        checks: list[dict] = []
    elif unread or failed:
        checks = [dict(watch="drawing_words", label="図面の文字の手がかり", target=f"図面 {len(drawings)} 件",
                       result="skipped",
                       detail="、".join(x for x in (
                           f"読んだ図面 {len(records)} 件" if records else "",
                           f"未読の図面 {len(unread)} 件（「図面の文字を読む」で読めます。AI は使いません）" if unread else "",
                           f"読めなかった図面 {len(failed)} 件（{failed[0]['error']}）" if failed else "") if x))]
    else:
        checks = [dict(watch="drawing_words", label="図面の文字の手がかり", target=f"図面 {len(drawings)} 件", result="ok",
                       detail=f"全部読んだ" + (f"（文字の無い頁 {unreadable} 頁は手がかりを探せない）" if unreadable else ""))]
    if wall_stale_ids:
        # 文字の手がかりは使える（上の項目）。壁の帯だけが古いので、別の項目で知らせる（黙って古い帯を使わない）
        checks.append(dict(watch="wall_bands_basis", label="壁の帯の材料", target=f"図面 {len(wall_stale_ids)} 件",
                           result="skipped",
                           detail=(f"壁の帯の読み直しが要る図面 {len(wall_stale_ids)} 件（読んだ後に取込・符号表が変わった、"
                                   "または壁の帯を読む前の記録。古い帯は見張りに使っていません。"
                                   "「図面の文字を読む」で読み直せます。AI は使いません）")))
    return {"drawings": len(drawings), "read": len(records), "unread": len(unread), "failed": len(failed),
            "wall_stale": len(wall_stale_ids or []), "unreadable_pages": unreadable, "checks": checks}
