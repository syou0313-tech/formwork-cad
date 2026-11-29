"""保存値だけを読む数量集計（帳票出力の読み取り専用経路・2026-08-03 段階4-2）

## なぜ要るか（直した欠陥）
計算根拠PDF（audit_report_service）と社内内訳書（internal_breakdown_export_service）は
`EstimationService.calculate_project` を呼んでいた。あの関数は

  1. `calculation_reasons` の A系統を **DELETE** し
  2. `members` の formwork_area / concrete_volume / effective_area /
     needs_review / review_reason を **UPDATE** し
  3. **commit** する

したがって **帳票を出すたびに DB が書き換わっていた**。元請へ提出した数字が、
その後に誰かが PDF を開き直しただけで動き得る、という状態だった。
承認済み案件では書込ガード（`MEMBER_WRITABLE_PREDICATE`）が数量列を守るが、
`calculation_reasons` の DELETE と再INSERT・`needs_review` の書き換えは
ガードの外なので、**承認済みでも監査証跡は毎回作り直されていた**。

本モジュールは「保存されている値を読むだけ」で帳票の材料を組み立てる。
DELETE も UPDATE も commit も行わない。

## 承認済み案件で数字が合うようになった副次効果
安全率は保存値方式（承認時に formwork_area と formwork_area_sfcgal の両方へ乗算済み・
段階4-3）。旧経路は採用値のうち `estimation_a` 系統だけ **その場で計算し直した A値**
（＝安全率が乗る前の値）を使っていたため、承認済み案件の特殊型枠7種・階段・ピット等が
**提出帳票でだけ安全率の分だけ過小**になっていた。保存値を読めばこの食い違いは起きない。

## 採用値（契約数量）の確定規則
`calculation_service.py` の読込ハイブリッド CASE と**完全に同一**にする。
`scripts/quantity_snapshot.py`（ベースライン計測の物差し）とも同一。
    ロック部材                  = formwork_area（人が確定した値）
    HYBRID_B_TYPES             = formwork_area_sfcgal（NULL なら formwork_area へ）
    それ以外                    = formwork_area（積算式A・特殊型枠7種・形状特異型）
ここを片方だけ直すと「API の合計と提出帳票の合計が合わない」が即座に起きる。
一致は `tests/test_export_api.py::TestReadOnlyPathMatchesAdoptionRule` が固定する
（`scripts/quantity_snapshot.fetch_quantities` と部材1件ずつ突き合わせる）。

## 根拠文は「保存されている文言」そのもの（既知の差）
根拠文は `calculation_reasons.reasoning`（VARCHAR(500)）から読む。計算時に 500 字で
切られた文はそのまま切られた形で出る（旧経路はその場で作り直した無切断の文を刷っていた）。
提出文書としては「保存された証跡と一字一句同じ」方が正しいのでこれを採る。
実測（2026-08-03 開発DB 全件）: 最長 65 字・500 字に達した行は 0 件。

## 足りないときは「足りない」と言う（黙って計算しない）
保存値が無いだけの部材は従来どおり `ProjectNotCalculatedError`（409）を上げる。
必要寸法不足・最新の計算失敗は計算画面と同じく対象外にし、未計算件数と理由を返す。
プレビューの小計を、数量ゼロの確定結果として扱わない。
旧経路のように**出力ついでに計算する**と、利用者は「いつ計算されたのか分からない数字」を
提出することになる。読込側で 0.0 に潰す（SQL の COALESCE(...,0.0)）のも採らない。
未計算が「数量ゼロの部材」に化けて、合計だけが静かに小さくなるため。
"""
from __future__ import annotations

import logging
import math
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions import ConflictError
from src.services.calculation_constants import HYBRID_B_TYPES
from src.services.quantity_validation import EXTENT_COLUMNS, candidate_range_of
from src.services.calculation_service import CalculationService
from src.services.calculation_staleness import report_rule_notes, stale_export_warning
from src.services.estimation_service import build_summary
from src.services.face_classes import load_context as load_face_context
from src.services.formwork_result import FormworkResult
from src.services.bottom_formwork import BottomFormwork, bottom_formwork
from pydantic import ValidationError
from src.utils.jis_round import jis_round
from src.services.work_zones import zone_parts_of

