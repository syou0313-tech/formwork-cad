"""見張りを案件の DB から流す入口（読み取りだけ・AI を使わない・計画の追記 9）。

部材と階を軽い読み出しで取り、見張り（純関数）に渡し、人の答えを重ねて返す。数量の列は書き換えない。
"""
from __future__ import annotations

import inspect
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .beam_tops import beam_tops
from .core import summarize, thresholds_from
from .drawing_set import drawing_set
from .drawing_words import (
    cue_pages, current_records, equipment_suggestions, section_views_stale, split_wall_stale, wall_materials, without_wall_bands,
)
from .expected_items import expected_items
from .beam_framing import beam_framing
from .connectivity import connectivity
from .fallback_marks import fallback_marks
from .fixes import summaries as fix_summaries
from .floor_coverage import floor_coverage, measure_levels
from .floor_fill import floor_fill
from .ground_slab_contacts import ground_slab_contacts
from .import_discards import (
    FORMWORK_TYPES, discard_findings, omitted_entries, page_symbol_candidates, saved_entries, schedule_symbol,
)
from .lowest_columns import lowest_column_check, lowest_column_suspicions
from .off_grid_beams import off_grid_beams
from .overcount import summarize_overcount
from .underfloor_beams import underfloor_beams
from .void_slabs import void_slabs
from .pickup import pickup
from .plan_sections import plan_sections, section_reconciliation
from .beam_depth_sums import beam_depth_sums
from .column_stubs import column_stubs
from .footing_dims import footing_dims
from .position_drift import gap_contacts_check, position_drift
from .slab_legend import slab_legend
from .slab_tops import slab_tops
from .wall_answer_asks import wall_answer_ask_findings

