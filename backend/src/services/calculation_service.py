"""
積算ロジックサービス
PostGISを利用して幾何学的演算を行う

JIS Z 8401 準拠の端数処理を適用
"""
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from .calculation_constants import HYBRID_B_TYPES
from .quantity_validation import EXTENT_COLUMNS
from .work_zones import detail_zone_area
from .member_input_requirements import (
    calculation_completion,
    dimension_issue_message,
    missing_required_dimensions,
)
from .spatial_calculation_service_v2 import jis_round


class CalculationService:
    @staticmethod
    async def calculate_project_formwork(
        db: AsyncSession,
        project_id: UUID,
        save_history: bool = True,
        apply_work_zone: bool = True,
        *,
        review_project=None,
    ) -> dict:
        """
        プロジェクト全体の型枠数量を計算する
        
        論理:
        優先順位(Priority)に基づいて、部材の重なりを除去(ST_Difference)する。
        Priority:
          1. COL (柱)
          2. GIR/BEM (梁)
          3. WAL (壁)
          4. SLB (スラブ)
        
        例えば、壁と柱が重なっている場合、壁の形状から柱の形状がくり抜かれる。
        その結果の「有効形状(Effective Geometry)」に対して面積・周長を計算し、型枠公式に当てはめる。
        """

        # ハイブリッド合算（第1段 2026-06-11・第2段で B にも積算基準補正層を適用済み）:
        #   ロック部材        = formwork_area（人間確定値。P1ガードで両書込から保護・D1と整合）
        #   HYBRID_B_TYPES   = formwork_area_sfcgal（書込B。幾何接触×補正層・重なり除去済み）
        #                      未計算(NULL)時は formwork_area へフォールバック（数量欠損防止）
        #   それ以外          = formwork_area（書込A。特殊型枠7種・STR/PIT/RWL/EVE 等の形状特異型）
        # ※ 社内Excel内訳書(S1-F/MVQ-3)は EstimationService(書込A) 直結のため本式の影響外。
        # ※ net/diff モードはこの基底値を呼び出し側(get_formwork_report)で
        #   SpatialCalculationServiceV2.compute_formwork_areas(幾何/SFCGAL)に差し替える。

        # 拾い確認は帳票と同じ行・同じ採用値を使う。一覧側で数量の規則を複製しない。
        review_columns = ""
        if review_project is not None:
            if save_history or not apply_work_zone or review_project.id != project_id:
                raise ValueError("拾い確認は同じ案件の工区を適用し、履歴を保存せずに読みます")
            review_columns = "m.relative_x, m.relative_y, m.is_anchor, m.parent_member_id,"
        sql = text(f"""
        SELECT
            {review_columns}
            m.id,
            m.floor_id,
            f.name as floor_name,
            m.name,
            m.type,
            m.height,
            m.width,
            m.depth,
            m.pos_x,
            m.pos_y,
            m.pos_z, m.properties, m.ai_extracted, m.is_confirmed,
            m.needs_review, m.review_reason, m.review_source, m.confidence_score,
            m.is_locked, m.is_locked_by_approval,
            m.grid_id_x, m.grid_id_y, m.offset_x, m.offset_y, m.offset_z,
            m.formwork_type, m.location_type, m.bottom_face_policy,
            m.source_drawing_id, m.source_page, m.source_bbox,
            p.quantity_basis, p.calculation_stale_at,
            a.calculation_type AS a_reason_type, a.reasoning AS a_reason,
            b_error.reasoning AS b_error_reason,
            ST_AsText(m.geometry) as geometry_wkt,
            CASE
                WHEN COALESCE(m.is_locked, false)
                    THEN m.formwork_area
                WHEN m.type IN :b_types
                    THEN COALESCE(m.formwork_area_sfcgal, m.formwork_area)
                ELSE m.formwork_area
            END as formwork_area,
            CASE
                WHEN COALESCE(m.is_locked, false) THEN 'locked'
                WHEN m.type IN :b_types AND m.formwork_area_sfcgal IS NOT NULL THEN 'geometry_b'
                ELSE 'estimation_a'
            END as area_source,
            -- 書込時に実輪郭・部材重複・基準上の開口を反映した採用体積。帳票側では再計算しない。
            m.concrete_volume as concrete_volume,
            -- 未解決の部材に依存する部材の判定に使う箱（quantity_validation.EXTENT_COLUMNS・2026-11-28）
            {EXTENT_COLUMNS}
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        JOIN projects p ON p.id = f.project_id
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
        WHERE f.project_id = :project_id
        AND COALESCE(m.is_deleted, false) = false
        ORDER BY f.elevation, m.type, m.name
        """).bindparams(bindparam("b_types", expanding=True))

        result = await db.execute(
            sql,
            {"project_id": project_id, "b_types": list(HYBRID_B_TYPES)},
        )
        rows = result.fetchall()

        # 集計
        total_formwork_area = 0.0
        total_concrete_volume = 0.0
        details = []
        by_floor = {}
        by_type = {}
        excluded_count = 0
        provisional_count = 0
        unconfirmed_count = 0
        from .member_input_review import build_input_status
        from .quantity_validation import (
            calculation_row_errors,
            quantity_review_notes,
            quantity_status,
            saved_evidence_errors,
        )
        from .member_evidence_review import attach_evidence_source_contexts

        inputs = [dict(row._mapping) for row in rows]
        await attach_evidence_source_contexts(db, inputs, project_id)
        statuses = {str(item["id"]): build_input_status(item, quantity_basis=item["quantity_basis"])
                    for item in inputs}
        # 見送りの理由と値を持たない部材は積算と同じ判定（quantity_validation.saved_evidence_errors・2026-11-29 板 T-X0）
        evidence_errors, no_value = saved_evidence_errors(inputs, statuses)
        # 拾う工区（板 T-K0・決定 24）。1 つに決まっていれば、範囲外の部材は合計・未計算・未確認の数に入れず、
        # またぐ部材は按分した拾う側だけを入れる（部材の保存値は変えない・work_zones.Selection）
        from .work_zones import UNPLACED as ZONE_UNPLACED, UNPLACED_REASON, OUTSIDE as ZONE_OUTSIDE
        from .work_zones import load_selection
        selection, zone_info = (await load_selection(db, project_id)) if apply_work_zone else (None, None)
        outside_ids: list[str] = []

        for row in rows:
            zone = selection.zone(str(row.id)) if selection is not None else None
            outside = zone == ZONE_OUTSIDE
            missing = missing_required_dimensions(row.type, row.width, row.depth, row.height, row.properties)
            input_status = statuses[str(row.id)]
            unconfirmed_count += (bool(input_status["confirmation_required"]) and not input_status["is_confirmed"]
                                  and not outside)
            evidence = list(evidence_errors.get(str(row.id), []))
            row_errors = calculation_row_errors(row._mapping)
            # 仮（見送りの理由はあるが、今の値で計算した値が保存されている）は合計に入れ、仮の印を付ける。
            # 値が無い・値を持たない種類の部材は今までどおり外す
            status = quantity_status(evidence, missing, row_errors, no_value=str(row.id) in no_value)
            if zone == ZONE_UNPLACED and status == "calculated":
                # 拾う工区が決まっているのに、どちらの工区か読めない部材は、全部を仮で入れる（黙って落とさない）
                status, evidence = "provisional", [UNPLACED_REASON]
            provisional = status == "provisional"
            errors = [] if provisional else evidence + (
                [dimension_issue_message(missing)] if missing else []) + row_errors
            excluded = status == "excluded"
            excluded_count += excluded and not outside
            provisional_count += provisional and not outside
            fw_area = 0.0 if excluded else float(row.formwork_area)
            vol = 0.0 if excluded else float(row.concrete_volume)

            # JIS Z 8401 丸め処理
            # 面積: 小数第2位 (0.01m²単位)
            # 体積: 小数第3位 (0.001m³単位)
            fw_area = jis_round(fw_area, 2)
            vol = jis_round(vol, 3)
            full_area = fw_area
            if selection is not None:
                fw_area, vol, _ = selection.take(str(row.id), fw_area, vol)

            total_formwork_area += fw_area
            total_concrete_volume += vol

            detail = {
                "id": str(row.id),
                "name": row.name,
                "type": row.type,
                "floor_name": row.floor_name,
                "formwork_area": fw_area,
                "concrete_volume": vol,
                "effective_area": 0.0,
                "width": row.width,
                "depth": row.depth,
                "pos_x": row.pos_x,
                "pos_y": row.pos_y,
                "geometry_wkt": row.geometry_wkt,
                # 採用系統: locked=人間確定値 / geometry_b=幾何計算 / estimation_a=積算式
                "area_source": "excluded" if excluded else row.area_source,
                "calculation_status": status,
                "missing_fields": missing,
                "calculation_errors": errors,
                # 仮の数量の理由（見送りの文。calculation_status が "provisional" の時だけ）
                "provisional_reasons": evidence if provisional else [],
                "input_status": input_status,
                "quantity_notes": quantity_review_notes(row.properties, row.type),
            }
            if outside:
                # 範囲外の部材は「うちの工事」ではないので、部材の一覧（帳票・汎用の出力・正味の方式）に載せない。
                # どの部材を外したかは work_zone.outside_ids に残す（黙って落とさない）
                outside_ids.append(str(row.id))
                continue
            if selection is not None:
                # 工区の扱い（inside・straddle・unplaced）と、按分の割合・按分の前の部材の面積
                detail.update(selection.detail_fields(str(row.id)), full_formwork_area=full_area)
            details.append(detail)

            # 階別・タイプ別集計
            f_name = row.floor_name
            if f_name not in by_floor:
                by_floor[f_name] = {"formwork": 0.0, "concrete": 0.0}
            by_floor[f_name]["formwork"] += fw_area
            by_floor[f_name]["concrete"] += vol

            t_name = row.type
            if t_name not in by_type:
                by_type[t_name] = {"formwork": 0.0, "concrete": 0.0}
            by_type[t_name]["formwork"] += fw_area
            by_type[t_name]["concrete"] += vol

        result_dict = {
            "total_formwork_area": jis_round(total_formwork_area, 2),
            "total_concrete_volume": jis_round(total_concrete_volume, 3),
            "by_floor": by_floor,
            "by_type": by_type,
            "details": details,
            "completion": calculation_completion(
                len(rows) - excluded_count - len(outside_ids), excluded_count, unconfirmed_count,
                stale=any(row.calculation_stale_at is not None for row in rows),
                provisional_count=provisional_count,
            ),
        }
        if zone_info is not None:
            # 拾う工区の扱い（範囲外の部材の数を含む）。決めごとが読めない時は確定にしない
            result_dict["work_zone"] = {**zone_info, "outside_count": len(outside_ids), "outside_ids": outside_ids}
            if zone_info.get("errors"):
                result_dict["completion"]["status"] = "partial"

        if review_project is not None:
            from .takeoff_review import read_takeoff_review
            return await read_takeoff_review(db, review_project, inputs, result_dict)

        from .drawing_coverage_review import apply_project_coverage
        result_dict["completion"] = await apply_project_coverage(db, project_id, result_dict["completion"])

        # 履歴保存と差分計算 (オプション)
        if save_history:
            latest = await CalculationService.get_latest_history(db, project_id)
            diff = CalculationService.calculate_diff(
                result_dict, latest.detail_json if latest else None
            )
            await CalculationService.save_history(db, project_id, result_dict)

            if diff:
                result_dict["diff"] = diff

        return result_dict

    @staticmethod
    async def save_history(db: AsyncSession, project_id: UUID, result: dict):
        from ..db.models import CalculationHistory

        history = CalculationHistory(
            project_id=project_id,
            total_formwork_area=result["total_formwork_area"],
            total_concrete_volume=result["total_concrete_volume"],
            detail_json=result
        )
        db.add(history)
        await db.commit()

    @staticmethod
    async def get_latest_history(db: AsyncSession, project_id: UUID):
        from sqlalchemy import select

        from ..db.models import CalculationHistory

        stmt = select(CalculationHistory).where(
            CalculationHistory.project_id == project_id
        ).order_by(CalculationHistory.created_at.desc()).limit(1)

        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    def calculate_diff(current: dict, previous: dict) -> dict:
        if not previous:
            return None

        return {
            "formwork_area": jis_round(
                current["total_formwork_area"] - previous["total_formwork_area"], 2
            ),
            "concrete_volume": jis_round(
                current["total_concrete_volume"] - previous["total_concrete_volume"], 3
            )
        }

    @staticmethod
    async def get_formwork_report(
        db: AsyncSession,
        project_id: UUID,
        mode: str = "standard"
    ) -> dict:
        """
        モード別型枠数量レポート

        Args:
            db: データベースセッション
            project_id: プロジェクトID
            mode: "standard" | "net" | "diff"

        Returns:
            モード別の型枠数量レポート
        """
        import copy

        from .spatial_calculation_service_v2 import (
            CalculationMode,
            SpatialCalculationServiceV2,
            jis_round,
        )

        mode_lower = mode.lower()

        if mode_lower == "diff":
            # 1. Standard Result (From DB - Persisted)
            standard_result = await CalculationService.calculate_project_formwork(
                db, project_id, save_history=False
            )

            # 2. Net Result (On-the-fly Calculation - Ephemeral)
            net_area_map = await SpatialCalculationServiceV2.compute_formwork_areas(
                db, project_id, mode=CalculationMode.NET
            )

            # Map UUID keys to string for easier lookup
            net_map_str = {str(k): v for k, v in net_area_map.items()}

            # Construct Net Result Object
            net_result = copy.deepcopy(standard_result)
            net_total = 0.0

            # Update details with Net areas
            for detail in net_result["details"]:
                mid = detail["id"] # str
                net_area = 0.0 if detail["calculation_status"] == "excluded" else net_map_str.get(mid, 0.0)
                net_area = detail_zone_area(detail, net_area)   # 拾う工区の按分（基準の側と同じ・板 T-K0）
                detail["formwork_area"] = net_area
                net_total += net_area

            net_result["total_formwork_area"] = jis_round(net_total, 2)

            # Re-aggregation
            by_floor = {}
            by_type = {}
            for d in net_result["details"]:
                 f_name = d["floor_name"]
                 t_name = d["type"]
                 area = d["formwork_area"]

                 if f_name not in by_floor: by_floor[f_name] = {"formwork": 0.0, "concrete": 0.0}
                 by_floor[f_name]["formwork"] += area
                 by_floor[f_name]["concrete"] += d["concrete_volume"]
                 if t_name not in by_type: by_type[t_name] = {"formwork": 0.0, "concrete": 0.0}
                 by_type[t_name]["formwork"] += area
                 by_type[t_name]["concrete"] += d["concrete_volume"]

            net_result["by_floor"] = by_floor
            net_result["by_type"] = by_type

            # 3. Calculate Difference
            diff_val = jis_round(
                standard_result["total_formwork_area"] - net_result["total_formwork_area"], 2
            )

            difference = {
                "formwork_area": diff_val,
                "description": "基準によって得している面積（Standard - Net）"
            }

            return {
                "mode": "diff",
                "completion": standard_result["completion"],
                "standard": standard_result,
                "net": net_result,
                "difference": difference
            }

        elif mode_lower == "net":
            # [Added] Net Mode handled on-the-fly to ensure Rule 9.1 exclusion
            standard_result = await CalculationService.calculate_project_formwork(
                db, project_id, save_history=False
            )
            net_area_map = await SpatialCalculationServiceV2.compute_formwork_areas(
                db, project_id, mode=CalculationMode.NET
            )
            net_map_str = {str(k): v for k, v in net_area_map.items()}

            net_total = 0.0
            for detail in standard_result["details"]:
                net_area = 0.0 if detail["calculation_status"] == "excluded" else net_map_str.get(detail["id"], 0.0)
                net_area = detail_zone_area(detail, net_area)   # 拾う工区の按分（基準の側と同じ・板 T-K0）
                detail["formwork_area"] = net_area
                net_total += net_area

            standard_result["total_formwork_area"] = jis_round(net_total, 2)
            standard_result["mode"] = "net"

            # Re-aggregation
            by_floor, by_type = {}, {}
            for d in standard_result["details"]:
                 if d["floor_name"] not in by_floor: by_floor[d["floor_name"]] = {"formwork": 0.0, "concrete": 0.0}
                 by_floor[d["floor_name"]]["formwork"] += d["formwork_area"]
                 by_floor[d["floor_name"]]["concrete"] += d["concrete_volume"]
                 if d["type"] not in by_type: by_type[d["type"]] = {"formwork": 0.0, "concrete": 0.0}
                 by_type[d["type"]]["formwork"] += d["formwork_area"]
                 by_type[d["type"]]["concrete"] += d["concrete_volume"]

            standard_result["by_floor"] = by_floor
            standard_result["by_type"] = by_type
            return standard_result

        else:
            # Standard モード (DB保存済みの値を返す)
            result = await CalculationService.calculate_project_formwork(
                db, project_id, save_history=False
            )
            result["mode"] = mode_lower
            return result

