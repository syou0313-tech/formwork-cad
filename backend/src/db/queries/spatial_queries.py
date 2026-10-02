"""
Spatial Calculation Queries
Separated from SpatialCalculationServiceV2 for better maintainability and readability.

=============================================================================
高さ方向（Z）の基準 — 全アプリ共通の唯一の規約（2026-08-02 段階2で確定）
=============================================================================
**members.pos_z は「その階の床（FL）を 0 とした、部材中心の階内相対Z」で格納する。**
**世界座標（絶対Z）が要る所でだけ Floor.elevation を足す。pos_z へ書き戻さない。**

    絶対Z（部材中心） = members.pos_z + floors.elevation
    ソリッドのZ範囲    = 絶対Z ± height/2

なぜ「階内相対で格納」を選んだか（絶対Zで格納する案を却下した理由）:
  1. 実データが既に階内相対で入っている。取込は伏図の「FL+1000」をそのまま
     階内相対で入れ（ai_vision_service のプロンプト）、実測でも基準案件 45e3180f の
     2F（elevation=3.5）の部材は pos_z=1.35〜3.41 で elevation が足されていない。
     絶対Z格納へ倒すと既存行の一括変換が要るが、階複製API（api/floors.py）だけは
     pos_z を高さ差分でずらしており「どの行が既に絶対か」を判別できない。
     判別できないまま +elevation すれば二重加算になる＝推測で金額を動かすことになる。
  2. 二重加算が構造的に起きない。elevation は「格納値」ではなく「投影のときの関数」
     なので、取込・座標解決・積算を何回流しても pos_z は変化しない。絶対Z格納だと
     「もう足したか」を状態で覚える必要があり、冪等性が運用手順に依存する。
  3. フロント（ThreeCanvas.tsx）が既に階内相対前提で表示時に elevation を足している。
     この規約なら表示と幾何が同じ式になり、フロントを触らずに一致する。
  4. 図面の FL 表記と DB の値が1対1で読める（人が図面と突き合わせて検算できる）。

この規約の弱点（隠さずに書く）:
  絶対Zを作る箇所が「ソリッド生成」「部材単体の再生成」「開口の3D生成」の3つに散る。
  1つでも elevation を足し忘れると、その経路だけ階が重なって静かに誤控除が起きる。
  → 3経路すべてを tests/test_spatial_calculation_v2.py で固定している。

廃止したもの:
  旧 HEAL_VERTICAL_ALIGNMENT（`f.elevation > 1.0 AND m.pos_z < (f.elevation - 1.0)`
  という条件付きで pos_z に elevation を足し込む「自動治癒」）は 2026-08-02 に廃止した。
  Z基準が決まっていないため「1.0m」という根拠のない閾値で絶対/相対を推測しており、
  実行のたびに一部の部材だけ絶対Zへ化ける（＝二重加算源）状態だった。
  基準を1つに決めた以上、推測で座標を書き換える処理は不要かつ有害。
=============================================================================
"""

from sqlalchemy import text

from src.db.geometry_hash import (
    explicit_geometry_hash_sql_expression,
    geometry_hash_sql_expression,
)
from src.services.calculation_constants import PRIORITY_MAP
from src.services.special_formwork_service import SPECIAL_TYPES

# === Index Creation ===
CREATE_INDEX_SOLID_GIST = text("""
    CREATE INDEX IF NOT EXISTS idx_members_solid_geometry_gist_nd
    ON members USING GIST (solid_geometry gist_geometry_ops_nd);
""")

CREATE_INDEX_NET_GIST = text("""
    CREATE INDEX IF NOT EXISTS idx_members_net_geometry_gist_nd
    ON members USING GIST (net_geometry gist_geometry_ops_nd);
""")

# === Complex Geometry Subdivision ===
FIND_COMPLEX_GEOMETRIES = text("""
    SELECT id, name, ST_NPoints(geometry) as vertex_count
    FROM members m JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id AND m.geometry IS NOT NULL AND ST_NPoints(m.geometry) > :threshold
    ORDER BY vertex_count DESC
""")

SUBDIVIDE_GEOMETRIES = text("""
    UPDATE members m SET geometry = ST_Union(subdivided.geom)
    FROM (
        SELECT member_id, ST_Subdivide(orig_geom, :max_vertices) as geom
        FROM (
            SELECT m2.id as member_id, m2.geometry as orig_geom
            FROM members m2 JOIN floors f ON m2.floor_id = f.id
            WHERE f.project_id = :project_id AND m2.geometry IS NOT NULL AND ST_NPoints(m2.geometry) > :threshold
        ) complex_geoms
    ) subdivided
    WHERE m.id = subdivided.member_id
""")

# === Helper Functions ===
CREATE_CALC_NORMAL_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.calc_polygon_normal(geom geometry)
RETURNS geometry AS $$
DECLARE
    p0 geometry; p1 geometry; p2 geometry;
    v1x float; v1y float; v1z float;
    v2x float; v2y float; v2z float;
    nx float; ny float; nz float;
    norm float;
    n_points int;
    i int;
BEGIN
    n_points := ST_NPoints(ST_ExteriorRing(geom));
    IF n_points < 4 THEN RETURN ST_MakePoint(0, 0, 0); END IF;
    
    p0 := ST_PointN(ST_ExteriorRing(geom), 1);
    
    -- Iterate to find non-collinear points
    FOR i IN 2..n_points-2 LOOP
        p1 := ST_PointN(ST_ExteriorRing(geom), i);
        p2 := ST_PointN(ST_ExteriorRing(geom), i+1);
        
        v1x := ST_X(p1) - ST_X(p0); v1y := ST_Y(p1) - ST_Y(p0);
        v1z := COALESCE(ST_Z(p1), 0) - COALESCE(ST_Z(p0), 0);
        
        v2x := ST_X(p2) - ST_X(p1); v2y := ST_Y(p2) - ST_Y(p1);
        v2z := COALESCE(ST_Z(p2), 0) - COALESCE(ST_Z(p1), 0);
        
        nx := v1y * v2z - v1z * v2y;
        ny := v1z * v2x - v1x * v2z;
        nz := v1x * v2y - v1y * v2x;
        
        norm := sqrt(nx*nx + ny*ny + nz*nz);
        
        IF norm > 1e-9 THEN
            RETURN ST_MakePoint(nx/norm, ny/norm, nz/norm);
        END IF;
    END LOOP;
    
    RETURN ST_MakePoint(0, 0, 0);
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

CREATE_CALC_AREA_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.calc_3d_polygon_area(geom geometry)
RETURNS float AS $$
DECLARE
    pts geometry[];
    n_points int;
    p0 geometry; pi geometry; pi1 geometry;
    area float := 0;
    vax float; vay float; vaz float;
    vbx float; vby float; vbz float;
    cx float; cy float; cz float;
    i int;
BEGIN
    -- ST_Polygon に加え ST_Triangle (SFCGAL ブーリアン結果の TIN 面) も対象。
    -- ST_ExteriorRing は TRIANGLE 非対応のため ST_DumpPoints で外周(path[1]=1)を取得する
    IF ST_GeometryType(geom) NOT IN ('ST_Polygon', 'ST_Triangle') THEN RETURN 0; END IF;
    SELECT array_agg(dp.geom ORDER BY dp.path[2])
      INTO pts
      FROM ST_DumpPoints(geom) dp
     WHERE dp.path[1] = 1;
    n_points := COALESCE(array_length(pts, 1), 0);
    IF n_points < 4 THEN RETURN 0; END IF;

    p0 := pts[1];
    FOR i IN 2..n_points-1 LOOP
        pi := pts[i];
        pi1 := pts[i+1];
        vax := ST_X(pi) - ST_X(p0);
        vay := ST_Y(pi) - ST_Y(p0);
        vaz := COALESCE(ST_Z(pi), 0) - COALESCE(ST_Z(p0), 0);
        vbx := ST_X(pi1) - ST_X(p0);
        vby := ST_Y(pi1) - ST_Y(p0);
        vbz := COALESCE(ST_Z(pi1), 0) - COALESCE(ST_Z(p0), 0);
        cx := vay * vbz - vaz * vby;
        cy := vaz * vbx - vax * vbz;
        cz := vax * vby - vay * vbx;
        area := area + 0.5 * sqrt(cx*cx + cy*cy + cz*cz);
    END LOOP;
    RETURN area;
EXCEPTION WHEN OTHERS THEN
    RETURN 0;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

CREATE_OUTWARD_NORMAL_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.calc_outward_normal(
    face_geom geometry, 
    solid_centroid geometry
) RETURNS geometry AS $$
DECLARE
    raw_normal geometry;
    face_center geometry;
    to_center_x float; to_center_y float; to_center_z float;
    nx float; ny float; nz float;
    dot float;