_MEMBERS = text("""
    SELECT m.id::text AS id, m.floor_id::text AS floor_id, m.type, m.name, m.width, m.depth, m.height,
           m.pos_x, m.pos_y, m.pos_z, m.bottom_face_policy, m.is_locked, m.is_confirmed,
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
           -- 独立基礎の縦横と伏図の寸法線（2026-11-24）: 取込の頁の箱（独立基礎だけ読む）
           CASE WHEN m.type::text = 'FND' THEN m.source_bbox END AS source_bbox,
           -- 見張りの床の候補で作った部材の印（2026-11-13・1 階の床の段）。作った床板を「梁と床板の上下」に重ねない
           m.properties -> 'watch_fill' AS watch_fill,
           m.properties ->> 'on_ground' AS on_ground,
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
               'on_grid', (m.grid_id_x IS NOT NULL OR m.grid_id_y IS NOT NULL),
               -- せいの和の書き方（2026-11-23・決定 16・台帳 43）: 符号の文字・寸法の候補・せいの読みの文字
               'source_text', m.ai_extracted #> '{input_evidence,source_text}',
               'plan_source_text', m.ai_extracted #> '{plan_read,input_evidence,source_text}',
               'candidates', m.ai_extracted #> '{input_evidence,dimension_candidates}',
               'plan_candidates', m.ai_extracted #> '{plan_read,input_evidence,dimension_candidates}',
               'field_readings', m.ai_extracted #> '{input_evidence,field_readings}',
               'plan_field_readings', m.ai_extracted #> '{plan_read,input_evidence,field_readings}'
               ) END AS beam_reading
    FROM members m JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
""")
# 部材ごとの最新の幾何の根拠の印（代わりの経路の印・段 3）。印の版がある根拠だけが、外形の帯の印を持つ。
# 印の版 2 から、2mm 以下のすき間を接続とみなした印（gap_mm）を持つ（2026-11-13 計画の追記 10）
_REASON_MARKS = text("""
    SELECT DISTINCT ON (r.member_id) r.member_id::text AS member_id,
           CASE WHEN m.type = 'FGB' THEN r.input_values END AS beam_reason,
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


class _Steps:
    """見張りを 1 つずつ流す（2026-11-21・優先表 C0 (4)）。1 つが例外で落ちても、ほかの見張りは流す。

    落ちた見張りは名前と例外の種類を確かめた項目（skipped）と failed_watches に残す（黙って捨てない）。DB を読む見張りは
    SAVEPOINT の中で流す（SQL の失敗で接続の取引が壊れ、後の見張りの読み出しまで落ちないように）。前の見張りの結果を
    使う見張りは、前が落ちたら流さずに、その旨を残す（空の結果で「疑いなし」に見せない）
    """

    def __init__(self, db: AsyncSession, project_id):
        self.db = db
        self.project_id = project_id
        self.failed: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []

    def _down(self, needs: tuple[str, ...]) -> dict[str, Any] | None:
        names = set(needs)
        return next((f for f in self.failed if f["watch"] in names), None)

    async def run(self, name: str, label: str, fn, default, *, needs: tuple[str, ...] = (), uses_db: bool = False):
        down = self._down(needs)
        if down is not None:
            self.failed.append({"watch": name, "label": label, "error": None, "skipped_by": down["watch"]})
            self.checks.append(dict(watch=name, label=label, target="案件全体", result="skipped",
                                    detail=f"前の見張り「{down['label']}」を流せなかったので、この見張りは流していません。"
                                           "開発に知らせてください"))
            return default
        try:
            if uses_db:
                async with self.db.begin_nested():
                    return await fn()
            value = fn()
            return await value if inspect.isawaitable(value) else value
        except Exception as exc:  # noqa: BLE001 — 1 つの見張りの不具合で、ほかの見張りと業務の画面・帳票を止めない
            logger.exception("見張り %s を流せませんでした: project=%s", name, self.project_id)
            self.failed.append({"watch": name, "label": label, "error": type(exc).__name__, "skipped_by": None})
            self.checks.append(dict(watch=name, label=label, target="案件全体", result="skipped",
                                    detail=f"この見張りを流せませんでした（{type(exc).__name__}）。ほかの見張りは流しました。"
                                           "開発に知らせてください"))
            return default


async def run_watches(db: AsyncSession, project) -> dict[str, Any]:
    """案件の見張りの結果（疑い・確かめた項目・合計・見積条件の文）。

    見張りが失敗しても、積算準備・承認・帳票は止めない。案件の入力（部材・階・図面・取込の記録）が読めない時は全体を
    error にする。個々の見張りの失敗は、その見張りだけを確かめた項目と failed_watches に残し、ほかは流す（2026-11-21）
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
    except Exception as exc:  # noqa: BLE001 — 見張りの不具合で業務の画面と帳票を止めない
        return _whole_failure(project, settings, thresholds, exc)
    steps = _Steps(db, project.id)

    # 使う側の鮮度（2026-11-18 残作業 03 §4 の 1）: 壁の帯を読んだ時の材料（取込の対応・符号表）が今と違う図面は、
    # 見張りが使う写しから壁の帯を外す（古い帯で聞かない）。読む仕事と同じ材料・同じ鍵で比べる。DB の記録は変えない。
    # 比べられなかった時は、全部の図面の壁の帯を外す（古いかもしれない帯で聞かない）
    async def _wall_fresh():
        frames_by_drawing, wall_schedule = await wall_materials(db, project.id)
        return split_wall_stale(records, frames_by_drawing, wall_schedule)

    if records:
        records, wall_stale_ids = await steps.run(
            "wall_bands_basis", "壁の帯の材料", _wall_fresh,
            ({k: without_wall_bands(v) for k, v in records.items()}, []), uses_db=True)
    else:
        wall_stale_ids = []

    async def _page_symbols():
        schedule_types: dict[str, str] = {}
        for row in (await db.execute(_SCHEDULE_TYPES, {"pid": project.id})).fetchall():
            key = schedule_symbol(row.symbol)
            if key and (key not in schedule_types or row.member_type in FORMWORK_TYPES):
                schedule_types[key] = str(row.member_type or "")
        return page_symbol_candidates(drawings, records, floors, schedule_types)

    page_symbols = await steps.run("page_symbols", "伏図の頁の符号の数え", _page_symbols, None, uses_db=True)

    def _discards():
        from src.services import plan_vertical_members

        return discard_findings(
            discards, floors, members, saved_dismissed(settings), page_symbols,
            verticals_below=plan_vertical_members.effective(settings) == plan_vertical_members.BELOW,
            omitted=omitted_entries(settings))

    found, discard_checks, explained, notes = await steps.run(
        "discards", "黙って捨てない", _discards, ([], [], {}, {}))
    # 床の高さごとの範囲は、捨てた物の見張りが説明した面積（吹抜けなど）を覆いに足す。説明が分からない時は流さない
    # （吹抜けを床の不足として聞かない）
    boxes, measured = await steps.run("measure_levels", "床の高さごとの範囲",
                                      lambda: measure_levels(members, floors, thresholds, explained), (None, None),
                                      needs=("discards",))
    levels = ("measure_levels",)
    coverage, coverage_checks = await steps.run(
        "floor_coverage", "床の網羅",
        lambda: floor_coverage(members, floors, thresholds, explained, notes, (boxes, measured)), ([], []), needs=levels)
    words_state = await steps.run("drawing_words", "図面の文字の手がかり",
                                  lambda: _words_state(drawings, records, unread, failed, wall_stale_ids), None)
    set_found, set_checks = await steps.run(
        "drawing_set", "図面のそろい",
        lambda: drawing_set(drawings, floors, members, records, unread, schedules, boxes,
                            thresholds["slab_level_tolerance_m"], discards), ([], []), needs=levels)
    # 伏図の頁の断面の図（2026-11-23・決定 16・台帳 42）: 頁の中の断面の図があるのに、その頁の部材の階に壁が 0 枚の頁を聞く。
    # 床の高さごとの範囲を使わない（その見張りが落ちても流す）
    section_found, section_checks = await steps.run(
        "plan_sections", "伏図の頁の断面の図",
        lambda: plan_sections(drawings, records, members, floors, settings.get("section_readings")), ([], []))
    review_found, review_checks = await steps.run(
        "section_reconciliation", "断面と登録した壁の照合",
        lambda: section_reconciliation(drawings, records, members, floors, settings.get("section_readings")),
        ([], []))

    # 梁のせいの和の書き方（2026-11-23・決定 16・台帳 43）: 符号の「150+600」を後ろの数で読んだ梁を、階ごとに量つきで聞く。
    # 取込の読みの文字だけを使う（ほかの見張りが落ちても流す）
    sum_found, sum_checks = await steps.run(
        "beam_depth_sums", "梁のせいの和の書き方", lambda: beam_depth_sums(members, floors), ([], []))
    # 図面の文字で比べる物は、図面を 1 件でも読んでいれば、読んだ分で比べる（全部未読なら比べない）
    expected, expected_checks = await steps.run(
        "expected_items", "有るはずの物",
        lambda: expected_items(boxes, measured, members, thresholds, cue_pages(records, drawings) if records else None,
                               discards, settings, equipment_suggestions(records, drawings) if records else None),
        ([], []), needs=levels)
    # 段 3: 位置のずれ・代わりの経路の印・つながり（知らせるだけが中心。数量は変えない）
    from src.services.calculation_constants import CONTACT_REACH_M

    drift, drift_checks = await steps.run(
        "position_drift", "位置のずれ", lambda: position_drift(boxes, members, thresholds, CONTACT_REACH_M), ([], []),
        needs=levels)

    async def _marks():
        return {row.member_id: {"marked": bool(row.marked), "outline_band": bool(row.outline_band),
                                "gap_marked": bool(row.gap_marked), "gap_contacts": int(row.gap_contacts or 0),
                                "beam_reason": row.beam_reason}
                for row in (await db.execute(_REASON_MARKS, {"pid": project.id})).fetchall()}

    marks = await steps.run("reason_marks", "計算の根拠の印", _marks, None, uses_db=True)
    # 2mm 以下のすき間は計算が接続として数える。その数を確かめた項目に出す（2026-11-13 計画の追記 10）
    gap_checks = await steps.run("gap_contacts", "すき間の接続", lambda: [gap_contacts_check(marks)], [],
                                 needs=("reason_marks",))
    fallback, fallback_checks = await steps.run("fallback_marks", "代わりの経路の印",
                                                lambda: fallback_marks(members, marks), ([], []), needs=("reason_marks",))
    links, link_checks = await steps.run(
        "connectivity", "つながり",
        lambda: connectivity(boxes, members, thresholds["column_end_tolerance_m"],
                             thresholds["connectivity_min_span_m"]), ([], []), needs=levels)

    # 梁の芯と通り芯の離れ（2026-11-18・反省の台帳 27）: 両端が通りに付くのに芯が通り芯から外れた大梁・基礎梁を階ごとに聞く
    async def _off_grid():
        from src.services.grid_positions import load_grids

        return off_grid_beams(members, floors, await load_grids(db, project.id))

    off_grid, off_grid_checks = await steps.run("off_grid_beams", "梁の芯と通り芯", _off_grid, ([], []), uses_db=True)

    # 大梁・基礎梁の架かり方（2026-11-28・決定 14 の (a)）: 通り芯の上で柱・壁・基礎から架かっていない大梁・基礎梁は、
    # 両端が通りに付いているかに関係なく階ごとに聞く（上の見張りとつながりの見張りの穴をふさぐ）
    async def _framing():
        from src.services.grid_positions import load_grids

        return beam_framing(members, floors, boxes, await load_grids(db, project.id),
                            thresholds["connectivity_min_span_m"])

    framing, framing_checks = await steps.run("beam_framing", "大梁・基礎梁の架かり方", _framing, ([], []),
                                              needs=levels, uses_db=True)
    # 梁の天端（2026-11-13・括弧つきの梁）: 伏図の注記の決まりと部材の天端を頁ごとに比べる（直す・聞く）。
    # 直すと床板を受けなくなる梁があれば、その数を出して推奨を外す（反省の台帳 12）
    tops, top_checks = await steps.run("beam_tops", "梁の天端",
                                       lambda: beam_tops(drawings, records, members, floors, unread, boxes), ([], []),
                                       needs=levels)
    # 床板の天端の凡例（2026-11-13・案 B）: 凡例の値と違う床板を「頁 × 凡例の値」で聞く。凡例が答えを持つ床板は
    # 次の「梁と床板の上下」から外す（二重に聞かない）
    legend_found, legend_checks, legend_slabs = await steps.run(
        "slab_legend", "床板の天端の凡例", lambda: slab_legend(drawings, records, members, floors, boxes),
        ([], [], set()), needs=levels)

    # 床の候補（2026-11-13・1 階の床の段）: 基礎梁で閉じた区画に床板を足す質問と、基礎梁と床板の間の質問
    async def _fill():
        slab_rows = [dict(row._mapping) for row in (await db.execute(_SLAB_SCHEDULES, {"pid": project.id})).fetchall()]
        return floor_fill(members, floors, boxes, measured, drawings, records, slab_rows, thresholds, settings, coverage)

    fill_found, fill_checks, filled_slabs = await steps.run(
        "floor_fill", "床の候補", _fill, ([], [], set()), needs=("measure_levels", "floor_coverage"), uses_db=True)
    # 吹抜を覆う床板（2026-11-22・優先表 C5）: 伏図の「吹抜」の文字が床板の内側にある階を聞く（数えすぎの側・直すのは人）
    void_found, void_checks = await steps.run(
        "void_slabs", "吹抜を覆う床板", lambda: void_slabs(members, floors, boxes, records), ([], []), needs=levels)
    # 最下階の床より下の梁（2026-11-23・優先表 C5）: 地上部に数えている床下の大梁・小梁を、区分の移し替えの量つきで聞く
    under_found, under_checks = await steps.run(
        "underfloor_beams", "最下階の床より下の梁",
        lambda: underfloor_beams(members, floors, boxes, thresholds["column_end_tolerance_m"]), ([], []), needs=levels)
    # 高さの無い柱の下の基礎柱（2026-11-24・決定 16・台帳 46）: 高さ 0 の柱が基礎梁と独立基礎の間にあれば、基礎柱として
    # 数えるかを階ごとに量つきで聞く（直すと天端を基礎梁の上面・高さを独立基礎の上面までにする）
    stub_found, stub_checks = await steps.run(
        "column_stubs", "高さの無い柱の下の基礎柱", lambda: column_stubs(members, floors, boxes), ([], []), needs=levels)
    # 独立基礎の縦横と伏図の寸法線（2026-11-24・決定 16・台帳 45）: 読んだ縦横が伏図の寸法線の組と違う独立基礎を、階ごとに
    # 量つきで聞く（直すと幅と奥行を寸法線の値にする）。図面の文字の記録だけを使う（ほかの見張りが落ちても流す）
    dims_found, dims_checks = await steps.run(
        "footing_dims", "独立基礎の縦横と伏図の寸法線", lambda: footing_dims(members, floors, drawings, records), ([], []))
    # 梁と床板の上下（2026-11-13・反省の台帳 12）: 梁がすべて下に離れた床板の区画を聞いて直す。凡例が答えを持つ
    # 床板と、床の候補で作った床板（基礎梁と床板の間の質問にまとめる）は外す。外す物が分からない時は流さない（二重に聞かない）
    slab_found, slab_checks = await steps.run(
        "slab_tops", "梁と床板の上下", lambda: slab_tops(boxes, members, floors, legend_slabs | filled_slabs),
        ([], []), needs=("measure_levels", "slab_legend", "floor_fill"))

    # 最下階の柱・基礎柱（2026-11-14）: 置かれ方が決まらない柱と、答えで数量が変わる柱を「階 × 種類」で聞く
    async def _columns():
        from src.services.lowest_column_records import watch_groups

        column_groups = await watch_groups(db, project.id, settings)
        return (lowest_column_suspicions(column_groups),
                [lowest_column_check(column_groups, sum(1 for m in members if m.get("type") == "COL"))])

    column_found, column_checks = await steps.run("lowest_columns", "最下階の柱", _columns, ([], []), uses_db=True)
    # 土間に触れる基礎梁があり得る時だけ、重複除外に使う床の候補と凡例を待つ。
    ground_found, ground_checks = [], []
    if any(m["type"] == "FGB" for m in members) and any(m["type"] in ("SLB", "SLA", "DOM") for m in members):
        ground_found, ground_checks = await steps.run(
            "ground_slab_contacts", "土間と基礎梁の高さ",
            lambda: ground_slab_contacts(members, floors, settings, marks,
                                        stale=getattr(project, "calculation_stale_at", None) is not None,
                                        drawings=drawings, exclude=legend_slabs | filled_slabs),
            ([], []), needs=("reason_marks", "slab_legend", "floor_fill"))

    # 壁の答えから作れなかった区間（2026-11-19・段A の A-5）: 計算の前の処理が残した記録から、階 × 理由ごとに聞く
    wall_asks, wall_ask_checks = await steps.run("wall_answer_asks", "壁の答えから作れなかった区間",
                                                 lambda: wall_answer_ask_findings(settings, floors), ([], []))
    # 拾いこぼし（2026-11-19 23:xx 翔さん決定の 2）: 拾う物の一覧の数字を、読んだ・答え・既定・不明で部位 × 階に
    # 数え、飛ばした頁を役割ごとに数える。疑い（質問）は作らず、合計にも足さない（確かめた項目と result["pickup"]）
    pickup_result, pickup_checks = await steps.run("pickup", "拾う物の一覧",
                                                   lambda: pickup(members, floors, drawings, records, settings),
                                                   (None, []))
    others = (coverage + found + set_found + expected + drift + fallback + links + off_grid + framing + tops + legend_found
              + review_found + ground_found
              + column_found + wall_asks + void_found + under_found + section_found + sum_found + stub_found + dims_found)
    all_checks = (coverage_checks + discard_checks + set_checks + expected_checks + drift_checks + gap_checks
                  + fallback_checks + link_checks + off_grid_checks + framing_checks + top_checks + legend_checks + fill_checks + slab_checks
                  + void_checks + under_checks + section_checks + sum_checks + stub_checks + dims_checks
                  + review_checks + ground_checks
                  + column_checks + wall_ask_checks + pickup_checks + (words_state["checks"] if words_state else []))

    # 数えすぎの恐れの側（2026-11-14・決め 2）: 底盤の可能性がある床板（積算準備と同じ候補）。量は最後の計算の値
    async def _candidates():
        from src.services.base_slab_candidates import base_slab_candidates_with_bottoms

        return await base_slab_candidates_with_bottoms(db, project.id)

    candidates = await steps.run("overcount", "数えすぎの恐れ", _candidates, None, uses_db=True)
    try:
        # 床の網羅が「小さいので推奨（吹抜・穴）で進めた」高さでも、床の候補は隠さない（推奨を付けずに残す。岐阜で、
        # 床の候補を作った後の残りの手がかりの近くの 4 区画のうち 3 つが普通の床だった・2026-11-14）
        result = summarize(others + fill_found + slab_found, steps.checks + all_checks, settings, thresholds)
        result["words"] = {k: v for k, v in words_state.items() if k != "checks"} if words_state else None
        result["pickup"] = pickup_result
        result["fixes"] = fix_summaries(settings)
        # 片付いていない疑いの数えすぎの側を、不足の見込みと別の欄に並べる。候補を読めなかった時は候補の欄を空にし、
        # 確かめた項目と failed_watches に残す（要再計算の時はその旨を添える）
        result["overcount"] = summarize_overcount(result["suspicions"], candidates or [],
                                                  stale=getattr(project, "calculation_stale_at", None) is not None)
    except Exception as exc:  # noqa: BLE001 — 見張りの不具合で業務の画面と帳票を止めない
        return _whole_failure(project, settings, thresholds, exc)
    result["failed_watches"] = steps.failed
    return result


def _whole_failure(project, settings: dict, thresholds: dict, exc: Exception) -> dict[str, Any]:
    """案件の入力が読めず、見張りを 1 つも流せなかった時の結果（error を立てる・積算準備と帳票が「確かめられなかった」と出す）"""
    logger.exception("見張りを流せませんでした: project=%s", project.id, exc_info=exc)
    result = summarize([], [dict(watch="watch", label="見張り", target="案件全体", result="skipped",
                                 detail=f"見張りを流せませんでした（{type(exc).__name__}）。開発に知らせてください")],
                       settings, thresholds)
    result["error"] = type(exc).__name__
    result["failed_watches"] = [{"watch": "watch", "label": "見張り", "error": type(exc).__name__, "skipped_by": None}]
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
    roles = {str(d["id"]): d.get("page_roles") for d in drawings}
    stale = sum(section_views_stale(record, roles.get(did)) for did, record in records.items())
    if stale:
        checks.append(dict(watch="section_headings", label="断面の見出しと寸法線", target=f"図面 {stale} 件",
                           result="skipped", detail="旧記録です。「図面の文字を読む」で断面の見出しと寸法線を読み直せます。"))
    return {**({"section_stale": stale} if stale else {}),
            "drawings": len(drawings), "read": len(records), "unread": len(unread), "failed": len(failed),
            "wall_stale": len(wall_stale_ids or []), "unreadable_pages": unreadable, "checks": checks}
