"""
Spatial Calculation Queries
Separated from SpatialCalculationServiceV2 for better maintainability and readability.
"""

from sqlalchemy import text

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
    ring geometry; n_points int;
    p0 geometry; pi geometry; pi1 geometry;
    area float := 0;
    vax float; vay float; vaz float;
    vbx float; vby float; vbz float;
    cx float; cy float; cz float;
    i int;
BEGIN
    IF ST_GeometryType(geom) != 'ST_Polygon' THEN RETURN 0; END IF;
    ring := ST_ExteriorRing(geom);
    n_points := ST_NPoints(ring);
    IF n_points < 4 THEN RETURN 0; END IF;
    
    p0 := ST_PointN(ring, 1);
    FOR i IN 2..n_points-1 LOOP
        pi := ST_PointN(ring, i);
        pi1 := ST_PointN(ring, i+1);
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

CREATE_PRIORITY_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.get_priority(member_type varchar)
RETURNS int AS $$
BEGIN
    RETURN CASE member_type
        WHEN 'FND' THEN 1
        WHEN 'FGB' THEN 1
        WHEN 'COL' THEN 2
        WHEN 'GIR' THEN 3
        WHEN 'BEM' THEN 3
        WHEN 'WAL' THEN 4
        WHEN 'SLA' THEN 5
        WHEN 'PAR' THEN 5
        ELSE 6
    END;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

# === Auto Healing ===
HEAL_VERTICAL_ALIGNMENT = text("""
    UPDATE members m SET pos_z = m.pos_z + f.elevation,
        integrity_message = 'Auto-Healed: Vertical Alignment'
    FROM floors f WHERE m.floor_id = f.id AND f.project_id = :project_id
      AND f.elevation > 1.0 AND m.pos_z < (f.elevation - 1.0)
""")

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
GENERATE_POLYGONS = text("""
UPDATE members m SET geometry = ST_SnapToGrid(ST_MakeEnvelope(
        ROUND(m.pos_x::numeric, 3)::float - ROUND(m.width::numeric, 3)::float/2, 
        ROUND(m.pos_y::numeric, 3)::float - ROUND(m.depth::numeric, 3)::float/2,
        ROUND(m.pos_x::numeric, 3)::float + ROUND(m.width::numeric, 3)::float/2, 
        ROUND(m.pos_y::numeric, 3)::float + ROUND(m.depth::numeric, 3)::float/2, 0
    ), 0.001)
FROM floors f WHERE m.floor_id = f.id AND f.project_id = :project_id
  AND m.width IS NOT NULL AND m.depth IS NOT NULL;
""")

GENERATE_SOLIDS = text("""
UPDATE members m SET solid_geometry = ST_Translate(ST_Extrude(
        ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)), 0, 0, 
        GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3)::float, 0.001)
    ), 0, 0, ROUND(COALESCE(m.pos_z, 0)::numeric, 3)::float)
FROM floors f WHERE m.floor_id = f.id AND f.project_id = :project_id AND m.geometry IS NOT NULL;
""")