BEGIN
    raw_normal := pg_temp.calc_polygon_normal(face_geom);
    face_center := ST_Centroid(face_geom);
    to_center_x := ST_X(solid_centroid) - ST_X(face_center);
    to_center_y := ST_Y(solid_centroid) - ST_Y(face_center);
    to_center_z := COALESCE(ST_Z(solid_centroid), 0) - 
                   COALESCE(ST_Z(face_center), 0);
    nx := ST_X(raw_normal);
    ny := ST_Y(raw_normal);
    nz := COALESCE(ST_Z(raw_normal), 0);
    dot := nx * to_center_x + ny * to_center_y + nz * to_center_z;
    IF dot > 0 THEN
        RETURN ST_MakePoint(-nx, -ny, -nz);
    ELSE
        RETURN raw_normal;
    END IF;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

# 優先順位の単一情報源は calculation_constants.PRIORITY_MAP。
# SQL 関数・減算チェーンの両方をここから生成し、定義の三重化（定数/SQL/チェーン）を解消する。
_PRIORITY_CASE_ARMS = "\n        ".join(
    f"WHEN '{t}' THEN {p}" for t, p in PRIORITY_MAP.items()
)

CREATE_PRIORITY_FUNC = text(f"""
CREATE OR REPLACE FUNCTION pg_temp.get_priority(member_type varchar)
RETURNS int AS $$
BEGIN
    RETURN CASE member_type
        {_PRIORITY_CASE_ARMS}
        ELSE 99
    END;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")


def build_priority_chain() -> list:
    """PRIORITY_MAP から優先順位減算チェーンを生成する。

    返り値: [(target_type, [subtrahend_types...]), ...]
    - 数値が小さい型ほど強い（減算されない側）
    - target は自分より強い型すべてを減算者として持つ
    - OPN（開口）は部材間ブーリアンの対象外（openings テーブルで別処理）
    """
    types = [t for t in PRIORITY_MAP if t != 'OPN']
    chain = []
    for target in types:
        subs = [s for s in types if PRIORITY_MAP[s] < PRIORITY_MAP[target]]
        if subs:
            chain.append((target, subs))
    return chain

# === Auto Healing（X/Y の通り芯スナップのみ。Zは触らない） ===
# 旧 HEAL_VERTICAL_ALIGNMENT はここにあったが 2026-08-02 に削除した。
# 「f.elevation > 1.0 かつ pos_z < elevation - 1.0 なら pos_z に elevation を足す」という
# 推測的な条件付き加算で、Z基準が未定義だったことの証拠そのもの。
# pos_z は階内相対（モジュール冒頭の規約）と決めたので、座標を推測で書き換える必要はない。
SNAP_TO_GRID_X = text("""
    UPDATE members SET pos_x = g.coordinate, grid_id_x = g.id, is_snapped = true
    FROM floors f JOIN grids g ON f.id = g.floor_id
    WHERE members.floor_id = f.id AND f.project_id = :project_id AND g.axis_type = 'X'
      AND ABS(members.pos_x - g.coordinate) <= 0.100 AND ABS(members.pos_x - g.coordinate) > 0.000001
""")

SNAP_TO_GRID_Y = text("""
    UPDATE members SET pos_y = g.coordinate, grid_id_y = g.id, is_snapped = true
    FROM floors f JOIN grids g ON f.id = g.floor_id
    WHERE members.floor_id = f.id AND f.project_id = :project_id AND g.axis_type = 'Y'
      AND ABS(members.pos_y - g.coordinate) <= 0.100 AND ABS(members.pos_y - g.coordinate) > 0.000001
""")

# === Geometry Generation ===
# 寸法入力は1mm単位でも、中心座標は奇数mm寸法の半分（0.5mm）になり得る。
# 旧版は中心を先に1mmへ丸め、さらに1mmグリッドへsnapしていたため、例えば
# 10.525mの梁が10.526mへ膨らんだ。境界を0.5mmグリッドへ直接snapすれば、
# mm単位の寸法とその半分の中心座標を同時に正確に表現できる。
# ⚠ 全2D geometryを矩形へ置換するため、AI取込等「パラメータ由来と確定した」経路専用。
# 通常再計算は下のREFRESH_DERIVED_POLYGONS_FOR_ALGORITHMを使う。
GENERATE_POLYGONS = text("""
UPDATE members m SET geometry = ST_SnapToGrid(ST_MakeEnvelope(
        m.pos_x - ROUND(m.width::numeric, 3)::float/2,
        m.pos_y - ROUND(m.depth::numeric, 3)::float/2,
        m.pos_x + ROUND(m.width::numeric, 3)::float/2,
        m.pos_y + ROUND(m.depth::numeric, 3)::float/2, 0
    ), 0.0005)
FROM floors f WHERE m.floor_id = f.id AND f.project_id = :project_id
  AND m.width IS NOT NULL AND m.depth IS NOT NULL;
""")

# 通常再計算で使う形状分類の共通SQL。
# schemaにprovenance列がないため、軸平行5点矩形かどうかと宣言寸法との一致を使う。
# 中心差だけを分類条件にすると、cascade_grid_move等でposだけ10mm動いた導出矩形を
# 見失い、古い位置の形状へ新hashを保存してしまう。旧snap誤差内の中心一致、または
# grid紐付きという明示provenanceがあり、寸法も一致する矩形をcurrent posへ再生成する。
_CURRENT_PARAMETER_ENVELOPE_SQL = """
ST_SnapToGrid(ST_MakeEnvelope(
    m.pos_x - ROUND(m.width::numeric, 3)::float/2,
    m.pos_y - ROUND(m.depth::numeric, 3)::float/2,
    m.pos_x + ROUND(m.width::numeric, 3)::float/2,
    m.pos_y + ROUND(m.depth::numeric, 3)::float/2, 0
), 0.0005)
""".strip()

_AXIS_ALIGNED_RECTANGLE_SQL = """
m.geometry IS NOT NULL
AND NOT ST_IsEmpty(m.geometry)
AND ST_IsValid(m.geometry)
AND ST_NPoints(m.geometry) = 5
AND ST_Equals(m.geometry, ST_Envelope(m.geometry))
""".strip()

# 形状中心が旧snap誤差内なら直前までparameterと整合していたと判断できる。
# それを超える移動は、実運用でposを直接cascadeするgrid紐付き行だけを同期対象にする。
# これにより、posを原点のまま絶対座標WKTを持つ明示矩形を誤って再中心化しない。
_POSITION_SYNC_PROVENANCE_SQL = """
m.grid_id_x IS NOT NULL
OR m.grid_id_y IS NOT NULL
OR (
    ABS(m.pos_x - (ST_XMin(m.geometry) + ST_XMax(m.geometry)) / 2) <= 0.001
    AND ABS(m.pos_y - (ST_YMin(m.geometry) + ST_YMax(m.geometry)) / 2) <= 0.001
)
""".strip()

_DERIVED_RECTANGLE_DIMENSIONS_MATCH_SQL = f"""
({_AXIS_ALIGNED_RECTANGLE_SQL})
AND m.width IS NOT NULL
AND m.depth IS NOT NULL
AND ABS(
    ROUND((ST_XMax(m.geometry) - ST_XMin(m.geometry))::numeric, 3)
    - ROUND(m.width::numeric, 3)
) <= 0.001
AND ABS(
    ROUND((ST_YMax(m.geometry) - ST_YMin(m.geometry))::numeric, 3)
    - ROUND(m.depth::numeric, 3)
) <= 0.001
AND ({_POSITION_SYNC_PROVENANCE_SQL})
""".strip()

_VALID_NON_RECTANGLE_SQL = f"""
m.geometry IS NOT NULL
AND NOT ST_IsEmpty(m.geometry)
AND ST_IsValid(m.geometry)
AND NOT ({_AXIS_ALIGNED_RECTANGLE_SQL})
""".strip()

# 通常再計算用の安全な2D geometry同期。
# - NULL / provenanceと寸法が一致する軸平行矩形: current parameter envelopeへ再生成
# - provenanceを確認できる非矩形DXF等: bbox中心からposへの差だけ平行移動し輪郭保持
# - 寸法不一致の軸平行矩形: 明示形状の可能性があるため触らない
# 同位置の非矩形はUPDATE対象にしないので、algorithm version移行だけならEWKBも不変。
REFRESH_DERIVED_POLYGONS_FOR_ALGORITHM = text(f"""
UPDATE members m
SET geometry = CASE
        WHEN m.geometry IS NULL
          OR ({_DERIVED_RECTANGLE_DIMENSIONS_MATCH_SQL})
        THEN {_CURRENT_PARAMETER_ENVELOPE_SQL}
        ELSE ST_Translate(
            m.geometry,
            m.pos_x - (ST_XMin(m.geometry) + ST_XMax(m.geometry)) / 2,
            m.pos_y - (ST_YMin(m.geometry) + ST_YMax(m.geometry)) / 2
        )
    END
FROM floors f
WHERE m.floor_id = f.id
  AND f.project_id = :project_id
  AND (
      (
          m.geometry IS NULL
          AND m.width IS NOT NULL
          AND m.depth IS NOT NULL
      )
      OR ({_DERIVED_RECTANGLE_DIMENSIONS_MATCH_SQL})
      OR (
          ({_VALID_NON_RECTANGLE_SQL})
          AND m.pos_x IS NOT NULL
          AND m.pos_y IS NOT NULL
          AND ({_POSITION_SYNC_PROVENANCE_SQL})
          AND (
              ABS(m.pos_x - (ST_XMin(m.geometry) + ST_XMax(m.geometry)) / 2)
                  > 0.000000001
              OR ABS(m.pos_y - (ST_YMin(m.geometry) + ST_YMax(m.geometry)) / 2)
                  > 0.000000001
          )
      )
  );
""")

GENERATE_SOLIDS = text("""
-- pos_z は部材「中心」の**階内相対**Z（モジュール冒頭の規約）。
-- ここが「階内相対 → 世界座標（絶対Z）」へ写す唯一の入口なので、必ず f.elevation を足す。
--   絶対Zの中心 = m.pos_z + f.elevation
-- 足さないと全ての階が 0〜階高 の同じ帯に重なり、3階の柱が2階の壁と接触判定されて
-- 控除に効く（2026-07-31 監査 critical #2・多階案件で数量が下振れする）。
-- 押し出しは底面起点のため、translate は 絶対Z中心 - height/2（底面の絶対Z）で行う。
-- 旧実装は pos_z を底面扱いし全部材が h/2 浮いていた（接触判定・ブーリアンの系統誤差の根因）
-- ST_Force3D: geometry 列は 2D/3D(Z=0) が混在し得るため入口で必ず 3D 化する。
-- ST_IsEmpty 除外: 特殊型枠（ラス=面積のみ・床段差=延長のみ等）は片寸法が正当に 0 で、
-- スナップ・修復後のフットプリントが POLYGON EMPTY になる。空の ST_Extrude は
-- Z なし立体を返し、Z 型の solid_geometry 列が拒否して UPDATE 全体（=取込・積算）が
-- 死ぬため対象から外す（特殊型枠は A式専用で立体不要・2026-07-28 実測で根治）
UPDATE members m SET solid_geometry = ST_Translate(ST_Extrude(
        ST_Force3D(ST_MakeValid(ST_SnapToGrid(m.geometry, 0.0005))), 0, 0,
        GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3)::float, 0.001)
    ), 0, 0, (
        ROUND(COALESCE(m.pos_z, 0)::numeric / 0.0005, 0) * 0.0005
        + ROUND(COALESCE(f.elevation, 0)::numeric, 3)
        - GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001) / 2.0
    )::float)
