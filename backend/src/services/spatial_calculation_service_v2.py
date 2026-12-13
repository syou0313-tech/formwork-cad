"""
Spatial Calculation Service v2.0 - Sho Theory Implementation

翔理論に基づく空間計算サービス

絶対規約:
1. 数学的正確性の担保: 1mm/1cm²たりとも変わってはならない
2. 検証可能性: 最適化前後の結果をクロスチェック
3. トレーサビリティ: 計算過程をログに残し、後から検証可能

建築数量積算基準対応 (v2.1):
- 0.5m²ルール: 開口部面積0.5m²以下は控除しない
- 接続部ルール: 梁床板・同幅柱梁の先側控除と、その他接続の1.0m²免除
- JIS Z 8401: 五捨五超入による端数処理
"""

import json
import logging
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from shapely.geometry import box, mapping, shape
from shapely.ops import unary_union

from ..db.geometry_hash import compute_geometry_hash as _compute_geometry_hash
from ..db.queries import spatial_queries as sq
from src.utils.jis_round import jis_round
from src.services.opening_voids import load_large_opening_voids, without_voids
from src.services.bottom_formwork import bottom_formwork
from src.services.wall_carried_beam_top import WALL_CARRIED_BEAM_TYPES, load_wall_carried_beam_tops
from src.services.slope_formwork import (
    SLOPE_AWARE_TYPES,
    resolve_slope_n,
    slope_top_area,
)
from src.services.calculation_constants import (
    BASE_SLAB_ORDER_KIND,
    CalculationMode,
    VerificationResult,
    SMALL_OPENING_THRESHOLD,
    resolve_small_opening_threshold,
    CONNECTION_THRESHOLD,
    CONTACT_PROBE_M,
    HYBRID_B_TYPES,
    FINISH_TOLERANCE,
    NORMAL_THRESHOLD_VERTICAL,
    NORMAL_THRESHOLD_HORIZONTAL,
    AUTO_SNAP_COLUMN_TO_WALL_MM,
    AUTO_SNAP_BEAM_TO_COLUMN_MM,
    AUTO_SNAP_OVERLAP_TOLERANCE_MM,
    ANGLE_SNAP_TOLERANCE_DEG,
    MIN_CROSS_SECTION_AREA_MM2,
    MIN_DIMENSION_MM,
    MIN_SHORTEST_EDGE_MM,
    ASPECT_RATIO_COLUMN_MAX,
    ASPECT_RATIO_WALL_MIN,
    PRIORITY_MAP,
    SAME_TYPE_ORDERED_TYPES,
    SLAB_BEAM_CONTACT_KEEP,
    geometry_option_params,
    member_cuts,
    resolve_calculation_options,
    resolve_slab_beam_contact,
)
from src.services.calculation_staleness import (
    clear_stale,
    is_stale,
    mark_stale,
    mark_stale_if_clear,
)

def _cut_options(settings) -> dict:
    return {**geometry_option_params(settings), "cut_threshold": resolve_small_opening_threshold(settings)}


# 計算の根拠に残す印の版（見張りの段 3）。1: 床の外形の帯で測った接続（outline_band）。
# 2: 読取の誤差のすき間（2mm 以下）を接続とみなした接続（gap_mm・2026-11-13 計画の追記 10）
REASON_MARKS_VERSION = 2

# 案件の設定「土間が接する基礎梁の側面」＝引かない（後打ち）で残した接続の規則名（2026-11-24 問 C-008）
SLAB_AFTER_BEAM_RULE = "slab_after_beam_kept"
# 土間とみなす部材（calculation_constants の slab_beam_contact の説明と同じ）。種類 DOM と、床板（SLB・SLA）のうち
# 底面を「計上しない」にした物・底面の扱いが未設定で取込が地盤の上と読んだ物。底盤（'base'）は基礎なので含めない
LATE_SLAB_CONDITION_SQL = """(m.type = 'DOM'
           OR (m.type IN ('SLB', 'SLA')
               AND (m.bottom_face_policy = 'exclude'
                    OR (m.bottom_face_policy IS NULL AND m.properties->>'on_ground' = 'true'))))"""
LATE_SLAB_IDS = text(f"""
    SELECT m.id FROM members m JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
      AND {LATE_SLAB_CONDITION_SQL}
""")

logger = logging.getLogger(__name__)


def remove_wall_opening_voids(faces: dict, wall_voids: dict) -> None:
    """面ごとの接続のうち、相手が開口のある壁のものから空きの範囲を除く（その場で書き換える）。

    範囲は面の平面の 2 次元座標（多角形か矩形）。除いた後は多角形で持ち、面積は SQL の面積から除いた分を引く。
    範囲の無い接続（判定不能・立体の交差で測ったもの）と、向きの分からない面は今までどおり（壁の箱）。
    """
    for face in faces.values():
        if face.get("axis") is None or face.get("plane") is None:
            continue
        for contact in face["contacts"]:
            entry = wall_voids.get(contact.get("other_id"))
            if entry is None or contact["contact_area"] <= 1e-9:
                continue
            polygon = contact.get("polygon")
            if polygon is not None:
                region = shape(json.loads(polygon) if isinstance(polygon, str) else polygon)
            elif contact.get("rectangle") is not None:
                region = box(*contact["rectangle"])
            else:
                continue
            rest, removed = without_voids(region, face["axis"], face["plane"], entry["voids"])
            if removed <= 1e-9:
                continue
            contact["contact_area"] = max(contact["contact_area"] - removed, 0.0)
            contact["polygon"] = mapping(rest)
            contact["rectangle"] = None
            contact["opening_void_area"] = removed


def notch_without_opening_voids(row, wall_voids: dict) -> float:
    """差し込みの切り欠きの範囲のうち、差し込む壁 a・差し込まれる壁 b の開口の空きに入る面積（2026-11-23・v22）。

    切り欠きは a と b の元の外形（箱）で測るが、開口の空きの高さでは a は b の面を切っていない（a の空きでは a が無く、
    b の空きでは b の面が無い）。岐阜 4 階の壁 XA9 YA3-YA2 で、長さいっぱいの開口の高さ 0.18×2.85＝0.513㎡ を
    切り欠きとして面に戻し、手計算より多かった。範囲（GeoJSON）や面の向きが無い行は 0（今までどおり）。
    """
    voids = [v for key in (str(row.a_id), str(row.b_id)) for v in (wall_voids or {}).get(key, {}).get("voids", ())]
    region = getattr(row, "region", None)
    if not voids or region is None or getattr(row, "normal_axis", None) is None or row.inside_at is None:
        return 0.0
    shape_ = shape(json.loads(region) if isinstance(region, str) else region)
    _rest, removed = without_voids(shape_, row.normal_axis, float(row.inside_at), voids)
    return min(removed, float(row.area or 0.0))


def _order_key(value):
    """SQL の other_order_key（JSON の配列）を比べられる tuple にする。無ければ None"""
    if value is None:
        return None
    items = json.loads(value) if isinstance(value, str) else value
    return (int(items[0]), float(items[1]), float(items[2]), str(items[3]))


def _insertion_regions(value) -> list[dict]:
    """面の insertion_inside（SQL の json_agg）を、相手ごとの {b_id, b_name, b_type, area, shape} に直す（v18・2026-11-14）。

    範囲は面の平面の 2 次元座標（接触の矩形と同じ軸）。面積は SQL が測った値を使い、形は控除の和集合に入れる。
    """
    if not value:
        return []
    items = json.loads(value) if isinstance(value, str) else value
    regions = []
    for item in items:
        area = float(item.get("area") or 0.0)
        geom = item.get("geom")
        if area <= 1e-9 or not geom:
            continue
        regions.append({"b_id": str(item["b_id"]), "b_name": item.get("b_name"), "b_type": item.get("b_type"),
                        "area": area, "shape": shape(geom)})
    return regions