logger = logging.getLogger(__name__)

# 未計算の部材をエラー本文に列挙する上限。全部並べると本文が流れて
# 「何をすれば直るか」が読めなくなる
MAX_LISTED_MEMBERS = 10

# 積算式A系統の計算根拠。B系統（'formwork_b'）は幾何側が自系統で管理する
A_SIDE_REASON_TYPES = ("formwork", "error")


class ProjectNotCalculatedError(ConflictError):
    """保存された数量が無い（＝まだ積算していない）状態で帳票を求められた

    409 CONFLICT。「リクエストは正しいが、資源の状態が今それを許さない」という意味で、
    承認済みプロジェクトへの書込拒否（段階4-4）と同じ扱いに揃えている。
    """

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message=message, details=details)
        self.code = "PROJECT_NOT_CALCULATED"


_MEMBERS_SQL = text(f"""
    SELECT m.id, m.name, m.type, m.width, m.height, m.depth,
           m.pos_x, m.pos_y, m.pos_z,
           f.name as floor_name, f.elevation, f.story_height,
           m.floor_id,
           m.formwork_type, m.location_type,
           -- is_locked_by_approval は **採用系統の判定に使わない**（段階4-4 の契約）。
           -- ここに足すと承認の瞬間に B採用の部材が A値へ切り替わって数量が跳ねる。
           -- 読むのは「承認で凍結中か」を診断・テストで見るためだけ。
           m.is_locked, m.is_locked_by_approval,
           m.formwork_area, m.formwork_area_sfcgal,
           m.concrete_volume,
           m.properties, m.ai_extracted, m.is_confirmed,
           m.grid_id_x, m.grid_id_y, m.offset_x, m.offset_y, m.offset_z,
           m.bottom_face_policy, m.source_drawing_id, m.source_page, m.source_bbox,
           -- 面ごとの区分（2026-11-11）。内訳の行を組む所（build_breakdown_rows）が読む
           m.side_class, m.bottom_class,
           -- 未解決の部材に依存する部材の判定に使う箱（quantity_validation.EXTENT_COLUMNS・2026-11-28）
           {EXTENT_COLUMNS},
           -- 最後の積算の理由（天端・位置が読めずに外した部材の判定と保存値の検査・calculation_service と同じ）
           a.calculation_type AS a_reason_type, a.reasoning AS a_reason,
           b_error.reasoning AS b_error_reason
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    LEFT JOIN LATERAL (
        SELECT calculation_type, reasoning FROM calculation_reasons r
        WHERE r.member_id = m.id AND r.project_id = f.project_id
          AND calculation_type IN ('formwork', 'error')
        ORDER BY created_at DESC, id DESC LIMIT 1
    ) a ON true
    LEFT JOIN LATERAL (
        SELECT reasoning FROM calculation_reasons r
        WHERE r.member_id = m.id AND r.project_id = f.project_id
          AND calculation_type = 'formwork_b_error'
        ORDER BY created_at DESC, id DESC LIMIT 1
    ) b_error ON true
    WHERE f.project_id = :pid
      AND COALESCE(m.is_deleted, false) = false
    -- 並び順は calculate_project と同一（帳票の行順を変えない）
    ORDER BY f.elevation, m.type, m.name
""")

_REASONS_SQL = text("""
    SELECT member_id::text AS member_id, calculation_type, reasoning, input_values
    FROM calculation_reasons
    WHERE project_id = :pid
      AND calculation_type IN :types
      AND member_id IS NOT NULL
    ORDER BY created_at, id
""").bindparams(bindparam("types", expanding=True))

_BOTTOM_REASONS_SQL = text("""
    SELECT DISTINCT ON (member_id, calculation_type)
           member_id::text AS member_id, calculation_type,
           input_values -> 'bottom_formwork' AS bottom_formwork
    FROM calculation_reasons
    WHERE project_id = :pid AND member_id IS NOT NULL
      AND calculation_type IN ('formwork', 'formwork_b')
    ORDER BY member_id, calculation_type, created_at DESC, id DESC
""")