FROM floors f WHERE m.floor_id = f.id AND f.project_id = :project_id AND m.geometry IS NOT NULL
  AND NOT ST_IsEmpty(ST_MakeValid(ST_SnapToGrid(m.geometry, 0.0005)));
""")

# === Formwork Calculation (v4.0) ===
# ⚠ 現在この定数はどこからも呼ばれていない（採用値Bを作るのは下の CALC_FACE_CONTACTS）。
#   加えて face_props が fd.width / fd.depth を参照しているが face_dump がその2列を
#   選んでいないため、そのまま実行すると SQL エラーになる（2026-08-02 に確認）。
#   復活させるなら列の欠落を直すこと。階の一致条件だけは下の v5.0 と同じ規約に揃えてある。
CALC_FORMWORK_AREAS_MAIN = text("""
WITH RECURSIVE 
face_dump AS (
    -- 1. Decompose Solids into Faces
    -- PolyhedralSurface は ST_Dump で直接面分解。それ以外は ST_Force3D 経由。
    SELECT
        m.id,
        m.floor_id,
        m.type,
        d.geom as face_geom,
        m.solid_geometry as solid
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    CROSS JOIN LATERAL ST_Dump(
        CASE
            WHEN ST_GeometryType(COALESCE(m.net_geometry, m.solid_geometry)) = 'ST_PolyhedralSurface'
            THEN COALESCE(m.net_geometry, m.solid_geometry)
            ELSE ST_Force3D(COALESCE(m.net_geometry, m.solid_geometry))
        END
    ) d
    WHERE f.project_id = :project_id
),
valid_faces AS (
    -- 1.5. 自己交差面をフィルタ（Boolean減算の精度問題で発生する微小な不正面を除去）
    -- 注: ST_Area は 2D 投影面積のため垂直面が 0 になる。3D面積でフィルタする
    SELECT * FROM face_dump fd
    WHERE ST_GeometryType(fd.face_geom) IN ('ST_Polygon', 'ST_Triangle')
      AND pg_temp.calc_3d_polygon_area(fd.face_geom) > 0.0001
),
face_props AS (
    -- 2. Calculate Normal and Area (Fix P-001: Use COALESCE for fallback)
    SELECT
        fd.id,
        fd.floor_id,
        fd.type,
        fd.face_geom,
        fd.width,
        fd.depth,
        pg_temp.calc_outward_normal(fd.face_geom, ST_Centroid(ST_CollectionExtract(fd.solid, 3))) as outward_normal,
        pg_temp.calc_3d_polygon_area(fd.face_geom) as face_area
    FROM valid_faces fd
),
side_faces AS (
    -- 3. Filter for Formwork Faces (Sides + Bottoms)
    SELECT
        fp.id,
        fp.floor_id,
        fp.type,
        fp.face_geom,
        fp.outward_normal,
        fp.face_area,
        ST_Centroid(fp.face_geom) as face_center
    FROM face_props fp
    WHERE face_area > 0.0001
      AND (
        -- Vertical Faces (Sides): |Z| < 0.9 (Normal is horizontal)
        ABS(ST_Z(outward_normal)) < 0.9
        OR (
            -- Bottom Faces: Z < -0.9 (Normal points down)
            -- Allowed for Beams and Slabs
            ST_Z(outward_normal) < -0.9
            AND type IN ('GIR', 'BEM', 'SLA', 'SLB', 'FGB')
        )
      )
      -- STRICT EXCLUSION: Explicitly exclude Top Faces (Z > 0.9) and any zero-normal errors
      AND ST_Z(outward_normal) < 0.9
),
contact_deduction AS (
    -- 4. Deduct Areas contacting Higher Priority Members
    SELECT 
        sf.id,
        sf.face_area,
        (
            SELECT COUNT(*)
            FROM members m2
            CROSS JOIN LATERAL (
                SELECT ST_Translate(
                    sf.face_center, 
                    ST_X(sf.outward_normal) * 0.001, 
                    ST_Y(sf.outward_normal) * 0.001, 
                    ST_Z(sf.outward_normal) * 0.001
                ) as nudged_pt
            ) pt
            -- 接触相手は同一階に限る（CALC_FACE_CONTACTS と同じ規約・2026-08-02）
            WHERE m2.floor_id = sf.floor_id
              AND m2.id != sf.id
              -- Explicit Z-Range Check (Robust against 2D fallback)
              AND ST_ZMax(m2.solid_geometry) >= ST_Z(pt.nudged_pt)
              AND ST_ZMin(m2.solid_geometry) <= ST_Z(pt.nudged_pt)
              AND m2.solid_geometry &&& pt.nudged_pt
              AND pg_temp.get_priority(m2.type) < pg_temp.get_priority(sf.type) -- Lower val = Higher Priority
              AND ST_3DIntersects(
                  ST_CollectionExtract(m2.solid_geometry, 3), 
                  pt.nudged_pt
              )
        ) as intersection_count
    FROM side_faces sf
)
-- Aggregate: Formwork Area per Member
SELECT 
    cd.id,
    SUM(CASE WHEN cd.intersection_count = 0 THEN cd.face_area ELSE 0 END) as formwork_area