class SpatialCalculationServiceV2:
    """
    翔理論に基づく空間計算サービス v2.0
    """

    @staticmethod
    def compute_geometry_hash(
        width: float | None,
        height: float | None,
        depth: float | None,
        pos_x: float | None,
        pos_y: float | None,
        pos_z: float | None,
        member_type: str | None,
        floor_elevation: float | None = 0.0,
    ) -> str:
        """
        部材のジオメトリパラメータからSHA256ハッシュを計算

        Audit Caching用: このハッシュが変わらなければ再計算をスキップ可能

        pos_z は階内相対（spatial_queries.py 冒頭の規約）なので、世界座標を決めるのは
        pos_z + floor_elevation。階の登録高さもハッシュの材料に含める
        （SQL 側 FIND_CHANGED_MEMBERS / CHECK_CACHE_HIT / UPDATE_GEOMETRY_HASHES と同じ材料・同じ順序）。
        """
        return _compute_geometry_hash(
            width=width,
            height=height,
            depth=depth,
            pos_x=pos_x,
            pos_y=pos_y,
            pos_z=pos_z,
            floor_elevation=floor_elevation,
            member_type=member_type,
        )

    @staticmethod
    async def project_settings(db: AsyncSession, project_id: UUID) -> dict | None:
        """案件の settings（積算の設定の resolve_* と build_priority_chain に渡す元の値）"""
        row = (await db.execute(text(
            "SELECT settings FROM projects WHERE id = :pid"),
            {"pid": str(project_id)})).fetchone()
        return row.settings if row else None

    @staticmethod
    async def geometry_options(db: AsyncSession, project_id: UUID) -> dict:
        """幾何計算の SQL に渡す案件設定（:ns_first・:cross_floor・:wall_structure・:column_through）。

        同じ種類の部材が交わる所の順序、別の階の部材との重なりの判定、構造の種類、基礎梁と柱の
        取り合い（2026-11-11）。減算（全件・バッチ・個別の再試行・編集直後）、体積の根拠、面の接触、
        確定前の確認が同じ値を使う。減算チェーンは同じ settings から sq.build_priority_chain で作る。
        """
        settings = await SpatialCalculationServiceV2.project_settings(db, project_id)
        return _cut_options(settings)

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
        """座標補正ボタン: 通り芯から 10mm 以内の部材を通り芯へ寄せる（X/Y だけ。**Z は一切触らない**）

        寄せない部材（偏心・固定・確定済みなど）は sq.SNAP_TO_GRID_X / Y の注記。2026-11-28（決定 15 の ①）に、
        (1) 寄せる部材をその条件で絞り、(2) 寄せた後の 2D の形を通常の再計算と同じ同期
        （refresh_derived_polygons_for_algorithm）で作り直し（旧版の generate_polygons_from_params は
        案件の全部材の形を矩形に置き換え、固定した L 形の床も四角にした）、(3) 部材を動かしたら
        積算の保存値が古いと示すようにした（旧版は動かしても印を立てず、古い数量が新しい位置の物に見えた）。

        Z の旧実装（「f.elevation > 1.0 かつ pos_z < elevation - 1.0 なら pos_z に elevation を足す」推測の
        Z 自動治癒）は 2026-08-02 に削除した。pos_z は階内相対（spatial_queries.py 冒頭の規約）。
        """
        logger.info(f"Applying grid snap X/Y for project {project_id}")
        moved: set[str] = set()
        for statement in (sq.SNAP_TO_GRID_X, sq.SNAP_TO_GRID_Y):
            result = await db.execute(statement, {"project_id": project_id})
            moved.update(str(row[0]) for row in result.fetchall())
        if moved:
            await mark_stale(db, project_id, f"座標補正で {len(moved)} 個の部材を通り芯へ寄せた")
            # 形の同期と立体は同じ取引で確定する（generate_solids が commit する）
            await SpatialCalculationServiceV2.refresh_derived_polygons_for_algorithm(db, project_id)
            await SpatialCalculationServiceV2.generate_solids(db, project_id)
        else:
            await db.commit()
        return {"healed": bool(moved), "snapped_count": len(moved)}

    @staticmethod
    async def apply_nudge(db: AsyncSession, project_id: UUID) -> int:
        """座標補正ボタンの入口。寄せた部材の数を返す（画面の「N 個の部材をスナップしました」）"""
        res = await SpatialCalculationServiceV2.apply_auto_healing(db, project_id)
        return int(res["snapped_count"])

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
        """2Dポリゴンから3Dソリッドを生成。

        柱は、直前に作り直した最下階の柱の決め（根拠の行 lowest_column・基礎梁上面から／基礎柱）の下端から立てる
        （2026-11-14・基準 第4編第1章第2節(2)）。決めと立体は同じ取引で確定する。
        """
        from src.services.lowest_column_records import record_column_decisions

        await db.execute(sq.INVALIDATE_INCOMPLETE_SOLIDS, {"project_id": project_id})
        await record_column_decisions(db, project_id)
        result = await db.execute(sq.GENERATE_SOLIDS, {"project_id": project_id})
        await db.commit()
        return result.rowcount

    @staticmethod
    async def refresh_derived_polygons_for_algorithm(
        db: AsyncSession,
        project_id: UUID,
    ) -> int:
        """旧generator由来と安全に推定できる2D形状だけを現algorithmへ移行する。"""
        result = await db.execute(
            sq.REFRESH_DERIVED_POLYGONS_FOR_ALGORITHM,
            {"project_id": project_id},
        )
        # 直後のGENERATE_SOLIDSと同じtransactionに置く。ここでcommitすると、
        # solid生成失敗時に2Dだけ新しくなりrollback不能になる。
        await db.flush()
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

        await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
        await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
        await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_AXIS_BOX_DIFF_FUNC)
        await db.execute(sq.CREATE_ITERATIVE_3D_DIFF_FUNC)
        await db.execute(sq.CREATE_WALL_CUT_PARTS_FUNC)
        await db.commit()

        # 不足部材の過去形状も、正常部材への減算者に再利用しない。
        await db.execute(sq.INVALIDATE_INCOMPLETE_SOLIDS, {"project_id": project_id})
        # Initialize net_geometry
        res = await db.execute(text("""
            UPDATE members m SET net_geometry = m.solid_geometry FROM floors f
            WHERE m.floor_id = f.id AND f.project_id = :project_id AND m.solid_geometry IS NOT NULL;
        """), {"project_id": str(project_id)})
        if res:
            logger.debug(f"Initialized net_geometry for {res.rowcount} members.")
        await db.commit()

        # 優先順位チェーンは区分の順序（calculation_constants）と案件の設定から生成（単一情報源）
        settings = await SpatialCalculationServiceV2.project_settings(db, project_id)
        priority_chain = sq.build_priority_chain(settings)
        options = _cut_options(settings)

        from src.services.opening_service import OpeningProcessingService
        await OpeningProcessingService.ensure_wkt_for_project(db, project_id)

        total_updated = 0
        for target_type, subtrahend_types in priority_chain:
            subtrahend_list = "', '".join(subtrahend_types)
            # WS-G 安全サブセット（2026-07-31）: EXISTS を同一プロジェクト・生存部材に限定。
            # 旧版は floors JOIN が無く、座標が重なる他案件・他テナントの部材や
            # ソフト削除済み部材まで減算候補に評価していた（テナント境界 兼 正確性）
            # 減算相手の階の条件は sq.partner_floor_sql（同じ案件で、同じ階か、別の階との判定が
            # 有効で高さの違う階）。2026-08-02〜11-11 は同じ階だけだった（バッチ版と同じ規約）。
            find_sql = text(f"""
                SELECT m.id FROM members m JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = :project_id AND {sq.member_order_kind_sql("m")} = :target_type AND m.solid_geometry IS NOT NULL
                  AND COALESCE(m.is_deleted, false) = false
                  AND {sq.solid_dimensions_valid_sql("m")}
                  AND EXISTS (
                      SELECT 1 FROM members s JOIN floors fs ON fs.id = s.floor_id
                      WHERE {sq.partner_floor_sql("fs", "f")}
                      AND {sq.member_order_kind_sql("s")} IN ('{subtrahend_list}')
                      AND s.id != m.id
                      AND {sq.same_type_filter_sql("s", "m")}
                      AND s.solid_geometry IS NOT NULL
                      AND {sq.solid_dimensions_valid_sql("s")}
                      AND COALESCE(s.is_deleted, false) = false
                      AND ST_ZMax(s.solid_geometry) >= ST_ZMin(m.net_geometry)
                      AND ST_ZMin(s.solid_geometry) <= ST_ZMax(m.net_geometry)
                      AND s.solid_geometry &&& m.net_geometry
                  )
            """)
            ids = [row[0] for row in (await db.execute(find_sql, {
                "project_id": str(project_id), "target_type": target_type, **options})).all()]

            for t_id in ids:
                try:
                    # Savepoint per member calculation
                    async with db.begin_nested():
                        # SFCGAL は減算失敗のたび全ジオメトリを有理数表記で NOTICE ダンプする
                        # （数KB×数百回＝2026-07-30 実測の DB CPU 97% の一因）。数値に影響しない
                        await db.execute(text("SET LOCAL client_min_messages = WARNING"))
                        # 減算相手の階の条件は上の find_sql と同じ規約
                        calc_sql = text(f"""
                            UPDATE members SET net_geometry = pg_temp.iterative_3d_diff(net_geometry, (
                                SELECT array_agg(piece.geom ORDER BY s.id,piece.n) FROM members s {sq.CUT_PARTS_JOIN}
                                JOIN floors fs ON fs.id = s.floor_id
                                JOIN floors ft ON ft.id = members.floor_id
                                WHERE {sq.partner_floor_sql("fs", "ft")}
                                AND {sq.member_order_kind_sql("s")} IN ('{subtrahend_list}')
                                AND s.id != members.id
                                AND {sq.same_type_filter_sql("s", "members")}
                                AND s.solid_geometry IS NOT NULL
                                AND {sq.solid_dimensions_valid_sql("s")}
                                AND COALESCE(s.is_deleted, false) = false
                                AND ST_ZMax(s.solid_geometry) >= ST_ZMin(members.net_geometry)
                                AND ST_ZMin(s.solid_geometry) <= ST_ZMax(members.net_geometry)
                                AND s.solid_geometry &&& members.net_geometry
                            )) WHERE id = :t_id;
                        """)
                        await db.execute(calc_sql, {"t_id": str(t_id), **options})
                    total_updated += 1
                except Exception as e:
                    # 1 部材の形の失敗で案件全体を止めない（2026-11-11）。その部材だけを印して続ける。
                    # 中断・ロック・接続などの全体の失敗は、今までどおり止める
                    if not SpatialCalculationServiceV2._is_member_geometry_error(e):
                        raise
                    await SpatialCalculationServiceV2._mark_member_uncalculated(db, project_id, t_id, e)

            await db.flush() # Flush per type loop

        await SpatialCalculationServiceV2._save_volume_before_openings(db, project_id)
        # Opening Subtraction for Wall
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_WALL_PRISM_CACHE)
        await db.execute(sq.RESET_WALL_PRISM_CACHE)
        await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)

        logger.info("Subtracting Openings from Walls...")
        # ARRAY_AGG(o.geometry) - Pass geometry directly
        wall_op_sql = text("""
            SELECT m.id, ARRAY_AGG(o.geometry) as geoms FROM members m
            JOIN floors f ON m.floor_id = f.id JOIN openings o ON o.member_id = m.id
            WHERE f.project_id = :project_id AND m.type = 'WAL'
              AND m.net_geometry IS NOT NULL GROUP BY m.id
        """)
        try:
            for row in (await db.execute(wall_op_sql, {"project_id": str(project_id)})).all():
                try:
                    async with db.begin_nested():
                        # NOTICE ダンプ抑制（上記と同じ・数値に影響しない）
                        await db.execute(text("SET LOCAL client_min_messages = WARNING"))
                        # 開口だけの反復では途中のsolidを保持し、第2開口も控除する。
                        await db.execute(text("""
                            UPDATE members SET net_geometry = pg_temp.subtract_wall_openings(net_geometry, :geoms)
                            WHERE id = :w_id
                        """), {"w_id": str(row[0]), "geoms": row[1]})
                    await db.commit()
                except Exception as e:
                    # 開口の減算に失敗した壁だけを印して続ける（2026-11-11）。全体の失敗は止める
                    if not SpatialCalculationServiceV2._is_member_geometry_error(e):
                        raise
                    await SpatialCalculationServiceV2._mark_member_uncalculated(db, project_id, row[0], e)
                    await db.commit()
        except Exception as outer_e:
            logger.error(f"Wall opening subtraction failed: {outer_e}")
            raise
        return total_updated

    @staticmethod
    async def _save_volume_before_openings(db: AsyncSession, project_id: UUID) -> None:
        """Durable geometry evidence: member priority subtraction, before any openings.

        全部材を 1 文で処理する。その 1 文が、部材の形が原因で失敗した時は、部材ごとに分けてやり直し、
        失敗した部材だけを「立体計算できなかった部材」にして続ける（2026-11-11。それまでは全部材に失敗を
        記録して計算を止めていた）。全体の失敗（中断・ロック・接続）は、今までどおり全部材に記録して止める。
        外側の取引は巻き戻さない（この段の前の差分が未確定の経路があるため）。
        """
        async def prepare() -> dict:
            for helper in (sq.CREATE_PRIORITY_FUNC, sq.CREATE_PLANAR_FACE_METRICS_FUNC,
                           sq.CREATE_WALL_PLANAR_FACES_FUNC, sq.CREATE_IS_AXIS_BOX_FUNC,
                           sq.CREATE_SOLID_COMPONENTS_FUNC, sq.CREATE_AXIS_BOX_DIFF_FUNC, sq.CREATE_WALL_CUT_PARTS_FUNC):
                await db.execute(helper)
            await db.execute(text("""
                DELETE FROM calculation_reasons r WHERE r.project_id=:pid
                  AND r.calculation_type='geometry_volume_before_openings'
                  AND r.member_id IN (SELECT m.id FROM members m WHERE
                    COALESCE(m.is_locked,false)=false AND COALESCE(m.is_locked_by_approval,false)=false)
            """),{"pid":project_id})
            return await SpatialCalculationServiceV2.geometry_options(db, project_id)

        try:
            # 開口の立体（壁の高さに貼り付く箱）を先に作る。体積の根拠が、重なりと開口の交わりを測るため
            # （2026-11-19。それまでは開口の減算の直前に作っていた）。後の呼び出しは作り直す物が無ければ何もしない
            from src.services.opening_service import OpeningProcessingService
            await OpeningProcessingService.ensure_wkt_for_project(db, project_id)
            options = await prepare()
            # 空間関数の多いこの文は、小さな案件でも JIT の準備が実計算を上回る。
            # 一括と個別の再試行にだけ適用し、この段の commit / rollback で元に戻す。
            await db.execute(text("SET LOCAL jit = off"))
            statement = SpatialCalculationServiceV2._volume_before_openings_sql()
            try:
                # savepoint の中で試す。失敗しても、ここまでの差分（未確定のこともある）と失敗の印を巻き戻さない
                async with db.begin_nested():
                    await db.execute(statement, {"pid": project_id, "only": None, **options})
                await db.commit()
                return
            except Exception as bulk_error:
                if not SpatialCalculationServiceV2._is_member_geometry_error(bulk_error):
                    raise
                logger.warning("体積の根拠の一括保存に失敗。部材ごとにやり直す: %s", bulk_error)
            ids = [row[0] for row in (await db.execute(text("""
                SELECT m.id FROM members m JOIN floors f ON f.id=m.floor_id
                WHERE f.project_id=:pid AND COALESCE(m.is_deleted,false)=false
                  AND COALESCE(m.is_locked,false)=false AND COALESCE(m.is_locked_by_approval,false)=false
                  AND m.solid_geometry IS NOT NULL AND m.net_geometry IS NOT NULL
                ORDER BY m.id
            """), {"pid": project_id})).all()]
            for member_id in ids:
                try:
                    async with db.begin_nested():
                        await db.execute(statement, {"pid": project_id, "only": member_id, **options})
                except Exception as member_error:
                    if not SpatialCalculationServiceV2._is_member_geometry_error(member_error):
                        raise
                    await SpatialCalculationServiceV2._mark_member_uncalculated(
                        db, project_id, member_id, member_error)
            await db.commit()
        except Exception as error:
            await SpatialCalculationServiceV2._record_geometry_failure(db, project_id, None, error)
            raise

    @staticmethod
    def _volume_before_openings_sql():
        """上位部材控除後・開口控除前の体積の根拠を保存する文。:only が空なら全部材、ID なら 1 部材だけ。

        引いた相手の集合は減算（BATCH_DIFF_BY_TYPE_SAFE）と同じ条件で作る。違うと立体の照合が
        外れて 10 進の体積が使われない。別の階の相手は、その相手の階の高さで立体を作り直して
        照合する（2026-11-11 まで同じ階だけで、測る部材の階 f を流用していた）。
        """
        return text(f"""
                WITH proof AS MATERIALIZED (
                SELECT m.id,f.project_id,m.solid_geometry,m.net_geometry,
                    exact.gross_volume_exact,exact.remaining_volume_exact,generation.grid,
                    opened.volume AS opening_solid_exact,after_both.volume AS after_openings_exact,
                    ST_AsEWKB(exact.result_geometry)=ST_AsEWKB(m.net_geometry) AS matches
                FROM members m JOIN floors f ON f.id=m.floor_id
                LEFT JOIN LATERAL (
                    SELECT array_agg(piece.geom ORDER BY s.id,piece.n) cuts,
                        COALESCE(bool_and(ST_AsEWKB(piece.geom)=ST_AsEWKB(s.solid_geometry)
                            AND COALESCE(ST_AsEWKB(s.solid_geometry)=ST_AsEWKB({sq.generated_solid_sql('s','fs',column_bottoms=True)}),false)
                            AND NOT EXISTS(SELECT 1 FROM ST_DumpPoints(s.geometry) p WHERE COALESCE(ST_Z(p.geom),0)<>0)),true) generated
                    FROM members s JOIN floors fs ON fs.id=s.floor_id {sq.CUT_PARTS_JOIN}
                    WHERE {sq.partner_floor_sql('fs','f')}
                        AND COALESCE(s.is_deleted,false)=false AND s.solid_geometry IS NOT NULL
                        AND {sq.solid_dimensions_valid_sql('s')}
                        AND s.id<>m.id AND {sq.precedes_sql('s','m')}
                        AND s.solid_geometry &&& m.solid_geometry
                ) candidates ON true
                CROSS JOIN LATERAL (SELECT CASE WHEN candidates.generated
                    AND ST_AsEWKB(m.solid_geometry)=ST_AsEWKB({sq.generated_solid_sql(column_bottoms=True)})
                    AND NOT EXISTS(SELECT 1 FROM ST_DumpPoints(m.geometry) p WHERE COALESCE(ST_Z(p.geom),0)<>0)
                    THEN 0.0005::numeric END grid) generation
                LEFT JOIN LATERAL pg_temp.axis_box_difference(m.solid_geometry,candidates.cuts,generation.grid) exact ON true
                -- 重なりと開口が交わる体積を測る材料（2026-11-19）。開口が全部立体を持つ部材だけ。
                -- 箱でない開口（円形など）は道具が値を返さず、体積は今までどおり「併存」で止まる
                LEFT JOIN LATERAL (
                    SELECT array_agg(o.geometry ORDER BY o.id) boxes, bool_and(o.geometry IS NOT NULL) complete
                    FROM openings o WHERE o.member_id=m.id
                ) holes ON true
                LEFT JOIN LATERAL (
                    SELECT d.gross_volume_exact-d.remaining_volume_exact AS volume
                    FROM pg_temp.axis_box_difference(m.solid_geometry,holes.boxes,generation.grid) d
                    WHERE holes.complete
                ) opened ON true
                LEFT JOIN LATERAL (
                    SELECT d.remaining_volume_exact AS volume
                    FROM pg_temp.axis_box_difference(m.solid_geometry,
                        COALESCE(candidates.cuts,ARRAY[]::geometry[])||holes.boxes,generation.grid) d
                    WHERE holes.complete
                ) after_both ON true
                WHERE f.project_id=:pid AND COALESCE(m.is_deleted,false)=false
                  AND COALESCE(m.is_locked,false)=false AND COALESCE(m.is_locked_by_approval,false)=false
                  AND m.solid_geometry IS NOT NULL AND m.net_geometry IS NOT NULL
                  AND (CAST(:only AS uuid) IS NULL OR m.id=CAST(:only AS uuid))
                ), volumes AS MATERIALIZED (
                    -- The helper validates the closed boundary before memoizing.
                    -- Reuse only an exact shape match; a new connection recomputes
                    -- the helper, while noneligible shapes retain native validation.
                    SELECT proof.*,
                        CASE WHEN matches THEN gross_volume_exact::double precision
                            ELSE ST_Volume(solid_geometry) END AS gross,
                        CASE WHEN matches THEN remaining_volume_exact::double precision
                            ELSE ST_Volume(net_geometry) END AS remaining
                    FROM proof
                )
                INSERT INTO calculation_reasons (id,project_id,member_id,calculation_type,
                    rule_applied,input_values,output_value,reasoning)
                SELECT gen_random_uuid(),project_id,id,'geometry_volume_before_openings',
                    '上位部材控除後・開口控除前の立体体積',
                    jsonb_strip_nulls(jsonb_build_object('gross_solid_volume_m3',gross,
                        'remaining_volume_before_openings_m3',remaining,
                        'member_overlap_removed_volume_m3',gross-remaining,
                        'gross_solid_volume_exact_m3',CASE WHEN matches THEN gross_volume_exact::text END,
                        'remaining_volume_before_openings_exact_m3',CASE WHEN matches THEN remaining_volume_exact::text END,
                        'exact_coordinate_grid_m',CASE WHEN matches THEN grid::text END,
                        'opening_solid_volume_exact_m3',CASE WHEN matches THEN opening_solid_exact::text END,
                        'remaining_volume_after_openings_exact_m3',CASE WHEN matches THEN after_openings_exact::text END)),
                    remaining,'開口の大小・箇所数の標準控除は別途適用'
                FROM volumes
            """)

    @staticmethod
    async def _record_geometry_failure(db: AsyncSession, project_id: UUID, member_id: UUID | None, error: Exception) -> None:
        """Keep failed B calculations distinct from valid zero or old saved quantities."""
        await db.rollback()
        await mark_stale_if_clear(db, project_id, "立体差分の計算に失敗・形状を要確認")
        params = {"pid": str(project_id), "mid": str(member_id) if member_id else None,
                  "reason": "立体差分を計算できません。形状・重複・空洞を確認し、対応する部材へ分割して再計算してください。"}
        await db.execute(text("""
            INSERT INTO calculation_reasons (id,project_id,member_id,calculation_type,
                rule_applied,input_values,output_value,reasoning)
            SELECT gen_random_uuid(),f.project_id,m.id,'formwork_b_error',
                '立体差分失敗・旧数量は採用しない','{}'::jsonb,0,:reason
            FROM members m JOIN floors f ON f.id=m.floor_id
            WHERE f.project_id=CAST(:pid AS uuid)
              AND (CAST(:mid AS uuid) IS NULL OR m.id=CAST(:mid AS uuid))
              AND COALESCE(m.is_deleted,false)=false
              AND COALESCE(m.is_locked,false)=false
              AND COALESCE(m.is_locked_by_approval,false)=false
              -- 同じ部材に同じ失敗の根拠が既にあれば足さない（同じ処理で最適化の経路と別の経路の両方が照合で落ちた時に、
              -- 根拠の一覧を 2 重の行で埋めない・2026-11-15 レビュー）。部材ごとの別の失敗の根拠は消さない
              AND NOT EXISTS (SELECT 1 FROM calculation_reasons r
                              WHERE r.member_id=m.id AND r.calculation_type='formwork_b_error'
                                AND r.rule_applied='立体差分失敗・旧数量は採用しない')
        """),params)
        await db.execute(text("""
            UPDATE members m SET geometry_hash=NULL FROM floors f
            WHERE m.floor_id=f.id AND f.project_id=CAST(:pid AS uuid)
              AND (CAST(:mid AS uuid) IS NULL OR m.id=CAST(:mid AS uuid))
              AND COALESCE(m.is_deleted,false)=false
              AND COALESCE(m.is_locked,false)=false
              AND COALESCE(m.is_locked_by_approval,false)=false
        """),params)
        await db.commit()

    @staticmethod
    def _is_member_geometry_error(error: Exception) -> bool:
        """その部材の形が原因の失敗か（そうなら、その部材だけを外して続けてよい）。

        形が原因とみなす SQLSTATE:
          P0001 … 補助関数の RAISE EXCEPTION（閉じない立体・内向きの殻・開口の形が無い）
          XX000 … PostGIS・SFCGAL の内部エラー（立体の差分を作れない）
          22xxx … 値の例外（不正な図形・0 で割る など）
        それ以外（問い合わせの中断・ロック・資源の不足・接続の切断、DB 以外の例外）は全体の失敗で、
        部材のせいにしない（全部材が「計算できなかった部材」になって警告つきで完了する、を防ぐ）。
        """
        original = getattr(error, "orig", None)
        state = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
        if not isinstance(state, str):
            return False
        return state in ("P0001", "XX000") or state.startswith("22")

    @staticmethod
    def geometry_failed_names(failed_members: list[dict], limit: int = 5) -> str:
        """立体計算できなかった部材の名前を、文に入れる形に並べる（先頭 limit 件・残りは件数）。"""
        names = "・".join(
            " ".join(part for part in (str(item.get("floor_name") or ""), str(item.get("name") or "")) if part)
            for item in failed_members[:limit])
        if len(failed_members) > limit:
            names += f" ほか {len(failed_members) - limit} 件"
        return names

    @staticmethod
    async def _mark_member_uncalculated(db: AsyncSession, project_id: UUID, member_id: UUID, error: Exception) -> None:
        """1 部材の立体差分の失敗を、その部材だけに記録する（2026-11-11）。ほかの部材の計算は続ける。

        2026-11-11 までは 1 部材の失敗で案件全体の計算を止めていた（_record_geometry_failure の直後に raise）。
        実務の規模（伏図 6 枚・1,796 部材）では壁 1 枚の失敗で数量が 1 つも出なかった。

        _record_geometry_failure との違い:
          - 外側の取引を巻き戻さない（ここまでに済んだ部材の結果を捨てない）。失敗した更新は、呼び出し側の
            savepoint が既に巻き戻している
          - 失敗した部材の net_geometry を空にする。これが「立体計算できなかった部材」の印
            （sq.LIST_GEOMETRY_FAILED_MEMBERS）。面積の段はこの部材の数量を書かない

        変えないこと: 根拠 formwork_b_error を残す（古い数量は採用されず、集計では未計算として外れる）。
        再利用の印（geometry_hash）を空にする（案件は要再計算のまま残る）。保存済みの数量の列は触らない。
        人が数量を固定した部材（ロック・承認）には、根拠を書かず、再利用の印も変えない（減算後の立体だけ
        空にする。その部材の数量は人が決めた値で、幾何の結果を使わない）。ほかの部材は、この部材の元の立体
        （solid_geometry）を相手に控除を計算するので、この失敗の影響を受けない。

        呼び出し側は、_is_member_geometry_error が真の失敗だけをここへ渡す（全体の失敗は止める）。
        """
        logger.warning("立体差分に失敗した部材を残して計算を続ける: member=%s: %s", member_id, error)
        params = {"pid": str(project_id), "mid": str(member_id),
                  "reason": "立体差分を計算できません。形状・重複・空洞を確認し、対応する部材へ分割して再計算してください。"}
        async with db.begin_nested():
            await mark_stale_if_clear(db, project_id, "立体差分の計算に失敗・形状を要確認")
            # 同じ部材の古い失敗の記録は 1 件にまとめる（再計算のたびに積み上げない）
            await db.execute(text("""
                DELETE FROM calculation_reasons r USING members m, floors f
                WHERE r.member_id=m.id AND m.floor_id=f.id AND f.project_id=CAST(:pid AS uuid)
                  AND r.project_id=f.project_id AND r.calculation_type='formwork_b_error'
                  AND m.id=CAST(:mid AS uuid)
                  AND COALESCE(m.is_locked,false)=false
                  AND COALESCE(m.is_locked_by_approval,false)=false
            """), params)
            await db.execute(text("""
                INSERT INTO calculation_reasons (id,project_id,member_id,calculation_type,
                    rule_applied,input_values,output_value,reasoning)
                SELECT gen_random_uuid(),f.project_id,m.id,'formwork_b_error',
                    '立体差分失敗・旧数量は採用しない','{}'::jsonb,0,:reason
                FROM members m JOIN floors f ON f.id=m.floor_id
                WHERE f.project_id=CAST(:pid AS uuid) AND m.id=CAST(:mid AS uuid)
                  AND COALESCE(m.is_deleted,false)=false
                  AND COALESCE(m.is_locked,false)=false
                  AND COALESCE(m.is_locked_by_approval,false)=false
            """), params)
            await db.execute(text("""
                UPDATE members m SET net_geometry=NULL,
                    geometry_hash=CASE WHEN COALESCE(m.is_locked,false)=false
                        AND COALESCE(m.is_locked_by_approval,false)=false THEN NULL ELSE m.geometry_hash END
                FROM floors f
                WHERE m.floor_id=f.id AND f.project_id=CAST(:pid AS uuid) AND m.id=CAST(:mid AS uuid)
            """), params)

    @staticmethod
    async def geometry_failed_members(db: AsyncSession, project_id: UUID) -> list[dict]:
        """立体計算できなかった部材の一覧（名前・種類・階）。計算の結果と画面の警告に出す。"""
        rows = (await db.execute(sq.LIST_GEOMETRY_FAILED_MEMBERS, {"project_id": str(project_id)})).all()
        return [{"id": str(row.id), "name": row.name, "type": row.type, "floor_name": row.floor_name}
                for row in rows]

    @staticmethod
    async def verify_calculation(db: AsyncSession, project_id: UUID) -> VerificationResult:
        """Phase 5: 検証機構

        3D閉殻と閉殻集合の検証はST_Volumeが行う。2DのST_IsValidへ
        渡すと、正しい複数立体もUnknown geometry typeになる。

        環境の印 CALC_VERIFY_VOLUME_BOTH=1（答えの棚の全部の再計算・2026-11-14 壁打ち）: 箱の差の結果の覚えた体積で測った
        正味の立体を、ST_Volume でも測って部材ごとに比べ、差が 0.001m³ を超える部材があれば照合を不合格にする。
        覚えた体積を使うと、箱の差の計算そのものの誤りはこの照合で見えなくなるので、独立の測り直しを棚で毎回残す。
        利用者の再計算は印なし（速い道）のまま。
        """
        # 別pool connectionでは証跡が存在しない。空表を用意し従来評価へ戻す。
        await db.execute(sq.CREATE_WALL_PRISM_CACHE)
        # 軸に平行な箱どうしの差の結果（正味の立体を作った時に axis_box_difference が閉じた殻を確かめて覚えた物）と
        # 同じ形の正味の立体は、覚えた 10 進の体積で測る（ST_Volume は面の多い立体で重い。柱が基礎梁を貫くと基礎梁の
        # 面が増え、岐阜で照合が約 5 分から 18.5 分に延びた・2026-11-14）。数量は変えない（照合の測り方だけ）
        await db.execute(sq.CREATE_AXIS_BOX_CACHE)
        sql = text("""
            WITH boxes AS MATERIALIZED (
                SELECT DISTINCT ON (h) h, wkb, remaining_raw
                FROM (SELECT md5(ST_AsEWKB(geom)::text) AS h, ST_AsEWKB(geom) AS wkb, remaining_raw
                      FROM pg_temp.axis_box_results) cached
                ORDER BY h
            )
            SELECT SUM(ST_Volume(solid_geometry)) as t_solid,
                   SUM(CASE WHEN m.type='WAL' AND proof.volume IS NOT NULL THEN proof.volume
                            WHEN box.remaining_raw IS NOT NULL THEN box.remaining_raw::double precision
                            ELSE ST_Volume(net_geometry) END) as t_net,
                   COUNT(*) FILTER (
                       WHERE net_geometry IS NOT NULL
                         AND ST_GeometryType(net_geometry) NOT IN ('ST_PolyhedralSurface', 'ST_Tin', 'ST_GeometryCollection')
                   ) as inv_count,
                   COUNT(box.h) AS box_measured,
                   COUNT(*) FILTER (WHERE net_geometry IS NOT NULL) AS net_count
            FROM members m JOIN floors f ON m.floor_id = f.id
            LEFT JOIN pg_temp.wall_prism_results proof
                ON proof.geometry_hash=md5(ST_AsEWKB(m.net_geometry)::text)
               AND proof.geometry_wkb=ST_AsEWKB(m.net_geometry)
            LEFT JOIN boxes box
                ON box.h=md5(ST_AsEWKB(m.net_geometry)::text)
               AND box.wkb=ST_AsEWKB(m.net_geometry)
            WHERE f.project_id = :project_id
              AND COALESCE(m.is_deleted, false) = false
        """)
        res = (await db.execute(sql, {"project_id": str(project_id)})).first()
        v_s, v_n = float(res[0] or 0), float(res[1] or 0)
        diff = v_s - v_n
        invalid = int(res[2] or 0)
        logger.info(f"体積の照合: 正味の立体 {int(res[4] or 0)} 個のうち、箱の差の結果で測った {int(res[3] or 0)} 個"
                    f"（残りは ST_Volume）・立体 {v_s:.3f}m³・正味 {v_n:.3f}m³")
        messages: list[str] = []
        if os.environ.get("CALC_VERIFY_VOLUME_BOTH") == "1":
            both = (await db.execute(text("""
                WITH boxes AS MATERIALIZED (
                    SELECT DISTINCT ON (h) h, wkb, remaining_raw
                    FROM (SELECT md5(ST_AsEWKB(geom)::text) AS h, ST_AsEWKB(geom) AS wkb, remaining_raw
                          FROM pg_temp.axis_box_results) cached
                    ORDER BY h
                ), measured AS MATERIALIZED (
                    -- 検算の ST_Volume は一致した部材ごとに一度だけ実行する。
                    -- 展開されると件数の FILTER と最大差の MAX がそれぞれ立体を測り直す。
                    SELECT abs(ST_Volume(m.net_geometry) - box.remaining_raw::double precision) AS gap
                    FROM members m JOIN floors f ON m.floor_id = f.id
                    JOIN boxes box ON box.h = md5(ST_AsEWKB(m.net_geometry)::text)
                                  AND box.wkb = ST_AsEWKB(m.net_geometry)
                    WHERE f.project_id = :project_id AND COALESCE(m.is_deleted, false) = false
                )
                SELECT COUNT(*), COUNT(*) FILTER (WHERE gap > 0.001), COALESCE(MAX(gap), 0) FROM measured
            """), {"project_id": str(project_id)})).first()
            checked, over, largest = int(both[0] or 0), int(both[1] or 0), float(both[2] or 0)
            logger.info(f"体積の照合（両方で測る）: 箱の差の結果で測った {checked} 個を ST_Volume でも測った・"
                        f"差が 0.001m³ を超えた部材 {over} 個・最大の差 {largest:.6f}m³")
            if over:
                messages.append(f"箱の差の結果の体積と ST_Volume の差が 0.001m³ を超えた部材が {over} 個"
                                f"（最大 {largest:.6f}m³）")
        return VerificationResult(diff >= -0.001 and v_n >= 0 and invalid == 0 and not messages,
                                  v_s, v_n, diff, invalid, messages)

    @staticmethod
    async def verify_or_record_failure(db: AsyncSession, project_id: UUID) -> VerificationResult:
        """体積の照合。照合が例外・不合格なら、失敗の根拠を残して投げる（取込・再計算の最適化の経路・別の経路で同じ扱い。
        2026-11-15: 別の経路にも照合を入れた時に 3 か所目の写しになったのを 1 つにした）"""
        try:
            result = await SpatialCalculationServiceV2.verify_calculation(db, project_id)
        except Exception as error:
            logger.error(f"Geometry verification failed: {error}")
            await SpatialCalculationServiceV2._record_geometry_failure(db, project_id, None, error)
            raise
        if not result.is_valid:
            error = ValueError("立体差分の検証に失敗しました。数量は確定されていません。")
            await SpatialCalculationServiceV2._record_geometry_failure(db, project_id, None, error)
            raise error
        return result

    @staticmethod
    async def _column_zones(db: AsyncSession, project_id: UUID) -> dict:
        """柱 id → 区間（lowest_column_extension＝最下階の柱の延びた分・foundation_column＝基礎柱）の高さ"""
        rows = (await db.execute(text("""
            SELECT member_id, input_values FROM calculation_reasons
            WHERE project_id = :pid AND calculation_type = 'lowest_column'
        """), {"pid": str(project_id)})).all()
        zones: dict = {}
        for row in rows:
            values = row.input_values or {}
            items = {}
            original, bottom = values.get("original_bottom"), values.get("bottom")
            if original is not None and bottom is not None and bottom < original - 1e-6:
                items["lowest_column_extension"] = (float(bottom), float(original))
            foundation = values.get("foundation_column")
            if isinstance(foundation, dict) and foundation.get("bottom") is not None and foundation.get("top") is not None:
                if foundation["bottom"] < foundation["top"] - 1e-6:
                    items["foundation_column"] = (float(foundation["bottom"]), float(foundation["top"]))
            if items:
                zones[row.member_id] = items
        return zones

    @staticmethod
    def _split_column_face(acc: dict, zones: dict, face: dict, polygons: list, rectangles: list) -> None:
        """柱の縦の面 1 つの総量と控除を、区間の高さで分けて acc["column_zones"] に足す。

        縦の面の平面の 2 次元座標は（横, 高さ）なので、控除の範囲（多角形・矩形）の和集合を高さの帯で切る。
        範囲の無い控除（接触の形が求まらなかった物）は区間に割り付けない（合計の側には入っている）。
        """
        zmin, zmax = face.get("zmin"), face.get("zmax")
        if zmin is None or zmax is None or zmax - zmin <= 1e-9:
            return
        shapes = list(polygons) + [box(x0, y0, x1, y1) for x0, y0, x1, y1 in rectangles]
        region = unary_union(shapes) if shapes else None
        out = acc.setdefault("column_zones", {})
        for name, (z0, z1) in zones.items():
            low, high = max(zmin, z0), min(zmax, z1)
            if high - low <= 1e-9:
                continue
            item = out.setdefault(name, {"gross": 0.0, "deduction": 0.0, "z0": z0, "z1": z1})
            gross = face["face_area"] * (high - low) / (zmax - zmin)
            item["gross"] += gross
            if region is not None and not region.is_empty:
                item["deduction"] += min(region.intersection(box(-1e9, low, 1e9, high)).area, gross)

    @staticmethod
    async def compute_formwork_breakdown(
        db: AsyncSession,
        project_id: UUID,
        mode: CalculationMode = CalculationMode.STANDARD,
        on_floor_progress=None,
    ) -> tuple:
        """[Core Logic] v5.0 面単位接触面積 × 積算基準補正層（第2段）

        ① 3D幾何で面と接触の実態を取得（CALC_FACE_CONTACTS・SFCGAL交差で実接触面積）
        ② 積算基準補正層を Python で適用:
           - 梁床板・同幅柱梁の確認可能な側面接触は先側で控除
           - その他の接続は部材の順序に関係なく CONNECTION_THRESHOLD(1.0㎡) 超のみ控除
             （1 か所＝測る面×相手の部材）。階段×壁は引かない（基準 (5)2)）
           - 床板は底面だけ（基準 (4)2)）。外周の厚みは拾わない。柱・壁に切られた底面は
             1 か所 1.0㎡ 以下なら足し戻す（幾何の立体は切られたまま）
           - 梁・基礎梁・壁の端は、他の部材に接している部分を面積によらず除き、空いている部分だけ拾う
           - 小開口戻し: SMALL_OPENING_THRESHOLD(0.5㎡) 以下の壁開口は控除しない
             （幾何側で全開口が減算済みのため両面分を加算で戻す）
           - 上面除外・底面は梁/スラブ系のみ計上（SQL側で適用済み）
           - 部材単位 JIS 丸め（小数2位）
        ③ 判定の内訳（面数・接触相手・控除採否）を breakdown として返し、
           calculation_reasons へ記録できるようにする（人間が検証可能な根拠）

        Args:
            on_floor_progress: `async (done, total, floor_name)` を受ける任意のコールバック。
                面接触の取得を **階ごとに分けて** 呼ぶための進捗通知（2026-08-02 段階2-4）。
                5階規模の実測でこの段階だけ286〜344秒かかり、その間ずっと進捗が
                無更新だった（利用者からは固まったように見え、停滞検知にも触れる）。

        Returns:
            (area_map, breakdown)
            - area_map: {member_id: 型枠面積(丸め済み)} — 後方互換の主出力
            - breakdown: {str(member_id): 判定内訳 dict}
        """
        logger.info(f"Computing Formwork Areas [v5.0 - 面単位接触×積算基準補正層] for {project_id}")
        # 小開口の控除下限（S9: 案件設定で上書き可・未設定=既定0.5m²）。
        # A式（estimation_service）と同じ resolve を通す＝A/B対称。
        # NET モードは従来どおり 0（全控除）。
        # 別の階の部材との接触の判定（cross_floor_contacts）はどのモードでも案件の設定に従う
        # （減算と同じ相手の範囲で面を測る）。
        settings_row = (await db.execute(text(
            "SELECT settings FROM projects WHERE id = :pid"),
            {"pid": str(project_id)})).fetchone()
        project_settings = settings_row.settings if settings_row else None
        if mode == CalculationMode.STANDARD:
            opening_threshold = resolve_small_opening_threshold(project_settings)
        else:
            opening_threshold = 0.0
        # 区分の順序（構造の種類・基礎梁と柱）と別の階の判定も、減算と同じ案件の設定で面を測る
        options = geometry_option_params(project_settings)
        # 根拠（formwork_b の input_values）に残す、この計算で使った積算の設定
        calculation_options = resolve_calculation_options(project_settings)
        contact_threshold = CONNECTION_THRESHOLD if mode == CalculationMode.STANDARD else 0.0
        # 土間を基礎梁の後に打つ案件（slab_beam_contact='keep'・2026-11-24 問 C-008）は、基礎梁の面に土間が接する所を
        # 引かない。土間の id（種類 DOM・底面を計上しない床板・取込で地盤の上と読んだ床板）を先に読む
        late_slab_ids: frozenset[str] = frozenset()
        if (mode == CalculationMode.STANDARD
                and resolve_slab_beam_contact(project_settings) == SLAB_BEAM_CONTACT_KEEP):
            late_slab_ids = frozenset(str(row[0]) for row in (await db.execute(
                LATE_SLAB_IDS, {"pid": str(project_id)})).all())

        # pg_temp ヘルパー関数群（セッションローカル）
        await db.execute(sq.CREATE_CALC_NORMAL_FUNC)
        await db.execute(sq.CREATE_CALC_AREA_FUNC)
        await db.execute(sq.CREATE_COPLANAR_OVERLAP_FUNC)
        await db.execute(sq.CREATE_OUTWARD_NORMAL_FUNC)
        await db.execute(sq.CREATE_PRIORITY_FUNC)
        await db.execute(sq.CREATE_CONTACT_AREA_FUNC)
        # 接触面積の高速経路（2026-08-06）。軸平行の矩形面×軸平行の直方体は
        # 3D ブーリアンを解かずに区間の重なりで厳密に求まる。
        # 判定関数(is_axis_aligned_box)と計算関数(fast_contact_area)は対で必要
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_FAST_CONTACT_FUNC)
        await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
        await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
        await db.execute(sq.CREATE_PLANAR_CONTACT_AREA_FUNC)
        # Keep this connection until the read completes. Committing here can
        # return it to the pool and lose the pg_temp functions on the next query.

        # 面接触は **階ごとに** 引く。面を測るのはその階の部材で、相手は別の階の部材も含む
        # （CALC_FACE_CONTACTS_ONE_FLOOR の scope_members と、LATERAL の階の条件 floor_pair_sql）。
        # 階ごとの結果を連結したものは案件まるごと1回で引いた結果と行集合として等しい。
        # 分ける目的は数量ではなく、長時間かかるこの段階の進捗を人へ出すこと。
        floor_rows = (await db.execute(
            sq.LIST_FLOORS_ORDERED, {"project_id": str(project_id)})).all()
        rows: list = []
        total_floors = len(floor_rows)
        # 大きな案件では階ごとに数百の式が JIT コンパイルされ、面を測る時間を上回る。
        # 面接触の SQL だけ翻訳を省く。元から無効なら触らず、失敗時も取引をまたいで残さない。
        jit_enabled = (await db.execute(text("SHOW jit"))).scalar_one() == "on"
        if jit_enabled:
            await db.execute(text("SET LOCAL jit = off"))
        for idx, fr in enumerate(floor_rows, start=1):
            rows.extend((await db.execute(sq.CALC_FACE_CONTACTS_ONE_FLOOR, {
                "project_id": str(project_id),
                "floor_id": str(fr[0]),
                "include_mlit_contacts": mode == CalculationMode.STANDARD,
                "cross_floor": options["cross_floor"],
                "wall_structure": options["wall_structure"],
                "column_through": options["column_through"],
                # 床の外形の帯から除く「床板を切る先の部材」の先後（同じ種類の位置の順・2026-11-12）
                "ns_first": options["ns_first"],
            })).all())
            if on_floor_progress is not None:
                try:
                    await on_floor_progress(idx, total_floors, fr[1])
                except Exception as progress_err:
                    # 進捗通知の失敗で数量計算を落とさない（通知は付帯機能）
                    logger.warning(f"floor progress report failed: {progress_err}")
        if jit_enabled:
            await db.execute(text("SET LOCAL jit = on"))
        logger.debug(
            f"compute_formwork_breakdown: {len(rows)} face-contact rows / {total_floors} floors")

        # 接触面積をどちらの経路で求めたかを必ず報告する（2026-08-06）。
        # 高速経路（区間演算）から外れたペアは SFCGAL の 3D 交差へ落ち、1件あたり約25ms
        # かかる。落ちていること自体は数量として正しい挙動だが、黙って落ちると
        # 「なぜ今回だけ積算が遅いのか」を後から追えなくなる（沈黙を作らない）
        slow_pairs = sum(1 for r in rows if getattr(r, "contact_method", None) == "sfcgal")
        fast_pairs = sum(1 for r in rows if getattr(r, "contact_method", None) == "fast")
        if slow_pairs:
            logger.info(
                f"接触面積: 区間演算 {fast_pairs} 件 / SFCGAL 3D交差 {slow_pairs} 件。"
                f"3D交差へ回ったのは、面が矩形でない（減算で欠けた）か"
                f"相手が軸平行の直方体でない部材です（1件あたり約25ms）")
        else:
            logger.info(f"接触面積: 全 {fast_pairs} 件を区間演算で算出（SFCGAL 3D交差 0 件）")

        # 最下階の柱の延びた分・基礎柱の分の高さの区間（根拠の行 lowest_column・2026-11-14）。
        # 柱の側面の型枠を高さで分けて、根拠に別の行で残す（数量の合計は変えない・棚と帳票の集計用）。
        # 基準どおりの方式だけで分ける（ほかの方式は矩形の控除を区間に割り付けないので、内数が合計を超え得る・2026-11-14 レビュー）
        column_zones = (await SpatialCalculationServiceV2._column_zones(db, project_id)
                        if mode == CalculationMode.STANDARD else {})

        # 面ごとに接触を集約（同一面に複数の部材が接触し得る）
        standard = mode == CalculationMode.STANDARD
        planar_wall_members = {
            r.member_id for r in rows if getattr(r, "is_planar_wall_face", False)
        }
        # 底面を拾わない部材（人の指定 'exclude' と、基礎梁の既定）。SQL 側が判定済みのフラグを読むだけ
        excluded_bottom_area = 0.0
        excluded_bottom_faces: set = set()
        # 部材ごとの除外面積。根拠（breakdown）に残すのと、全面が除外で消えた部材を
        # area_map に B=0 で載せるため（載せないと旧値が無言残置される）
        bottom_excluded_members: dict = {}
        opening_reveal_excluded_members: dict = {}
        excluded_opening_reveal_faces: set = set()
        # 床板は底面だけ拾うので、外周の厚み（柱や梁に切られた面も含む）は集計に入れない。
        # 全部が切られて底面が残らない床も B=0 を書くために、見たことだけは覚える
        slab_members_seen: set = set()

        faces = {}
        member_types = {}
        for r in rows:
            if mode == CalculationMode.STANDARD and getattr(r, "is_opening_reveal", False):
                fkey = (r.member_id, r.face_idx)
                if fkey not in excluded_opening_reveal_faces:
                    excluded_opening_reveal_faces.add(fkey)
                    opening_reveal_excluded_members[r.member_id] = (
                        opening_reveal_excluded_members.get(r.member_id, 0.0)
                        + float(r.face_area))
                member_types[r.member_id] = r.member_type
                continue
            if standard and r.member_type in ('SLB', 'SLA') and getattr(r, "is_edge_face", False):
                slab_members_seen.add(r.member_id)
                member_types[r.member_id] = r.member_type
                continue
            if getattr(r, "is_excluded_bottom", False):
                fkey = (r.member_id, r.face_idx)
                if fkey not in excluded_bottom_faces:
                    excluded_bottom_faces.add(fkey)
                    excluded_bottom_area += float(r.face_area)
                    bottom_excluded_members[r.member_id] = (
                        bottom_excluded_members.get(r.member_id, 0.0)
                        + float(r.face_area))
                member_types[r.member_id] = r.member_type
                continue
            key = (r.member_id, r.face_idx)
            f = faces.setdefault(key, {
                "face_kind": r.face_kind,
                "face_area": float(r.face_area),
                "is_planar_wall_face": bool(getattr(r, "is_planar_wall_face", False)),
                # 差し込み（T の取り合い・v18・2026-11-14）: 差し込む側（先の部材）の面のうち、後の部材の元の外形の中の
                # 範囲（相手ごと・面の平面の 2 次元座標）。補正層が面積によらず数えない
                "insertion": (_insertion_regions(getattr(r, "insertion_inside", None)) if standard else []),
                # STANDARD の端の面（梁・基礎梁・壁）。接している部分はしきい値なしで除く
                "is_edge_face": standard and bool(getattr(r, "is_edge_face", False)),
                "contact_plane": (getattr(r, "contact_plane", None)
                                  if mode == CalculationMode.STANDARD else None),
                "zmin": (float(r.face_zmin) if getattr(r, "face_zmin", None) is not None else None),
                "zmax": (float(r.face_zmax) if getattr(r, "face_zmax", None) is not None else None),
                "axis": getattr(r, "face_axis", None),
                "plane": (float(r.face_plane) if getattr(r, "face_plane", None) is not None else None),
                "contacts": [],
            })
            member_types[r.member_id] = r.member_type
            if r.other_id is not None:
                # SQL候補の同じ面×相手の重複は、接続面の資格/控除を増やさない。
                if (f["contact_plane"] or f["is_planar_wall_face"]) and any(c["other_id"] == str(r.other_id) for c in f["contacts"]):
                    continue
                f["contacts"].append({
                    "other_type": r.other_type,
                    # 相手の順序の区分（底盤の印の床板は BSE・2026-11-12）。先に切った部材を選ぶのに使う
                    "other_kind": r.other_order_kind,
                    # 相手の同じ種類どうしの順の鍵（同一幅の柱と梁で、梁を先に切った同じ種類の部材を選ぶ・2026-11-21）
                    "order_key": _order_key(getattr(r, "other_order_key", None)),
                    # 相手の符号を根拠に残す。種別(COL/GIR)だけでは
                    # 「どの柱に食われたのか」を人が図面で確かめられない（2026-08-03 段階3-4）
                    "other_id": str(r.other_id),
                    "other_name": getattr(r, "other_name", None),
                    "contact_area": float(r.contact_area) if r.contact_area is not None else -1.0,
                    # どちらの方法で解いたか（'fast'=区間演算/'sfcgal'=3Dブーリアン・2026-08-06）。
                    # breakdown → calculation_reasons へ永続化され、後から
                    # 「この控除はどちらの計算か」を部材単位で追える（ログ1行だけにしない）
                    "method": getattr(r, "contact_method", None),
                    "deduction_rule": (getattr(r, "deduction_rule", None)
                                       if mode == CalculationMode.STANDARD else None),
                    # 床の外形の帯で測った接続（代わりの経路の印・2026-11-12）。数量は変えない
                    "outline_band": bool(getattr(r, "outline_band", False)),
                    # 面と相手の間のすき間（m）。0.25mm を超えて接続になった時だけ根拠に印を残す（2026-11-13）
                    "gap": (float(r.contact_gap) if getattr(r, "contact_gap", None) is not None else None),
                    "rectangle": getattr(r, "contact_rectangle", None),
                    "polygon": getattr(r, "contact_polygon", None),
                })

        if excluded_bottom_faces:
            logger.info(
                f"底面を拾わない部材があるため {len(excluded_bottom_faces)} 面 "
                f"（合計 {excluded_bottom_area:.2f} m²）を集計から除外した")

        # 相手の壁の開口（下限を超えるもの）の空きは接していない（基準 第4編第2章第2節 1(2)2)・opening_voids.py・
        # 2026-11-19）。腰壁の上の梁・床板の底面などで、相手の壁の箱で測った接続の範囲から空きを除く。
        # 1.0㎡ の判定・面の和集合・同じ平面の合算は、除いた後の範囲で行う（下の処理はこの値を読む）
        # 差し込みの切り欠き（下）も同じ空きを除く（v22）
        wall_voids: dict = {}
        if standard:
            wall_voids = await load_large_opening_voids(db, project_id, opening_threshold)
            if wall_voids:
                remove_wall_opening_voids(faces, wall_voids)

        def contact_shape(contact):
            """接触の範囲（面の平面の 2 次元座標）。多角形か矩形が無ければ None"""
            polygon = contact.get("polygon")
            if polygon is not None:
                return shape(json.loads(polygon) if isinstance(polygon, str) else polygon)
            if contact.get("rectangle") is not None:
                x0, y0, x1, y1 = contact["rectangle"]
                return box(x0, y0, x1, y1)
            return None

        def inside_insertion_area(face, contact) -> float:
            """1.0㎡ の判定で測る接続の範囲のうち、差し込む側の面の「相手の元の外形の中」（v18）に入る面積（2026-11-21）。

            その所は差し込まれる相手との接続（面積によらず数えない）で、取り付く側は相手の面までの内法で測るので、
            同じ面のほかの相手との接続には数えない（手計算の読みと同じ）。例: 小梁の端が直交する小梁の中で終わり、
            底が耐圧盤の天端に載る形で、底と耐圧盤の接続 1.019㎡ のうち 0.053㎡ が相手の中 → 0.966㎡ で判定する。
            """
            if not standard or not face.get("insertion"):
                return 0.0
            if contact.get("other_id") in {item["b_id"] for item in face["insertion"]}:
                return 0.0
            own = contact_shape(contact)
            if own is None:
                return 0.0
            return own.intersection(unary_union([item["shape"] for item in face["insertion"]])).area

        # 箱形壁の元外周・同一平面×同一相手を1接続として1㎡を判定。
        # triangulationの違いで[1.2]と[.6,.6]の控除資格が変わらないようにする。
        # 差し込みの相手の外形の中の範囲は除いてから足す（上の関数）
        wall_contact_groups = {}
        for (mid, _idx), face in faces.items():
            if not face["contact_plane"] or face["is_edge_face"]:
                continue
            for contact in face["contacts"]:
                if contact["contact_area"] > 0 and not contact["deduction_rule"]:
                    contact["inside_insertion_area"] = inside_insertion_area(face, contact)
                    group = (mid, face["contact_plane"], contact["other_id"])
                    wall_contact_groups[group] = (wall_contact_groups.get(group, 0.0) + contact["contact_area"]
                                                  - contact["inside_insertion_area"])

        def cuts_partner(other, contact, same_type: bool) -> bool:
            """同じ面の接続の相手 other が、接続の相手 contact の部材を先に切る（さきの部分）か。

            種類が違えば区分の順序と案件の設定（member_cuts）。同じ種類は same_type の時だけ、位置の順
            （SQL の _same_type_order_key と同じ鍵 other_order_key）で比べる。鍵が無ければ切らない扱い（今までどおり）。
            """
            if other["other_kind"] != contact["other_kind"]:
                return member_cuts(other["other_kind"], contact["other_kind"], project_settings)
            if not same_type or other["other_kind"] not in SAME_TYPE_ORDERED_TYPES:
                return False
            mine, theirs = contact.get("order_key"), other.get("order_key")
            return mine is not None and theirs is not None and tuple(theirs) < tuple(mine)

        def wall_slab_connections(face) -> dict:
            """壁式構造の壁と床板の接続部と、同一幅の柱と梁の接続部（面積によらず引く）の、実際に接する範囲（2026-11-11・
            同一幅は 2026-11-21。手計算の読み 2「あとの部分が実際に接している所だけを引く」）。

            接触は相手の元の立体で測るので、相手を先に切った部材（小梁・壁・柱など。区分の順序と
            案件の設定 member_cuts）が同じ面に接している所も含む。そこは相手の接続部ではない
            （相手は切られて面に届いていない）ので、同じ面の接触の範囲から除く。
            例: 壁の面に床板 6.0×0.15 と小梁の端 0.4×0.6 が接する → 床板の接続は 5.6×0.15。
            返り値: {接触の位置: (範囲, 除いた相手の符号)}
            """
            found = {}
            if not standard or face["is_edge_face"]:
                return found
            for index, contact in enumerate(face["contacts"]):
                rule = contact.get("deduction_rule")
                if ((rule not in sq.WALL_SLAB_RULES and rule != 'mlit_equal_width_column_beam_first')
                        or contact["contact_area"] <= 1e-9):
                    continue
                own = contact_shape(contact)
                if own is None:
                    continue
                # 先後は順序の区分で比べる（底盤の印の床板は BSE。壁式構造でも壁に切られない・2026-11-12）。
                # 同一幅の柱と梁は、同じ種類の位置の順で梁より先の部材（直交する大梁など）も梁を切る（2026-11-21）
                same_type = rule == 'mlit_equal_width_column_beam_first'
                earlier = [(other, contact_shape(other)) for other in face["contacts"]
                           if other is not contact and other["contact_area"] > 1e-9
                           and cuts_partner(other, contact, same_type)]
                # 辺で触れるだけの相手は除かない（面積のある重なりだけ）
                earlier = [(other, region) for other, region in earlier
                           if region is not None and region.intersection(own).area > 1e-9]
                if earlier:
                    found[index] = (own.difference(unary_union([region for _, region in earlier])),
                                    [other.get("other_name") for other, _ in earlier])
            return found

        # 部材ごとに補正層を適用
        raw = {}
        bottom_raw = {}
        for (mid, _idx), f in faces.items():
            acc = raw.setdefault(mid, {
                "gross": 0.0, "deduction": 0.0, "faces": 0,
                "contacts": [], "unknown": 0,
            })
            acc["gross"] += f["face_area"]
            acc["faces"] += 1
            face_ded = 0.0
            deduction_rectangles = []
            deduction_polygons = []
            effective_connections = wall_slab_connections(f)
            insertion_partners = {item["b_id"] for item in f["insertion"]}
            for contact_index, c in enumerate(f["contacts"]):
                ca = c["contact_area"]
                if c.get("other_id") in insertion_partners:
                    # 差し込む側の面と、差し込まれる相手の接触は、相手の外形の中の範囲（下で面積によらず引く）に入る。
                    # ここでは引かずに、どの範囲に含めたかを根拠に残す（2026-11-14 v18）
                    acc["contacts"].append({
                        "other_type": c["other_type"],
                        "other_id": c.get("other_id"),
                        "other_name": c.get("other_name"),
                        "face_idx": _idx,
                        "contact_area": jis_round(ca, 3) if ca >= 0 else None,
                        "deducted": False,
                        "undetermined": False,
                        "method": c.get("method"),
                        "deduction_rule": "mlit_insertion_covered",
                        "contact_plane": f["contact_plane"],
                    })
                    continue
                if ca < 0:
                    # SFCGAL判定不能 → 控除しない（数量は多め＝施工者安全側）。
                    # **相手の符号ごと捨てない**（2026-08-03 段階3 是正）。
                    # 控除されていない＝数量が上振れしている側なので、控除された接触より
                    # 人が図面で確かめる必要が大きい。件数だけ出していた頃は、
                    # どの部材を見に行けばよいか画面から辿れなかった
                    acc["unknown"] += 1
                    acc["contacts"].append({
                        "other_type": c["other_type"],
                        "other_id": c.get("other_id"),
                        "other_name": c.get("other_name"),
                        "face_idx": _idx,
                        # None＝面積そのものが求まらなかった。0.0 を入れると
                        # 「接触面積 0」と読め、判定できなかった事実が消える
                        "contact_area": None,
                        "deducted": False,
                        "undetermined": True,
                        "method": c.get("method"),
                    })
                    continue
                if ca <= 1e-9 and not c.get("opening_void_area"):
                    continue
                rule = c.get("deduction_rule")
                group_area = wall_contact_groups.get((mid, f["contact_plane"], c["other_id"]))
                # 壁式構造の壁と床板の接続部は、相手を先に切った部材の接する所を除いた範囲（上の関数）
                connection = effective_connections.get(contact_index)
                measured_area = None
                if connection is not None:
                    measured_area = ca
                    ca = connection[0].area
                if (late_slab_ids and member_types.get(mid) == 'FGB'
                        and c.get("other_id") in late_slab_ids and rule != 'mlit_cut_face'):
                    # 案件の設定「土間が接する基礎梁の側面」＝引かない（後打ち・2026-11-24 問 C-008）。
                    # 端の面・1.0㎡ の判定によらず、土間が接する所は基礎梁の型枠に残す
                    rule = SLAB_AFTER_BEAM_RULE
                    deducted = False
                elif rule == 'mlit_stair_wall':
                    # 基準 (5)2)「階段スラブによる壁の型枠の欠除はないものとする」
                    deducted = False
                elif rule == 'mlit_cut_face':
                    deducted = True
                elif f["is_edge_face"]:
                    # 端の面の接している部分は接続部なので拾わない。1.0㎡ の判定は測る面の規則で、
                    # 端そのものは接していない部分だけが型枠になる
                    rule = 'mlit_edge_contact'
                    deducted = True
                elif rule == 'mlit_later_part':
                    deducted = False
                elif rule in ('mlit_beam_slab_first', 'mlit_equal_width_column_beam_first', *sq.WALL_SLAB_RULES,
                              'mlit_slab_on_beam_top'):
                    # 通則(2)2) の面積によらず「さきの部分」で引く接続部（梁と床板・同一幅の柱と梁等・
                    # 壁式構造の壁と床板）。床板の底に梁・基礎の天端が接する所も梁と床板（2026-11-14）
                    deducted = True
                else:
                    # STANDARD は A 式と同じ部材表示精度で境界を判定する。
                    # NET/DIFF の実接触と無条件控除の例外は丸めない。
                    # 差し込みの相手の外形の中の範囲は除いて判定する（群は除いた値・2026-11-21）
                    judged_area = group_area if group_area is not None else ca - c.get("inside_insertion_area", 0.0)
                    compared_area = jis_round(judged_area, 2) if mode == CalculationMode.STANDARD else ca
                    deducted = compared_area > contact_threshold
                acc["contacts"].append({
                    "other_type": c["other_type"],
                    "other_id": c.get("other_id"),
                    "other_name": c.get("other_name"),
                    # どの面での接触か（2026-08-03 段階3 是正）。1本の梁が同じ柱と
                    # 3面で接すると同じ符号が3行並ぶため、面の別が無いと
                    # 人には「理由なく重複している」ようにしか見えない
                    "face_idx": _idx,
                    "contact_area": jis_round(ca, 3),
                    "deducted": deducted,
                    "undetermined": False,
                    "method": c.get("method"),
                    "deduction_rule": rule,
                    "contact_group_area": jis_round(group_area, 3) if group_area is not None else None,
                    "contact_threshold_unit": "wall_plane_same_member" if group_area is not None else "face",
                    "contact_plane": f["contact_plane"],
                    **({"measured_contact_area": jis_round(measured_area, 3),
                        "excluded_earlier_parts": connection[1]} if connection is not None else {}),
                    # 相手の壁の開口の空きで除いた面積（接続の範囲は除いた後・2026-11-19）
                    **({"opening_void_area": jis_round(c["opening_void_area"], 3)}
                       if c.get("opening_void_area") else {}),
                    # 1.0㎡ の判定から除いた、差し込みの相手の外形の中の面積（2026-11-21）
                    **({"inside_insertion_area": jis_round(c["inside_insertion_area"], 3)}
                       if c.get("inside_insertion_area", 0.0) > 1e-9 else {}),
                    # 代わりの経路の印（床の外形の帯で測った接続だけに付ける・見張りが数える）
                    **({"outline_band": True} if c.get("outline_band") else {}),
                    # 読取の誤差のすき間（2mm 以下）を接続とみなした印（すき間の mm・見張りが数える・2026-11-13）
                    **({"gap_mm": round(c["gap"] * 1000, 1)}
                       if c.get("gap") is not None and c["gap"] > CONTACT_PROBE_M else {}),
                })
                if deducted and connection is not None:
                    # 範囲は面の平面の 2 次元座標。下の重なりの判定にもこの範囲を使う
                    face_ded += ca
                    deduction_polygons.append(connection[0])
                elif deducted:
                    face_ded += ca
                    if (mode == CalculationMode.STANDARD or f["is_planar_wall_face"]) and c.get("polygon") is not None:
                        polygon = c["polygon"]
                        deduction_polygons.append(shape(json.loads(polygon) if isinstance(polygon, str) else polygon))
                    elif c.get("rectangle") is not None:
                        deduction_rectangles.append(c["rectangle"])
            # 差し込み（v18）: 差し込む側の面のうち相手の元の外形の中の範囲は数えない（基準の内法・相手との接続の中）。
            # 面積によらず引き、範囲は下の和集合に入れてほかの控除との重なりを 1 回にする
            for item in f["insertion"]:
                face_ded += item["area"]
                deduction_polygons.append(item["shape"])
                acc["insertion_inside"] = acc.get("insertion_inside", 0.0) + item["area"]
                acc["contacts"].append({
                    "other_type": item["b_type"],
                    "other_id": item["b_id"],
                    "other_name": item["b_name"],
                    "face_idx": _idx,
                    "contact_area": jis_round(item["area"], 3),
                    "deducted": True,
                    "undetermined": False,
                    "method": "insertion",
                    "deduction_rule": "mlit_insertion_inside",
                    "contact_plane": f["contact_plane"],
                })
            # 床の帯（多角形）と他の部材（長方形）が同じ面で重なる時も、重なりは 1 回だけ引く。
            # どちらも面の平面の同じ 2 次元座標で持っている
            if deduction_polygons or (mode == CalculationMode.STANDARD and deduction_rectangles):
                shapes = list(deduction_polygons)
                if mode == CalculationMode.STANDARD:
                    shapes += [box(x0, y0, x1, y1) for x0, y0, x1, y1 in deduction_rectangles]
                overlap = max(sum(item.area for item in shapes) - unary_union(shapes).area, 0.0)
                face_ded -= overlap
                acc["overlap_removed_amount"] = acc.get("overlap_removed_amount", 0.0) + overlap
            if mid in column_zones and f["face_kind"] == "side":
                SpatialCalculationServiceV2._split_column_face(
                    acc, column_zones[mid], f, deduction_polygons, deduction_rectangles)
            # 同一面で複数控除が重なっても面の面積を超えて控除しない。
            # クランプが効くと「画面の控除行を足した値 > 接続部控除」になるため、
            # 起きた事実を根拠に残す（audit_service が内訳の整合チェックに使う）
            if face_ded > f["face_area"] + 1e-9:
                acc["clamped_faces"] = acc.get("clamped_faces", 0) + 1
                acc["clamped_amount"] = (acc.get("clamped_amount", 0.0)
                                         + face_ded - f["face_area"])
            acc["deduction"] += min(face_ded, f["face_area"])
            if f["face_kind"] == "bottom":
                bottom_acc = bottom_raw.setdefault(mid, {"gross": 0.0, "contact": 0.0, "unknown": False})
                bottom_acc["gross"] += f["face_area"]
                bottom_acc["contact"] += min(face_ded, f["face_area"])
                # 差し込みの相手との接触は、面積が解けなくても相手の中の範囲（SQL の箱）で引くので判定不能にしない
                # （側面の acc["unknown"] と同じ・2026-11-14 レビュー）
                bottom_acc["unknown"] |= any(c["contact_area"] < 0 and c.get("other_id") not in insertion_partners
                                             for c in f["contacts"])

        # 差し込み（v18・2026-11-14）: 差し込まれる側（後の部材）の面の切り欠き。立体は差し込む部材に切られて面が欠けて
        # いるので、元の面として面合計に戻し、取り合い（相手ごと・面ごとの切り欠きの面積）が 1.0㎡ を超える時だけ
        # 接続として引く（通則(2)2) の後段「1.0㎡ 以下の箇所の型枠の欠除はない」・手計算の notch と同じ）。
        # 切り欠きの奥の面（切られてできた面）は今までどおり接続部として拾わない
        if standard:
            notch_rows = (await db.execute(sq.INSERTION_NOTCHES, {
                "project_id": str(project_id),
                "include_mlit_contacts": True,
                "cross_floor": options["cross_floor"],
                "wall_structure": options["wall_structure"],
                "column_through": options["column_through"],
                "ns_first": options["ns_first"],
            })).all()
            for row in notch_rows:
                notch = float(row.area or 0.0)
                # 差し込む壁 a・差し込まれる壁 b の開口の空き（下限を超える開口）では、a は b の面を切っていない
                # （a が無いか、b の面が無い）。範囲から除いてから戻す・判定する（手計算の notch と同じ・v22）
                notch_void = notch_without_opening_voids(row, wall_voids)
                notch -= notch_void
                if notch <= 1e-9:
                    continue
                notch_deducted = jis_round(notch, 2) > contact_threshold
                acc = raw.setdefault(row.b_id, {
                    "gross": 0.0, "deduction": 0.0, "faces": 0,
                    "contacts": [], "unknown": 0,
                })
                acc["gross"] += notch
                acc["insertion_notch"] = acc.get("insertion_notch", 0.0) + notch
                if notch_deducted:
                    acc["deduction"] += notch
                acc["contacts"].append({
                    "other_type": row.a_type,
                    "other_id": str(row.a_id),
                    "other_name": row.a_name,
                    "face_idx": None,
                    "contact_area": jis_round(notch, 3),
                    "deducted": notch_deducted,
                    "undetermined": False,
                    "method": "insertion",
                    "deduction_rule": "mlit_insertion_notch",
                    "contact_plane": row.plane_key,
                    **({"opening_void_area": jis_round(notch_void, 3)} if notch_void > 1e-9 else {}),
                })
                if row.plane_key == "z:min":
                    bottom_acc = bottom_raw.setdefault(row.b_id, {"gross": 0.0, "contact": 0.0, "unknown": False})
                    bottom_acc["gross"] += notch
                    if notch_deducted:
                        bottom_acc["contact"] += notch

        # 小開口の加算戻し（壁のみ。SELECT_WALL_OPENINGS 側で WAL に限定済み）
        opn_map = {}
        if opening_threshold > 0:
            try:
                opn_rows = (await db.execute(sq.SELECT_WALL_OPENINGS, {
                    "project_id": str(project_id),
                    "threshold": opening_threshold,
                })).all()
                opn_map = {str(r[0]): float(r[1]) * 2.0 for r in opn_rows}
            except Exception as e:
                logger.warning(f"小開口の加算戻しをスキップ: {e}")
                opn_map = {}

        # スラブ開口の算術控除（幾何側はスラブ開口を減算していないため、
        # 閾値超の開口のみ底面1面分を控除する。NET モードは threshold=0 で全控除）
        slab_opn_map = {}
        slab_openings_available = True
        try:
            slab_opn_rows = (await db.execute(sq.SELECT_SLAB_OPENINGS, {
                "project_id": str(project_id),
                "threshold": opening_threshold,
            })).all()
            slab_opn_map = {str(r[0]): float(r[1]) for r in slab_opn_rows}
        except Exception as e:
            logger.warning(f"スラブ開口控除をスキップ: {e}")
            slab_opn_map = {}
            slab_openings_available = False

        # 底面除外で面が1つも残らなかった部材（例: 底面 exclude の耐圧盤）も
        # B=0 を明示的に書く。raw に居ないと area_map から落ち、
        # 旧 formwork_area_sfcgal が無言残置されて採用され続ける（1b の0確定は
        # 減算消滅＝空ジオメトリしか拾わない）。旧値が NULL の部材は A式=0 と合わさって
        # FLAG_UNQUANTIFIABLE が「計算不可」を誤って立てる（人が選んだ0は計算済みの0）
        for mid in bottom_excluded_members.keys() | opening_reveal_excluded_members.keys() | slab_members_seen:
            raw.setdefault(mid, {
                "gross": 0.0, "deduction": 0.0, "faces": 0,
                "contacts": [], "unknown": 0,
            })

        # 傾斜上面の型枠（勾配 n/10 超・ハンチ・2026-08-12）。
        #
        # ⚠ A式（estimation_service）と **同時に** 足すこと。片方だけ増やすと、
        #   採用値が部材型によってどちらの系統を通るかで食い違い、
        #   どちらが正なのか誰にも分からなくなる（OPENING_AWARE_TYPES と同じ理由）。
        #
        # なぜ幾何から出さないか: 本製品の部材は直方体で持っており、ハンチや勾配は
        # その直方体に入っていない＝面接触の計算では原理的に見えない。
        # 人が入力した値を、判定規則（slope_formwork が唯一の情報源）に通して足す。
        slope_area_map: dict = {}
        try:
            _slope_rows = (await db.execute(text("""
                SELECT m.id, m.type, m.width, m.height, m.depth, m.properties,
                       p.settings
                FROM members m
                JOIN floors f ON m.floor_id = f.id
                JOIN projects p ON f.project_id = p.id
                WHERE f.project_id = CAST(:pid AS uuid)
                  AND COALESCE(m.is_deleted, false) = false
                  AND m.type = ANY(:types)
            """), {"pid": str(project_id), "types": list(SLOPE_AWARE_TYPES)})).fetchall()
            for _r in _slope_rows:
                _n = resolve_slope_n(_r.settings)
                _a, _ = slope_top_area(
                    _r.type, _r.properties,
                    float(_r.width or 0), float(_r.height or 0), float(_r.depth or 0),
                    _n)
                if _a > 0:
                    slope_area_map[_r.id] = _a
        except Exception as e:
            # 黙って 0 にしない。傾斜が計上されないまま数量が出るのが最悪
            logger.warning(f"傾斜上面型枠の加算をスキップ: {e}")
            slope_area_map = {}

        # 階の中間にある壁付きの梁の上面の型枠（通則(2)5)・2026-11-28）。面の計算は上面を数えないので、傾斜上面と同じく
        # 足す面として、積算式 A と同じ 1 つの関数（wall_carried_beam_top）の値を足す
        wall_top_map = await load_wall_carried_beam_tops(db, project_id)

        area_map = {}
        breakdown = {}
        for mid, acc in raw.items():
            addback = opn_map.get(str(mid), 0.0)
            # スラブ開口控除は「開口控除前の残面積」を超えない範囲に制限（net≥0 を保証）。
            # gross のみでクランプすると接続部控除との合算で net<0 → 下の net>0 フィルタで
            # 部材が無言で脱落し、古い formwork_area_sfcgal が採用値に残存する（敵対レビュー指摘）
            remaining = max(acc["gross"] - acc["deduction"] + addback, 0.0)
            slab_opn = min(slab_opn_map.get(str(mid), 0.0), remaining)
            # 傾斜上面は「面接触で削られる面」ではなく **足す面**。
            # 控除・クランプの後に足す（控除の対象にすると、接続部が
            # 傾斜面を食ったことになり実態と合わない）
            slope_add = slope_area_map.get(mid, 0.0)
            wall_top_add = wall_top_map.get(str(mid), (0.0, []))[0]
            net = acc["gross"] - acc["deduction"] + addback - slab_opn + slope_add + wall_top_add
            # スラブ開口を控除した部材は net=0 でも必ず書き込む（0 = 開口が計上面を
            # 食い尽くした正当な値。脱落させると開口控除前の旧値が無言で残る）。
            # 底面除外（耐圧盤指定）の部材も同じ理由で net=0 を必ず書き込む
            if (net > 0.0 or acc["deduction"] > 0.0 or slab_opn > 0.0
                    or mid in bottom_excluded_members or mid in opening_reveal_excluded_members
                    or mid in slab_members_seen):
                net = max(net, 0.0)
                area_map[mid] = jis_round(net, 2)
                breakdown[str(mid)] = {
                    "member_type": member_types.get(mid),
                    "face_count": acc["faces"],
                    "face_measurement": "coplanar_wall_region" if mid in planar_wall_members else "mesh_faces",
                    "gross_faces_area": jis_round(acc["gross"], 2),
                    "contact_deduction": jis_round(acc["deduction"], 2),
                    "small_opening_addback": jis_round(addback, 2),
                    "opening_reveal_excluded_area": jis_round(
                        opening_reveal_excluded_members.get(mid, 0.0), 2),
                    # 面合計に含めた、柱・壁との取り合い（1 か所 1.0㎡ 以下・通則(2)2)）
                    "slab_opening_deduction": jis_round(slab_opn, 2),
                    # 傾斜上面（勾配 n/10 超・ハンチ）。0 でも欄を出す
                    # ＝「足されていない」ことが検算で見える
                    "slope_top_addition": jis_round(slope_add, 2),
                    # 階の中間にある壁付きの梁の上面（通則(2)5)）。梁だけ欄を出す（0 でも＝足していないことが見える）
                    **({"wall_carried_top_addition": jis_round(wall_top_add, 2),
                        "wall_carried_top_reasons": wall_top_map.get(str(mid), (0.0, []))[1]}
                       if member_types.get(mid) in WALL_CARRIED_BEAM_TYPES else {}),
                    "contacts": acc["contacts"],
                    "undetermined_contacts": acc["unknown"],
                    # 面積上限クランプが効いた面の数と、切り捨てた量（2026-08-03 段階3 是正）。
                    # 効くと「控除行の合計 > 接続部控除」になり、人が足すと合わない表になる。
                    # 起きた事実を残さないと audit_service が黙って食い違いを表示する
                    "clamped_faces": acc.get("clamped_faces", 0),
                    "clamped_amount": jis_round(acc.get("clamped_amount", 0.0), 3),
                    "overlap_removed_amount": jis_round(acc.get("overlap_removed_amount", 0.0), 3),
                    # 差し込み（v18）: 相手の外形の中で数えなかった面と、面合計に戻した切り欠き（1.0㎡ 超は控除に入る）
                    "insertion_inside_not_counted": jis_round(acc.get("insertion_inside", 0.0), 3),
                    "insertion_notch_restored": jis_round(acc.get("insertion_notch", 0.0), 3),
                    # 最下階の柱の延びた分・基礎柱の分の側面の型枠（基準の区分の名前で・合計の内数・2026-11-14）
                    **({"column_zones": {
                        name: {"area_m2": jis_round(max(z["gross"] - z["deduction"], 0.0), 2),
                               "gross_m2": jis_round(z["gross"], 2), "deduction_m2": jis_round(z["deduction"], 2),
                               "z_from": round(z["z0"], 4), "z_to": round(z["z1"], 4)}
                        for name, z in acc["column_zones"].items()}} if acc.get("column_zones") else {}),
                    "mode": mode.value,
                    "contact_threshold": contact_threshold,
                    # この計算で使った積算の設定（構造の種類・同じ種類の順序・基礎梁と柱・別の階）。
                    # 根拠を読む人が、どの扱いで出た数量かを部材ごとに確かめられるようにする
                    "calculation_options": dict(calculation_options),
                    # 代わりの経路の印の版（見張りの段 3・2026-11-12）。この版から、床の外形の帯で測った接続に
                    # "outline_band" の印が付く。印の版の無い根拠は、印を付ける前の計算（見張りは数えない）
                    "marks_version": REASON_MARKS_VERSION,
                }
                bottom_acc = bottom_raw.get(mid, {"gross": 0.0, "contact": 0.0, "unknown": False})
                bottom_issue = (
                    "UNDETERMINED_CONTACT" if bottom_acc["unknown"] else
                    "OPENING_CALCULATION_FAILED" if not slab_openings_available and member_types.get(mid) in ('SLB', 'SLA') else None)
                breakdown[str(mid)]["bottom_formwork"] = bottom_formwork(
                    'geometry_b', bottom_acc["gross"], contact=bottom_acc["contact"],
                    opening=slab_opn_map.get(str(mid), 0.0),
                    excluded=bottom_excluded_members.get(mid, 0.0),
                    reason=(('FOUNDATION_BEAM_BOTTOM_NOT_COUNTED' if member_types.get(mid) == 'FGB'
                             else 'BOTTOM_FACE_EXCLUDED') if mid in bottom_excluded_members else
                            'NO_BOTTOM_IN_GEOMETRY' if member_types.get(mid) not in ('GIR', 'BEM', 'SLA', 'SLB', 'FGB') else None),
                    unavailable=bottom_issue,
                )
                if slab_opn > breakdown[str(mid)]["bottom_formwork"]["opening_deduction_m2"] + 1e-8:
                    breakdown[str(mid)]["bottom_formwork"]["reason_codes"].append('OPENING_EXCEEDS_BOTTOM')
                # 底面を拾わなかった部材は、除外した面積を根拠に残す。
                # 残さないと「面合計 0」だけが出て、人が検算するとき
                # 「なぜ0なのか」を図面と突き合わせられない
                if mid in bottom_excluded_members:
                    breakdown[str(mid)]["bottom_excluded_area"] = jis_round(
                        bottom_excluded_members[mid], 2)

        logger.debug(f"compute_formwork_breakdown final: {len(area_map)} members with area")
        return area_map, breakdown

    @staticmethod
    async def compute_formwork_areas(
        db: AsyncSession,
        project_id: UUID,
        mode: CalculationMode = CalculationMode.STANDARD
    ) -> dict:
        """後方互換ラッパー: 面積マップのみ返す（実体は compute_formwork_breakdown）"""
        area_map, _ = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            db, project_id, mode
        )
        return area_map


    @staticmethod
    async def calculate_formwork_areas(
        db: AsyncSession,
        project_id: UUID,
        mode: CalculationMode = CalculationMode.STANDARD,
        on_floor_progress=None,
    ) -> dict:
        """
        型枠面積を計算し、DBに保存する。
        計算できなかった部材には needs_review フラグを立てる。

        on_floor_progress: 面接触の取得を階ごとに進めるたびに呼ばれる任意のコールバック
        （進捗の階単位報告・compute_formwork_breakdown を参照）

        Returns: dict with 'calculated', 'needs_review', 'total' counts
        """
        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            db, project_id, mode, on_floor_progress=on_floor_progress
        )
        # 立体計算できなかった部材（減算後の立体が無い）には、幾何の数量を書かない（2026-11-11）。
        # 面の取得は元の立体で代用されるので area_map には載るが、それは減算前の面積で、数量ではない。
        # ほかの部材の控除は、この部材の元の立体を相手に計算済み（面の SQL は相手の solid_geometry を使う）
        failed_ids = [row.id for row in (await db.execute(
            sq.LIST_GEOMETRY_FAILED_MEMBERS, {"project_id": str(project_id)})).all()]
        for failed_id in failed_ids:
            area_map.pop(failed_id, None)
            breakdown.pop(str(failed_id), None)

        if mode == CalculationMode.STANDARD:
            # この計算で使った積算の設定（根拠の文と、面の残らない部材の根拠に残す）
            settings = await SpatialCalculationServiceV2.project_settings(db, project_id)
            wall_structure = geometry_option_params(settings)["wall_structure"]
            calculation_options = resolve_calculation_options(settings)
            # 0. B系統(formwork_b)の既存根拠を冪等削除（A系統 'formwork' の根拠は消さない）
            volume_rows = (await db.execute(text("""
                SELECT member_id,input_values FROM calculation_reasons
                WHERE project_id=:pid AND calculation_type='geometry_volume_before_openings'
            """),{"pid":project_id})).all()
            volume_by_member = {str(r.member_id):r.input_values for r in volume_rows}
            try:
                await db.execute(text("""
                    DELETE FROM calculation_reasons
                    WHERE project_id = CAST(:pid AS uuid)
                      AND calculation_type = 'formwork_b'
                      AND member_id IN (SELECT id FROM members WHERE
                          COALESCE(is_locked, false) = false
                          AND COALESCE(is_locked_by_approval, false) = false)
                """), {"pid": str(project_id)})
            except Exception:
                pass

            # 1. 計算成功した部材を保存 + 計算根拠ログ（面単位の判定内訳つき）
            reason_rows = []
            for mid, area in area_map.items():
                await db.execute(sq.UPDATE_FORMWORK_RESULT, {"a": area, "m": str(mid)})
                bd = breakdown.get(str(mid), {})
                bd.update(volume_by_member.get(str(mid), {}))
                contact_notes = []
                for c in bd.get("contacts", []):
                    rule = c.get("deduction_rule")
                    if c.get("undetermined"):
                        mark = "判定不能・控除なし"
                    elif rule == 'mlit_stair_wall':
                        mark = "控除なし(階段スラブによる壁の欠除なし)"
                    elif rule == SLAB_AFTER_BEAM_RULE:
                        mark = "控除なし(土間は基礎梁の後打ち・案件の設定)"
                    elif rule == 'mlit_small_connection_kept':
                        mark = "控除なし(≤1.0㎡・底面に含める)"
                    elif rule == 'mlit_cut_face':
                        mark = "切られてできた面は接続部なので拾わない"
                    elif rule == 'mlit_edge_contact':
                        mark = "端の接続部は拾わない"
                    elif rule == 'mlit_later_part':
                        mark = "控除なし(先側で控除)"
                    elif rule in ('mlit_beam_slab_first', 'mlit_equal_width_column_beam_first'):
                        mark = "先側で控除(1㎡免除の対象外)"
                    elif rule == 'mlit_slab_on_beam_top':
                        mark = "梁・基礎の天端に載る床板の底(面積によらず控除・1㎡免除の対象外)"
                    elif rule == 'mlit_insertion_inside':
                        mark = "差し込み: 相手の外形の中の面は数えない(基準の内法・面積によらず)"
                    elif rule == 'mlit_insertion_covered':
                        mark = "差し込み: 相手の外形の中の範囲に含めた(二重に引かない)"
                    elif rule == 'mlit_insertion_notch':
                        mark = ("差し込みの取り合い(切り欠き) 1.0㎡ 超→控除" if c["deducted"]
                                else "差し込みの取り合い(切り欠き) 1.0㎡ 以下→面に戻した(欠除なし)")
                    elif rule == 'mlit_wall_slab_first':
                        mark = "壁式構造の壁と床板・先側で控除(1㎡免除の対象外)"
                    elif rule == 'mlit_wall_slab_inner':
                        mark = "壁式構造の床板は壁の内法・控除(1㎡免除の対象外)"
                    else:
                        mark = "控除" if c["deducted"] else "控除なし(≤1.0㎡)"
                    # 読取の誤差のすき間を接続とみなした接続は、すき間の幅を添える（人が図面で確かめられるように・2026-11-13）
                    gap_note = f"（すき間 {c['gap_mm']}mm を接続とみなした）" if c.get("gap_mm") else ""
                    contact_notes.append(f"{c['other_type']}接触 {c['contact_area']}㎡{gap_note}→{mark}")
                note = "、".join(contact_notes) if contact_notes else "対象部材との接触なし"
                if bd.get("overlap_removed_amount"):
                    note += f"、重複接触 {bd['overlap_removed_amount']}㎡ は一度だけ控除"
                if bd.get("undetermined_contacts"):
                    note += f"、判定不能{bd['undetermined_contacts']}件は控除せず計上(安全側)"
                if bd.get("bottom_excluded_area"):
                    note += ((f"、基礎梁の底面 {bd['bottom_excluded_area']}㎡ は基準により拾わない"
                              "（必要な部材は底面型枠を「計上する」に指定）")
                             if bd.get("member_type") == 'FGB' else
                             (f"、耐圧盤指定: 底面 {bd['bottom_excluded_area']}㎡ は"
                              f"型枠不要（捨てコン直打ち）のため除外"))
                if bd.get("opening_reveal_excluded_area"):
                    note += (f"、開口見込 {bd['opening_reveal_excluded_area']}㎡ は"
                             "基準により面合計から除外")
                slab_opn_part = (
                    f" − スラブ開口控除 {bd.get('slab_opening_deduction', 0)}"
                    if bd.get("slab_opening_deduction") else ""
                )
                reasoning = (
                    f"型枠面積 {jis_round(area, 2)} m² ＝ 面合計 {bd.get('gross_faces_area', 0)}"
                    f" − 接続部控除 {bd.get('contact_deduction', 0)}"
                    f" ＋ 小開口戻し {bd.get('small_opening_addback', 0)}"
                    f"{slab_opn_part}"
                    + (f" ＋ 階の中間にある壁付きの梁の上面 {bd['wall_carried_top_addition']}（通則(2)5)）"
                       if bd.get("wall_carried_top_addition") else "")
                    + f"（{bd.get('face_count', 0)}面・{note}）"
                )
                reason_rows.append({
                    "project_id": str(project_id),
                    "member_id": str(mid),
                    "calculation_type": "formwork_b",
                    "rule_applied": "3D幾何接触×積算基準補正層(梁床板・同幅柱梁は先側控除・その他接続1.0㎡以下控除なし・床板は底面のみ・端は接続部を除く・小開口補正"
                                    + ("・壁式構造の壁と床板は先側控除" if wall_structure else "") + ")",
                    "input_values": json.dumps(bd, ensure_ascii=False),
                    "output_value": area,
                    "reasoning": reasoning[:500],
                })
            # バッチ INSERT で計算根拠ログを保存
            if reason_rows:
                for row in reason_rows:
                    try:
                        await db.execute(text("""
                            INSERT INTO calculation_reasons
                            (id, project_id, member_id, calculation_type, rule_applied,
                             input_values, output_value, reasoning)
                            SELECT gen_random_uuid(), CAST(:project_id AS uuid), CAST(:member_id AS uuid),
                             :calculation_type, :rule_applied, CAST(:input_values AS jsonb),
                             :output_value, :reasoning
                            FROM members m JOIN floors f ON m.floor_id = f.id
                            WHERE m.id = CAST(:member_id AS uuid)
                              AND f.project_id = CAST(:project_id AS uuid)
                              AND COALESCE(m.is_locked, false) = false
                              AND COALESCE(m.is_locked_by_approval, false) = false
                        """), row)
                    except Exception:
                        # 注意（2026-11-15 壁打ちの b3）: 保存点が無いので、根拠の行の書込みが DB で失敗すると取引ごと止まり、
                        # 次の文で段全体が失敗して別の経路（照合つき）でやり直す。ここで握りつぶしても計算は続けられない
                        # （保存点で包む形は第 2 版の一覧）
                        pass

            # 1b. 完全消滅部材（減算で体積ゼロ＝空ジオメトリ）の型枠を 0 に確定する。
            await db.execute(text(f"""
                INSERT INTO calculation_reasons
                    (id, project_id, member_id, calculation_type, rule_applied,
                     input_values, output_value, reasoning)
                SELECT gen_random_uuid(), f.project_id, m.id, 'formwork_b',
                       '減算による完全消滅',
                       jsonb_build_object('member_type', m.type, 'face_count', 0,
                           'gross_faces_area', 0, 'contact_deduction', 0,
                           'bottom_formwork', CAST(:bottom AS jsonb),
                           'calculation_options', CAST(:options AS jsonb))
                           || COALESCE((SELECT r.input_values FROM calculation_reasons r
                               WHERE r.project_id=f.project_id AND r.member_id=m.id
                                 AND r.calculation_type='geometry_volume_before_openings' LIMIT 1),'{{}}'::jsonb),
                       0, '部材・開口の減算後の形状が空のため型枠面積0㎡'
                FROM members m JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = CAST(:pid AS uuid)
                  AND {sq.MEMBER_WRITABLE_PREDICATE_M}
                  AND COALESCE(m.is_deleted, false) = false
                  AND m.net_geometry IS NOT NULL AND ST_IsEmpty(m.net_geometry)
            """), {"pid": str(project_id), "bottom": json.dumps(
                bottom_formwork('geometry_b', reason='FULLY_CONSUMED'), ensure_ascii=False),
                # この計算で使った積算の設定（面の残る部材の根拠と同じ値）
                "options": json.dumps(calculation_options, ensure_ascii=False)})
            # Only this run's successful members (including genuine empty solids)
            # clear an old failure. Unquantifiable members retain their error.
            await db.execute(text("""
                DELETE FROM calculation_reasons r USING members m,floors f
                WHERE r.member_id=m.id AND m.floor_id=f.id AND f.project_id=:pid
                  AND r.project_id=f.project_id AND r.calculation_type='formwork_b_error'
                  AND COALESCE(m.is_locked,false)=false AND COALESCE(m.is_locked_by_approval,false)=false
                  AND (m.id=ANY(:calculated_ids) OR (m.net_geometry IS NOT NULL AND ST_IsEmpty(m.net_geometry)))
            """),{"pid":project_id,"calculated_ids":list(area_map)})

            # 空ジオメトリの下面も、未計算と区別できる0の根拠を残す。
            # 面が出ないため area_map に載らず、旧値が無言残置されて採用され続ける
            # （2026-07-31 敵対レビュー確定）。0 は減算後の空形状という根拠のある値。
            await db.execute(text(f"""
                UPDATE members m SET formwork_area_sfcgal = 0
                FROM floors f
                WHERE m.floor_id = f.id AND f.project_id = CAST(:pid AS uuid)
                  AND {sq.MEMBER_WRITABLE_PREDICATE_M}
                  AND COALESCE(m.is_deleted, false) = false
                  AND m.net_geometry IS NOT NULL AND ST_IsEmpty(m.net_geometry)
            """), {"pid": str(project_id)})

            # 2. 計算できなかった部材にフラグを立てる（NULLのみ。0は全面接触として容認）
            await db.execute(sq.FLAG_UNQUANTIFIABLE_MEMBERS, {"pid": str(project_id)})
            if failed_ids:
                # 立体計算できなかった部材は、数量の列を触らずに要レビューにする（理由を読取確認・部材表に出す）
                await db.execute(sq.FLAG_GEOMETRY_FAILED_MEMBERS, {
                    "pid": str(project_id), "member_ids": failed_ids,
                    "reason": sq.GEOMETRY_FAILED_REVIEW_REASON})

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
    async def _ensure_diff_functions(db: AsyncSession) -> None:
        """差分用の一時関数が今の接続に無ければ作る。

        一時関数は接続ごとの存在で、セッションは commit のたびに接続をプールへ返す。
        プールに複数の接続があると commit の後は別の接続になりうるので、使う取引の中で確かめる。
        """
        exists = (await db.execute(text(
            "SELECT to_regproc('pg_temp.iterative_3d_diff')"
        ))).scalar()
        if exists is not None:
            return
        await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
        await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
        await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_AXIS_BOX_DIFF_FUNC)
        await db.execute(sq.CREATE_ITERATIVE_3D_DIFF_FUNC)
        await db.execute(sq.CREATE_WALL_CUT_PARTS_FUNC)

    @staticmethod
    async def _refresh_is_superseded(db: AsyncSession, project_id: UUID, task_name: str) -> bool:
        """再計算が待機中・走行中か、再計算が編集を取り込み済みなら True。"""
        return bool((await db.execute(
            sq.REFRESH_IS_SUPERSEDED, {"calc_task_name": task_name, "pid": str(project_id)},
        )).scalar())

    @staticmethod
    async def refresh_cluster_geometry(
        db: AsyncSession, project_id: UUID, member_ids: set[UUID] | list[UUID],
    ) -> dict:
        """編集した部材とその周囲の形状だけを、入力から作り直す。

        数量列（formwork_area_sfcgal 等）と calculation_reasons は書かない。
        ここで作るのは 3D 表示と次回再計算の下準備だけで、数量の正は積算実行だけである。
        calculation_stale_at にも触らないので、成功しても確定扱いにならない。

        案件の再計算が待機中か走行中になったら、残りをやめて戻る。再計算は全部材の
        solid_geometry と net_geometry を作り直すので、途中でやめても残らない。
        要再計算の印が無い時（再計算が編集を取り込み済み）も同じようにやめる。
        確認は書き込みの前と部材ごとに行い、INIT と差分の文自身にも同じ条件を入れる。
        """
        started = time.time()
        calc_task_name = f"Calculate Quantities for Project {project_id}"

        def stopped(stage: str) -> dict:
            logger.info(
                "再計算と重なる、または取り込み済みなので裏の形状更新をやめる project=%s stage=%s",
                project_id, stage,
            )
            return {"status": "stopped_for_calculation", "stage": stage}

        rows = (await db.execute(text("""
            SELECT m.id, m.floor_id FROM members m
            JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = :pid AND m.id = ANY(:ids)
              AND COALESCE(m.is_deleted, false) = false
        """), {"pid": str(project_id), "ids": [str(i) for i in member_ids]})).all()
        if not rows:
            return {"status": "skipped", "affected_count": 0}

        # 減算の相手の範囲（区分の順序・同じ種類の順序・別の階）は全件の計算と同じ案件の設定に従う
        settings = await SpatialCalculationServiceV2.project_settings(db, project_id)
        options = _cut_options(settings)
        prior_victims: set[UUID] = set()
        for member_id, _floor_id in rows:
            prior_victims.update(r[0] for r in (await db.execute(
                sq.IDENTIFY_VICTIM_MEMBERS,
                {"mid": str(member_id), "cross_floor": options["cross_floor"]}
            )).all())

        if await SpatialCalculationServiceV2._refresh_is_superseded(db, project_id, calc_task_name):
            return stopped("solid")

        await db.execute(sq.INVALIDATE_INCOMPLETE_SOLIDS, {"project_id": project_id})
        for member_id, _ in rows:
            await db.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS, {"mid": str(member_id)})
        await db.commit()

        affected = {member_id for member_id, _ in rows} | prior_victims
        for member_id, _floor_id in rows:
            affected.update(r[0] for r in (await db.execute(
                sq.IDENTIFY_VICTIM_MEMBERS,
                {"mid": str(member_id), "cross_floor": options["cross_floor"]}
            )).all())

        # 確認と書き込みの間に再計算が始まっても、文の中の条件で書かれない
        await db.execute(sq.INIT_NET_GEOMETRY_FOR_CLUSTER, {
            "ids": [str(i) for i in affected],
            "calc_task_name": calc_task_name, "pid": str(project_id),
        })
        await db.commit()

        masters_of = dict(sq.build_priority_chain(settings))
        # 減算の相手は順序の区分で選ぶ（底盤の印の床板は BSE・2026-11-12。全件の計算と同じ）
        targets = (await db.execute(text(f"""
            SELECT id, {sq.member_order_kind_sql("members")} AS kind FROM members
            WHERE id = ANY(:ids) AND COALESCE(is_deleted, false) = false
              AND solid_geometry IS NOT NULL
        """), {"ids": [str(i) for i in affected]})).all()
        failed = 0
        for target_id, target_type in targets:
            masters = masters_of.get((target_type or "OTH").upper())
            if not masters:
                continue
            if await SpatialCalculationServiceV2._refresh_is_superseded(db, project_id, calc_task_name):
                return stopped("diff")
            sub_ids = [r[0] for r in (await db.execute(
                sq.FIND_CLUSTER_SUBTRAHEND_IDS,
                {"tid": str(target_id), "types": masters, **options}
            )).all()]
            if sub_ids:
                await SpatialCalculationServiceV2._ensure_diff_functions(db)
                try:
                    async with db.begin_nested():
                        # 減算失敗のたびに全形状を出す NOTICE を抑える（数値に影響しない）
                        await db.execute(text("SET LOCAL client_min_messages = WARNING"))
                        await db.execute(sq.DIFF_CLUSTER_MEMBER, {
                            "tid": str(target_id), "s_ids": sub_ids, **options,
                            "calc_task_name": calc_task_name, "pid": str(project_id),
                        })
                except Exception as exc:
                    # 面積に効かず、次回再計算で作り直されるので次の部材へ進む
                    failed += 1
                    logger.warning("裏の形状差分に失敗 member=%s: %s", target_id, exc)
            # 部材ごとに確定し、行ロックを持ち続けて利用者の保存を止めない
            await db.commit()

        return {
            "status": "success",
            "affected_count": len(affected),
            "failed_count": failed,
            "execution_time_ms": int((time.time() - started) * 1000),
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

        # 記号 FS・耐圧スラブの床板に底盤の既定を当てる（決定 27・板 T-D0）。形を作る前に（区分の順序が変わる）。
        # 取引は呼び手（取込）のもの。ここでは flush だけ
        from src.services.base_slab_defaults import apply_base_slab_defaults

        await apply_base_slab_defaults(db, project_id)

        # 図ごとの読みの壁の厚さを、取込の値が無い・既定の壁へ渡し、違う壁を確かめに回す（板 T-M0・ER-DRW-44）。
        # 形を作る前に（厚さの箱が変わる）。取引は呼び手のもの。ここでは flush だけ
        from src.services.figure_value_fill import apply_figure_values

        await apply_figure_values(db, project_id)

        # await SpatialCalculationServiceV2.apply_auto_healing(db, project_id)

        # 取込は新規部材だけを座標解決済み。通常再計算で相対座標を再適用すると、
        # 人が修正した既存位置を戻してしまうため、保存された位置から形状を作る。
        from src.services.coordinate_resolver_service import CoordinateResolverService

        if on_progress:
            await on_progress(10, "3D形状を再生成中...")
        await SpatialCalculationServiceV2.refresh_derived_polygons_for_algorithm(db, project_id)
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

        v_res = await SpatialCalculationServiceV2.verify_or_record_failure(db, project_id)

        if on_progress:
            await on_progress(90, "型枠面積を計算中（ルール9.1）...")
        f_count = await SpatialCalculationServiceV2.calculate_formwork_areas(
            db, project_id
        )

        # Audit Caching: 計算完了後にハッシュを更新
        # 次回計算時にハッシュ比較でスキップ可能にする。
        # ハッシュのversion・材料・順序は src.db.geometry_hash に一本化する
        # （同じ式をここに複製すると、材料を足した時に片方だけ古くなって
        #   「更新した材料で判定 / 別の材料で保存」というズレが静かに起きる）
        await db.execute(sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project_id)})
        failed_members = await SpatialCalculationServiceV2.geometry_failed_members(db, project_id)
        await db.commit()

        if on_progress:
            await on_progress(100, "計算が完了しました。")

        return {
            "net_updated": n_upd,
            "formwork_updated": f_count,
            "verification": v_res if isinstance(v_res, dict) else v_res.__dict__,
            # 立体計算できなかった部材（ほかの部材は計算済み）。呼び出し側が警告として出す
            "geometry_failed_members": failed_members,
        }

    @staticmethod
    async def apply_approval_lock(
        db: AsyncSession,
        project_id: UUID,
        safety_factor: float = 1.0
    ) -> dict:
        """承認による凍結を1文で行う（元値の退避・安全率の乗算・承認ロック）

        2026-08-03 段階4-3 / 4-4 で全面的に書き直した。旧 apply_safety_factor は
        (1) 乗算だけを行い元値を残さず、(2) 自前で commit していたため、
        後続の処理（settings 更新・ロック）が失敗すると
        **「数量だけ 1.1 倍で未承認」** という中途半端な状態がDBに残った。

        ## 3つを1文でやる理由（冪等トークン）
        `WHERE COALESCE(is_locked_by_approval, false) = false` で対象を絞り、
        同じ文の中で is_locked_by_approval = true を立てる。したがって
        2 回目の実行は 0 行にしか当たらず、**係数が二度掛かることが構造的に起きない**
        （同時に2本の承認 API が走っても、後発は行ロック解放後に 0 行を見る）。

        ## 両方の面積列に掛ける
        採用値は部材型により formwork_area（積算式A）と formwork_area_sfcgal（幾何B）に
        分かれる。片方だけに掛けると「B採用の部材だけ安全率が乗らない」沈黙が生まれる。

        ## is_locked は触らない
        人が個別に掛けたロックは承認と無関係の意味を持つ（段階4-4）。

        Args:
            db: DBセッション。**commit しない**（呼び出し側のトランザクションに載る）
            project_id: 対象プロジェクト
            safety_factor: 安全率係数（1.0 なら乗算は恒等。退避とロックは行う）

        Returns:
            dict: locked_count（凍結した部材数）/ safety_factor
        """
        sql = text("""
            UPDATE members m
            SET is_locked_by_approval = true,
                pre_approval_formwork_area = m.formwork_area,
                pre_approval_formwork_area_sfcgal = m.formwork_area_sfcgal,
                formwork_area = m.formwork_area * :factor,
                formwork_area_sfcgal = m.formwork_area_sfcgal * :factor
            FROM floors f
            WHERE m.floor_id = f.id
              AND f.project_id = CAST(:pid AS uuid)
              AND COALESCE(m.is_locked_by_approval, false) = false
        """)
        result = await db.execute(sql, {"factor": safety_factor, "pid": str(project_id)})

        logger.info(f"承認ロック適用: project_id={project_id}, factor={safety_factor}, "
                    f"locked={result.rowcount}")

        return {"locked_count": result.rowcount, "safety_factor": safety_factor}

    @staticmethod
    async def release_approval_lock(db: AsyncSession, project_id: UUID) -> dict:
        """承認ロックを解除し、承認直前の元値を**代入で**書き戻す

        除算で戻さない理由（旧実装の事故）:
          1. float の乗除は往復で元値に戻る保証が無い（提出済み数量が微妙にずれる）
          2. 旧実装は条件なしの一律除算で、**掛かっていない部材まで 1/1.1** され
             約9%過小になった（承認後に追加された部材が該当）
        対象は is_locked_by_approval が立っている行だけ。この列は
        apply_approval_lock が立てた行にしか付かないので、掛かっていない部材は触らない。

        is_locked（人手ロック）は触らない ＝ 人が確定させた部材は取消後もロックのまま残る。

        Args:
            db: DBセッション。**commit しない**（呼び出し側のトランザクションに載る）

        Returns:
            dict: released_count（解除した部材数）
        """
        sql = text("""
            UPDATE members m
            SET is_locked_by_approval = false,
                formwork_area = m.pre_approval_formwork_area,
                formwork_area_sfcgal = m.pre_approval_formwork_area_sfcgal,
                pre_approval_formwork_area = NULL,
                pre_approval_formwork_area_sfcgal = NULL
            FROM floors f
            WHERE m.floor_id = f.id
              AND f.project_id = CAST(:pid AS uuid)
              AND COALESCE(m.is_locked_by_approval, false) = true
        """)
        result = await db.execute(sql, {"pid": str(project_id)})

        logger.info(f"承認ロック解除: project_id={project_id}, released={result.rowcount}")

        return {"released_count": result.rowcount}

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
        - 失敗は対象の根拠へ記録し、旧数量を計算成功として確定しない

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

        await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
        await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
        await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_AXIS_BOX_DIFF_FUNC)
        await db.execute(sq.CREATE_ITERATIVE_3D_DIFF_FUNC)
        await db.execute(sq.CREATE_WALL_CUT_PARTS_FUNC)
        await db.commit()

        await db.execute(sq.INVALIDATE_INCOMPLETE_SOLIDS, {"project_id": project_id})
        # === Step 1: net_geometry を solid_geometry で初期化 ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=5, message="ジオメトリを初期化中...", phase="INIT"
            )

        await db.execute(sq.BATCH_INIT_NET_GEOMETRY, {"project_id": str(project_id)})
        await db.commit()

        # === Step 2: 優先順位チェーンに従ってバッチ差分計算 ===
        # チェーンは区分の順序（calculation_constants）と案件の設定（構造の種類・基礎梁と柱）から生成
        settings = await SpatialCalculationServiceV2.project_settings(db, project_id)
        priority_chain = sq.build_priority_chain(settings)
        # 同じ種類の順序・別の階の判定・構造の種類・基礎梁と柱（案件の設定）。体積の根拠・面の接触と同じ値を使う
        options = _cut_options(settings)

        from src.services.opening_service import OpeningProcessingService
        await OpeningProcessingService.ensure_wkt_for_project(db, project_id)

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
                        # 底盤（順序の区分 BSE）は部材の種類の記号ではないので、利用者には「底盤」と出す
                        message=("底盤の差分計算中..." if target_type == BASE_SLAB_ORDER_KIND
                                 else f"{target_type}型部材の差分計算中..."),
                        phase="BATCH_DIFF"
                    )

                # バッチ差分SQL実行
                result = await db.execute(sq.BATCH_DIFF_BY_TYPE_SAFE, {
                    "project_id": str(project_id),
                    "target_type": target_type,
                    "subtrahend_types": subtrahend_types,
                    **options,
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
                    raise

            processed_types += 1

        await SpatialCalculationServiceV2._save_volume_before_openings(db, project_id)
        # === Step 2.5: Opening Subtraction ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=70, message="開口部の減算処理中...", phase="OPENING_SUBTRACT"
            )

        # Opening Subtraction for Wall
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_WALL_PRISM_CACHE)
        await db.execute(sq.RESET_WALL_PRISM_CACHE)
        await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)

        logger.info("Subtracting Openings from Walls...")
        wall_op_sql = text("""
            SELECT m.id, ARRAY_AGG(o.geometry) as geoms FROM members m
            JOIN floors f ON m.floor_id = f.id JOIN openings o ON o.member_id = m.id
            WHERE f.project_id = :project_id AND m.type = 'WAL'
              AND m.net_geometry IS NOT NULL GROUP BY m.id
        """)
        try:
            for row in (await db.execute(wall_op_sql, {"project_id": str(project_id)})).all():
                try:
                    async with db.begin_nested():
                        # Pass geometry array directly
                        await db.execute(text("""
                            UPDATE members SET net_geometry = pg_temp.subtract_wall_openings(net_geometry, :geoms)
                            WHERE id = :w_id
                        """), {"w_id": str(row[0]), "geoms": row[1]})
                    await db.commit()
                    total_affected += 1 # Count affected walls
                except Exception as e:
                    # 開口の減算に失敗した壁だけを印して続ける（2026-11-11）。全体の失敗は止める
                    if not SpatialCalculationServiceV2._is_member_geometry_error(e):
                        raise
                    await SpatialCalculationServiceV2._mark_member_uncalculated(db, project_id, row[0], e)
                    await db.commit()
        except Exception as outer_e:
            logger.error(f"Wall opening subtraction failed: {outer_e}")
            raise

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

        バッチSQLが失敗した場合に部材ごとに再試行する。失敗した部材は「立体計算できなかった部材」として
        記録し（_mark_member_uncalculated）、同じ種類の残りの部材を続ける（2026-11-11。それまでは停止していた）。
        """
        # 減算者(subtrahend)の階の条件はバッチ版（BATCH_DIFF_BY_TYPE_SAFE）と同じ sq.partner_floor_sql。
        # 2026-08-02〜11-11 は同じ階だけ（全階が同じZ帯に重なっていた頃の対策）。立体を絶対座標で
        # 作るようになったので、高さの違う階の部材とも実際の形で減算する。高さが同じ階どうしは外す。
        # 案件の一致も条件に入れる（テナント境界）。
        options = await SpatialCalculationServiceV2.geometry_options(db, project_id)
        subtrahend_list = "', '".join(subtrahend_types)
        find_sql = text(f"""
            SELECT m.id FROM members m JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id AND {sq.member_order_kind_sql("m")} = :target_type
              AND m.solid_geometry IS NOT NULL
              AND {sq.solid_dimensions_valid_sql("m")}
              AND COALESCE(m.is_deleted, false) = false
              AND EXISTS (
                  SELECT 1 FROM members s JOIN floors fs ON fs.id = s.floor_id
                  WHERE {sq.partner_floor_sql("fs", "f")}
                    AND {sq.member_order_kind_sql("s")} IN ('{subtrahend_list}')
                    AND s.id != m.id
                    AND {sq.same_type_filter_sql("s", "m")}
                    AND {sq.solid_dimensions_valid_sql("s")}
                    AND COALESCE(s.is_deleted, false) = false
                    AND s.solid_geometry &&& m.net_geometry
              )
        """)

        ids = [row[0] for row in (await db.execute(
            find_sql, {"project_id": str(project_id), "target_type": target_type, **options}
        )).all()]

        # 相手（上と同じ階の条件）を配列で渡す。PolyhedralSurfaceを2D ST_Unionへ渡さず、
        # 正規箱は全切断平面から一度で差分を作る。任意形状はhelper内で逐次処理する。
        pick_subs = text(f"""
            SELECT s.id FROM members s
            JOIN floors fs ON fs.id = s.floor_id
            JOIN members t ON t.id = :t_id
            JOIN floors ft ON ft.id = t.floor_id
            WHERE {sq.partner_floor_sql("fs", "ft")}
              AND {sq.member_order_kind_sql("s")} IN ('{subtrahend_list}')
              AND s.id != :t_id
              AND {sq.same_type_filter_sql("s", "t")}
              AND {sq.solid_dimensions_valid_sql("s")}
              AND COALESCE(s.is_deleted, false) = false
              AND s.solid_geometry IS NOT NULL
              AND s.solid_geometry &&& (SELECT net_geometry FROM members WHERE id = :t_id)
            ORDER BY s.id
        """)
        await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
        await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
        await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_AXIS_BOX_DIFF_FUNC)
        await db.execute(sq.CREATE_ITERATIVE_3D_DIFF_FUNC)
        await db.execute(sq.CREATE_WALL_CUT_PARTS_FUNC)
        calc_sql = text(f"""
            UPDATE members SET net_geometry = pg_temp.iterative_3d_diff(
                net_geometry,
                ARRAY(SELECT piece.geom FROM members s {sq.CUT_PARTS_JOIN} WHERE s.id = ANY(:s_ids) ORDER BY s.id,piece.n)
            ) WHERE id = :t_id
        """)

        count = 0
        for t_id in ids:
            sub_ids = [r[0] for r in (await db.execute(
                pick_subs, {"t_id": str(t_id), **options})).all()]
            if not sub_ids:
                continue
            try:
                async with db.begin_nested():
                    await db.execute(calc_sql, {"t_id": str(t_id), "s_ids": sub_ids, **options})
                count += 1
            except Exception as e:
                # 1 部材の形の失敗で案件全体を止めない（2026-11-11）。その部材だけを印して、同じ種類の残りを続ける。
                # 全体の失敗（中断・ロック・接続）は止める
                if not SpatialCalculationServiceV2._is_member_geometry_error(e):
                    raise
                await SpatialCalculationServiceV2._mark_member_uncalculated(db, project_id, t_id, e)

        await db.commit()
        return count

    @staticmethod
    async def run_optimized_pipeline(
        db: AsyncSession,
        project_id: UUID,
        task_id: str | None = None,
        force_recalc: bool = False,
        calculation_started_at: datetime | None = None,
        defer_stale_clear: bool = False,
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
            calculation_started_at: 統合taskの開始時刻。taskの既存clear条件と揃える。
            defer_stale_clear: Trueならpipelineが立てたmarkerを成功時も残し、
                A/B統合callerが全処理成功後に ``clear_stale`` する。

        Transaction / stale contract:
            pipelineは複数の既存commit境界を持つため、cache miss/forceで元々cleanな
            案件には最初のsolid commitと同時にstale markerを確定する。後続失敗時は
            markerを残す。direct caller（既定）はB系統の成功時に自身のmarkerだけを
            下ろす。Celery等A/B統合callerは ``defer_stale_clear=True`` を指定し、
            両系統成功後に既存の ``clear_stale`` 契約で下ろす責任を持つ。

        Returns:
            dict: 計算結果
        """
        from .progress_service import ProgressService

        start_time = time.time()
        pipeline_started_at = calculation_started_at or datetime.utcnow()
        force_recalc_requested = force_recalc
        logger.info(f"Starting optimized pipeline for {project_id}")

        # === Step 0: キャッシュチェック ===
        # ⚠ キャッシュの判定材料は **部材の幾何ハッシュだけ**（spatial_queries.CHECK_CACHE_HIT）。
        #    案件設定（小口を拾うか・安全率）は材料に入っていないので、
        #    「小口の扱いを変えて再計算」を押しても全件キャッシュヒットで素通りし、
        #    数量が1 m² も動かないまま「計算完了」と返っていた（2026-08-03 段階4-6 実測）。
        #    要再計算の印が立っている案件はキャッシュを使わない。
        #    ＝人が入力を変えたと分かっている時だけ全計算に落ちるので、常時 force とは違う。
        project_was_stale = await is_stale(db, project_id)
        if not force_recalc and project_was_stale:
            logger.info(
                f"{project_id}: 要再計算の印が立っているためキャッシュを使わず全計算する")
            force_recalc = True

        if not force_recalc:
            # 幾何ハッシュが一致しても、旧計算には下面内訳がない。
            # 再計算の明示操作で新形式へ移す。承認・手動ロックは対象にしない。
            missing_bottom = (await db.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM members m JOIN floors f ON m.floor_id = f.id
                    WHERE f.project_id = CAST(:pid AS uuid)
                      AND COALESCE(m.is_deleted, false) = false
                      AND COALESCE(m.is_locked, false) = false
                      AND COALESCE(m.is_locked_by_approval, false) = false
                      AND m.type = ANY(:types)
                      AND m.formwork_area_sfcgal IS NOT NULL
                      AND (
                          SELECT r.input_values -> 'bottom_formwork' ->> 'version'
                          FROM calculation_reasons r
                          WHERE r.member_id = m.id AND r.project_id = f.project_id
                            AND r.calculation_type = 'formwork_b'
                          -- 表示と同じ最新根拠を確認し、古い内訳で欠損を隠さない。
                          ORDER BY r.created_at DESC, r.id DESC
                          LIMIT 1
                      ) IS DISTINCT FROM '1'
                )
            """), {"pid": str(project_id), "types": list(HYBRID_B_TYPES)})).scalar()
            if missing_bottom:
                force_recalc = True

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

        # この後は既存method内のcommitにより部分結果が外から見える。元々cleanな案件だけへ
        # 再計算中markerを置き、最初のsolid commitと同時に確定させる。条件付きUPDATEなので
        # 既存の入力変更理由・時刻や、並行して立ったmarkerは上書きしない。
        stale_reason = (
            "強制再計算の開始"
            if force_recalc_requested
            else "形状計算アルゴリズム・入力差分の再計算開始"
        )
        stale_marked_at = await mark_stale_if_clear(
            db,
            project_id,
            stale_reason,
            marked_at=pipeline_started_at,
        )
        pipeline_owns_stale_marker = stale_marked_at is not None

        # === Step 0.5: 導出2D形状の安全な移行 → 3Dソリッド再生成 ===
        # pos_z（階内相対）と floors.elevation から絶対Zのソリッドを作り直す。
        # 再計算のたびに必ず通す理由（2026-08-02 段階2）:
        #   このパイプラインは solid_geometry を「既にあるもの」として使うため、
        #   ここを通さないと Z 規約を直しても既存案件のソリッドは古い高さのまま残り、
        #   再計算しても数量が変わらない＝直したつもりで直っていない沈黙になる。
        #   ソリッドは常に2D geometryからの導出値なので作り直しは冪等。
        #   2DはNULLまたは寸法一致の軸平行矩形をcurrent posの0.5mm版へ移行する。
        #   非矩形DXF等はposとの差だけ平行移動し、輪郭を保ったまま3Dを再生成する。
        await SpatialCalculationServiceV2.refresh_derived_polygons_for_algorithm(
            db, project_id,
        )
        await SpatialCalculationServiceV2.generate_solids(db, project_id)

        # === Step 1: バッチ差分計算 ===
        net_result = await SpatialCalculationServiceV2.calculate_net_geometries_batch(
            db, project_id, task_id
        )

        # === Step 2: 検証 ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=80, message="計算結果を検証中...", phase="VERIFY"
            )

        v_res = await SpatialCalculationServiceV2.verify_or_record_failure(db, project_id)

        # === Step 3: 型枠面積計算 ===
        if task_id:
            await ProgressService.update_progress(
                task_id, percent=85, message="型枠面積を計算中...", phase="FORMWORK"
            )

        # 進捗の階単位報告（2026-08-02 段階2-4）。
        # この段階は5階の実測で286〜344秒かかる。1回の更新だけだとその間ずっと
        # 無更新になり、利用者からは固まって見える（停滞検知にも触れる）。
        async def _report_floor(done: int, total: int, floor_name: str):
            if not task_id or total <= 0:
                return
            await ProgressService.update_progress(
                task_id,
                percent=85 + int(10 * done / total),   # 85 → 95
                message=f"型枠面積を計算中... {floor_name}（{done}/{total}階）",
                phase="FORMWORK",
            )

        f_count = await SpatialCalculationServiceV2.calculate_formwork_areas(
            db, project_id, on_floor_progress=_report_floor
        )

        # === Step 4: ハッシュ更新（次回キャッシュ用） ===
        await db.execute(sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project_id)})
        cache_ineligible_count = (await db.execute(
            sq.COUNT_GEOMETRY_HASH_INELIGIBLE,
            {"project_id": str(project_id)},
        )).scalar_one()
        # 立体計算できなかった部材。再利用の印を保存しないので cache_ineligible_count にも数えられ、
        # 要再計算の印は下りない（下の条件と、統合taskの条件は今のまま）
        failed_members = await SpatialCalculationServiceV2.geometry_failed_members(db, project_id)
        await db.commit()

        # direct callerではB系統完了までをpipeline自身が所有する。統合taskはA系統完了まで
        # markerを残す。不整合形状がありhashを保存できなかった場合も、cache missの事実を
        # 人から隠さないためmarkerを残す。
        stale_cleared_by_pipeline = False
        if (
            pipeline_owns_stale_marker
            and not defer_stale_clear
            and cache_ineligible_count == 0
        ):
            stale_cleared_by_pipeline = await clear_stale(
                db,
                project_id,
                pipeline_started_at,
            )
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
            "mode": "optimized_batch",
            "cache_ineligible_count": cache_ineligible_count,
            "geometry_failed_members": failed_members,
            "pipeline_stale_cleared": stale_cleared_by_pipeline,
        }
