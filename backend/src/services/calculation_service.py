"""
積算ロジックサービス
PostGISを利用して幾何学的演算を行う

JIS Z 8401 準拠の端数処理を適用
"""
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from .calculation_constants import HYBRID_B_TYPES
from .spatial_calculation_service_v2 import jis_round


class CalculationService:
    @staticmethod
    async def calculate_project_formwork(
        db: AsyncSession,
        project_id: UUID,
        save_history: bool = True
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

        sql = text("""
        SELECT
            m.id,
            m.floor_id,
            f.name as floor_name,
            m.name,
            m.type,
            COALESCE(m.height, 3.0) as height,
            m.width,
            m.depth,
            m.pos_x,
            m.pos_y,
            ST_AsText(m.geometry) as geometry_wkt,
            CASE
                WHEN COALESCE(m.is_locked, false)
                    THEN COALESCE(m.formwork_area, 0.0)
                WHEN m.type IN :b_types
                    THEN COALESCE(m.formwork_area_sfcgal, m.formwork_area, 0.0)
                ELSE COALESCE(m.formwork_area, 0.0)
            END as formwork_area,
            CASE
                WHEN COALESCE(m.is_locked, false) THEN 'locked'
                WHEN m.type IN :b_types AND m.formwork_area_sfcgal IS NOT NULL THEN 'geometry_b'
                ELSE 'estimation_a'
            END as area_source,
            -- コンクリート体積は一旦簡易計算 (幅*奥行*高さ) のちほど ST_Volume(net_geometry) に対応検討
            COALESCE(m.concrete_volume, 0.0) as concrete_volume
        FROM members m
        JOIN floors f ON m.floor_id = f.id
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

        for row in rows:
            fw_area = float(row.formwork_area)
            vol = float(row.concrete_volume)

            # JIS Z 8401 丸め処理
            # 面積: 小数第2位 (0.01m²単位)
            # 体積: 小数第3位 (0.001m³単位)
            fw_area = jis_round(fw_area, 2)
            vol = jis_round(vol, 3)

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
                "area_source": row.area_source,
            }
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
            "details": details
        }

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
                net_area = net_map_str.get(mid, 0.0)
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
                 if t_name not in by_type: by_type[t_name] = {"formwork": 0.0, "concrete": 0.0}
                 by_type[t_name]["formwork"] += area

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
                net_area = net_map_str.get(detail["id"], 0.0)
                detail["formwork_area"] = net_area
                net_total += net_area

            standard_result["total_formwork_area"] = jis_round(net_total, 2)
            standard_result["mode"] = "net"

            # Re-aggregation
            by_floor, by_type = {}, {}
            for d in standard_result["details"]:
                 if d["floor_name"] not in by_floor: by_floor[d["floor_name"]] = {"formwork": 0.0, "concrete": 0.0}
                 by_floor[d["floor_name"]]["formwork"] += d["formwork_area"]
                 if d["type"] not in by_type: by_type[d["type"]] = {"formwork": 0.0, "concrete": 0.0}
                 by_type[d["type"]]["formwork"] += d["formwork_area"]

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