FROM contact_deduction cd
GROUP BY cd.id
""")

# 「断面の根拠が無い部材」の判定式（2026-08-02 段階2-3 是正）。
#
# 取込時に「符号表にこの階の断面が無い」で needs_review を立てても、直後の積算が
# needs_review=FALSE で無条件に上書きしてしまい、取込→計算という標準フローを通ると
# 警告が必ず消えていた（＝人に届かない沈黙）。積算が消してよいのは「積算が立てた
# フラグ」だけで、取込が立てた別の理由のフラグを消してはいけない。
#
# 消える条件（人が明示的に閉じられる出口を必ず用意する）:
#   is_confirmed = true … 人がその部材を確認済みにしたら再掲しない
# ai_extracted.schedule_status は取込時の記録なので、再取込するまで消えない。
SCHEDULE_GAP_PREDICATE = (
    "COALESCE(ai_extracted->>'schedule_status', '') = 'unresolved_floor'"
    " AND COALESCE(is_confirmed, false) = false"
)

# 取込時の詳細な理由（どの階に断面が無いか）が失われていた場合の代替文。
SCHEDULE_GAP_REASON = "符号表にこの階の断面が無い符号です。断面の根拠を確認してください"

# 「人が立てた要レビュー」の判定式（2026-08-06 実案件投入の教訓）。
#
# 実案件の手動投入で立てた needs_review が、直後の積算で FALSE に戻る事象を実測した。
# SCHEDULE_GAP_PREDICATE と同じ構図（積算が消してよいのは積算が立てたフラグだけ）で、
# 出所が「人」のフラグは積算が触らない。
# 消える出口は2つ（沈黙の恒久化を防ぐ）:
#   is_confirmed = true にする（人が確認済みへ）／ needs_review を False にする
#   （bulk-update 経路が review_source も NULL へ戻す）
# 別名 m を付ける版は JOIN を含む UPDATE 用（MEMBER_WRITABLE_PREDICATE と同じ理由）。
HUMAN_REVIEW_PREDICATE = (
    "review_source = 'human'"
    " AND COALESCE(is_confirmed, false) = false"
)
HUMAN_REVIEW_PREDICATE_M = (
    "m.review_source = 'human'"
    " AND COALESCE(m.is_confirmed, false) = false"
)

# =============================================================================
# 数量を書き換えてよい部材か（ロックガードの正典・2026-08-03 段階4-4）
# =============================================================================
# ロックは意味の違う2種類がある。**どちらが立っていても数量は書き換えない**。
#   is_locked              … 人が個別に確定させた値（承認とは無関係。取消でも外れない）
#   is_locked_by_approval  … 案件が承認（確定）されたことによる凍結（取消で外れる）
#
# なぜ文字列の定数にしたか:
#   同じ述語が積算(estimation_service)・幾何計算(spatial_calculation_service_v2)・
#   本ファイルに散っている。片方だけ更新すると「積算では守られるが幾何計算では
#   上書きされる」という部分的な沈黙が生まれる（この製品が最も避けるべき壊れ方）。
#   参照する側は必ずこの定数を使い、`COALESCE(is_locked, false) = false` を手書きしない。
#
# 別名 m を付ける版は JOIN を含む UPDATE 用。
MEMBER_WRITABLE_PREDICATE = (
    "COALESCE(is_locked, false) = false"
    " AND COALESCE(is_locked_by_approval, false) = false"
)
MEMBER_WRITABLE_PREDICATE_M = (
    "COALESCE(m.is_locked, false) = false"
    " AND COALESCE(m.is_locked_by_approval, false) = false"
)

# === Update Formwork Results ===
UPDATE_FORMWORK_RESULT = text(f"""
    UPDATE members
    SET formwork_area_sfcgal = :a,
        -- 積算が成功しても「断面の根拠が無い」事実と「人が立てた要レビュー」は消さない
        needs_review = CASE WHEN {HUMAN_REVIEW_PREDICATE}
                                 OR {SCHEDULE_GAP_PREDICATE} THEN TRUE ELSE FALSE END,
        review_reason = CASE WHEN {HUMAN_REVIEW_PREDICATE} THEN review_reason
                             WHEN {SCHEDULE_GAP_PREDICATE}
                             THEN COALESCE(review_reason, '{SCHEDULE_GAP_REASON}')
                             ELSE NULL END
    WHERE id = :m
      AND {MEMBER_WRITABLE_PREDICATE}
""")

# === Update Effective Areas (formwork - opening deductions) ===
UPDATE_EFFECTIVE_AREAS = text(f"""
    -- effective_area = 幾何計算済みの開口控除後面積（B値そのもの）。
    -- B値は net_geometry の段階で開口を幾何減算済みのため、ここで開口を再控除しない（二重控除防止）
    UPDATE members m
    SET effective_area = COALESCE(m.formwork_area_sfcgal, 0)
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :pid
      AND COALESCE(m.is_deleted, false) = false
      AND {MEMBER_WRITABLE_PREDICATE_M}
""")

FLAG_UNQUANTIFIABLE_MEMBERS = text(f"""
    UPDATE members m
    SET needs_review = TRUE,
        -- 人が書いた理由文はシステム文で上書きしない（needs_review は両者とも TRUE で一致）
        review_reason = CASE WHEN {HUMAN_REVIEW_PREDICATE_M} THEN m.review_reason
                             ELSE '型枠面積計算不可（ジオメトリエラーまたは接続エラー）' END
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :pid
      AND m.net_geometry IS NOT NULL
      AND m.formwork_area_sfcgal IS NULL
      AND (m.formwork_area IS NULL OR m.formwork_area = 0)
      AND COALESCE(m.is_deleted, false) = false
      AND {MEMBER_WRITABLE_PREDICATE_M}
      -- 特殊型枠7種は幾何計算(書込B)の対象外。積算式(書込A)で計算されるため対象外とする
      AND m.type NOT IN ('MIZ', 'KMB', 'JTK', 'YDS', 'LAS', 'UCH', 'SUC')
""")

GET_CALCULATION_STATS = text("""
    SELECT 
        COUNT(*) as total,
        SUM(CASE WHEN needs_review = TRUE THEN 1 ELSE 0 END) as needs_review
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :pid
""")

# === Opening Subtraction ===
# 控除面積は COALESCE(o.area, o.width*o.height)（S9・2026-08-07）。
# area は円形開口（π/4·d²）の SSoT。既存行は area=NULL＝従来の width*height のまま
# ＝数値不変（A式 opening_deduction_area と同じ規則・A/B対称）
SELECT_WALL_OPENINGS = text("""
    SELECT o.member_id,
           SUM(COALESCE(o.area, o.width * o.height)) as total_opn_area
    FROM openings o
    JOIN members m ON o.member_id = m.id
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND m.type = 'WAL'
      AND COALESCE(m.is_deleted, false) = false
      AND COALESCE(o.area, o.width * o.height) <= :threshold
    GROUP BY o.member_id
""")

# スラブ開口（階段穴・マンホール等）: 幾何側はスラブ開口を減算しないため、
# 補正層が「閾値超の開口のみ」底面1面分を算術控除する（壁の加算戻しと対称の扱い）
SELECT_SLAB_OPENINGS = text("""
    SELECT o.member_id,
           SUM(COALESCE(o.area, o.width * o.height)) as total_opn_area
    FROM openings o
    JOIN members m ON o.member_id = m.id
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND m.type = 'SLB'
      AND COALESCE(m.is_deleted, false) = false
      AND COALESCE(o.area, o.width * o.height) > :threshold
    GROUP BY o.member_id
""")

# === Cluster Recalculation ===
IDENTIFY_VICTIM_MEMBERS = text("""
    SELECT id FROM members 
    WHERE id != :mid AND floor_id = :fid 
      AND solid_geometry &&& (SELECT solid_geometry FROM members WHERE id = :mid)
""")

INIT_NET_GEOMETRY_FOR_CLUSTER = text("""
    UPDATE members SET net_geometry = solid_geometry 
    WHERE id = ANY(:ids)
""")

FIND_SUBTRAHENDS_FOR_CLUSTER = text("""
    SELECT id, type, ST_AsText(solid_geometry) as wkt FROM members 
    WHERE floor_id = :fid AND solid_geometry &&& (
        SELECT ST_3DExtent(solid_geometry) FROM members WHERE id = ANY(:ids)
    )
""")

DIFF_CLUSTER_MEMBER = text("""
    UPDATE members SET net_geometry = pg_temp.iterative_3d_diff(net_geometry, (
        SELECT ARRAY_AGG(ST_SetSRID(ST_GeomFromText(s_wkt), 0)) FROM UNNEST(:subs) s_wkt
    )) WHERE id = :tid