# === Formwork Calculation (v4.0) ===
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
        fd.type,
        fd.face_geom,
        pg_temp.calc_outward_normal(fd.face_geom, ST_Centroid(ST_CollectionExtract(fd.solid, 3))) as outward_normal,
        pg_temp.calc_3d_polygon_area(fd.face_geom) as face_area
    FROM valid_faces fd
),
side_faces AS (
    -- 3. Filter for Formwork Faces (Sides + Bottoms)
    SELECT 
        fp.id, 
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
            JOIN floors f2 ON m2.floor_id = f2.id
            CROSS JOIN LATERAL (
                SELECT ST_Translate(
                    sf.face_center, 
                    ST_X(sf.outward_normal) * 0.001, 
                    ST_Y(sf.outward_normal) * 0.001, 
                    ST_Z(sf.outward_normal) * 0.001
                ) as nudged_pt
            ) pt
            WHERE f2.project_id = :project_id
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

# === Update Formwork Results ===
UPDATE_FORMWORK_RESULT = text("""
    UPDATE members
    SET formwork_area_sfcgal = :a,
        needs_review = FALSE,
        review_reason = NULL
    WHERE id = :m
      AND COALESCE(is_locked, false) = false
""")

# === Update Effective Areas (formwork - opening deductions) ===
UPDATE_EFFECTIVE_AREAS = text("""
    UPDATE members m
    SET effective_area = COALESCE(m.formwork_area_sfcgal, 0)
        - COALESCE((
            SELECT SUM(o.area)
            FROM openings o
            WHERE o.member_id = m.id AND o.is_deducted = TRUE
        ), 0)
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :pid
      AND COALESCE(m.is_deleted, false) = false
""")

FLAG_UNQUANTIFIABLE_MEMBERS = text("""
    UPDATE members m
    SET needs_review = TRUE,
        review_reason = '型枠面積計算不可（ジオメトリエラーまたは接続エラー）'
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :pid
      AND m.net_geometry IS NOT NULL
      AND m.formwork_area_sfcgal IS NULL
      AND (m.formwork_area IS NULL OR m.formwork_area = 0)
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
SELECT_WALL_OPENINGS = text("""
    SELECT o.member_id, SUM(o.width * o.height) as total_opn_area
    FROM openings o
    JOIN members m ON o.member_id = m.id
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND (o.width * o.height) <= :threshold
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

UPDATE_MEMBER_GEOMETRY_FROM_PARAMS = text("""
    UPDATE members m SET 
        geometry = ST_SnapToGrid(ST_MakeEnvelope(
            m.pos_x - m.width/2, m.pos_y - m.depth/2,
            m.pos_x + m.width/2, m.pos_y + m.depth/2, 0
        ), 0.001),
        solid_geometry = ST_Translate(ST_Extrude(
            ST_MakeValid(ST_SnapToGrid(ST_MakeEnvelope(
                m.pos_x - m.width/2, m.pos_y - m.depth/2,
                m.pos_x + m.width/2, m.pos_y + m.depth/2, 0
            ), 0.001)), 0, 0, GREATEST(COALESCE(m.height, 3.0), 0.001)
        ), 0, 0, COALESCE(m.pos_z, 0))
    WHERE id = :mid
""")


# =============================================================================
# Phase 1: キャッシュ戦略 - 変更検出クエリ
# =============================================================================

# ジオメトリハッシュ計算SQL
COMPUTE_GEOMETRY_HASH = text("""
    encode(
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
""")

# 変更された部材を特定（ハッシュ比較）
FIND_CHANGED_MEMBERS = text("""
    SELECT m.id, m.type, m.name
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND (
          m.geometry_hash IS NULL
          OR m.geometry_hash != encode(
              sha256(
                  (ROUND(COALESCE(m.width, 0)::numeric, 3)::text || ':' ||
                   ROUND(COALESCE(m.height, 0)::numeric, 3)::text || ':' ||
                   ROUND(COALESCE(m.depth, 0)::numeric, 3)::text || ':' ||
                   ROUND(COALESCE(m.pos_x, 0)::numeric, 3)::text || ':' ||
                   ROUND(COALESCE(m.pos_y, 0)::numeric, 3)::text || ':' ||
                   ROUND(COALESCE(m.pos_z, 0)::numeric, 3)::text || ':' ||
                   COALESCE(m.type, 'OTH'))::bytea
              ), 'hex'
          )
      )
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
UPDATE_GEOMETRY_HASHES = text("""
    UPDATE members m
    SET geometry_hash = encode(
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
    FROM floors f
    WHERE m.floor_id = f.id AND f.project_id = :project_id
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

# バッチ差分計算（タイプ別）
# 対象タイプの部材に対して、上位タイプとの干渉を一括で引く
BATCH_DIFF_BY_TYPE = text("""
    UPDATE members target
    SET net_geometry = (
        SELECT COALESCE(
            ST_Force3D(
                ST_3DDifference(
                    target.net_geometry,
                    (SELECT ST_Union(s.solid_geometry)
                     FROM members s
                     JOIN floors fs ON s.floor_id = fs.id
                     WHERE fs.project_id = :project_id
                       AND s.type = ANY(:subtrahend_types)
                       AND s.solid_geometry IS NOT NULL
                       -- Explicit Z-Range Check (Robust against 2D fallback)
                       AND ST_ZMax(s.solid_geometry) >= ST_ZMin(target.net_geometry)
                       AND ST_ZMin(s.solid_geometry) <= ST_ZMax(target.net_geometry)
                       AND s.solid_geometry &&& target.net_geometry
                       AND ST_3DIntersects(
                           ST_CollectionExtract(s.solid_geometry, 3), 
                           ST_CollectionExtract(target.net_geometry, 3)
                       )
                    )
                )
            ),
            target.net_geometry
        )
    )
    FROM floors f
    WHERE target.floor_id = f.id
      AND f.project_id = :project_id
      AND target.type = :target_type
      AND target.solid_geometry IS NOT NULL
      AND EXISTS (
          SELECT 1
          FROM members s
          JOIN floors fs ON s.floor_id = fs.id
          WHERE fs.project_id = :project_id
            AND s.type = ANY(:subtrahend_types)
            AND s.solid_geometry IS NOT NULL
            -- Explicit Z-Range Check (Robust against 2D fallback)
            AND ST_ZMax(s.solid_geometry) >= ST_ZMin(target.net_geometry)
            AND ST_ZMin(s.solid_geometry) <= ST_ZMax(target.net_geometry)
            AND s.solid_geometry &&& target.net_geometry
            AND ST_3DIntersects(
                ST_CollectionExtract(s.solid_geometry, 3), 
                ST_CollectionExtract(target.net_geometry, 3)
            )
      )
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
    ),
    subtrahends AS (
        SELECT m.id, m.solid_geometry, m.floor_id
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :project_id
          AND m.type = ANY(:subtrahend_types)
          AND m.solid_geometry IS NOT NULL
    ),
    diffs AS (
        SELECT 
            t.id,
            CASE 
                -- P-002 Fix: Proper WHEN clause for no subtrahends with Type Conversion
                -- Ensure we never return PolyhedralSurface to prevents AsyncPG Type 13 errors
                WHEN COUNT(s.id) = 0 THEN 
                    CASE WHEN ST_GeometryType(t.net_geometry) = 'ST_PolyhedralSurface'
                    THEN (SELECT ST_CollectionExtract(ST_Collect(geom), 3) FROM ST_Dump(t.net_geometry))
                    ELSE t.net_geometry END
                ELSE 
                ELSE 
                    pg_temp.iterative_3d_diff(
                        t.net_geometry,
                        array_agg(s.solid_geometry)
                    )
                END as new_net
        FROM targets t
        LEFT JOIN subtrahends s ON s.floor_id = t.floor_id
            AND s.solid_geometry &&& t.net_geometry
        GROUP BY t.id, t.net_geometry
    )
    UPDATE members m
    SET net_geometry = d.new_net
    FROM diffs d
    WHERE m.id = d.id
      AND d.new_net IS NOT NULL
      AND ST_IsValid(d.new_net)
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
CHECK_CACHE_HIT = text("""
    SELECT 
        COUNT(*) as total,
        SUM(CASE WHEN geometry_hash IS NOT NULL THEN 1 ELSE 0 END) as with_hash,
        SUM(CASE 
            WHEN geometry_hash = encode(
                sha256(
                    (ROUND(COALESCE(width, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(height, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(depth, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(pos_x, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(pos_y, 0)::numeric, 3)::text || ':' ||
                     ROUND(COALESCE(pos_z, 0)::numeric, 3)::text || ':' ||
                     COALESCE(type, 'OTH'))::bytea
                ), 'hex'
            ) THEN 1 ELSE 0 
        END) as cache_hit
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
""")