def _enum_value(raw, default: str) -> str:
    """SQLAlchemy Enum / 文字列 / None の3ケースを文字列へ寄せる

    calculate_project の同じ処理と挙動を揃える（片方だけ None の扱いが違うと
    型枠区分別集計の行が画面と帳票で割れる）。
    """
    if raw is None:
        return default
    return raw.value if hasattr(raw, "value") else str(raw)


def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _round_saved(value, digits):
    # 非有限値をDecimalへ渡さない。共通ゲートが不正値として除外するまで保持する。
    if value is None:
        return None
    number = float(value)
    return jis_round(number, digits) if math.isfinite(number) else number


def adopt(row) -> tuple[float | None, float | None, str]:
    """1部材の採用値（契約数量）・体積・出所を保存値から決める

    calculation_service.py と同じ採用規則。面積も体積も
    **None（＝保存値なし）** を保持し、未計算を実数量 0 に置き換えない。

    Returns:
        (採用面積 or None, 採用体積 or None, 出所) — None は保存値が無い
    """
    fw = row.formwork_area
    sfcgal = row.formwork_area_sfcgal
    concrete = _round_saved(row.concrete_volume, 3)

    if bool(row.is_locked):
        return (_round_saved(fw, 2)), concrete, "locked"
    if row.type in HYBRID_B_TYPES:
        if sfcgal is not None:
            return _round_saved(sfcgal, 2), concrete, "geometry_b"
        # 幾何Bが未算出の部材は積算式Aの保存値へ落ちる（CASE の COALESCE と同じ順）
        return (_round_saved(fw, 2)), concrete, "estimation_a"
    return (_round_saved(fw, 2)), concrete, "estimation_a"


def _rule_notes_with_classes(project, summary: dict) -> list[str]:
    """帳票に印字する積算の扱いに、型枠の区分の一覧と決まりを足す（面ごとの区分・2026-11-11）

    足した区分も決まりも無い案件では何も足さない（今までの帳票と同じ）。要再計算の注記は最後に置く。
    """
    from src.services.export_notice import append_before_stale

    notes = report_rule_notes(project)
    face_notes = list((summary.get("face_classes") or {}).get("notes") or [])
    return append_before_stale(notes, face_notes) if face_notes else notes


async def attach_watch(db: AsyncSession, project_id: UUID, report: dict) -> dict:
    """帳票を作る時だけ、見張りの結果を足す（2026-11-12・計画の追記 9）。

    未確定の文と別紙・別頁「見張り」の元（report["watch"]）と、「別途」「除外」の答えの見積条件の文
    （積算の扱いの後ろ）。実績照合・補助項目・内訳書の画面の行では流さない（使わない計算をしない）
    """
    if db is None:
        # 数量の読み出しを差し替えて DB 無しで帳票の部品を確かめる試験。本番の帳票には必ず DB がある
        return report
    from types import SimpleNamespace

    from src.services.export_notice import with_watch_conditions
    from src.services.watches.service import run_watches

    try:
        project_row = (await db.execute(text("SELECT settings, calculation_stale_at FROM projects WHERE id = :pid"),
                                        {"pid": project_id})).first()
        settings = project_row.settings if project_row else None
        # 要再計算の印も渡す（数えすぎの恐れの側の量に「最後の計算の値」を添えるため・2026-11-14 決め 2）
        watch = await run_watches(db, SimpleNamespace(id=project_id, settings=settings or {},
                                                      calculation_stale_at=project_row.calculation_stale_at
                                                      if project_row else None))
    except Exception as exc:  # noqa: BLE001 — 見張りが読めなくても帳票は出す。読めなかったことは帳票に刷る
        logger.exception("帳票に見張りを足せませんでした: project=%s", project_id)
        watch = {"error": type(exc).__name__, "suspicions": [], "conditions": [], "totals": {},
                 "checks": [{"watch": "watch", "label": "見張り", "target": "案件全体", "result": "skipped",
                             "detail": f"見張りを流せませんでした（{type(exc).__name__}）"}]}
    report["watch"] = watch
    report["calculation_rule_notes"] = with_watch_conditions(report.get("calculation_rule_notes"), watch,
                                                             approved=report.get("report_status") == "approved")
    # 工区ごとの小計の別紙・別頁の元（工区の決めごとがある案件だけ・板 T-K0）
    from src.services.work_zones import attach_report
    return await attach_report(db, project_id, report)