""")

# 人が1部材を直した直後の再生成。GENERATE_SOLIDS と同じ Z 規約でなければならない
# （ここだけ elevation を足し忘れると、編集した部材だけが 1F の高さへ落ちる）。
UPDATE_MEMBER_GEOMETRY_FROM_PARAMS = text(f"""
    UPDATE members m SET
        geometry = {_CURRENT_PARAMETER_ENVELOPE_SQL},
        solid_geometry = ST_Translate(ST_Extrude(
            ST_Force3D(ST_MakeValid({_CURRENT_PARAMETER_ENVELOPE_SQL})), 0, 0,
            GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3)::float, 0.001)
        ), 0, 0, (
            ROUND(COALESCE(m.pos_z, 0)::numeric / 0.0005, 0) * 0.0005
            + ROUND(COALESCE(f.elevation, 0)::numeric, 3)
            - GREATEST(
                ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001
            ) / 2.0
        )::float)
    FROM floors f
    WHERE m.floor_id = f.id AND m.id = :mid
""")


# =============================================================================
# Phase 1: キャッシュ戦略 - 変更検出クエリ
# =============================================================================

# ジオメトリハッシュの材料:
#   algorithm version, width, height, depth, pos_x, pos_y, pos_z,
#   floors.elevation, type
# pos_z は階内相対なので世界座標は pos_z + elevation で決まる。elevation を材料に
# 入れないと「階の高さを直す → 再計算 → キャッシュヒットで丸ごとスキップ」となり、
# 古い高さのまま『計算済み』表示になる（新しい沈黙を作らないための必須条件）。
# versionと材料順は src.db.geometry_hash がPython/SQL双方の唯一の正典。
_GEOMETRY_HASH_SQL = geometry_hash_sql_expression("m", "f")
_EXPLICIT_GEOMETRY_HASH_SQL = explicit_geometry_hash_sql_expression("m", "f")

# cacheがB系統の完了を要求する母集団。soft-delete済み行は数量対象外であり、正式な
# 特殊型枠7種は形状が正当に縮退し得るA専用型なので、2D/solid/hashを要求しない。
# CHECK / changed検出 / ineligible count / hash保存の全てが必ずこのscopeを共有する。
_SPECIAL_TYPES_SQL = ", ".join(
    f"'{member_type}'" for member_type in SPECIAL_TYPES
)
_GEOMETRY_CACHE_MEMBER_SCOPE_SQL = f"""
COALESCE(m.is_deleted, false) = false
AND COALESCE(m.type, '') NOT IN ({_SPECIAL_TYPES_SQL})
""".strip()

# hashを保存してよい形状の条件。形状とparameterが食い違うhash済み矩形へcurrent hashを
# 保存すると、次回はcache hitして旧位置・旧寸法が恒久化する。実体が存在し、current
# envelopeと一致する導出矩形だけを標準parameter hashのeligibleとする。
# NULL/EMPTYおよび全非矩形は標準hashへ入れない（非矩形はEWKB入りnamespaceを使う）。
_GEOMETRY_CACHE_ELIGIBLE_SQL = f"""
m.geometry IS NOT NULL
AND NOT ST_IsEmpty(m.geometry)
AND ST_IsValid(m.geometry)
AND ({_AXIS_ALIGNED_RECTANGLE_SQL})
AND m.width IS NOT NULL
AND m.depth IS NOT NULL
AND ST_Equals(m.geometry, {_CURRENT_PARAMETER_ENVELOPE_SQL})
""".strip()

# parameter由来の軸平行矩形でないと形状から安全に判別できる、有効な明示geometry。
# 標準hashとは別namespaceに入れ、実形状EWKBもhash材料にする。寸法欠損・位置不整合の
# 軸平行矩形は由来を判別できないため、explicitへ昇格させずcache missを維持する。
_EXPLICIT_GEOMETRY_CACHE_ELIGIBLE_SQL = _VALID_NON_RECTANGLE_SQL

# CHECK / changed検出 / ineligible countが必ず共有するcache-valid契約。
# hash文字列だけでなく、2D eligibilityと導出solidの存在も同時に満たす必要がある。
# PolyhedralSurfaceへST_IsValidは使えないため、solidは非NULLだけを確認する。
_GEOMETRY_CACHE_VALID_SQL = f"""
m.solid_geometry IS NOT NULL
AND (
    (
        m.geometry_hash = {_GEOMETRY_HASH_SQL}
        AND ({_GEOMETRY_CACHE_ELIGIBLE_SQL})
    )
    OR (
        m.geometry_hash = {_EXPLICIT_GEOMETRY_HASH_SQL}
        AND ({_EXPLICIT_GEOMETRY_CACHE_ELIGIBLE_SQL})
    )
)
""".strip()

# 変更された部材を特定（ハッシュ比較）
FIND_CHANGED_MEMBERS = text(f"""
    SELECT m.id, m.type, m.name
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND ({_GEOMETRY_CACHE_MEMBER_SCOPE_SQL})
      AND NOT COALESCE(({_GEOMETRY_CACHE_VALID_SQL}), FALSE)
""")

# 変更部材に影響を受ける「被害者」部材を特定
FIND_VICTIM_MEMBERS_BY_CHANGED = text("""
    SELECT DISTINCT v.id
    FROM members v
    JOIN floors f ON v.floor_id = f.id
    WHERE f.project_id = :project_id
      AND v.id NOT IN (SELECT UNNEST(:changed_ids))
      AND v.solid_geometry IS NOT NULL
      AND EXISTS (
          SELECT 1
          FROM members c
          WHERE c.id = ANY(:changed_ids)
            AND c.solid_geometry IS NOT NULL
            AND c.solid_geometry &&& v.solid_geometry
      )
""")

# ハッシュを一括更新
UPDATE_GEOMETRY_HASHES = text(f"""
    UPDATE members m
    SET geometry_hash = CASE
        WHEN ({_GEOMETRY_CACHE_ELIGIBLE_SQL}) THEN {_GEOMETRY_HASH_SQL}
        WHEN ({_EXPLICIT_GEOMETRY_CACHE_ELIGIBLE_SQL})
        THEN {_EXPLICIT_GEOMETRY_HASH_SQL}
        ELSE m.geometry_hash
    END
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :project_id
      AND ({_GEOMETRY_CACHE_MEMBER_SCOPE_SQL})
""")

COUNT_GEOMETRY_HASH_INELIGIBLE = text(f"""
    SELECT COUNT(*)
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND ({_GEOMETRY_CACHE_MEMBER_SCOPE_SQL})
      AND NOT COALESCE(({_GEOMETRY_CACHE_VALID_SQL}), FALSE)
""")


# =============================================================================
# Phase 1: バッチ計算 - タイプ別一括差分SQL
# =============================================================================

# net_geometryを一括初期化
BATCH_INIT_NET_GEOMETRY = text("""
    UPDATE members m
    SET net_geometry = m.solid_geometry
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :project_id
      AND m.solid_geometry IS NOT NULL
""")

# 特定の部材IDリストに対してnet_geometryを初期化
BATCH_INIT_NET_GEOMETRY_FOR_IDS = text("""
    UPDATE members
    SET net_geometry = solid_geometry
    WHERE id = ANY(:member_ids)
      AND solid_geometry IS NOT NULL
""")

# バッチ差分計算（安全版 - SFCGAL例外をキャッチ）
BATCH_DIFF_BY_TYPE_SAFE = text("""
    WITH targets AS (
        SELECT m.id, m.net_geometry, m.floor_id
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :project_id
          AND m.type = :target_type
          AND m.solid_geometry IS NOT NULL
          AND COALESCE(m.is_deleted, false) = false
    ),
    subtrahends AS (
        SELECT m.id, m.solid_geometry, m.floor_id
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :project_id
          AND m.type = ANY(:subtrahend_types)
          AND m.solid_geometry IS NOT NULL
          AND COALESCE(m.is_deleted, false) = false
    ),
    diffs AS (
        SELECT
            t.id,
            CASE
                WHEN COUNT(s.id) = 0 THEN t.net_geometry
                ELSE
                    pg_temp.iterative_3d_diff(
                        t.net_geometry,
                        array_agg(s.solid_geometry)
                    )
                END as raw_net
        FROM targets t
        LEFT JOIN subtrahends s ON s.floor_id = t.floor_id
            AND s.solid_geometry &&& t.net_geometry
        GROUP BY t.id, t.net_geometry
    ),
    -- PolyhedralSurface を必ず MultiPolygon へ正規化してから ST_IsValid に渡す。
    -- iterative_3d_diff が全減算失敗で target(PolyhedralSurface) をそのまま返すケースでも
    -- ST_IsValid(PolyhedralSurface) の「Unknown geometry type」でクエリ全体が落ちない
    -- (AsyncPG Type 13 エラー対策も兼ねる)
    normed AS (
        SELECT
            d.id,
            CASE WHEN ST_GeometryType(d.raw_net) = 'ST_PolyhedralSurface'
                 THEN (SELECT ST_CollectionExtract(ST_Collect(geom), 3) FROM ST_Dump(d.raw_net))
                 ELSE d.raw_net END as new_net
        FROM diffs d
        WHERE d.raw_net IS NOT NULL
    )
    UPDATE members m
    SET net_geometry = n.new_net
    FROM normed n
    WHERE m.id = n.id
      AND n.new_net IS NOT NULL
      AND ST_IsValid(n.new_net)
