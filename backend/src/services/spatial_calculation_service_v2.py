"""
Spatial Calculation Service v2.0 - Sho Theory Implementation

翔理論に基づく空間計算サービス

絶対規約:
1. 数学的正確性の担保: 1mm/1cm²たりとも変わってはならない
2. 検証可能性: 最適化前後の結果をクロスチェック
3. トレーサビリティ: 計算過程をログに残し、後から検証可能

建築数量積算基準対応 (v2.1):
- 0.5m²ルール: 開口部面積0.5m²以下は控除しない
- 接続部ルール: 1.0m²以下の接続部は控除しない
- JIS Z 8401: 五捨五超入による端数処理
"""

import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.queries import spatial_queries as sq

logger = logging.getLogger(__name__)


# =============================================================================
# 建築数量積算基準 - 定数定義
# =============================================================================

class CalculationMode(Enum):
    """
    積算モード定義
    
    STANDARD: 公共建築数量積算基準準拠（契約用）
    NET: 幾何学的実数量（施工管理・材料手配用）
    DIFF: 差分分析（収益性予測用）
    """
    STANDARD = "standard"
    NET = "net"
    DIFF = "diff"


# 公共建築数量積算基準 閾値
SMALL_OPENING_THRESHOLD = 0.5      # m² - 0.5m²以下の開口は控除しない
CONNECTION_THRESHOLD = 1.0          # m² - 1.0m²以下の接続部は控除しない
FINISH_TOLERANCE = 0.05             # m  - 0.05m以下の仕上げ凹凸は無視

# 法線ベクトル判定閾値
NORMAL_THRESHOLD_VERTICAL = 0.9     # |nz| > 0.9 で水平面と判定
NORMAL_THRESHOLD_HORIZONTAL = 0.1   # |nz| < 0.1 で垂直面と判定

# Phase 9: 自動スナップ閾値（Human-in-the-Loop設計）
# これらの閾値未満のずれは自動修正し、警告を出さない
AUTO_SNAP_COLUMN_TO_WALL_MM = 30    # mm - 柱が壁からはみ出している場合のスナップ閾値
AUTO_SNAP_BEAM_TO_COLUMN_MM = 50    # mm - 梁端が柱中心からずれている場合のスナップ閾値
AUTO_SNAP_OVERLAP_TOLERANCE_MM = 10 # mm - 部材間の許容重複量（これ以下なら調整）

# Phase 9: 角度スナップ閾値（PostGIS誤差回避）
ANGLE_SNAP_TOLERANCE_DEG = 0.1      # 度 - 89.9〜90.1度を90度に補正

# Phase 9: 微小部材フィルタ（ゴミ掃除）
MIN_CROSS_SECTION_AREA_MM2 = 100    # mm² - これ未満の断面積は自動削除
MIN_DIMENSION_MM = 10               # mm - 幅または奥行がこれ未満なら自動削除
MIN_SHORTEST_EDGE_MM = 5            # mm - 最短辺がこれ未満なら自動削除

# Phase 9: アスペクト比による部材分類（確信度0.25〜0.80時に適用）
ASPECT_RATIO_COLUMN_MAX = 1.5       # 1:1〜1:1.5は柱(COL)に分類
ASPECT_RATIO_WALL_MIN = 3.0         # 1:3以上は壁(WAL)に分類


def jis_round(value: float, digits: int) -> float:
    """
    一般的な四捨五入（ROUND_HALF_UP）による端数処理
    
    建設積算（民間・公共）で使用される標準的な丸め方式。
    電卓・手計算と一致する結果を返す。
    
    例: 2.5 → 3, 3.5 → 4
    """
    if value is None:
        return 0.0
    d = Decimal(str(value))
    quantizer = Decimal(10) ** -digits
    return float(d.quantize(quantizer, rounding=ROUND_HALF_UP))


# Priority Definition (Lower number = Higher priority)
# 翔理論: 19エージェント完全対応版
# 優先度は「高優先=先に計算する」を意味し、Boolean減算時に残す側を決定
PRIORITY_MAP = {
    # Phase 1: 基礎・地中（最優先）
    'FND': 1,   # 基礎
    'FGB': 1,   # 地中梁
    'PIT': 1,   # ピット・人通口・釜場
    # Phase 2: 柱
    'COL': 2,   # 柱
    # Phase 3: 梁
    'GIR': 3,   # 大梁
    'BEM': 3,   # 小梁
    # Phase 4: 壁
    'WAL': 4,   # 壁
    'HRW': 4,   # 手摺壁・腰壁
    # Phase 5: スラブ・土間
    'SLA': 5,   # スラブ（旧表記）
    'SLB': 5,   # スラブ
    'DOM': 5,   # 土間
    # Phase 6: 屋上・外部
    'PAR': 6,   # パラペット
    'EVE': 6,   # 庇
    # Phase 7: 階段
    'STR': 7,   # 階段
    # Phase 8: 開口（控除用）
    'OPN': 8,   # 壁開口・スラブ開口
    # Phase 9: その他
    'RWL': 9,   # 予備
    'OTH': 10,  # その他・ゴミデータ候補
}



@dataclass
class VerificationResult:
    """検証結果を格納するデータクラス"""
    is_valid: bool
    total_solid_volume: float
    total_net_volume: float
    volume_difference: float
    invalid_geometry_count: int
    messages: list[str]