class QuantityReadService:
    """保存値だけを読んで帳票の材料を組み立てる（DB を一切書き換えない）"""

    @staticmethod
    async def read_bottom_formwork(db: AsyncSession, project_id: UUID, *, stale: bool = False) -> dict:
        rows = (await db.execute(_MEMBERS_SQL, {"pid": project_id})).fetchall()
        reasons = (await db.execute(_BOTTOM_REASONS_SQL, {"pid": project_id})).fetchall()
        saved: dict = {}
        for reason in reasons:
            # 最新の根拠に内訳がなければ旧版へ戻さない。
            saved[(str(reason.member_id), reason.calculation_type)] = reason.bottom_formwork
        from .member_evidence_review import attach_evidence_source_contexts
        from .member_input_review import build_input_status
        from .member_input_requirements import missing_required_dimensions
        from .quantity_validation import saved_evidence_errors, saved_quantity_status

        inputs = [dict(row._mapping) for row in rows]
        await attach_evidence_source_contexts(db, inputs, project_id)
        statuses = {str(item["id"]): build_input_status(item) for item in inputs}
        # 見送りの理由のある部材は、仮の値が保存されていれば仮として底受けも出す（集計と同じ判定・2026-11-29 板 T-X0）
        evidence_errors, no_value = saved_evidence_errors(inputs, statuses)
        result_rows = []
        floors: dict = {}
        for row, item in zip(rows, inputs):
            quantity, _, source = adopt(row)
            family = "formwork_b" if source == "geometry_b" else "formwork"
            raw = saved.get((str(row.id), family))
            status = None
            if str(row.id) in evidence_errors:
                missing = missing_required_dimensions(row.type, row.width, row.depth, row.height, row.properties)
                status = saved_quantity_status({**item, "formwork_area": quantity}, evidence_errors, no_value, missing)
            issue = ('INPUT_EVIDENCE_UNRESOLVED' if status == "excluded"
                     else 'MANUAL_LOCK' if source == 'locked' else 'NOT_CALCULATED' if quantity is None
                     else 'CALCULATION_ERROR' if not math.isfinite(quantity) or quantity < 0 else None)
            try:
                data = BottomFormwork.model_validate(raw).model_dump() if not issue else None
                expected_source = 'geometry_b' if family == 'formwork_b' else 'formula_a'
                if data is not None and data['source'] != expected_source:
                    issue = 'INCOMPATIBLE_CALCULATION'
            except ValidationError:
                data = None
                issue = 'BOTTOM_BREAKDOWN_MISSING'
            if issue or data is None:
                data = bottom_formwork('geometry_b' if family == 'formwork_b' else 'formula_a',
                                       unavailable=issue or 'BOTTOM_BREAKDOWN_MISSING')
                # 未計算の応答を計算時刻として見せない。
                data['calculation_run'] = ''
            entry = {
                'member_id': str(row.id), 'member_name': row.name or '',
                'member_type': row.type, 'floor_id': str(row.floor_id),
                'floor_name': row.floor_name or '', 'bottom_formwork': data,
                # 仮の値（見送りの理由が残る部材を今の値で計算した。確定ではない）
                'provisional': status == "provisional" and data['net_area_m2'] is not None,
            }
            result_rows.append(entry)
            group = floors.setdefault(str(row.floor_id), {
                'floor_id': str(row.floor_id), 'floor_name': row.floor_name or '', 'rows': [],
            })
            group['rows'].append(entry)

        # 拾う工区（板 T-K0・決定 24）: 合計と同じ work_zones.Selection で、範囲外の部材は行から外し（どれを外したかは
        # work_zone.outside_ids）、またぐ部材は底面の面積を合計と同じ丸めで拾う側だけにする（zone_net_area_m2）
        from .work_zones import OUTSIDE as ZONE_OUTSIDE, STRADDLE as ZONE_STRADDLE
        from .work_zones import UNPLACED as ZONE_UNPLACED, load_selection, selected_part
        selection, zone_info = await load_selection(db, project_id)
        outside_ids: list[str] = []
        if selection is not None:
            kept = []
            for entry in result_rows:
                zone = selection.zone(entry['member_id'])
                if zone == ZONE_OUTSIDE:
                    outside_ids.append(entry['member_id'])
                    continue
                entry['work_zone'] = zone
                net = entry['bottom_formwork']['net_area_m2']
                if zone == ZONE_STRADDLE and net is not None:
                    entry['zone_net_area_m2'] = selected_part(
                        net, 0.0, selection.shares[entry['member_id']], selection.take_first)[0]
                elif zone == ZONE_UNPLACED and net is not None:
                    entry['provisional'] = True   # どちらの工区か読めない部材は全部を仮で入れる（合計と同じ）
                kept.append(entry)
            result_rows = kept
            for group in floors.values():
                group['rows'] = [entry for entry in group['rows'] if entry['member_id'] not in outside_ids]

        def taken(item: dict):
            return item.get('zone_net_area_m2', item['bottom_formwork']['net_area_m2'])

        def summary(items: list) -> dict:
            known = sum(taken(item) or 0 for item in items)
            missing = sum(item['bottom_formwork']['net_area_m2'] is None for item in items)
            return {'known_area_m2': known, 'total_area_m2': None if missing or stale else known,
                    'unavailable_count': missing, 'member_count': len(items),
                    'provisional_count': sum(item['provisional'] for item in items)}

        result = {'project_id': str(project_id), 'rows': result_rows, 'summary': summary(result_rows),
                  'by_floor': [{**summary(f['rows']), 'floor_id': f['floor_id'], 'floor_name': f['floor_name']}
                               for f in floors.values()]}
        if zone_info is not None:
            result['work_zone'] = {**zone_info, 'outside_count': len(outside_ids), 'outside_ids': outside_ids}
        return result

    @staticmethod
    async def read_face_parts(db: AsyncSession, project_id: UUID) -> dict:
        """部材ごとの、面ごとの区分と、採用済みの面積の分け方（読むだけ・面ごとの区分 2026-11-11）

        内訳の行（build_breakdown_rows）と同じ部品（face_classes.FaceContext）で分ける。
        行は多くの部材を足したものなので、「どの部材のどの面が、どの区分に、いくつ入ったか」をここで追える。
        計算の対象外の部材（寸法不足・計算できなかった部材など）は、区分だけを返し、面積は返さない。
        """
        rows = (await db.execute(_MEMBERS_SQL, {"pid": project_id})).fetchall()
        calculation = await CalculationService.calculate_project_formwork(db, project_id, save_history=False)
        detail_by_id = {item["id"]: item for item in calculation["details"]}
        face = await load_face_context(db, project_id)
        # 拾う工区（板 T-K0）: 範囲外の部材は載せず、またぐ部材は内訳の行と同じ分け方（build_summary と同じ）
        face.zone_parts = zone_parts_of(calculation["details"])
        outside_ids = set((calculation.get("work_zone") or {}).get("outside_ids") or [])
        members = []
        for row in rows:
            if str(row.id) in outside_ids:
                continue
            formwork_type = _enum_value(row.formwork_type, "NORMAL")
            classes = face.resolver.resolve(row, formwork_type)
            detail = detail_by_id.get(str(row.id)) or {}
            item = {
                "member_id": str(row.id), "member_name": row.name or "", "member_type": row.type,
                "floor_id": str(row.floor_id), "floor_name": row.floor_name or "",
                **classes,
                "side_class_name": face.class_name(classes["side"]),
                "bottom_class_name": face.class_name(classes["bottom"]),
                "calculated": False, "adopted_area": None, "area_source": detail.get("area_source"), "parts": [],
            }
            area = detail.get("formwork_area")
            if detail.get("calculation_status") not in (None, "excluded") and area is not None:
                parts = face.parts(row, formwork_type, (area, detail.get("concrete_volume"), detail.get("area_source")))
                item.update(calculated=True, adopted_area=area, parts=[
                    {"class": part["class"], "class_name": face.class_name(part["class"]),
                     "area": part["area"], "face": part["face"]} for part in parts])
            members.append(item)
        return {
            "project_id": str(project_id), "members": members,
            "summary": {
                "split_members": len(face.split_members), "unsplit_members": len(face.unsplit_members),
                "unsplit_member_ids": list(face.unsplit_members),
                "undecided_rule_members": len(face.resolver.undecided_members),
            },
        }

    @staticmethod
    async def read_project_quantities(db: AsyncSession, project_id: UUID) -> dict:
        """`EstimationService.calculate_project` と同じ形の dict を、書込なしで返す

        Raises:
            ProjectNotCalculatedError: 部材が無い、または有効な入力の数量が未保存の場合

        Returns:
            dict: results / summary / mode / standard
                  （calculate_project と同一キー。帳票側は差し替えだけで動く）
        """
        rows = (await db.execute(_MEMBERS_SQL, {"pid": project_id})).fetchall()

        if not rows:
            raise ProjectNotCalculatedError(
                "部材が1件も登録されていない（＝未計算）ため帳票を出力できません。"
                "図面を取り込むか部材を登録してから、積算を実行してください",
                details={"project_id": str(project_id), "member_count": 0},
            )

        # 読取専用の画面と同じ入力検査・最新エラー・採用値規則を通す。
        # 再計算も履歴保存も行わず、古いB値を現在の不足入力へ再採用しない。
        calculation = await CalculationService.calculate_project_formwork(
            db, project_id, save_history=False,
        )
        detail_by_id = {item["id"]: item for item in calculation["details"]}
        # 拾う工区の外の部材は帳票に載せない（板 T-K0。どれを外したかは work_zone.outside_ids）
        outside_ids = set((calculation.get("work_zone") or {}).get("outside_ids") or [])
        rows = [row for row in rows if str(row.id) not in outside_ids]
        project = (await db.execute(text("""
            SELECT settings, calculation_stale_at, calculation_stale_reason
            FROM projects WHERE id = :pid
        """), {"pid": project_id})).one()

        # --- 採用値（保存値）を先に確定し、欠けている部材を洗い出す ---
        #
        # 欠けている理由まで分けて数える（2026-08-03 段階4 是正）。
        # 旧実装は理由を問わず「積算を実行してから出力してください」と案内していたが、
        # ロック中（is_locked / is_locked_by_approval）の部材は書込ガードで
        # 数量列が守られるため、**積算を何回実行しても保存値は入らない**。
        # 案内どおりに操作しても永久に 409 のまま＝出口の無い袋小路だった（実測）。
        adopted_by_member: dict[str, tuple[float, float, str]] = {}
        missing: list[str] = []
        missing_locked: list[str] = []
        missing_frozen: list[str] = []
        for row in rows:
            area, concrete, source = adopt(row)
            detail = detail_by_id[str(row.id)]
            # 保存値なしだけの場合の既存409と、入力不足/計算失敗の除外を区別する。
            errors = detail["calculation_errors"]
            only_unsaved = bool(errors) and all(
                error in {"保存された数量がありません", "保存された体積がありません"}
                for error in errors
            )
            if (area is None or concrete is None) and only_unsaved:
                label = row.name or str(row.id)
                missing.append(label)
                if bool(getattr(row, "is_locked_by_approval", False)):
                    missing_frozen.append(label)
                elif bool(row.is_locked):
                    missing_locked.append(label)
                continue
            adopted_by_member[str(row.id)] = (
                detail["formwork_area"], detail["concrete_volume"], detail["area_source"],
            )

        if missing:
            QuantityReadService._raise_not_calculated(
                project_id, len(rows), missing,
                locked=missing_locked, frozen=missing_frozen)

        # --- 計算根拠（積算式A）。数量そのものではなく「根拠」の材料 ---
        reasons_by_member, error_members, inputs_by_member = \
            await QuantityReadService._fetch_reasons(db, project_id)

        results: list[FormworkResult] = []
        member_by_id: dict = {}
        for row in rows:
            mid = str(row.id)
            member_by_id[mid] = row
            inputs = inputs_by_member.get(mid, {})
            detail = detail_by_id[mid]
            excluded = detail["calculation_status"] == "excluded"
            adopted_volume = adopted_by_member[mid][1]
            results.append(FormworkResult(
                member_id=mid,
                member_name=row.name,
                member_type=row.type,
                # 控除前・控除・有効面積は計算根拠に記録された算出時の値。
                # 根拠が無い部材は 0 のままにし、根拠が無い事実は
                # reasons が空であることで帳票側が判別する（作り話をしない）
                gross_area=0.0 if excluded else _as_float(inputs.get("gross_area")),
                deduction=0.0 if excluded else _as_float(inputs.get("deduction")),
                net_area=0.0 if excluded else _as_float(inputs.get("net_area")),
                # 体積は保存値。面積と同じく「保存されているもの」で揃える
                concrete_volume=adopted_volume,
                reasons=(detail["calculation_errors"] if excluded else list(reasons_by_member.get(mid, []))),
                has_error=excluded,
                formwork_type=_enum_value(row.formwork_type, "NORMAL"),
                location_type=_enum_value(row.location_type, "ABOVE_GROUND"),
            ))

        # 集計は calculate_project と共有（別集計を書かない）。拾う工区の外の部材は合計に入れない（板 T-K0）
        def counted(mid: str) -> bool:
            return detail_by_id[mid]["calculation_status"] != "excluded"

        summary = await build_summary(
            db=db,
            project_id=project_id,
            members=[row for row in rows if counted(str(row.id))],
            member_by_id={mid: row for mid, row in member_by_id.items() if counted(mid)},
            results=[r for r in results if not r.has_error and counted(r.member_id)],
            adopted_by_member=adopted_by_member,
            zone_parts=zone_parts_of(calculation["details"]),
        )

        return {
            "results": [
                {
                    "member_id": r.member_id,
                    "member_name": r.member_name,
                    "member_type": r.member_type,
                    "floor_id": str(member_by_id[r.member_id].floor_id),
                    "floor_name": member_by_id[r.member_id].floor_name,
                    "width": member_by_id[r.member_id].width,
                    "depth": member_by_id[r.member_id].depth,
                    "height": member_by_id[r.member_id].height,
                    "formwork_type": r.formwork_type,
                    "location_type": r.location_type,
                    "gross_area": jis_round(r.gross_area, 2),
                    "deduction": jis_round(r.deduction, 2),
                    "net_area": jis_round(r.net_area, 2),
                    "adopted_area": adopted_by_member[r.member_id][0],
                    "area_source": adopted_by_member[r.member_id][2],
                    "concrete_volume": jis_round(r.concrete_volume, 3),
                    "reasons": r.reasons,
                    "has_error": r.has_error,
                    "calculation_status": detail_by_id[r.member_id]["calculation_status"],
                    "calculation_errors": detail_by_id[r.member_id]["calculation_errors"],
                    "provisional_reasons": detail_by_id[r.member_id].get("provisional_reasons", []),
                    "missing_fields": detail_by_id[r.member_id]["missing_fields"],
                    "input_status": detail_by_id[r.member_id]["input_status"],
                    "quantity_notes": detail_by_id[r.member_id].get("quantity_notes", []),
                    **({"work_zone": detail_by_id[r.member_id]["work_zone"],
                        "zone_fraction": detail_by_id[r.member_id]["zone_fraction"]}
                       if "work_zone" in detail_by_id[r.member_id] else {}),
                    # 候補の幅（2026-11-29 第 171 回）。仮の部材だけ、最後の積算が根拠に残した値を同じ根拠の読み出しから
                    # 出す（再計算しない）。根拠に無ければ読めないと書く
                    **({"candidate_range": candidate_range_of(inputs_by_member.get(r.member_id))}
                       if detail_by_id[r.member_id]["calculation_status"] == "provisional" else {}),
                }
                for r in results
            ],
            "summary": summary,
            "completion": calculation["completion"],
            # 拾う工区（決めごとが無ければ None＝工区を分けない）
            "work_zone": calculation.get("work_zone"),
            "stale_warning": stale_export_warning(project),
            "report_status": "approved" if (project.settings or {}).get("status") == "approved" else "draft",
            # 帳票に印字する積算の扱い（案件の積算の設定と小口の扱い・2026-11-11）。
            # 国交省様式・根拠書・内訳書がこの 1 か所から読む
            "calculation_rule_notes": _rule_notes_with_classes(project, summary),
            # 数字の出所を戻り値の中でも明示する。「出力のたびに計算し直した値」ではなく
            # 「保存値」であることを示す。確定可否は completion/report_status/stale_warning に従う。
            "mode": "stored_values",
            "standard": "公共建築数量積算基準（令和5年改定）",
        }

    @staticmethod
    def _raise_not_calculated(
        project_id: UUID,
        total: int,
        missing: list[str],
        locked: list[str] | None = None,
        frozen: list[str] | None = None,
    ) -> None:
        """未計算をそのまま報告する（勝手に計算しない・0 で埋めない）

        ## 直し方まで名指しする（2026-08-03 段階4 是正）
        「拒否したが、どうすれば直るか伝わらない」は新しい沈黙。ロック中の部材は
        積算を実行しても数量が入らない（書込ガードで弾かれる）ので、
        「積算を実行してください」と案内するのは**実行不可能な手順の案内**になる。
        欠けている理由ごとに、実際に状態を変えられる操作を書く。
        """
        locked = locked or []
        frozen = frozen or []

        def _listed(names: list[str]) -> str:
            head = "、".join(names[:MAX_LISTED_MEMBERS])
            if len(names) > MAX_LISTED_MEMBERS:
                head += f" ほか{len(names) - MAX_LISTED_MEMBERS}件"
            return head

        if len(missing) == total:
            head = f"このプロジェクトは未計算です（{total}部材すべて数量が未保存）。"
        else:
            head = f"未計算の部材が {len(missing)}/{total} 件あります（{_listed(missing)}）。"

        actions: list[str] = []
        if frozen:
            actions.append(
                f"承認（確定）で凍結中のため積算しても数量が入らない部材が"
                f"{len(frozen)}件あります（{_listed(frozen)}）。"
                f"承認を取り消してから積算を実行してください"
            )
        if locked:
            actions.append(
                f"ロック（人が確定）中のため積算しても数量が入らない部材が"
                f"{len(locked)}件あります（{_listed(locked)}）。"
                f"ロックを解除してから積算を実行してください"
            )
        if len(missing) > len(frozen) + len(locked):
            actions.append(
                "積算を実行してから出力してください"
                "（出力時に自動で計算はしません。いつ確定した数量かが"
                "分からなくなるためです）"
            )

        raise ProjectNotCalculatedError(
            head + "。".join(actions),
            details={
                "project_id": str(project_id),
                "member_count": total,
                "missing_count": len(missing),
                "missing_members": missing[:MAX_LISTED_MEMBERS],
                # 画面が「どのボタンを出すか」を出し分けられるように理由も返す
                "locked_count": len(locked),
                "locked_members": locked[:MAX_LISTED_MEMBERS],
                "approval_frozen_count": len(frozen),
                "approval_frozen_members": frozen[:MAX_LISTED_MEMBERS],
            },
        )

    @staticmethod
    async def _fetch_reasons(
        db: AsyncSession, project_id: UUID,
    ) -> tuple[dict[str, list[str]], set[str], dict[str, dict]]:
        """積算式A系統の計算根拠を読む（数量は読まない・根拠だけ）

        Returns:
            (member_id → 根拠文の list, エラー部材の member_id 集合,
             member_id → 算出時の input_values)
        """
        reasons_by_member: dict[str, list[str]] = {}
        error_members: set[str] = set()
        inputs_by_member: dict[str, dict] = {}
        try:
            rows = await db.execute(
                _REASONS_SQL, {"pid": project_id, "types": list(A_SIDE_REASON_TYPES)},
            )
        except Exception as e:  # 根拠が読めなくても数量は保存値で確定している
            logger.warning(f"積算式A系統の計算根拠の読み出しに失敗: {e}")
            return reasons_by_member, error_members, inputs_by_member

        for row in rows:
            mid = row.member_id
            if row.reasoning:
                reasons_by_member.setdefault(mid, []).append(row.reasoning)
            if row.calculation_type == "error":
                error_members.add(mid)
            if isinstance(row.input_values, dict):
                inputs_by_member[mid] = row.input_values
        return reasons_by_member, error_members, inputs_by_member