""")

# タイプ別の部材カウント取得（進捗計算用）
GET_MEMBER_COUNTS_BY_TYPE = text("""
    SELECT m.type, COUNT(*) as cnt
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND m.solid_geometry IS NOT NULL
    GROUP BY m.type
    ORDER BY CASE m.type
        WHEN 'FND' THEN 1
        WHEN 'COL' THEN 2
        WHEN 'GIR' THEN 3
        WHEN 'BEM' THEN 4
        WHEN 'WAL' THEN 5
        WHEN 'SLB' THEN 6
        ELSE 99
    END
""")

# プロジェクトの総部材数取得
GET_TOTAL_MEMBER_COUNT = text("""
    SELECT COUNT(*)
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND m.solid_geometry IS NOT NULL
""")

# 計算スキップ可能かチェック（キャッシュヒット判定）
CHECK_CACHE_HIT = text(f"""
    SELECT 
        COUNT(*) as total,
        SUM(CASE WHEN geometry_hash IS NOT NULL THEN 1 ELSE 0 END) as with_hash,
        SUM(CASE 
            WHEN COALESCE(({_GEOMETRY_CACHE_VALID_SQL}), FALSE) THEN 1 ELSE 0
        END) as cache_hit
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND ({_GEOMETRY_CACHE_MEMBER_SCOPE_SQL})
""")



# === Formwork Calculation v5.0（第2段: 積算基準補正層） ===
# 面と隣接部材の「実接触面積」を SFCGAL で算出する。
# 面を外向き法線方向に 1mm 押し込んでから上位部材ソリッドと 3D 交差を取ることで、
# 「面一(つらいち)接触」（体積重なりゼロ）でも接触領域が安定して得られる。
# 失敗時は -1（判定不能マーカー）を返し、呼び出し側 Python で安全側（控除なし）に倒す。
CREATE_CONTACT_AREA_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.safe_contact_area(
    face_geom geometry,
    nx float, ny float, nz float,
    other_solid geometry
) RETURNS float AS $$
DECLARE
    nudged geometry;
    inter geometry;
    total float := 0;
    g geometry;
BEGIN
    nudged := ST_Translate(face_geom, nx * 0.001, ny * 0.001, nz * 0.001);
    inter := ST_3DIntersection(nudged, ST_MakeSolid(other_solid));
    IF inter IS NULL OR ST_IsEmpty(inter) THEN
        RETURN 0;
    END IF;
    FOR g IN SELECT (ST_Dump(inter)).geom LOOP
        total := total + pg_temp.calc_3d_polygon_area(g);
    END LOOP;
    RETURN total;
EXCEPTION WHEN OTHERS THEN
    RETURN -1;
END;
$$ LANGUAGE plpgsql;
""")

# === 接触面積の高速経路（2026-08-06 設計変更） ===
# 上の safe_contact_area は面1つ×相手1つごとに SFCGAL の 3D ブーリアンを1回呼ぶ。
# これが積算全体の支配的コストで、実測 1回あたり約25ms・基準案件で 2,244回。
#
# ただし本アプリの部材ソリッドは GENERATE_POLYGONS(ST_MakeEnvelope) →
# GENERATE_SOLIDS(ST_Extrude) で作るため **軸に平行な直方体** であり、
# その面もまた **軸に平行な矩形** になる。この2条件が揃うとき、面を法線方向へ
# 1mm 押し込んだ矩形と相手ソリッドの交差面積は
#   「押し込んだ平面が相手の区間内にあるか」＋「残り2軸の区間の重なりの積」
# で **厳密に** 決まる。3D ブーリアンを解く必要がない。
#
# 実測（2026-08-06・両プロジェクトとも全ペアを1件ずつ突き合わせ）:
#   基準 45e3180f（157部材・3階）  2,244ペア   71.06秒 → 0.70秒
#   フィクスチャ cd781ad8（785部材・5階） 11,220ペア  365.65秒 → 2.32秒
#   SFCGAL の値との差は最大 1.76e-5 m²（SFCGAL 側の三角形分割による丸め誤差）。
#   **控除するか否か（接続部1.0㎡の閾値）が変わる行は両案件とも 0 件＝数量は動かない**
#
# 前提が崩れる形（減算後の net_geometry で矩形でなくなった面・斜めの面・
# 直方体でない相手）は下の CALC_FACE_CONTACTS 側で判別し、従来の SFCGAL 経路へ回す。
# 判別に失敗した時は必ず SFCGAL 側に倒す（速度より数量の正しさを優先する）。

# 相手ソリッドが軸平行の直方体か。判定は座標比較だけで行い SFCGAL を呼ばない
# （速くするための判定自体が SFCGAL を呼んでは本末転倒になる）。
CREATE_IS_AXIS_BOX_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.is_axis_aligned_box(solid geometry)
RETURNS boolean AS $$
DECLARE
    tol float := 1e-6;   -- 座標は mm 単位でスナップ済み。1μm 以内なら同一点とみなす
    xmin float; xmax float; ymin float; ymax float; zmin float; zmax float;
    off_corner int;
    distinct_corners int;
    patch geometry;
    pxmin float; pxmax float; pymin float; pymax float; pzmin float; pzmax float;
    flat_x boolean; flat_y boolean; flat_z boolean;
    face_bit int;
    face_mask int := 0;
BEGIN
    IF solid IS NULL OR ST_IsEmpty(solid) THEN RETURN false; END IF;
    -- 押し出した直方体は必ず6面。減算後の立体・複合形状はここで外れる
    IF ST_NumGeometries(solid) <> 6 THEN RETURN false; END IF;

    xmin := ST_XMin(solid); xmax := ST_XMax(solid);
    ymin := ST_YMin(solid); ymax := ST_YMax(solid);
    zmin := ST_ZMin(solid); zmax := ST_ZMax(solid);

    -- どれかの軸で厚みが潰れた立体は、面の表裏（どちら側に接触するか）を
    -- 区間だけでは決められないため箱として扱わない
    IF xmax - xmin <= tol OR ymax - ymin <= tol OR zmax - zmin <= tol THEN
        RETURN false;
    END IF;

    -- 全頂点が外接直方体の8隅のいずれかに乗ること。
    -- L字・斜め切り・面取りなど、隅以外に頂点を持つ形はここで外れる
    SELECT COUNT(*) INTO off_corner
      FROM ST_DumpPoints(solid) dp
     WHERE LEAST(ABS(ST_X(dp.geom) - xmin), ABS(ST_X(dp.geom) - xmax)) > tol
        OR LEAST(ABS(ST_Y(dp.geom) - ymin), ABS(ST_Y(dp.geom) - ymax)) > tol
        OR LEAST(ABS(COALESCE(ST_Z(dp.geom), 0) - zmin),
                 ABS(COALESCE(ST_Z(dp.geom), 0) - zmax)) > tol;
    IF off_corner > 0 THEN RETURN false; END IF;

    -- 相異なる頂点がちょうど8個であること（2026-08-06 敵対レビュー是正）。
    -- 「6面・全頂点が8隅上」だけでは、底面を対角線で2枚に割った四角錐
    -- （6パッチ・頂点5個・全て隅上）が箱と誤判定され、区間演算が実際より
    -- 大きい接触＝過大控除＝数量の下振れを生む
    SELECT COUNT(DISTINCT (ROUND(ST_X(dp.geom)::numeric, 6),
                           ROUND(ST_Y(dp.geom)::numeric, 6),
                           ROUND(COALESCE(ST_Z(dp.geom), 0)::numeric, 6)))
      INTO distinct_corners
      FROM ST_DumpPoints(solid) dp;
    IF distinct_corners <> 8 THEN RETURN false; END IF;

    -- 各パッチが「外接直方体の1つの面をちょうど覆う四角形」であること。
    --   ・5点リング（矩形の閉リング）
    --   ・ちょうど1軸で平坦（斜めのパッチを排除）
    --   ・平坦座標が外接直方体の境界（内部を横切る仕切り面を排除）
    --   ・残り2軸でパッチの範囲＝立体の範囲（面の一部しか覆わない形を排除）
    --   ・6つの (軸,側) が1枚ずつ（同じ面に2枚・欠けた面を排除）
    -- ここまで満たせば境界は直方体の境界そのもの＝区間演算の前提が厳密に成立する
    FOR patch IN SELECT (ST_Dump(solid)).geom LOOP
        IF ST_NPoints(patch) <> 5 THEN RETURN false; END IF;
        pxmin := ST_XMin(patch); pxmax := ST_XMax(patch);
        pymin := ST_YMin(patch); pymax := ST_YMax(patch);
        pzmin := ST_ZMin(patch); pzmax := ST_ZMax(patch);
        flat_x := (pxmax - pxmin) <= tol;
        flat_y := (pymax - pymin) <= tol;
        flat_z := (pzmax - pzmin) <= tol;
        IF (flat_x::int + flat_y::int + flat_z::int) <> 1 THEN RETURN false; END IF;
        IF flat_x THEN
            IF ABS(pymin - ymin) > tol OR ABS(pymax - ymax) > tol
               OR ABS(pzmin - zmin) > tol OR ABS(pzmax - zmax) > tol THEN
                RETURN false;
            END IF;
            IF ABS(pxmin - xmin) <= tol THEN face_bit := 1;
            ELSIF ABS(pxmin - xmax) <= tol THEN face_bit := 2;
            ELSE RETURN false; END IF;
        ELSIF flat_y THEN
            IF ABS(pxmin - xmin) > tol OR ABS(pxmax - xmax) > tol
               OR ABS(pzmin - zmin) > tol OR ABS(pzmax - zmax) > tol THEN
                RETURN false;
            END IF;
            IF ABS(pymin - ymin) <= tol THEN face_bit := 4;
            ELSIF ABS(pymin - ymax) <= tol THEN face_bit := 8;
            ELSE RETURN false; END IF;
        ELSE
            IF ABS(pxmin - xmin) > tol OR ABS(pxmax - xmax) > tol
               OR ABS(pymin - ymin) > tol OR ABS(pymax - ymax) > tol THEN
                RETURN false;
            END IF;
            IF ABS(pzmin - zmin) <= tol THEN face_bit := 16;
            ELSIF ABS(pzmin - zmax) <= tol THEN face_bit := 32;
            ELSE RETURN false; END IF;
        END IF;
        IF (face_mask & face_bit) <> 0 THEN RETURN false; END IF;
        face_mask := face_mask | face_bit;
    END LOOP;
    RETURN face_mask = 63;