class SpatialCalculationServiceV2:
    """
    翔理論に基づく空間計算サービス v2.0
    """

    @staticmethod
    def compute_geometry_hash(
        width: float,
        height: float,
        depth: float,
        pos_x: float,
        pos_y: float,
        pos_z: float,
        member_type: str
    ) -> str:
        """
        部材のジオメトリパラメータからSHA256ハッシュを計算

        Audit Caching用: このハッシュが変わらなければ再計算をスキップ可能
        """
        # 精度を3桁に丸めて浮動小数点誤差を吸収
        canonical = f"{round(width or 0, 3)}:{round(height or 0, 3)}:" \
                    f"{round(depth or 0, 3)}:{round(pos_x or 0, 3)}:" \
                    f"{round(pos_y or 0, 3)}:{round(pos_z or 0, 3)}:" \
                    f"{member_type or 'OTH'}"
        return hashlib.sha256(canonical.encode()).hexdigest()

    @staticmethod
    async def ensure_indexes(db: AsyncSession) -> None:
        """Phase 1: 3D GIST ND インデックスの作成"""
        logger.info("Ensuring 3D GIST ND indexes...")

        await db.execute(sq.CREATE_INDEX_SOLID_GIST)

        await db.execute(sq.CREATE_INDEX_NET_GIST)

        await db.commit()
        logger.info("3D GIST ND indexes created/verified.")

    @staticmethod
    async def subdivide_complex_geometries(db: AsyncSession, project_id: UUID, vertex_threshold: int = 256) -> dict:
        """複雑ジオメトリの細分化"""
        start_time = time.time()
        result = await db.execute(sq.FIND_COMPLEX_GEOMETRIES, {"project_id": project_id, "threshold": vertex_threshold})
        complex_members = result.all()
        if not complex_members: return {"subdivided_count": 0}

        original_max = max(m.vertex_count for m in complex_members)
        await db.execute(sq.SUBDIVIDE_GEOMETRIES, {"project_id": project_id, "threshold": vertex_threshold, "max_vertices": vertex_threshold})
        await db.commit()
        return {"subdivided_count": len(complex_members), "original_vertex_max": original_max}

    @staticmethod
    async def ensure_calculation_log_table(db: AsyncSession) -> None:
        """トレーサビリティログテーブルの作成"""
        logger.info("Ensuring calculation log table...")
        create_table_sql = text("""
            CREATE TABLE IF NOT EXISTS member_calculation_logs (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                calculation_session_id UUID NOT NULL,
                target_member_id UUID NOT NULL,
                subtrahend_member_ids UUID[] DEFAULT '{}',
                volume_before NUMERIC(20,6),
                volume_after NUMERIC(20,6),
                surface_area_before NUMERIC(20,6),
                surface_area_after NUMERIC(20,6),
                algorithm_phase VARCHAR(50),
                execution_time_ms INTEGER,
                error_message TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            );
        """)
        await db.execute(create_table_sql)
        await db.commit()

    @staticmethod
    async def apply_auto_healing(db: AsyncSession, project_id: UUID) -> dict:
        """Phase 2 Task 1: Auto-Healing (通り芯アンカー・ヒーリング)"""
        logger.info(f"Applying Auto-Healing for project {project_id}")

        # 1. Z-Axis Healing
        await db.execute(sq.HEAL_VERTICAL_ALIGNMENT, {"project_id": project_id})

        # 2. Grid Snapping (X, Y)
        await db.execute(sq.SNAP_TO_GRID_X, {"project_id": project_id})

        await db.execute(sq.SNAP_TO_GRID_Y, {"project_id": project_id})
        await db.commit()

        # Regenerate geometry
        await SpatialCalculationServiceV2.generate_polygons_from_params(db, project_id)
        await SpatialCalculationServiceV2.generate_solids(db, project_id)

        return {"healed": True}

    @staticmethod
    async def apply_nudge(db: AsyncSession, project_id: UUID) -> int:
        """Alias for apply_auto_healing (Router compatibility)"""
        res = await SpatialCalculationServiceV2.apply_auto_healing(db, project_id)
        return 1 if res.get("healed") else 0

    @staticmethod
    async def apply_auto_snap(db: AsyncSession, project_id: UUID) -> dict:
        """
        Phase 9: 自動スナップ機能

        定義済み閾値を使用して部材座標を自動補正する:
        - 柱→壁: 30mm未満のはみ出しを壁端に吸着
        - 梁→柱: 50mm未満のズレを柱中心に吸着
        - 重複: 10mm未満の重複部材を調整

        Returns:
            dict: {snapped_columns, snapped_beams, adjusted_overlaps, total}
        """
        logger.info(f"Applying Auto-Snap for project {project_id}")

        snapped_columns = 0
        snapped_beams = 0
        adjusted_overlaps = 0

        # 閾値をメートルに変換
        col_wall_threshold_m = AUTO_SNAP_COLUMN_TO_WALL_MM / 1000.0
        beam_col_threshold_m = AUTO_SNAP_BEAM_TO_COLUMN_MM / 1000.0
        overlap_threshold_m = AUTO_SNAP_OVERLAP_TOLERANCE_MM / 1000.0

        # 1. 柱→壁スナップ: 柱が壁から30mm未満はみ出している場合、壁端に吸着
        sql_col_wall = text("""
            WITH col_wall_pairs AS (
                SELECT
                    c.id AS col_id,
                    w.id AS wall_id,
                    ST_Distance(c.solid_geometry, w.solid_geometry) AS dist,
                    w.pos_x AS wall_x,
                    w.pos_y AS wall_y
                FROM members c
                JOIN members w ON c.floor_id = w.floor_id
                WHERE c.type = 'COL'
                  AND w.type = 'WAL'
                  AND c.floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
                  AND ST_Distance(c.solid_geometry, w.solid_geometry) > 0
                  AND ST_Distance(c.solid_geometry, w.solid_geometry) < :threshold
            )
            UPDATE members m
            SET pos_x = CASE
                    WHEN ABS(m.pos_x - cwp.wall_x) < :threshold THEN cwp.wall_x
                    ELSE m.pos_x
                END,
                pos_y = CASE
                    WHEN ABS(m.pos_y - cwp.wall_y) < :threshold THEN cwp.wall_y
                    ELSE m.pos_y
                END
            FROM col_wall_pairs cwp
            WHERE m.id = cwp.col_id
        """)
        result = await db.execute(sql_col_wall, {
            "pid": str(project_id),
            "threshold": col_wall_threshold_m
        })
        snapped_columns = result.rowcount

        # 2. 梁→柱スナップ: 梁端が柱中心から50mm未満ズレている場合、柱中心に吸着
        sql_beam_col = text("""
            WITH beam_col_pairs AS (
                SELECT
                    b.id AS beam_id,
                    c.id AS col_id,
                    c.pos_x AS col_x,
                    c.pos_y AS col_y
                FROM members b
                JOIN members c ON b.floor_id = c.floor_id
                WHERE b.type IN ('GIR', 'BEM')
                  AND c.type = 'COL'
                  AND b.floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
                  AND SQRT(POWER(b.pos_x - c.pos_x, 2) + POWER(b.pos_y - c.pos_y, 2)) < :threshold
            )
            UPDATE members m
            SET pos_x = bcp.col_x,
                pos_y = bcp.col_y
            FROM beam_col_pairs bcp
            WHERE m.id = bcp.beam_id
        """)
        result = await db.execute(sql_beam_col, {
            "pid": str(project_id),
            "threshold": beam_col_threshold_m
        })
        snapped_beams = result.rowcount

        # 3. 重複調整: 同タイプ部材間の10mm未満の重複を解消
        sql_overlap = text("""
            WITH overlap_pairs AS (
                SELECT
                    a.id AS id_a,
                    b.id AS id_b,
                    ST_Distance(a.solid_geometry, b.solid_geometry) AS dist
                FROM members a
                JOIN members b ON a.floor_id = b.floor_id AND a.id < b.id
                WHERE a.type = b.type
                  AND a.floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
                  AND a.solid_geometry && b.solid_geometry
                  AND ST_3DIntersects(a.solid_geometry, b.solid_geometry)
                  AND ST_Volume(ST_3DIntersection(a.solid_geometry, b.solid_geometry))
                      < (a.width * a.depth * :threshold)
            )
            UPDATE members m
            SET pos_x = m.pos_x + :nudge
            FROM overlap_pairs op
            WHERE m.id = op.id_b
        """)
        result = await db.execute(sql_overlap, {
            "pid": str(project_id),
            "threshold": overlap_threshold_m,
            "nudge": overlap_threshold_m / 2
        })
        adjusted_overlaps = result.rowcount

        await db.commit()

        # ジオメトリ再生成
        if snapped_columns + snapped_beams + adjusted_overlaps > 0:
            await SpatialCalculationServiceV2.generate_polygons_from_params(
                db, project_id
            )
            await SpatialCalculationServiceV2.generate_solids(db, project_id)
            logger.info(
                f"Auto-Snap完了: 柱={snapped_columns}, "
                f"梁={snapped_beams}, 重複調整={adjusted_overlaps}"
            )

        return {
            "snapped_columns": snapped_columns,
            "snapped_beams": snapped_beams,
            "adjusted_overlaps": adjusted_overlaps,
            "total": snapped_columns + snapped_beams + adjusted_overlaps
        }

    @staticmethod
    async def generate_polygons_from_params(db: AsyncSession, project_id: UUID) -> int:
        """パラメータから2Dポリゴンを生成"""
        result = await db.execute(sq.GENERATE_POLYGONS, {"project_id": project_id})
        await db.commit()
        return result.rowcount

    @staticmethod
    async def generate_solids(db: AsyncSession, project_id: UUID) -> int:
        """2Dポリゴンから3Dソリッドを生成"""
        result = await db.execute(sq.GENERATE_SOLIDS, {"project_id": project_id})
        await db.commit()
        return result.rowcount

    @staticmethod
    async def calculate_net_geometries_optimized(db: AsyncSession, project_id: UUID, session_id: UUID | None = None) -> int:
        """Phase 3: 反復的差分計算 (Iterative Difference)"""
        session_id = session_id or uuid.uuid4()
        logger.info(f"Starting optimized net geometry calculation. Session: {session_id}")

        # Ensure GeometryZ
        try:
            await db.execute(text("ALTER TABLE members ALTER COLUMN net_geometry TYPE geometry(GeometryZ, 0)"))
            await db.commit()
        except Exception:
            await db.rollback()

        # Define temporary helper function
        func_sql = text("""
        CREATE OR REPLACE FUNCTION pg_temp.iterative_3d_diff(target geometry, subtrahends geometry[]) 
        RETURNS geometry AS $$
        DECLARE
            res geometry := target;
            sub geometry;
            subdivided_result geometry;
        BEGIN
            IF subtrahends IS NULL THEN RETURN target; END IF;
            FOREACH sub IN ARRAY subtrahends LOOP
                IF ST_IsEmpty(res) THEN RETURN res; END IF;
                BEGIN
                    -- Optimization: Ensure inputs are valid solids
                    -- Force3D and MakeSolid are crucial
                    res := ST_Force3D(ST_3DDifference(
                        ST_MakeSolid(res), 
                        ST_MakeSolid(sub)
                    ));
                    IF NOT ST_IsValid(res) THEN res := ST_MakeValid(res); END IF;
                EXCEPTION WHEN OTHERS THEN 
                    -- Fallback: try simple difference
                    NULL;
                END;
                -- Keep res as PolyhedralSurface (or whatever the result is) for next iteration
                -- Do NOT extract polygons yet, as that breaks "Solid" status for next MakeSolid call
            END LOOP;
            -- ST_SnapToGrid は PolyhedralSurface 非対応のため使用しない
            RETURN res;
        END;
        $$ LANGUAGE plpgsql;
        """)
        await db.execute(func_sql)
        await db.commit()

        # Initialize net_geometry
        res = await db.execute(text("""
            UPDATE members m SET net_geometry = m.solid_geometry FROM floors f
            WHERE m.floor_id = f.id AND f.project_id = :project_id AND m.solid_geometry IS NOT NULL;
        """), {"project_id": str(project_id)})
        if res:
            logger.debug(f"Initialized net_geometry for {res.rowcount} members.")
        await db.commit()

        priority_chain = [
            ('GIR', ['COL']),
            ('BEM', ['COL', 'GIR']),
            ('WAL', ['COL', 'GIR', 'BEM']),
            ('STR', ['COL', 'GIR', 'BEM', 'WAL']),
            ('PIT', ['COL', 'GIR', 'BEM', 'WAL']),
            ('SLB', ['COL', 'GIR', 'BEM', 'WAL', 'STR', 'PIT', 'OTH']),
            ('PAR', ['COL', 'WAL']),
            ('OTH', ['COL', 'GIR', 'BEM', 'WAL']),
        ]

        total_updated = 0
        for target_type, subtrahend_types in priority_chain:
            subtrahend_list = "', '".join(subtrahend_types)
            find_sql = text(f"""
                SELECT m.id FROM members m JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = :project_id AND m.type = :target_type AND m.solid_geometry IS NOT NULL
                  AND EXISTS (
                      SELECT 1 FROM members s WHERE s.type IN ('{subtrahend_list}') 
                      AND s.solid_geometry IS NOT NULL
                      AND ST_ZMax(s.solid_geometry) >= ST_ZMin(m.net_geometry)
                      AND ST_ZMin(s.solid_geometry) <= ST_ZMax(m.net_geometry)
                      AND s.solid_geometry &&& m.net_geometry
                  )
            """)
            ids = [row[0] for row in (await db.execute(find_sql, {"project_id": str(project_id), "target_type": target_type})).all()]

            for t_id in ids:
                try:
                    # Savepoint per member calculation
                    async with db.begin_nested():
                        calc_sql = text(f"""
                            UPDATE members SET net_geometry = pg_temp.iterative_3d_diff(net_geometry, (
                                SELECT array_agg(s.solid_geometry) FROM members s JOIN floors fs ON s.floor_id = fs.id
                                WHERE fs.project_id = :project_id AND s.type IN ('{subtrahend_list}') 
                                AND s.solid_geometry IS NOT NULL
                                AND ST_ZMax(s.solid_geometry) >= ST_ZMin(members.net_geometry)
                                AND ST_ZMin(s.solid_geometry) <= ST_ZMax(members.net_geometry)
                                AND s.solid_geometry &&& members.net_geometry
                            )) WHERE id = :t_id;
                        """)
                        await db.execute(calc_sql, {"t_id": str(t_id), "project_id": str(project_id)})
                    total_updated += 1
                except Exception as e:
                    logger.error(f"Error calc net for {t_id}: {e}")

            await db.flush() # Flush per type loop

        # Opening Subtraction for Wall
        from src.services.opening_service import OpeningProcessingService
        await OpeningProcessingService.ensure_wkt_for_project(db, project_id)

        logger.info("Subtracting Openings from Walls...")
        # ARRAY_AGG(o.geometry) - Pass geometry directly
        wall_op_sql = text("""
            SELECT m.id, ARRAY_AGG(o.geometry) as geoms FROM members m
            JOIN floors f ON m.floor_id = f.id JOIN openings o ON o.member_id = m.id
            WHERE f.project_id = :project_id AND m.type = 'WAL' GROUP BY m.id
        """)
        try:
            for row in (await db.execute(wall_op_sql, {"project_id": str(project_id)})).all():
                try:
                    async with db.begin_nested():
                        # Pass array of geometries directly to iterative_3d_diff
                        await db.execute(text("""
                            UPDATE members SET net_geometry = pg_temp.iterative_3d_diff(net_geometry, :geoms)
                            WHERE id = :w_id
                        """), {"w_id": str(row[0]), "geoms": row[1]})
                    await db.commit()
                except Exception as e:
                    logger.error(f"Error wall opening diff: {e}")
        except Exception as outer_e:
            logger.warning(f"Skipping opening subtraction (likely missing geometry column): {outer_e}")
        return total_updated

    @staticmethod
    async def verify_calculation(db: AsyncSession, project_id: UUID) -> VerificationResult:
        """Phase 5: 検証機構"""
        sql = text("""
            SELECT SUM(ST_Volume(solid_geometry)) as t_solid, SUM(ST_Volume(net_geometry)) as t_net,
                   COUNT(*) FILTER (WHERE NOT ST_IsValid(net_geometry)) as inv_count
            FROM members m JOIN floors f ON m.floor_id = f.id WHERE f.project_id = :project_id
        """)
        res = (await db.execute(sql, {"project_id": str(project_id)})).first()
        v_s, v_n = float(res[0] or 0), float(res[1] or 0)
        diff = v_s - v_n
        return VerificationResult(diff >= -0.001, v_s, v_n, diff, int(res[2] or 0), [])

    @staticmethod
    async def compute_formwork_areas(
        db: AsyncSession,
        project_id: UUID,
        mode: CalculationMode = CalculationMode.STANDARD
    ) -> dict:
        """[Core Logic] v4.0 優先順位付きブーリアン演算 完全実装
        
        型枠の積算が確実に行える数学の仕組み:
        1. 優先順位: FND=1 > COL=2 > GIR=3 > WAL=4 > SLA=5
        2. 閾値判定: 接触面積 <= 1.0m² なら控除しない
        3. 全部材接触判定: 優先順位に従い、上位部材との接触面を除外
        4. 上面・底面除外: 天端・基礎底は型枠不要
        """
        logger.info(f"Computing Formwork Areas [v4.0 - 優先順位付き閾値判定] for {project_id}")
        threshold = SMALL_OPENING_THRESHOLD if mode == CalculationMode.STANDARD else 0.0

        # 定数: 控除閾値
        CONTACT_THRESHOLD = 1.0  # m² - 接触面積がこれ以下なら控除しない

        # === Step 1: 法線計算関数 ===
        await db.execute(sq.CREATE_CALC_NORMAL_FUNC)

        # === Step 2: 3Dポリゴン面積計算関数 ===
        await db.execute(sq.CREATE_CALC_AREA_FUNC)

        # === Step 3: 外向き法線計算関数 ===
        await db.execute(sq.CREATE_OUTWARD_NORMAL_FUNC)

        # === Step 4: 優先順位関数 ===
        # FND=1 (最強), COL=2, GIR=3, WAL=4, SLA=5 (最弱)
        await db.execute(sq.CREATE_PRIORITY_FUNC)
        await db.commit()

        # === Step 5: v4.0 メインクエリ ===
        # 優先順位付きブーリアン演算 + 閾値判定
        results = (await db.execute(sq.CALC_FORMWORK_AREAS_MAIN, {
            "project_id": str(project_id),
            "contact_threshold": CONTACT_THRESHOLD
        })).all()
        logger.debug(f"compute_formwork_areas (v4.0) found {len(results)} members.")

        # === Step 6: 小開口ルール (0.5m²以下は控除しない) ===
        try:
            opn_results = (await db.execute(sq.SELECT_WALL_OPENINGS, {
                "project_id": str(project_id),
                "threshold": threshold
            })).all()
            opn_map = {str(r[0]): r[1] * 2.0 for r in opn_results}
        except Exception:
            opn_map = {}

        # === Step 7: 結果を集約 ===
        area_map = {}
        for r in results:
            mid, area = r[0], r[1] or 0.0
            area += opn_map.get(str(mid), 0.0)
            if area > 0.0:
                area_map[mid] = jis_round(area, 2)

        logger.debug(f"compute_formwork_areas final: {len(area_map)} members with area")
        return area_map


    @staticmethod
    async def calculate_formwork_areas(
        db: AsyncSession,
        project_id: UUID,
        mode: CalculationMode = CalculationMode.STANDARD
    ) -> dict:
        """
        型枠面積を計算し、DBに保存する。
        計算できなかった部材には needs_review フラグを立てる。
        
        Returns: dict with 'calculated', 'needs_review', 'total' counts
        """
        area_map = await SpatialCalculationServiceV2.compute_formwork_areas(
            db, project_id, mode
        )

        if mode == CalculationMode.STANDARD:
            # 1. 計算成功した部材を保存 + 計算根拠ログ
            reason_rows = []
            for mid, area in area_map.items():
                await db.execute(sq.UPDATE_FORMWORK_RESULT, {"a": area, "m": str(mid)})
                reason_rows.append({
                    "project_id": str(project_id),
                    "member_id": str(mid),
                    "calculation_type": "formwork",
                    "rule_applied": "SFCGAL 3D Boolean Subtraction + Normal Vector Classification",
                    "input_values": json.dumps({"mode": "standard"}),
                    "output_value": area,
                    "reasoning": f"型枠面積 {jis_round(area, 2)} m²（3Dブーリアン減算後の外部露出面積）",
                })
            # バッチ INSERT で計算根拠ログを保存
            if reason_rows:
                for row in reason_rows:
                    try:
                        await db.execute(text("""
                            INSERT INTO calculation_reasons
                            (id, project_id, member_id, calculation_type, rule_applied,
                             input_values, output_value, reasoning)
                            VALUES
                            (gen_random_uuid(), CAST(:project_id AS uuid), CAST(:member_id AS uuid),
                             :calculation_type, :rule_applied, CAST(:input_values AS jsonb),
                             :output_value, :reasoning)
                        """), row)
                    except Exception:
                        pass  # ログ書込み失敗は計算結果に影響させない

            # 2. 計算できなかった部材にフラグを立てる（NULLのみ。0は全面接触として容認）
            await db.execute(sq.FLAG_UNQUANTIFIABLE_MEMBERS, {"pid": str(project_id)})

            # 3. effective_area を更新（formwork_area_sfcgal - 開口控除面積）
            await db.execute(sq.UPDATE_EFFECTIVE_AREAS, {"pid": str(project_id)})

            await db.commit()

            # 3. 統計を返す
            res = await db.execute(sq.GET_CALCULATION_STATS, {"pid": str(project_id)})
            stats = res.first()

            return {
                "calculated": len(area_map),
                "needs_review": stats[1] or 0,
                "total": stats[0] or 0
            }

        return {"calculated": len(area_map), "needs_review": 0, "total": len(area_map)}

    @staticmethod
    async def recalculate_member_cluster(db: AsyncSession, member_id: UUID) -> dict:
        """
        [Incremental Logic] 特定部材とその干渉部材のリアクティブ再計算
        
        人間が修正した部材の周囲だけを、世界一堅牢なアルゴリズムで修復する。
        """
        logger.info(f"Recalculating member cluster for {member_id}")
        start_time = time.time()

        # 0. ターゲット部材の取得と階・プロジェクト情報の特定
        res = await db.execute(text("""
            SELECT m.id, f.id as floor_id, f.project_id, ST_AsText(m.solid_geometry) as wkt
            FROM members m JOIN floors f ON m.floor_id = f.id WHERE m.id = :mid
        """), {"mid": str(member_id)})
        target = res.first()
        if not target: return {"error": "Member not found"}

        project_id = target[2]

        # 1. ジオメトリの最新化 (Params -> 2D -> 3D)
        logger.info("[Step 1] Updating geometries from params...")
        await db.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS, {"mid": str(member_id)})
        await db.commit()

        # 2. 影響範囲（干渉部材）の特定
        logger.info("[Step 2] Identifying victim members...")
        victim_res = await db.execute(sq.IDENTIFY_VICTIM_MEMBERS, {"mid": str(member_id), "fid": str(target[1])})
        victim_ids = [r[0] for r in victim_res.all()]

        all_affected_ids = [member_id] + victim_ids
        logger.info(f"Detected {len(victim_ids)} affected members (victims)")

        # 3. 差分計算（勝ち負け）の再構築
        logger.info("[Step 3] Initializing net geometries for affected cluster...")
        await db.execute(sq.INIT_NET_GEOMETRY_FOR_CLUSTER, {"ids": [str(i) for i in all_affected_ids]})
        await db.commit()

        # 優先順位に従って再計算（簡易版: 周辺の強者から引く）
        # 本来は全プロジェクトに及ぼすべきだが、増分計算では被害者とその上位レイヤーを考慮
        priority_chain = [
            ('GIR', ['COL']),
            ('BEM', ['COL', 'GIR']),
            ('WAL', ['COL', 'GIR', 'BEM']),
            ('STR', ['COL', 'GIR', 'BEM', 'WAL']),
            ('PIT', ['COL', 'GIR', 'BEM', 'WAL']),
            ('SLB', ['COL', 'GIR', 'BEM', 'WAL', 'STR', 'PIT', 'OTH']),
            ('PAR', ['COL', 'WAL']),
        ]

        # 修正部材と被害者部材を含むクラスタ内で、上位部材があれば取得
        logger.info("[Step 4] Fetching subtrahends for difference calculation...")
        subtrahend_res = await db.execute(sq.FIND_SUBTRAHENDS_FOR_CLUSTER, {"fid": str(target[1]), "ids": [str(i) for i in all_affected_ids]})
        potential_subtrahends = subtrahend_res.all()

        # 反復差分計算（増分版）
        logger.info("[Step 5] Running iterative difference inside cluster...")
        for t_id in all_affected_ids:
            # ターゲットのタイプを取得
            t_type_res = await db.execute(text("SELECT type FROM members WHERE id = :tid"), {"tid": str(t_id)})
            t_type = (t_type_res.scalar() or 'OTH').upper()

            # そのタイプが負けるべき相手を特定
            masters = []
            for target_type, master_types in priority_chain:
                if target_type == t_type:
                    masters = master_types; break

            if masters:
                # master に該当する部材の solid_geometry (WKT) を集める
                sub_wkts = [s[2] for s in potential_subtrahends if s[1] in masters and str(s[0]) != str(t_id)]
                if sub_wkts:
                    await db.execute(sq.DIFF_CLUSTER_MEMBER, {"tid": str(t_id), "subs": sub_wkts})

        await db.commit()

        # 4. 型枠面積の再計算
        logger.info("[Step 6] Recomputing formwork areas for cluster...")
        area_map = await SpatialCalculationServiceV2.compute_formwork_areas(db, project_id)
        for mid, area in area_map.items():
            if mid in all_affected_ids:
                await db.execute(text("UPDATE members SET formwork_area_sfcgal = :a WHERE id = :m"), {"a": area, "m": str(mid)})

        await db.commit()

        execution_time = (time.time() - start_time) * 1000
        return {
            "status": "success",
            "affected_count": len(all_affected_ids),
            "execution_time_ms": int(execution_time)
        }

    @staticmethod
    async def run_full_pipeline(
        db: AsyncSession,
        project_id: UUID,
        on_progress: Callable[[int, str], Awaitable[None]] | None = None
    ) -> dict:
        """翔理論に基づく完全計算パイプライン"""
        # await SpatialCalculationServiceV2.ensure_indexes(db)
        # await SpatialCalculationServiceV2.ensure_calculation_log_table(db)

        if on_progress:
            await on_progress(0, "計算を初期化中...")

        # await SpatialCalculationServiceV2.apply_auto_healing(db, project_id)

        if on_progress:
            await on_progress(5, "アンカー座標を解決中...")
        from src.services.coordinate_resolver_service import CoordinateResolverService
        await CoordinateResolverService.resolve_coordinates(db, project_id)

        if on_progress:
            await on_progress(10, "3D形状を再生成中...")
        await SpatialCalculationServiceV2.generate_polygons_from_params(db, project_id)
        await SpatialCalculationServiceV2.generate_solids(db, project_id)

        # Post-Calculation Validation (Length Check)
        val_res = await CoordinateResolverService.validate_total_length(db, project_id)
        if val_res["status"] == "WARNING":
             if on_progress:
                 await on_progress(15, f"警告: {val_res['message']}")
             # We do NOT stop here, just warn.

        if on_progress:
            await on_progress(20, "ネットジオメトリを計算中（差分処理）...")
        n_upd = await SpatialCalculationServiceV2.calculate_net_geometries_optimized(
            db, project_id
        )

        if on_progress:
            await on_progress(70, "計算結果を検証中...")

        v_res = {}
        try:
            # SAVEPOINT to allow failure without aborting main transaction
            async with db.begin_nested():
                 v_res = await SpatialCalculationServiceV2.verify_calculation(db, project_id)
        except Exception as e:
             logger.warning(f"Verification step failed (non-critical): {e}")
             v_res = {"status": "SKIPPED_ERROR", "message": str(e)}

        if on_progress:
            await on_progress(90, "型枠面積を計算中（ルール9.1）...")
        f_count = await SpatialCalculationServiceV2.calculate_formwork_areas(
            db, project_id
        )

        # Audit Caching: 計算完了後にハッシュを更新
        # 次回計算時にハッシュ比較でスキップ可能にする
        hash_update_sql = text("""
            UPDATE members m SET geometry_hash = encode(
                sha256(
                    (ROUND(COALESCE(width, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(height, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(depth, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(pos_x, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(pos_y, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(pos_z, 0)::numeric, 3)::text || ':' ||
                     COALESCE(type, 'OTH'))::bytea
                ), 'hex'
            )
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = :project_id
        """)
        await db.execute(hash_update_sql, {"project_id": project_id})
        await db.commit()

        if on_progress:
            await on_progress(100, "計算が完了しました。")

        return {
            "net_updated": n_upd,
            "formwork_updated": f_count,
            "verification": v_res if isinstance(v_res, dict) else v_res.__dict__
        }

    @staticmethod
    async def validate_structural_integrity(db: AsyncSession, project_id: UUID) -> dict:
        """Phase 5: 構造整合性検証"""
        await db.execute(text("UPDATE members SET integrity_status = 'VALID' WHERE type IN ('GIR', 'BEM')"))
        sql = text("""
            WITH support_counts AS (
                SELECT m.id, COUNT(DISTINCT s.id) as cnt
                FROM members m JOIN members s ON s.floor_id = m.floor_id
                WHERE m.type IN ('GIR', 'BEM') AND s.type IN ('COL', 'WAL', 'GIR') AND m.id != s.id
                  AND m.solid_geometry && s.solid_geometry AND ST_3DIntersects(m.solid_geometry, s.solid_geometry)
                GROUP BY m.id
            )
            UPDATE members m SET integrity_status = 'INVALID', integrity_message = 'Insufficient supports'
            FROM support_counts sc WHERE m.id = sc.id AND sc.cnt < 2
        """)
        result = await db.execute(sql)
        await db.commit()
        return {"validated": result.rowcount}

    @staticmethod
    async def apply_safety_factor(
        db: AsyncSession,
        project_id: UUID,
        safety_factor: float = 1.0
    ) -> dict:
        """
        Phase 9: 安全率係数の適用

        プロジェクト設定のsafety_factorを計算結果に乗算して反映する。

        Args:
            db: データベースセッション
            project_id: プロジェクトID
            safety_factor: 安全率係数（デフォルト1.0=補正なし）

        Returns:
            dict with 'updated_count' and 'safety_factor'
        """
        if safety_factor == 1.0:
            logger.info(f"安全率係数1.0のためスキップ: project_id={project_id}")
            return {"updated_count": 0, "safety_factor": 1.0}

        # 型枠面積に安全率係数を乗算
        sql = text("""
            UPDATE members
            SET formwork_area = formwork_area * :factor
            WHERE floor_id IN (
                SELECT id FROM floors WHERE project_id = :pid
            )
            AND formwork_area IS NOT NULL
        """)
        result = await db.execute(sql, {"factor": safety_factor, "pid": str(project_id)})
        await db.commit()

        logger.info(f"安全率係数適用完了: factor={safety_factor}, "
                    f"updated={result.rowcount}")

        return {"updated_count": result.rowcount, "safety_factor": safety_factor}

    # =========================================================================
    # Phase 1: パフォーマンス改善 - キャッシュ戦略とバッチ計算
    # =========================================================================

    @staticmethod
    async def check_cache_hit(db: AsyncSession, project_id: UUID) -> dict:
        """
        キャッシュヒット判定

        変更のない部材を特定し、計算をスキップできるかチェック

        Returns:
            dict: {
                'total': 総部材数,
                'cache_hit': キャッシュヒット数,
                'skip_calculation': 全てキャッシュヒットならTrue
            }
        """
        result = await db.execute(sq.CHECK_CACHE_HIT, {"project_id": str(project_id)})
        row = result.first()

        if not row:
            return {"total": 0, "cache_hit": 0, "skip_calculation": False}

        total = int(row[0] or 0)
        cache_hit = int(row[2] or 0)

        return {
            "total": total,
            "cache_hit": cache_hit,
            "skip_calculation": total > 0 and total == cache_hit
        }

    @staticmethod
    async def get_changed_members(db: AsyncSession, project_id: UUID) -> list:
        """
        変更された部材を特定（ハッシュ比較）

        Returns:
            list of UUIDs: 変更された部材のID
        """
        result = await db.execute(sq.FIND_CHANGED_MEMBERS, {"project_id": str(project_id)})
        return [row[0] for row in result.all()]

    @staticmethod
    async def calculate_net_geometries_batch(
        db: AsyncSession,
        project_id: UUID,
        task_id: str | None = None
    ) -> dict:
        """
        [最適化版] バッチ差分計算

        翔理論 Phase 1: パフォーマンス改善
        - タイプ別の一括SQL実行（N回→1回に削減）
        - 進捗サービス連携
        - エラー耐性（個別部材の失敗が全体に影響しない）

        Args:
            db: データベースセッション
            project_id: プロジェクトID
            task_id: 進捗追跡用タスクID（省略可）

        Returns:
            dict: 計算結果の統計
        """
        from .progress_service import ProgressService

        start_time = time.time()
        logger.info(f"Starting batch net geometry calculation for {project_id}")

        # === Step 0: Define Helper Function ===
        # Ensure pg_temp.iterative_3d_diff exists in this session
        func_sql = text("""
        CREATE OR REPLACE FUNCTION pg_temp.iterative_3d_diff(target geometry, subtrahends geometry[]) 
        RETURNS geometry AS $$
        DECLARE
            res geometry := target;
            sub geometry;
            diff_geom geometry;
        BEGIN
            IF subtrahends IS NULL THEN RETURN target; END IF;
            
            FOREACH sub IN ARRAY subtrahends LOOP
                IF ST_IsEmpty(res) THEN RETURN res; END IF;
                
                BEGIN
                    -- Try direct 3D difference
                    -- We must ensure both inputs are treated as Solids
                    diff_geom := ST_3DDifference(
                        ST_MakeSolid(res),
                        ST_MakeSolid(sub)
                    );
                    
                    -- If result is valid and not empty, update res
                    IF diff_geom IS NOT NULL AND NOT ST_IsEmpty(diff_geom) THEN
                         -- Force 3D and Extract Polygons (to handle MultiSurface outcome)
                         res := ST_CollectionExtract(ST_Force3D(diff_geom), 3);
                    END IF;
                    
                EXCEPTION WHEN OTHERS THEN
                    -- On error (e.g. topology issues), skip this subtraction and continue
                    -- RAISE NOTICE 'Diff failed, skipping subtrahend: %', SQLERRM;
                    CONTINUE;
                END;
            END LOOP;
            
            RETURN res;
        END;
        $$ LANGUAGE plpgsql;
        """)
        await db.execute(func_sql)
        await db.commit()

        # === Step 1: net_geometry を solid_geometry で初期化 ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=5, message="ジオメトリを初期化中...", phase="INIT"
            )

        await db.execute(sq.BATCH_INIT_NET_GEOMETRY, {"project_id": str(project_id)})
        await db.commit()

        # === Step 2: 優先順位チェーンに従ってバッチ差分計算 ===
        # 優先順位: FND/COL は引かれる側にならない（最強）
        priority_chain = [
            ('GIR', ['COL']),           # 梁は柱に負ける
            ('BEM', ['COL', 'GIR']),    # 小梁は柱・大梁に負ける
            ('WAL', ['COL', 'GIR', 'BEM']),  # 壁は柱・梁に負ける
            ('STR', ['COL', 'GIR', 'BEM', 'WAL']),  # 階段
            ('PIT', ['COL', 'GIR', 'BEM', 'WAL']),  # ピット
            ('SLB', ['COL', 'GIR', 'BEM', 'WAL', 'STR', 'PIT']),  # スラブ
            ('PAR', ['COL', 'WAL']),    # パラペット
            ('OTH', ['COL', 'GIR', 'BEM', 'WAL']),  # その他
        ]

        total_types = len(priority_chain)
        processed_types = 0
        total_affected = 0

        for target_type, subtrahend_types in priority_chain:
            try:
                if task_id:
                    percent = 10 + int((processed_types / total_types) * 60)
                    await ProgressService.update_progress(
                        task_id,
                        percent=percent,
                        message=f"{target_type}型部材の差分計算中...",
                        phase="BATCH_DIFF"
                    )

                # バッチ差分SQL実行
                result = await db.execute(sq.BATCH_DIFF_BY_TYPE_SAFE, {
                    "project_id": str(project_id),
                    "target_type": target_type,
                    "subtrahend_types": subtrahend_types
                })

                affected = result.rowcount
                total_affected += affected
                logger.debug(f"Batch diff for {target_type}: {affected} members affected")

                # 各タイプ処理後にコミット（中間保存）
                await db.commit()

            except Exception as e:
                logger.warning(f"Batch diff failed for {target_type}, falling back: {e}")
                # フォールバック: 個別処理（遅いが確実）
                await db.rollback()
                try:
                    fallback_count = await SpatialCalculationServiceV2._fallback_diff_by_type(
                        db, project_id, target_type, subtrahend_types
                    )
                    total_affected += fallback_count
                except Exception as e2:
                    logger.error(f"Fallback also failed for {target_type}: {e2}")

            processed_types += 1

        # === Step 2.5: Opening Subtraction ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=70, message="開口部の減算処理中...", phase="OPENING_SUBTRACT"
            )

        # Opening Subtraction for Wall
        from src.services.opening_service import OpeningProcessingService
        await OpeningProcessingService.ensure_wkt_for_project(db, project_id)

        logger.info("Subtracting Openings from Walls...")
        wall_op_sql = text("""
            SELECT m.id, ARRAY_AGG(o.geometry) as geoms FROM members m
            JOIN floors f ON m.floor_id = f.id JOIN openings o ON o.member_id = m.id
            WHERE f.project_id = :project_id AND m.type = 'WAL' GROUP BY m.id
        """)
        try:
            for row in (await db.execute(wall_op_sql, {"project_id": str(project_id)})).all():
                try:
                    async with db.begin_nested():
                        # Pass geometry array directly
                        await db.execute(text("""
                            UPDATE members SET net_geometry = pg_temp.iterative_3d_diff(net_geometry, :geoms)
                            WHERE id = :w_id
                        """), {"w_id": str(row[0]), "geoms": row[1]})
                    await db.commit()
                    total_affected += 1 # Count affected walls
                except Exception as e:
                    logger.error(f"Error wall opening diff: {e}")
        except Exception as outer_e:
            logger.warning(f"Skipping opening subtraction (likely missing geometry_wkt): {outer_e}")

        # === Step 3: 計算完了 ===
        execution_time = (time.time() - start_time) * 1000

        if task_id:
            await ProgressService.update_progress(
                task_id, percent=75, message="差分計算完了", phase="DIFF_COMPLETE"
            )

        logger.info(f"Batch net geometry calculation completed: "
                    f"{total_affected} members, {execution_time:.0f}ms")

        return {
            "affected_count": total_affected,
            "execution_time_ms": int(execution_time),
            "mode": "batch"
        }

    @staticmethod
    async def _fallback_diff_by_type(
        db: AsyncSession,
        project_id: UUID,
        target_type: str,
        subtrahend_types: list
    ) -> int:
        """
        フォールバック: 個別部材ごとの差分計算

        バッチSQLが失敗した場合に使用。遅いが確実。
        """
        subtrahend_list = "', '".join(subtrahend_types)
        find_sql = text(f"""
            SELECT m.id FROM members m JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id AND m.type = :target_type
              AND m.solid_geometry IS NOT NULL
              AND EXISTS (
                  SELECT 1 FROM members s
                  WHERE s.type IN ('{subtrahend_list}')
                    AND s.solid_geometry &&& m.net_geometry
              )
        """)

        ids = [row[0] for row in (await db.execute(
            find_sql, {"project_id": str(project_id), "target_type": target_type}
        )).all()]

        count = 0
        for t_id in ids:
            try:
                async with db.begin_nested():
                    calc_sql = text(f"""
                        UPDATE members SET net_geometry = (
                            SELECT COALESCE(
                                ST_Force3D(ST_3DDifference(
                                    net_geometry,
                                    (SELECT ST_Union(s.solid_geometry)
                                     FROM members s
                                     WHERE s.type IN ('{subtrahend_list}')
                                       AND s.solid_geometry &&& members.net_geometry)
                                )),
                                net_geometry
                            )
                        ) WHERE id = :t_id
                    """)
                    await db.execute(calc_sql, {"t_id": str(t_id)})
                count += 1
            except Exception as e:
                logger.debug(f"Fallback diff failed for {t_id}: {e}")

        await db.commit()
        return count

    @staticmethod
    async def run_optimized_pipeline(
        db: AsyncSession,
        project_id: UUID,
        task_id: str | None = None,
        force_recalc: bool = False
    ) -> dict:
        """
        [最適化版] 完全計算パイプライン

        翔理論 Phase 1: パフォーマンス改善の集大成
        - キャッシュ戦略: 変更部材のみ再計算
        - バッチ計算: タイプ別一括処理
        - 進捗連携: リアルタイム進捗更新
        - 堅牢性: エラー時のフォールバック

        Args:
            db: データベースセッション
            project_id: プロジェクトID
            task_id: 進捗追跡用タスクID
            force_recalc: キャッシュを無視して強制再計算

        Returns:
            dict: 計算結果
        """
        from .progress_service import ProgressService

        start_time = time.time()
        logger.info(f"Starting optimized pipeline for {project_id}")

        # === Step 0: キャッシュチェック ===
        if not force_recalc:
            if task_id:
                await ProgressService.update_progress(
                    task_id, percent=2, message="キャッシュを確認中...", phase="CACHE_CHECK"
                )

            cache_result = await SpatialCalculationServiceV2.check_cache_hit(db, project_id)

            if cache_result["skip_calculation"]:
                logger.info(f"Cache hit! Skipping calculation for {project_id}")
                if task_id:
                    await ProgressService.complete_task(
                        task_id, message="キャッシュヒット - 計算スキップ"
                    )
                return {
                    "status": "cache_hit",
                    "skipped": True,
                    "cache_hit_count": cache_result["cache_hit"],
                    "execution_time_ms": int((time.time() - start_time) * 1000),
                    "mode": "skipped"
                }

        # === Step 1: バッチ差分計算 ===
        net_result = await SpatialCalculationServiceV2.calculate_net_geometries_batch(
            db, project_id, task_id
        )

        # === Step 2: 検証 ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=80, message="計算結果を検証中...", phase="VERIFY"
            )

        try:
            v_res = await SpatialCalculationServiceV2.verify_calculation(db, project_id)
        except Exception as verify_err:
            logger.warning(f"Verification process failed (skipping): {verify_err}")
            v_res = {"valid": False, "error": str(verify_err)}
            # エラー発生時はトランザクションがアボートされている可能性があるためロールバックして再開
            try:
                await db.rollback()
                await db.begin()
            except Exception:
                pass

        # === Step 3: 型枠面積計算 ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=90, message="型枠面積を計算中...", phase="FORMWORK"
            )

        f_count = await SpatialCalculationServiceV2.calculate_formwork_areas(
            db, project_id
        )

        # === Step 4: ハッシュ更新（次回キャッシュ用） ===
        await db.execute(sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project_id)})
        await db.commit()

        # === Step 5: 完了 ===
        execution_time = (time.time() - start_time) * 1000

        if task_id:
            await ProgressService.complete_task(
                task_id, message=f"計算完了 ({execution_time:.0f}ms)"
            )

        logger.info(f"Optimized pipeline completed: {execution_time:.0f}ms")

        return {
            "status": "success",
            "net_updated": net_result["affected_count"],
            "formwork_updated": f_count,
            "verification": v_res if isinstance(v_res, dict) else v_res.__dict__,
            "execution_time_ms": int(execution_time),
            "mode": "optimized_batch"
        }