EXCEPTION WHEN OTHERS THEN
    -- 判定できない形は「箱ではない」に倒す＝SFCGAL 経路へ回るだけで数量は変わらない
    RETURN false;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

# 軸平行の矩形面 × 軸平行の直方体に限った接触面積。区間の重なりだけで解く。
# 適用条件を満たさない入力には -1（判定不能マーカー）を返す。これは safe_contact_area の
# 失敗時と同じ値で、Python 層は「控除しない（数量は多め＝施工者の安全側）」に倒す。
CREATE_FAST_CONTACT_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.fast_contact_area(
    face_geom geometry,
    nx float, ny float, nz float,
    other_solid geometry
) RETURNS float AS $$
DECLARE
    plane float;   -- 面を法線方向へ 1mm 押し込んだ位置（safe_contact_area の nudge と同値）
    d1 float;
    d2 float;
BEGIN
    IF ABS(nx) > 0.999999 THEN
        plane := ST_XMin(face_geom) + nx * 0.001;
        IF plane < ST_XMin(other_solid) OR plane > ST_XMax(other_solid) THEN
            RETURN 0;
        END IF;
        d1 := LEAST(ST_YMax(face_geom), ST_YMax(other_solid))
            - GREATEST(ST_YMin(face_geom), ST_YMin(other_solid));
        d2 := LEAST(ST_ZMax(face_geom), ST_ZMax(other_solid))
            - GREATEST(ST_ZMin(face_geom), ST_ZMin(other_solid));
    ELSIF ABS(ny) > 0.999999 THEN
        plane := ST_YMin(face_geom) + ny * 0.001;
        IF plane < ST_YMin(other_solid) OR plane > ST_YMax(other_solid) THEN
            RETURN 0;
        END IF;
        d1 := LEAST(ST_XMax(face_geom), ST_XMax(other_solid))
            - GREATEST(ST_XMin(face_geom), ST_XMin(other_solid));
        d2 := LEAST(ST_ZMax(face_geom), ST_ZMax(other_solid))
            - GREATEST(ST_ZMin(face_geom), ST_ZMin(other_solid));
    ELSIF ABS(nz) > 0.999999 THEN
        plane := ST_ZMin(face_geom) + nz * 0.001;
        IF plane < ST_ZMin(other_solid) OR plane > ST_ZMax(other_solid) THEN
            RETURN 0;
        END IF;
        d1 := LEAST(ST_XMax(face_geom), ST_XMax(other_solid))
            - GREATEST(ST_XMin(face_geom), ST_XMin(other_solid));
        d2 := LEAST(ST_YMax(face_geom), ST_YMax(other_solid))
            - GREATEST(ST_YMin(face_geom), ST_YMin(other_solid));
    ELSE
        -- 軸に平行でない面は区間だけでは解けない（呼び出し側が弾く想定の防御）
        RETURN -1;
    END IF;
    RETURN GREATEST(d1, 0) * GREATEST(d2, 0);
EXCEPTION WHEN OTHERS THEN
    RETURN -1;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

# 面単位の生データ＋接触内訳を返す（集計・閾値判定は Python 層で行う）。
# 列: member_id, member_type, face_idx, face_kind(side/bottom), face_area,
#     other_id, other_type, contact_area（接触なしの面は other_* が NULL の1行）,
#     contact_method（'fast'=区間演算 / 'sfcgal'=3Dブーリアン。どちらで求めた値かの記録）
_CALC_FACE_CONTACTS_TEMPLATE = """
WITH box_flags AS MATERIALIZED (
    -- 接触相手が軸平行の直方体かを **部材ごとに1回だけ** 判定する。
    -- 面×相手のペアごとに判定すると回数が2桁増え（基準案件で 157回 vs 2,244回）、
    -- 判定コスト自体が高速化の効果を食い潰す。
    -- MATERIALIZED を外すと PostgreSQL が下の LATERAL へインライン展開でき、
    -- ペアごとの評価に戻り得るため明示している
    SELECT m.id, pg_temp.is_axis_aligned_box(m.solid_geometry) AS is_box
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      {floor_filter}
      AND COALESCE(m.is_deleted, false) = false
      AND m.solid_geometry IS NOT NULL
),
face_dump AS (
    SELECT
        m.id,
        m.floor_id,
        m.type,
        -- face_idx は WITH ORDINALITY の連番（部材内で常に一意）。
        -- 旧 d.path[1] は入れ子ジオメトリでピース番号に潰れ、複数の面が同一キーに
        -- 畳まれて面積が過小になり得た（2026-07-31 敵対レビュー・現行格納形では等価）
        d.face_ord AS face_idx,
        d.geom as face_geom,
        m.width,
        m.depth,
        m.bottom_face_policy,
        m.solid_geometry as solid
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    CROSS JOIN LATERAL ST_Dump(
        CASE
            WHEN ST_GeometryType(COALESCE(m.net_geometry, m.solid_geometry)) = 'ST_PolyhedralSurface'
            THEN COALESCE(m.net_geometry, m.solid_geometry)
            ELSE ST_Force3D(COALESCE(m.net_geometry, m.solid_geometry))
        END
    ) WITH ORDINALITY AS d(path, geom, face_ord)
    WHERE f.project_id = :project_id
      {floor_filter}
      AND COALESCE(m.is_deleted, false) = false
),
valid_faces AS (
    SELECT * FROM face_dump fd
    WHERE ST_GeometryType(fd.face_geom) IN ('ST_Polygon', 'ST_Triangle')
      AND pg_temp.calc_3d_polygon_area(fd.face_geom) > 0.0001
),
face_props AS (
    SELECT
        fd.id,
        -- 接触相手を同一階に限定するため階IDを最後まで持ち回る（下の LATERAL で使う）
        fd.floor_id,
        fd.type,
        fd.face_idx,
        fd.face_geom,
        -- 小口判定に長手方向が要るため部材の平面寸法を持ち回る
        fd.width,
        fd.depth,
        fd.bottom_face_policy,
        pg_temp.calc_outward_normal(fd.face_geom, ST_Centroid(ST_CollectionExtract(fd.solid, 3))) as outward_normal,
        pg_temp.calc_3d_polygon_area(fd.face_geom) as face_area
    FROM valid_faces fd
),
side_faces AS (
    SELECT
        fp.id,
        fp.floor_id,
        fp.type,
        fp.face_idx,
        fp.face_geom,
        fp.outward_normal,
        fp.face_area,
        CASE WHEN ST_Z(fp.outward_normal) < -0.9 THEN 'bottom' ELSE 'side' END as face_kind,
        -- 小口（こぐち）＝部材の「端部の見付け面」。
        --   スラブ: 板の外周の厚み部分（側面すべて）
        --   梁・地中梁・壁: 長手方向の両端にある面（法線が長手軸と平行）
        --   柱: 4側面はいずれも型枠であって小口ではない
        -- 拾うか拾わないかは現場によって変わるため、案件設定で切り替える
        -- （檀社長ヒアリング回答「現場による」・2026-07-31）
        CASE
            WHEN ST_Z(fp.outward_normal) < -0.9 THEN false
            WHEN fp.type IN ('SLB', 'SLA') THEN true
            WHEN fp.type IN ('GIR', 'BEM', 'FGB', 'WAL') THEN
                CASE WHEN COALESCE(fp.width, 0) >= COALESCE(fp.depth, 0)
                     THEN ABS(ST_X(fp.outward_normal)) > 0.9
                     ELSE ABS(ST_Y(fp.outward_normal)) > 0.9 END
            ELSE false
        END as is_edge_face,
        -- 耐圧盤・土間の底面（2026-08-06 S3）: 実務は捨てコン直打ちで底面型枠を
        -- 組まないのが通例だが、どの板を「不要」とするかは檀社長未決のため
        -- ソフトに固定しない。人が部材ごとに 'exclude' を選んだ底面だけ
        -- 集計から外す（未指定 NULL は現状維持＝計上する。数量は減る方向にしか動かない）
        CASE
            WHEN ST_Z(fp.outward_normal) < -0.9
                 AND fp.bottom_face_policy = 'exclude'
            THEN true ELSE false
        END as is_excluded_bottom,
        -- 面が「軸に平行な矩形」か（接触面積の高速経路の適用条件・2026-08-06）。
        -- 5点リング（矩形の閉リング）で、法線が軸と一致し、面積が外接矩形の面積と
        -- 一致すること。面は net_geometry（他部材を 3D 減算した結果）から取るため、
        -- 減算で欠けて矩形でなくなることがある。その面を外接矩形で近似すると
        -- 接触面積が過大になり、控除が効きすぎて数量が下振れする
        -- （＝請求できるはずの型枠が消える）。false の面は従来どおり SFCGAL へ回す。
        -- 5点条件の意図（2026-08-06 敵対レビュー是正）: 面積照合に使う
        -- calc_3d_polygon_area は外周リングしか測らないため、外周が矩形のまま
        -- 内側に穴を持つ面は面積が一致してすり抜ける。現行の格納形（SFCGAL の
        -- ブーリアン結果は三角形分割）では穴あき単一ポリゴンは生まれないが、
        -- 生まれた瞬間に数量が黙って狂う構造を許さない。穴あき面は点数が
        -- 5+穴分で必ず 5 を超えるため、この1条件で構造的に高速経路から外れる
        CASE
            WHEN ST_NPoints(fp.face_geom) <> 5 THEN false
            WHEN ABS(ST_X(fp.outward_normal)) > 0.999999 THEN
                 ABS(fp.face_area
                     - (ST_YMax(fp.face_geom) - ST_YMin(fp.face_geom))
                     * (ST_ZMax(fp.face_geom) - ST_ZMin(fp.face_geom))) <= 1e-6
            WHEN ABS(ST_Y(fp.outward_normal)) > 0.999999 THEN
                 ABS(fp.face_area
                     - (ST_XMax(fp.face_geom) - ST_XMin(fp.face_geom))
                     * (ST_ZMax(fp.face_geom) - ST_ZMin(fp.face_geom))) <= 1e-6
            WHEN ABS(ST_Z(fp.outward_normal)) > 0.999999 THEN
                 ABS(fp.face_area
                     - (ST_XMax(fp.face_geom) - ST_XMin(fp.face_geom))
                     * (ST_YMax(fp.face_geom) - ST_YMin(fp.face_geom))) <= 1e-6
            ELSE false
        END as is_axis_rect
    FROM face_props fp
    WHERE face_area > 0.0001
      AND (
        ABS(ST_Z(outward_normal)) < 0.9
        OR (
            ST_Z(outward_normal) < -0.9
            AND type IN ('GIR', 'BEM', 'SLA', 'SLB', 'FGB')
        )
      )
      AND ST_Z(outward_normal) < 0.9
)
SELECT
    sf.id AS member_id,
    sf.type AS member_type,
    sf.face_idx,
    sf.face_kind,
    sf.is_edge_face,
    sf.is_excluded_bottom,
    sf.face_area,
    m2.id AS other_id,
    m2.type AS other_type,
    -- 相手の符号（C1・G12 等）。人が控除を検算するとき「何と接触して引かれたか」は
    -- 部材種別(COL/GIR)だけでは特定できず、図面と突き合わせられない（2026-08-03 段階3-4）
    m2.name AS other_name,
    -- どちらの方法で接触面積を出したかを残す（2026-08-06）。
    -- 高速経路から外れた面・相手がどれだけ出たかを呼び出し側がログに出せるようにする。
    -- 黙って遅い経路へ落ちていると、性能が戻った理由を後から追えない
    CASE WHEN m2.id IS NULL THEN NULL
         WHEN sf.is_axis_rect AND m2.is_box THEN 'fast'
         ELSE 'sfcgal'
    END AS contact_method,
    CASE
        WHEN m2.id IS NULL THEN NULL
        -- 軸平行の矩形面 × 軸平行の直方体は区間の重なりで厳密に解ける（3D交差は不要）
        WHEN sf.is_axis_rect AND m2.is_box THEN pg_temp.fast_contact_area(
             sf.face_geom,
             ST_X(sf.outward_normal), ST_Y(sf.outward_normal), ST_Z(sf.outward_normal),
             m2.solid_geometry
         )
        ELSE pg_temp.safe_contact_area(
             sf.face_geom,
             ST_X(sf.outward_normal), ST_Y(sf.outward_normal), ST_Z(sf.outward_normal),
             m2.solid_geometry
         )
    END AS contact_area
FROM side_faces sf
LEFT JOIN LATERAL (
    SELECT m2.id, m2.type, m2.name, m2.solid_geometry, bf.is_box
    FROM members m2
    JOIN box_flags bf ON bf.id = m2.id
    WHERE
      -- 接触相手は**同一階**に限る（2026-08-02 段階2）。
      -- 旧実装は「案件が同じ」だけを条件にしていて階の一致条件が無く、
      -- 全階が同じZ帯に重なっていた状態と相まって「3階の柱が2階の壁と接触」と
      -- 判定され、控除に効いて多階案件の数量が下振れしていた（監査 critical #2）。
      -- 階をまたぐ接触を扱う例外は入れない（必要という根拠が現時点で無い）。
      -- floor_id 一致はプロジェクト一致より強い条件なので、テナント境界も同時に満たす
      -- （floors.project_id 経由で必ず同一案件の階になる）。
          m2.floor_id = sf.floor_id
      AND m2.id != sf.id
      AND COALESCE(m2.is_deleted, false) = false
      AND m2.solid_geometry IS NOT NULL
      AND m2.solid_geometry &&& sf.face_geom
      AND pg_temp.get_priority(m2.type) < pg_temp.get_priority(sf.type)
) m2 ON true
"""

# 案件まるごと1回で引く版（従来どおり。単発の検証・ベンチで使う）
CALC_FACE_CONTACTS = text(_CALC_FACE_CONTACTS_TEMPLATE.format(floor_filter=""))

# 階を1つだけ引く版（2026-08-02 段階2-4）。
# 接触相手は上の LATERAL が `m2.floor_id = sf.floor_id` で同一階に閉じているため、
# 全階ぶんを順に引いて連結した結果は CALC_FACE_CONTACTS の結果と行集合として等しい。
# 分ける目的は数量ではなく **進捗を階単位で出せるようにすること**（5階の実測で
# この段階だけ286〜344秒かかり、その間ずっと無更新だった）。
CALC_FACE_CONTACTS_ONE_FLOOR = text(_CALC_FACE_CONTACTS_TEMPLATE.format(
    floor_filter="AND m.floor_id = CAST(:floor_id AS uuid)"))

# 階の一覧（下から順・名前つき）。階単位に分けて回す側が使う
LIST_FLOORS_ORDERED = text("""
    SELECT id, name FROM floors
    WHERE project_id = CAST(:project_id AS uuid)
    ORDER BY COALESCE(elevation, 0), name
""")
