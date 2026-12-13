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
from src.services.calculation_constants import (
    BASE_SLAB_ORDER_KIND,
    BASE_SLAB_POLICY,
    BASE_SLAB_TYPES,
    BOTTOM_FACE_EXCLUDED_POLICIES,
    COLUMN_THROUGH_ORDER,
    CONTACT_GAP_M,
    CONTACT_PROBE_M,
    CONTACT_REACH_M,
    NO_SUBTRACTION_PAIRS,
    ORDER_KIND_PRIORITY_MAP,
    PRIORITY_MAP,
    SAME_TYPE_ORDERED_TYPES,
    SMALL_OPENING_THRESHOLD,
    WALL_STRUCTURE_PRIORITY_MAP,
    WALL_STRUCTURE_SLAB_TYPES,
    WALL_STRUCTURE_WALL_TYPES,
    member_cuts,
)
from src.services.special_formwork_service import SPECIAL_TYPES


# === 接しているかの判定（幾何 B のすべての接続の所が使う唯一の式・2026-11-13 計画の追記 10） ===
# 面（位置 plane・外向きの符号 direction）の外側 CONTACT_PROBE_M（0.25mm）〜CONTACT_REACH_M（2.25mm）の区間と、相手の
# 法線の向きの区間 [lo, hi] が交わるか。下端は 2026-11-12 の押し出し（格子の半分）と同じなので、ぴったり接する面と
# 0.5mm の重なりは今までどおり接続（台帳 5）。上端で、AI が読んだ位置の誤差の 2mm 以下のすき間も接続にする
# （CONTACT_GAP_M。2.0mm は拾い 2.5mm は拾わない）。区間演算・壁の接触の帯・梁と床板・外形の帯を切る部材がこれを使う。
def contact_reach_sql(plane: str, direction: str, lo: str, hi: str) -> str:
    return (f"(CASE WHEN ({direction}) > 0 "
            f"THEN ({hi}) >= ({plane}) + {CONTACT_PROBE_M} AND ({lo}) <= ({plane}) + {CONTACT_REACH_M} "
            f"ELSE ({lo}) <= ({plane}) - {CONTACT_PROBE_M} AND ({hi}) >= ({plane}) - {CONTACT_REACH_M} END)")


# 軸に平行な面から、相手の外接の箱の近い側までのすき間（m・法線の向き。0 以下は接する・重なる。斜めの面は NULL）。
# SFCGAL の経路の測り直しと、根拠の印（すき間で接続とみなした接続の gap_mm）に使う
def contact_gap_sql(face: str, nx: str, ny: str, nz: str, other: str) -> str:
    return (f"(CASE WHEN ABS({nx}) > 0.999999 THEN CASE WHEN ({nx}) > 0 THEN ST_XMin({other}) - ST_XMax({face}) "
            f"ELSE ST_XMin({face}) - ST_XMax({other}) END "
            f"WHEN ABS({ny}) > 0.999999 THEN CASE WHEN ({ny}) > 0 THEN ST_YMin({other}) - ST_YMax({face}) "
            f"ELSE ST_YMin({face}) - ST_YMax({other}) END "
            f"WHEN ABS({nz}) > 0.999999 THEN CASE WHEN ({nz}) > 0 THEN ST_ZMin({other}) - ST_ZMax({face}) "
            f"ELSE ST_ZMin({face}) - ST_ZMax({other}) END END)")


# 候補の絞り込み（&&&）に使う、届く距離だけ広げた外接の箱（すき間で向き合う相手を落とさない）
def reach_box_sql(geometry: str) -> str:
    return f"ST_Expand({geometry}, {CONTACT_REACH_M})"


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

WALL_PRISM_CACHE_DDL = """
CREATE TEMP TABLE IF NOT EXISTS wall_prism_results (
    geometry_hash text PRIMARY KEY,
    geometry_wkb bytea NOT NULL,
    volume double precision NOT NULL
) ON COMMIT PRESERVE ROWS
"""
CREATE_WALL_PRISM_CACHE = text(WALL_PRISM_CACHE_DDL)

# 軸に平行な箱どうしの差（pg_temp.axis_box_difference）が接続ごとに覚える結果の表。関数の中の CREATE と同じ定義
# （試験 test_axis_box_cache_ddl_matches_the_function が守る）。体積の照合（verify_calculation）は、正味の立体がこの表の
# 結果と同じ形の部材だけ、覚えた 10 進の体積を使い、重い ST_Volume を飛ばす（別の接続では表が空で、今までどおり測る）
AXIS_BOX_CACHE_DDL = """CREATE TEMP TABLE IF NOT EXISTS axis_box_results (
        key text PRIMARY KEY, target_wkb bytea NOT NULL, cuts_wkb bytea[] NOT NULL,
        geom geometry NOT NULL, gross_raw numeric NOT NULL, remaining_raw numeric NOT NULL,
        gross_grid numeric NOT NULL, remaining_grid numeric NOT NULL)"""
CREATE_AXIS_BOX_CACHE = text(AXIS_BOX_CACHE_DDL)
RESET_WALL_PRISM_CACHE = text("TRUNCATE pg_temp.wall_prism_results")

CREATE_SOLID_COMPONENTS_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.solid_components(source geometry)
RETURNS geometry AS $$
DECLARE
    face geometry; segment geometry; shell geometry; result geometry;
    faces geometry[]:=ARRAY[]::geometry[]; shells geometry[]:=ARRAY[]::geometry[];
    parent int[]:=ARRAY[]::int[]; edge_owner jsonb:='{}'::jsonb;
    a text; b text; edge_key text; i int:=0; j int; root int; other_root int;
    roots int[]:=ARRAY[]::int[]; volume float; degenerate_count int;
BEGIN
    IF source IS NULL THEN RAISE EXCEPTION '3D difference returned NULL'; END IF;
    IF ST_IsEmpty(source) THEN RETURN ST_GeomFromText('GEOMETRYCOLLECTION Z EMPTY',ST_SRID(source)); END IF;
    IF GeometryType(source)='POLYHEDRALSURFACE' THEN
        -- Repeated exact Boolean cuts can emit A,B,A,A triangle rings. Such a
        -- hole-free face has at most two distinct XYZ points and contributes
        -- exactly zero surface/volume. Remove only this combinatorial degeneracy;
        -- never use an area epsilon (or 2D area) to discard real narrow faces.
        SELECT COUNT(*) INTO degenerate_count FROM ST_Dump(source) d
        WHERE ST_NumInteriorRings(d.geom)=0 AND
            (SELECT COUNT(DISTINCT ST_AsEWKB(p.geom)) FROM ST_DumpPoints(d.geom) p)<3;
        IF degenerate_count>0 THEN
            SELECT ST_GeomFromText('POLYHEDRALSURFACE Z ('||
                string_agg(substring(ST_AsText(d.geom,17) FROM 11),',' ORDER BY d.path)||')',ST_SRID(source))
              INTO source FROM ST_Dump(source) d
              WHERE ST_NumInteriorRings(d.geom)>0 OR
                (SELECT COUNT(DISTINCT ST_AsEWKB(p.geom)) FROM ST_DumpPoints(d.geom) p)>=3;
            IF source IS NULL THEN RAISE EXCEPTION '3D result has only degenerate faces'; END IF;
        END IF;
    END IF;
    IF GeometryType(source)='TIN' THEN
        -- SFCGAL treats triangulated surfaces differently from solid shells.
        -- Reuse the exact planar union (orientation and holes preserved) before
        -- closing the shell; do not round, snap or simplify its vertices.
        SELECT ST_Collect(p.face_geom) INTO source FROM pg_temp.wall_planar_faces(source,source) p;
    END IF;
    -- Preserve a valid connected native shell exactly (including SFCGAL's
    -- conforming boundary representation). Only disconnected shells need splitting.
    IF GeometryType(source)='POLYHEDRALSURFACE' THEN
        BEGIN
            volume:=ST_Volume(ST_MakeSolid(source));
            IF volume IS NULL OR volume<=0 OR volume='Infinity'::float THEN
                RAISE EXCEPTION '3D result contains an inward, empty-volume or unsupported inner shell';
            END IF;
            RETURN ST_MakeSolid(source);
        EXCEPTION WHEN OTHERS THEN
            IF SQLERRM NOT LIKE '%not connected%' THEN RAISE; END IF;
        END;
    END IF;
    -- SFCGAL serializes disconnected solids as one PolyhedralSurface. Partition
    -- by exact 3D edges, without snapping coordinates or changing triangulation.
    FOR face IN SELECT d.geom FROM ST_Dump(source) d LOOP
        IF GeometryType(face)='TRIANGLE' THEN
            SELECT ST_MakePolygon(ST_MakeLine(p.geom ORDER BY p.path)) INTO face FROM ST_DumpPoints(face) p;
        END IF;
        IF GeometryType(face)<>'POLYGON' THEN RAISE EXCEPTION '3D result contains a non-surface component'; END IF;
        i:=i+1; faces[i]:=face; parent[i]:=i;
        FOR segment IN SELECT d.geom FROM ST_DumpSegments(face) d LOOP
            a:=encode(ST_AsEWKB(ST_StartPoint(segment)),'hex');
            b:=encode(ST_AsEWKB(ST_EndPoint(segment)),'hex');
            edge_key:=least(a,b)||greatest(a,b);
            IF edge_owner ? edge_key THEN
                root:=i; WHILE parent[root]<>root LOOP root:=parent[root]; END LOOP;
                other_root:=(edge_owner->>edge_key)::int;
                WHILE parent[other_root]<>other_root LOOP other_root:=parent[other_root]; END LOOP;
                IF root<>other_root THEN parent[root]:=other_root; END IF;
            ELSE edge_owner:=jsonb_set(edge_owner,ARRAY[edge_key],to_jsonb(i)); END IF;
        END LOOP;
    END LOOP;
    FOR j IN 1..i LOOP
        root:=j; WHILE parent[root]<>root LOOP root:=parent[root]; END LOOP;
        roots[j]:=root;
    END LOOP;
    FOR root IN SELECT DISTINCT unnest(roots) LOOP
        SELECT ST_MakeSolid(ST_GeomFromText('POLYHEDRALSURFACE Z ('||
            string_agg(substring(ST_AsText(faces[k],17) FROM 11),',' ORDER BY k)||')',ST_SRID(source)))
          INTO shell FROM generate_series(1,i) k WHERE roots[k]=root;
        -- ST_MakeSolid only sets a flag; ST_Volume performs SFCGAL's closed-shell
        -- validation. Negative inner shells must not be counted as positive solids.
        volume:=ST_Volume(shell);
        IF volume IS NULL OR volume<=0 OR volume='Infinity'::float THEN
            RAISE EXCEPTION '3D result contains an inward, empty-volume or unsupported inner shell';
        END IF;
        FOREACH result IN ARRAY shells LOOP
            IF result &&& shell AND ST_Volume(ST_MakeSolid(ST_3DIntersection(result,shell)))>0 THEN
                RAISE EXCEPTION '3D result contains overlapping or nested solid shells';
            END IF;
        END LOOP;
        shells:=array_append(shells,shell);
    END LOOP;
    IF cardinality(shells)=1 THEN RETURN shells[1]; END IF;
    RETURN ST_MakeSolid(ST_Collect(shells));
END;
$$ LANGUAGE plpgsql;
""")

CREATE_ITERATIVE_3D_DIFF_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.iterative_3d_diff(target geometry, subtrahends geometry[])
RETURNS geometry AS $$
DECLARE result geometry:=target; sub geometry; part geometry; difference geometry; child geometry;
    parts geometry[]; next_parts geometry[]; i int;
BEGIN
    IF target IS NULL THEN RAISE EXCEPTION '3D difference target is missing'; END IF;
    IF subtrahends IS NULL OR cardinality(subtrahends)=0 THEN RETURN target; END IF;
    IF array_position(subtrahends,NULL) IS NOT NULL THEN RAISE EXCEPTION '3D difference operand is missing'; END IF;
    IF to_regprocedure('pg_temp.axis_box_difference(geometry,geometry[],numeric)') IS NOT NULL THEN
        SELECT r.result_geometry INTO difference FROM pg_temp.axis_box_difference(target,subtrahends) r;
        IF difference IS NOT NULL THEN RETURN difference; END IF;
    END IF;
    IF GeometryType(result) IN ('TIN','GEOMETRYCOLLECTION') THEN result:=pg_temp.solid_components(result); END IF;
    FOREACH sub IN ARRAY subtrahends LOOP
        IF sub IS NULL THEN RAISE EXCEPTION '3D difference operand is missing'; END IF;
        IF GeometryType(sub) IN ('TIN','GEOMETRYCOLLECTION') THEN sub:=pg_temp.solid_components(sub); END IF;
        IF ST_IsEmpty(result) THEN RETURN result; END IF;
        parts:=CASE WHEN GeometryType(result)='GEOMETRYCOLLECTION' THEN
            ARRAY(SELECT ST_GeometryN(result,k) FROM generate_series(1,ST_NumGeometries(result)) k)
            ELSE ARRAY[result] END;
        next_parts:=ARRAY[]::geometry[];
        FOREACH part IN ARRAY parts LOOP
            -- Boundary-only contact has no volume to subtract. Avoid asking
            -- SFCGAL to remesh a previously cut coincident surface a second time.
            IF ST_XMax(part)<=ST_XMin(sub) OR ST_XMin(part)>=ST_XMax(sub)
               OR ST_YMax(part)<=ST_YMin(sub) OR ST_YMin(part)>=ST_YMax(sub)
               OR ST_ZMax(part)<=ST_ZMin(sub) OR ST_ZMin(part)>=ST_ZMax(sub) THEN
                next_parts:=array_append(next_parts,part); CONTINUE;
            END IF;
            difference:=pg_temp.solid_components(ST_3DDifference(ST_MakeSolid(part),ST_MakeSolid(sub)));
            IF ST_IsEmpty(difference) THEN CONTINUE; END IF;
            IF GeometryType(difference)='GEOMETRYCOLLECTION' THEN
                FOR i IN 1..ST_NumGeometries(difference) LOOP
                    next_parts:=array_append(next_parts,ST_GeometryN(difference,i));
                END LOOP;
            ELSE next_parts:=array_append(next_parts,difference); END IF;
        END LOOP;
        result:=CASE WHEN cardinality(next_parts)=0 THEN ST_GeomFromText('GEOMETRYCOLLECTION Z EMPTY',ST_SRID(target))
            WHEN cardinality(next_parts)=1 THEN ST_MakeSolid(next_parts[1])
            ELSE ST_MakeSolid(ST_Collect(next_parts)) END;
    END LOOP;
    RETURN result;
END;
$$ LANGUAGE plpgsql;
""")

CREATE_WALL_OPENING_DIFF_FUNC = text(f"""
CREATE OR REPLACE FUNCTION pg_temp.subtract_wall_openings(target geometry, openings geometry[])
RETURNS geometry AS $$
DECLARE
    result geometry := target;
    opening geometry;
    difference geometry;
    local_target geometry; local_opening geometry; cap geometry;
    expected geometry[]; sections geometry[] := ARRAY[]::geometry[];
    patch geometry; candidate geometry; points geometry[]; expected_points geometry[];
    prism_parts geometry[]:=ARRAY[]::geometry[];
    used boolean[]; eligible boolean; matched boolean; same_ring boolean;
    swap_axis boolean; thickness float; low_z float; high_z float;
    cap_low float; cap_high float; tolerance float := 1e-9;
    n int; j int; k int; start_at int; idx int; shape_idx int := 0;
    surface_text text;
    prism_volume float;
BEGIN
    IF openings IS NULL THEN RETURN target; END IF;
    -- 箱形・一定厚・貫通開口だけは、正面の同じ輪郭を2D減算して押し出せる。
    -- 円の頂点数は減らさない。任意切除壁/斜め壁/非prismは従来3Dへ戻す。
    -- 開口の各面が「断面を押出した境界」と頂点順まで一致することを確認する。
    -- bboxや体積一致だけでは、穴/ねじれ/欠面を見逃すため適格としない。
    eligible := pg_temp.is_axis_aligned_box(target);
    IF eligible AND EXISTS (SELECT 1 FROM ST_DumpPoints(target) p
        WHERE ST_X((p).geom) NOT IN (ST_XMin(target),ST_XMax(target))
           OR ST_Y((p).geom) NOT IN (ST_YMin(target),ST_YMax(target))
           OR ST_Z((p).geom) NOT IN (ST_ZMin(target),ST_ZMax(target))) THEN
        eligible:=false;
    END IF;
    IF eligible THEN
        swap_axis := ST_XMax(target)-ST_XMin(target) < ST_YMax(target)-ST_YMin(target);
        local_target := CASE WHEN swap_axis
            THEN ST_Affine(target,0,1,0,0,0,1,1,0,0,0,0,0)
            ELSE ST_Affine(target,1,0,0,0,0,1,0,-1,0,0,0,0) END;
        low_z := ST_ZMin(local_target); high_z := ST_ZMax(local_target);
        thickness := high_z-low_z;
        -- target自身も同じ境界照合へ通す。8隅/6面だけでは反転面やbowtieを通してしまう。
        FOREACH opening IN ARRAY array_prepend(target,openings) LOOP
            shape_idx:=shape_idx+1;
            IF opening IS NULL THEN RAISE EXCEPTION 'Wall opening geometry is missing'; END IF;
            IF GeometryType(opening) <> 'POLYHEDRALSURFACE' OR ST_IsEmpty(opening) THEN
                eligible := false; EXIT;
            END IF;
            local_opening := CASE WHEN swap_axis
                THEN ST_Affine(opening,0,1,0,0,0,1,1,0,0,0,0,0)
                ELSE ST_Affine(opening,1,0,0,0,0,1,0,-1,0,0,0,0) END;
            cap_low := ST_ZMin(local_opening); cap_high := ST_ZMax(local_opening);
            IF cap_low > low_z OR cap_high < high_z OR cap_high-cap_low <= tolerance THEN
                eligible := false; EXIT;
            END IF;
            SELECT (d).geom INTO cap FROM ST_Dump(local_opening) d
              WHERE abs(ST_ZMax((d).geom)-cap_low)<=tolerance
                AND abs(ST_ZMin((d).geom)-cap_low)<=tolerance LIMIT 1;
            IF cap IS NULL OR GeometryType(cap)<>'POLYGON' OR ST_NumInteriorRings(cap)<>0 THEN
                eligible := false; EXIT;
            END IF;
            cap := ST_Force2D(cap);
            IF NOT ST_IsValid(cap) OR ST_Area(cap)<=0 THEN eligible:=false; EXIT; END IF;
            SELECT array_agg((d).geom) INTO expected FROM ST_Dump(ST_Extrude(
                ST_Translate(ST_Force3D(cap),0,0,cap_low),0,0,cap_high-cap_low)) d;
            IF cardinality(expected)<>ST_NumGeometries(local_opening) THEN eligible:=false; EXIT; END IF;
            used := array_fill(false,ARRAY[cardinality(expected)]);
            FOR patch IN SELECT (d).geom FROM ST_Dump(local_opening) d LOOP
                IF GeometryType(patch)<>'POLYGON' OR ST_NumInteriorRings(patch)<>0 THEN
                    eligible:=false; EXIT;
                END IF;
                matched:=false;
                SELECT array_agg((p).geom ORDER BY (p).path) INTO points FROM ST_DumpPoints(patch) p;
                n:=cardinality(points)-1;
                FOR j IN 1..cardinality(expected) LOOP
                    candidate:=expected[j];
                    IF used[j] OR ST_NPoints(candidate)<>n+1
                       OR abs(ST_XMin(candidate)-ST_XMin(patch))>tolerance
                       OR abs(ST_XMax(candidate)-ST_XMax(patch))>tolerance
                       OR abs(ST_YMin(candidate)-ST_YMin(patch))>tolerance
                       OR abs(ST_YMax(candidate)-ST_YMax(patch))>tolerance
                       OR abs(ST_ZMin(candidate)-ST_ZMin(patch))>tolerance
                       OR abs(ST_ZMax(candidate)-ST_ZMax(patch))>tolerance THEN CONTINUE; END IF;
                    SELECT array_agg((p).geom ORDER BY (p).path) INTO expected_points FROM ST_DumpPoints(candidate) p;
                    FOR start_at IN 1..n LOOP
                        IF NOT ST_3DDWithin(points[1],expected_points[start_at],tolerance) THEN CONTINUE; END IF;
                        same_ring:=true;
                        FOR k IN 1..n LOOP
                            idx:=(start_at+k-2)%n+1;
                            IF NOT ST_3DDWithin(points[k],expected_points[idx],tolerance) THEN
                                same_ring:=false; EXIT;
                            END IF;
                        END LOOP;
                        IF same_ring THEN matched:=true; EXIT; END IF;
                    END LOOP;
                    IF matched THEN used[j]:=true; EXIT; END IF;
                END LOOP;
                IF NOT matched THEN eligible:=false; EXIT; END IF;
            END LOOP;
            EXIT WHEN NOT eligible;
            IF shape_idx>1 THEN sections:=array_append(sections,cap); END IF;
        END LOOP;
        IF eligible AND cardinality(sections)>0 THEN
            difference:=ST_Difference(ST_MakeEnvelope(ST_XMin(local_target),ST_YMin(local_target),
                ST_XMax(local_target),ST_YMax(local_target),ST_SRID(target)),ST_UnaryUnion(ST_Collect(sections)));
            -- 開口付き箱形壁は計測時に同平面を結合するため、微小な三角片の
            -- 数では数量が変わらない。形状資格は上記の全境界照合で判定する。
            prism_volume:=ST_Area(difference)*thickness;
            IF ST_IsEmpty(difference) THEN
                result:=ST_GeomFromText('POLYHEDRALSURFACE Z EMPTY',ST_SRID(target));
            ELSE
            -- 全立体のTesselateは高コスト。穴を含む正面も面ごとに三角化して
            -- 既存の面積/法線関数へ穴なし面を渡す（内孔の取りこぼしを防ぐ）。
            -- 独立した2D領域を別々に押し出す。分断領域を1殻へ詰めると、
            -- 別connectionで体積を検証したときnot connectedになる。
            FOR candidate IN SELECT d.geom FROM ST_Dump(difference) d LOOP
                SELECT string_agg(substring(ST_AsText((t).geom,17) from '\\(.*'),',') INTO surface_text
                FROM ST_Dump(ST_Extrude(ST_Translate(ST_Force3D(candidate),0,0,low_z),0,0,thickness)) d
                CROSS JOIN LATERAL ST_Dump(ST_Tesselate((d).geom)) t;
                prism_parts:=array_append(prism_parts,ST_GeomFromText('POLYHEDRALSURFACE Z ('||surface_text||')',ST_SRID(target)));
            END LOOP;
            result:=CASE WHEN cardinality(prism_parts)=1 THEN prism_parts[1] ELSE ST_Collect(prism_parts) END;
            IF result IS NULL THEN RAISE EXCEPTION 'Wall opening prism difference returned NULL'; END IF;
            result:=CASE WHEN swap_axis THEN ST_Affine(result,0,0,1,1,0,0,0,1,0,0,0,0)
                ELSE ST_Affine(result,1,0,0,0,0,-1,0,1,0,0,0,0) END;
            -- 立体フラグも保持する。証明なしconnectionでのST_Volumeが0を返さない。
            result:=ST_MakeSolid(result);
            END IF;
            -- 生成を証明できたprismだけに限定する、接続ローカルの検証証跡。
            -- hashは検索用。verifyは必ずexact EWKBも照合し、衝突/古い形状は使わない。
            {WALL_PRISM_CACHE_DDL};
            INSERT INTO pg_temp.wall_prism_results(geometry_hash,geometry_wkb,volume)
            VALUES (md5(ST_AsEWKB(result)::text),ST_AsEWKB(result),prism_volume)
            ON CONFLICT (geometry_hash) DO UPDATE SET geometry_wkb=EXCLUDED.geometry_wkb,volume=EXCLUDED.volume;
            RETURN result;
        END IF;
    END IF;
    FOREACH opening IN ARRAY openings LOOP
        IF ST_IsEmpty(result) THEN RETURN result; END IF;
        IF opening IS NULL THEN
            RAISE EXCEPTION 'Wall opening geometry is missing';
        END IF;
        result := pg_temp.iterative_3d_diff(result,ARRAY[opening]);
    END LOOP;
    RETURN result;
END;
$$ LANGUAGE plpgsql;
""")

CREATE_COPLANAR_OVERLAP_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.coplanar_overlap_area(face geometry, surface geometry)
RETURNS float AS $$
DECLARE
    surface_pts geometry[]; face_pts geometry[];
    origin geometry; p geometry;
    nx float := 0; ny float := 0; nz float := 0; norm float := 0;
    ax float; ay float; az float; bx float; by_ float; bz float;
    projected_face geometry; projected_surface geometry;
    scale float; i int;
BEGIN
    -- 見込と元外周の「同一平面上の面積」だけを比較する。
    -- SFCGALの面同士3D交差は円形分割面の接点でゼロ長LineStringを返し得る。
    -- 平面を確認してから2Dへ射影し、GEOSで交差面積を求めて3D面積へ戻す。
    SELECT array_agg(dp.geom ORDER BY dp.path) INTO surface_pts FROM ST_DumpPoints(surface) dp;
    SELECT array_agg(dp.geom ORDER BY dp.path) INTO face_pts FROM ST_DumpPoints(face) dp;
    IF COALESCE(array_length(surface_pts, 1), 0) < 4
       OR COALESCE(array_length(face_pts, 1), 0) < 4 THEN RETURN 0; END IF;
    origin := surface_pts[1];
    FOR i IN 2..array_length(surface_pts, 1)-1 LOOP
        ax := ST_X(surface_pts[i])-ST_X(origin);
        ay := ST_Y(surface_pts[i])-ST_Y(origin);
        az := ST_Z(surface_pts[i])-ST_Z(origin);
        bx := ST_X(surface_pts[i+1])-ST_X(origin);
        by_ := ST_Y(surface_pts[i+1])-ST_Y(origin);
        bz := ST_Z(surface_pts[i+1])-ST_Z(origin);
        nx := ay*bz-az*by_; ny := az*bx-ax*bz; nz := ax*by_-ay*bx;
        norm := sqrt(nx*nx+ny*ny+nz*nz);
        EXIT WHEN norm > 1e-12;
    END LOOP;
    IF norm <= 1e-12 THEN RETURN 0; END IF;
    nx := nx/norm; ny := ny/norm; nz := nz/norm;
    FOREACH p IN ARRAY array_cat(surface_pts, face_pts) LOOP
        IF abs(nx*(ST_X(p)-ST_X(origin)) + ny*(ST_Y(p)-ST_Y(origin))
               + nz*(ST_Z(p)-ST_Z(origin))) > 1e-7 THEN RETURN 0; END IF;
    END LOOP;
    -- GEOSへ渡す前にTriangleだけPolygonへする。Polygonの内周リングは保持する。
    IF ST_GeometryType(face) = 'ST_Triangle' THEN
        face := ST_MakePolygon(ST_MakeLine(face_pts));
    END IF;
    IF ST_GeometryType(surface) = 'ST_Triangle' THEN
        surface := ST_MakePolygon(ST_MakeLine(surface_pts));
    END IF;
    IF abs(nx) >= abs(ny) AND abs(nx) >= abs(nz) THEN
        projected_face := ST_Force2D(ST_Affine(face, 0,1,0, 0,0,1, 1,0,0, 0,0,0));
        projected_surface := ST_Force2D(ST_Affine(surface, 0,1,0, 0,0,1, 1,0,0, 0,0,0));
        scale := abs(nx);
    ELSIF abs(ny) >= abs(nz) THEN
        projected_face := ST_Force2D(ST_Affine(face, 1,0,0, 0,0,1, 0,1,0, 0,0,0));
        projected_surface := ST_Force2D(ST_Affine(surface, 1,0,0, 0,0,1, 0,1,0, 0,0,0));
        scale := abs(ny);
    ELSE
        projected_face := ST_Force2D(face);
        projected_surface := ST_Force2D(surface);
        scale := abs(nz);
    END IF;
    RETURN ST_Area(ST_Intersection(projected_face, projected_surface)) / scale;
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

# 区分の順序の単一情報源は calculation_constants（PRIORITY_MAP・WALL_STRUCTURE_PRIORITY_MAP・
# COLUMN_THROUGH_ORDER・member_precedes）。減算チェーン（build_priority_chain）と SQL の順序の式
# （member_rank_sql・type_precedes_sql）をここから生成し、案件の設定（構造の種類・基礎梁と柱）を
# どの経路でも同じ値で受ける（2026-11-11。それまでは順位が固定で、pg_temp.get_priority が CASE の写しだった）。
#
# pg_temp.get_priority は案件の設定を受けない固定の順位（ラーメン構造）なので、数量の経路では使わない。
# 使っていない旧版の CALC_FORMWORK_AREAS_MAIN と、ヘルパーを作るだけの試験・ベンチのために残す。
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


def build_priority_chain(settings) -> list:
    """区分の順序（案件の設定）から優先順位減算チェーンを生成する。

    返り値: [(target_type, [subtrahend_types...]), ...]
    - target は自分の「さきの部分」になる種類すべてを減算者として持つ（calculation_constants.member_cuts:
      構造の種類で順位が変わり、基礎梁と柱は foundation_beam_column で入れ替わる。引かない組は除く）
    - 同じ種類にも順序を付ける種類は自分の種類も持つ（same_type_filter_sql で位置の順に絞る）
    - OPN（開口）は部材間ブーリアンの対象外（openings テーブルで別処理）
    settings は案件の settings（必須。渡し忘れを既定の順序で黙って通さない）。
    """
    # 順序の区分（部材の種類と底盤 BSE）ごとに組む。減算の SQL は member_order_kind_sql で区分を比べる
    types = [t for t in ORDER_KIND_PRIORITY_MAP if t != 'OPN']
    chain = []
    for target in types:
        subs = [s for s in types if member_cuts(s, target, settings)]
        if target in SAME_TYPE_ORDERED_TYPES:
            subs.append(target)  # 同じ種類どうしは same_type_filter_sql で順序を絞る
        if subs:
            chain.append((target, subs))
    return chain


# 案件の設定（calculation_constants.geometry_option_params）をバインド変数で受ける。
#   :ns_first       … 同じ種類の部材が交わる所で南北方向に長い部材を先にする（既定 false）
#   :cross_floor    … 別の階の部材とも重なり・接続を判定する（既定 true）
#   :wall_structure … 壁式構造の区分の順序と、壁と床板の接続部の扱い（既定 false＝ラーメン構造）
#   :column_through … 基礎梁と柱の取り合いで柱を通す（既定 true）
# 文字列に値を埋め込まず、どの経路も同じ SQL で同じ値を受ける。渡し忘れはエラーになる
# （既定値を持たせるのは試験が直接実行する面の接触の SQL だけ）。
SAME_TYPE_NS_FIRST_SQL = "CAST(:ns_first AS boolean)"
CROSS_FLOOR_SQL = "CAST(:cross_floor AS boolean)"
WALL_STRUCTURE_SQL = "CAST(:wall_structure AS boolean)"
COLUMN_THROUGH_SQL = "CAST(:column_through AS boolean)"

# 壁式構造の壁と床板の接続部の規則名（面の接触の SQL が付け、補正層が面積によらず引く）。
#   mlit_wall_slab_first … 壁の面に床板が接する（壁がさきの部分）
#   mlit_wall_slab_inner … 床板の底面が壁に載る（床板は壁の内法）
WALL_SLAB_RULES = ('mlit_wall_slab_first', 'mlit_wall_slab_inner')


def member_order_kind_sql(alias: str) -> str:
    """区分の順序に使う区分の式（calculation_constants.member_order_kind と同じ規則・試験で全組を照合）。

    alias は type と bottom_face_policy を持つ部材の行の別名。底盤の床板（SLB・SLA で底面の扱いが
    'base'）は 'BSE'、ほかは部材の種類のまま（2026-11-12）。順序（減算・接続の先後・確定前の確認）は
    この式で比べ、面の規則は部材の種類（{alias}.type）で決める。
    """
    types = ", ".join(f"'{kind}'" for kind in BASE_SLAB_TYPES)
    return (f"(CASE WHEN {alias}.type IN ({types}) AND {alias}.bottom_face_policy = '{BASE_SLAB_POLICY}' "
            f"THEN '{BASE_SLAB_ORDER_KIND}' ELSE {alias}.type END)")


def member_rank_sql(type_expr: str) -> str:
    """区分の順位の式（数の小さい方が「さきの部分」）。構造の種類（:wall_structure）で変わる。

    calculation_constants.member_priority_map と同じ値（試験で全種類を照合）。
    """
    arms = []
    for kind, rahmen in ORDER_KIND_PRIORITY_MAP.items():
        wall = WALL_STRUCTURE_PRIORITY_MAP.get(kind, rahmen)
        value = (str(rahmen) if wall == rahmen
                 else f"CASE WHEN {WALL_STRUCTURE_SQL} THEN {wall} ELSE {rahmen} END")
        arms.append(f"WHEN '{kind}' THEN {value}")
    return f"(CASE {type_expr} {' '.join(arms)} ELSE 99 END)"


def type_precedes_sql(first_type: str, second_type: str) -> str:
    """種類 first_type が種類 second_type の「さきの部分」である条件（区分の順序と案件の設定）。

    calculation_constants.member_precedes と同じ規則（試験で全組×設定を照合）。基礎梁と柱は
    :column_through の時だけ順位にかかわらず柱が先。同じ種類どうしは偽（位置の順序は別の式）。
    """
    early, late = COLUMN_THROUGH_ORDER
    return (f"((({member_rank_sql(first_type)}) < ({member_rank_sql(second_type)}) "
            f"AND NOT ({COLUMN_THROUGH_SQL} AND {first_type} = '{late}' AND {second_type} = '{early}')) "
            f"OR ({COLUMN_THROUGH_SQL} AND {first_type} = '{early}' AND {second_type} = '{late}'))")


def _same_type_order_key(alias: str) -> str:
    """同じ種類どうしの順序。小さい方が先の部分（重なりはこちらに属する）。

    1 番目: 既定は東西方向に長い（X の幅 >= Y の幅）部材が 0、南北方向が 1。ns_first なら逆。
    2〜4 番目: 南の位置（YMin）、西の位置（XMin）、部材の ID。
    """
    solid = f"{alias}.solid_geometry"
    east_west = f"ST_XMax({solid})-ST_XMin({solid}) >= ST_YMax({solid})-ST_YMin({solid})"
    return (f"ROW(CASE WHEN ({east_west}) <> {SAME_TYPE_NS_FIRST_SQL} THEN 0 ELSE 1 END, "
            f"ST_YMin({solid}), ST_XMin({solid}), {alias}.id)")


def same_type_order_key_json_sql(alias: str) -> str:
    """_same_type_order_key と同じ鍵を JSON の配列で返す式（補正層が接続の相手どうしの先後を比べる・2026-11-21）。

    [東西・南北の順 0/1, YMin, XMin, ID の文字列]。Python の tuple の比較で ROW の比較と同じ順になる
    （ID は小文字の 16 進の文字列で、uuid のバイトの順と同じ）。
    """
    solid = f"{alias}.solid_geometry"
    east_west = f"ST_XMax({solid})-ST_XMin({solid}) >= ST_YMax({solid})-ST_YMin({solid})"
    return (f"json_build_array(CASE WHEN ({east_west}) <> {SAME_TYPE_NS_FIRST_SQL} THEN 0 ELSE 1 END, "
            f"ST_YMin({solid}), ST_XMin({solid}), {alias}.id::text)")


def same_type_filter_sql(subtrahend: str, target: str) -> str:
    """引く相手 subtrahend が、同じ順序の区分の時は target より先の部分である条件。

    区分は member_order_kind_sql（底盤の印の床板は 'BSE'）。両方の別名に type と bottom_face_policy が要る。
    """
    return (f"({member_order_kind_sql(subtrahend)} <> {member_order_kind_sql(target)} "
            f"OR {_same_type_order_key(subtrahend)} < {_same_type_order_key(target)})")


def floor_elevation_sql(floor_alias: str) -> str:
    """階の高さ。立体を作る時と同じ 1mm に丸め、未設定は 0（generated_solid_sql と同じ）。"""
    return f"ROUND(COALESCE({floor_alias}.elevation, 0)::numeric, 3)"


def floor_pair_sql(partner_floor_id: str, partner_elevation: str,
                   target_floor_id: str, target_elevation: str) -> str:
    """相手の部材と測る部材の階が関わり合う条件（どちらも同じ案件の部材である前提）。

    同じ階なら常に関わる。別の階は :cross_floor の時だけで、高さ（elevation）が同じ階どうしは
    関わらない。立体は絶対座標なので、高さが違えば階をまたいでも重なり・接続は実際の形で決まる。
    高さが未設定（0）のまま複数の階に部材を登録した案件では、全部の階が同じ高さの帯に積み重なり、
    階をまたぐ判定が誤った控除を生む（2026-08-02 の監査）。その組み合わせだけを外し、
    確定前の確認（FLOORS_SHARE_ELEVATION）に出す。
    """
    return (f"({partner_floor_id} = {target_floor_id} OR ({CROSS_FLOOR_SQL} "
            f"AND {partner_elevation} <> {target_elevation}))")


def partner_floor_sql(partner_floor: str, target_floor: str) -> str:
    """floors の別名どうしで書く floor_pair_sql。案件の一致も条件に入れる。"""
    return (f"({partner_floor}.project_id = {target_floor}.project_id AND "
            + floor_pair_sql(f"{partner_floor}.id", floor_elevation_sql(partner_floor),
                             f"{target_floor}.id", floor_elevation_sql(target_floor)) + ")")


def precedes_sql(first: str, second: str) -> str:
    """first が second から引かれる「さきの部分」である条件（部材の別名どうし）。

    減算チェーン（build_priority_chain）と同じ規則: 種類の順序（type_precedes_sql）で、引かない組を除き、
    同じ種類は位置の順序。バインド変数 :wall_structure・:column_through・:ns_first が要る
    （pg_temp の関数は使わないので、計算の接続でなくても使える＝確定前の確認と同じ式）。
    """
    first_kind, second_kind = member_order_kind_sql(first), member_order_kind_sql(second)
    exempt = " OR ".join(
        f"({second_kind} = '{late}' AND {first_kind} = '{early}')"
        for late, early in sorted(NO_SUBTRACTION_PAIRS))
    ordered = ", ".join(f"'{kind}'" for kind in SAME_TYPE_ORDERED_TYPES)
    return (f"(({type_precedes_sql(first_kind, second_kind)} AND NOT ({exempt})) "
            f"OR ({first_kind} = {second_kind} AND {first_kind} IN ({ordered}) "
            f"AND {_same_type_order_key(first)} < {_same_type_order_key(second)}))")

# === Auto Healing（X/Y の通り芯スナップのみ。Zは触らない） ===
# 旧 HEAL_VERTICAL_ALIGNMENT はここにあったが 2026-08-02 に削除した。
# 「f.elevation > 1.0 かつ pos_z < elevation - 1.0 なら pos_z に elevation を足す」という
# 推測的な条件付き加算で、Z基準が未定義だったことの証拠そのもの。
# pos_z は階内相対（モジュール冒頭の規約）と決めたので、座標を推測で書き換える必要はない。
# 座標補正ボタン（/api/spatial-calc/nudge）が寄せる幅。画面の確認の文「通り芯から10mm以内」と同じ。
# 旧版は 0.100（100mm）で、文と食い違い、50mm の偏心も黙って消した（2026-11-28・決定 15 の ①）。
SNAP_TOLERANCE_M = 0.010


# 寄せる SQL（SNAP_TO_GRID_X / SNAP_TO_GRID_Y）は MEMBER_WRITABLE_PREDICATE の後に置く。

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

def solid_dimensions_valid_sql(alias: str = "m") -> str:
    """3D 演算は有限の正の3寸法を持つ部材だけ。特殊型枠の0軸はA式専用。"""
    return " AND ".join(
        f"({alias}.{field} > 0 AND {alias}.{field} < 'Infinity'::float8)"
        for field in ("width", "depth", "height")
    )


INVALIDATE_INCOMPLETE_SOLIDS = text(f"""
    UPDATE members m SET solid_geometry=NULL, net_geometry=NULL, geometry_hash=NULL
    FROM floors f WHERE m.floor_id=f.id AND f.project_id=:project_id
      AND NOT COALESCE(({solid_dimensions_valid_sql()}), FALSE)
      AND (m.solid_geometry IS NOT NULL OR m.net_geometry IS NOT NULL
           OR m.geometry_hash IS NOT NULL)
""")


def snapped_footprint_sql(footprint_sql: str) -> str:
    """立体の元になる 2D 輪郭（0.5mm 格子へ揃えて修復したもの）。"""
    return f"ST_MakeValid(ST_SnapToGrid({footprint_sql}, 0.0005))"


def column_solid_bottom_sql(member_alias: str = "m") -> str:
    """計算の時に決めた柱の立体の下端（最下階の柱・基礎柱・2026-11-14）。決めが無ければ NULL。

    services.lowest_column_records が計算のたびに calculation_reasons（calculation_type='lowest_column'）へ
    全部の柱の決めを書き、その solid_bottom（0.5mm 格子へ揃える）を読む。部材の位置・寸法は書き換えない。
    """
    return (f"(SELECT ROUND((r.input_values->>'solid_bottom')::numeric / 0.0005, 0) * 0.0005 "
            f"FROM calculation_reasons r WHERE r.member_id = {member_alias}.id "
            f"AND r.calculation_type = 'lowest_column' AND r.input_values ? 'solid_bottom' "
            f"ORDER BY r.created_at DESC, r.id DESC LIMIT 1)")


def generated_solid_sql(member_alias: str = "m", floor_alias: str = "f",
                        footprint_sql: str | None = None, column_bottoms: bool = False) -> str:
    """パラメータから立体を作る唯一の式。全件の生成・部材単体の再生成・体積の根拠の照合が共用する。

    footprint_sql を渡すと m.geometry の代わりにその輪郭から作る（同じ UPDATE の中で輪郭も
    書き換える部材単体の再生成用。SET の右辺の m.geometry は更新前の値なので）。

    座標を 0.5mm 格子の 10 進の値に最も近い 2 進の値へ揃える（2026-11-11）。
    押し出しの上端は「高さ + 下端」の 2 進の足し算で、梁（高さ 0.7・下端 -0.6）の上端が
    0.09999999999999998、床板（高さ 0.15・下端 -0.05）の上端が 0.1 になり、梁の上に厚さ
    1e-17m の床板の帯が残って床板の底面として数えられていた。輪郭は 0.5mm 格子、下端は
    numeric で 0.5mm 格子の値なので、正しい座標は小数 4 桁で表せる。小数 4 桁の文字列を経由して
    読み直す（PostGIS 3.5 の ST_SnapToGrid は POLYHEDRALSURFACE を扱えず
    「Unsupported geometry type」になる。隔離 DB で確認・docs/verification/2026-11-11-quantity-options）。
    面の数・頂点の順・向きは変わらない。開口の立体（opening_service が小数 6 桁で書く）とも
    同じ値になり、戸の下端と壁の下端が 2 進の 1 単位ずれる薄い帯も生じない。
    減算の結果は丸めない（solid_components・axis_box_difference の規約）。

    column_bottoms=True（形の計算の流れ・2026-11-14）: 柱は、計算の時に決めた下端（column_solid_bottom_sql・
    最下階の柱は基礎梁上面から、基礎柱は独立基礎上面か基礎梁の下端まで）から元の上端まで立てる。部材単体の再生成
    （人の編集）は False のまま元の寸法で作り、案件は要再計算になって次の計算で決めの下端に揃う。
    """
    footprint = footprint_sql or f"{member_alias}.geometry"
    height = f"GREATEST(ROUND(COALESCE({member_alias}.height, 3.0)::numeric, 3), 0.001)"
    bottom = (f"(ROUND(COALESCE({member_alias}.pos_z, 0)::numeric / 0.0005, 0) * 0.0005"
              f" + ROUND(COALESCE({floor_alias}.elevation, 0)::numeric, 3) - {height} / 2.0)")
    if column_bottoms:
        solid_bottom = (f"(CASE WHEN {member_alias}.type = 'COL' "
                        f"THEN COALESCE({column_solid_bottom_sql(member_alias)}, {bottom}) ELSE {bottom} END)")
        extrude_height = f"GREATEST(({bottom} + {height}) - {solid_bottom}, 0.001)"
    else:
        solid_bottom, extrude_height = bottom, height
    extruded = f"""ST_Translate(ST_Extrude(
        ST_Force3D({snapped_footprint_sql(footprint)}), 0, 0,
        ({extrude_height})::float
    ), 0, 0, ({solid_bottom})::float)"""
    return (f"ST_MakeSolid(ST_GeomFromText(ST_AsText({extruded}, 4), "
            f"ST_SRID({footprint})))")


GENERATE_SOLIDS = text(f"""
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
UPDATE members m SET solid_geometry = {generated_solid_sql(column_bottoms=True)}
FROM floors f WHERE m.floor_id = f.id AND f.project_id = :project_id AND m.geometry IS NOT NULL
  AND {solid_dimensions_valid_sql()}
  AND NOT ST_IsEmpty({snapped_footprint_sql("m.geometry")});
""")

# === Formwork Calculation (v4.0) ===
# ⚠ 現在この定数はどこからも呼ばれていない（採用値Bを作るのは下の CALC_FACE_CONTACTS）。
#   加えて face_props が fd.width / fd.depth を参照しているが face_dump がその2列を
#   選んでいないため、そのまま実行すると SQL エラーになる（2026-08-02 に確認）。
#   復活させるなら列の欠落を直すこと。階の条件は 2026-08-02 の「同じ階だけ」のままで、
#   2026-11-11 に v5.0 側を floor_pair_sql（高さの違う階とも判定）へ変えた時に揃えていない。
#   順序も固定の pg_temp.get_priority のままで、案件の設定（構造の種類・基礎梁と柱）を受けない
#   （v5.0 側は type_precedes_sql）。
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

# 位置/寸法の入力矛盾は計算成功だけでは解消しない。明示確認まで理由を保持する。
INPUT_REVIEW_PREDICATE = (
    "ai_extracted->>'input_review_reason' IS NOT NULL"
    " AND COALESCE(is_confirmed, false) = false"
)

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

# === 座標補正ボタン（/api/spatial-calc/nudge）: 通り芯から SNAP_TOLERANCE_M 以内の部材を通り芯へ寄せる ===
# 寄せない部材（2026-11-28・決定 15 の ①・決定 14 (a)「読めた寄りの寸法つき」の偏心は正しい位置）:
#   - 読めた偏心がある（offset_x / offset_y が 0 でない。取込が図面の寄りの寸法をここへ写す）
#   - 人の固定・承認の固定（MEMBER_WRITABLE_PREDICATE_M）・確定済み・削除済み
#   - 別の通り芯に結び付いている（grid_id が別の通り芯）
#   - 幅の中に同じ向きの通り芯が 2 本以上ある（どちらへ寄せるか決まらない）
# 旧版はどれも見ず、100mm 以内の全部材を寄せていた。寄せた部材の id を返す（画面の「N 個」）。
SNAP_TO_GRID_X = text(f"""
    UPDATE members m SET pos_x = g.coordinate, grid_id_x = g.id, is_snapped = true
    FROM floors f JOIN grids g ON f.id = g.floor_id
    WHERE m.floor_id = f.id AND f.project_id = :project_id AND g.axis_type = 'X'
      AND ABS(m.pos_x - g.coordinate) <= {SNAP_TOLERANCE_M}
      AND ABS(m.pos_x - g.coordinate) > 0.000001
      AND {MEMBER_WRITABLE_PREDICATE_M}
      AND COALESCE(m.is_confirmed, false) = false
      AND COALESCE(m.is_deleted, false) = false
      AND ABS(COALESCE(m.offset_x, 0.0)) <= 0.000001
      AND (m.grid_id_x IS NULL OR m.grid_id_x = g.id)
      AND NOT EXISTS (
          SELECT 1 FROM grids other
          WHERE other.floor_id = g.floor_id AND other.axis_type = g.axis_type AND other.id <> g.id
            AND ABS(m.pos_x - other.coordinate) <= {SNAP_TOLERANCE_M}
      )
    RETURNING m.id
""")

SNAP_TO_GRID_Y = text(f"""
    UPDATE members m SET pos_y = g.coordinate, grid_id_y = g.id, is_snapped = true
    FROM floors f JOIN grids g ON f.id = g.floor_id
    WHERE m.floor_id = f.id AND f.project_id = :project_id AND g.axis_type = 'Y'
      AND ABS(m.pos_y - g.coordinate) <= {SNAP_TOLERANCE_M}
      AND ABS(m.pos_y - g.coordinate) > 0.000001
      AND {MEMBER_WRITABLE_PREDICATE_M}
      AND COALESCE(m.is_confirmed, false) = false
      AND COALESCE(m.is_deleted, false) = false
      AND ABS(COALESCE(m.offset_y, 0.0)) <= 0.000001
      AND (m.grid_id_y IS NULL OR m.grid_id_y = g.id)
      AND NOT EXISTS (
          SELECT 1 FROM grids other
          WHERE other.floor_id = g.floor_id AND other.axis_type = g.axis_type AND other.id <> g.id
            AND ABS(m.pos_y - other.coordinate) <= {SNAP_TOLERANCE_M}
      )
    RETURNING m.id
""")

# === Update Formwork Results ===
UPDATE_FORMWORK_RESULT = text(f"""
    UPDATE members
    SET formwork_area_sfcgal = :a,
        -- 積算が成功しても「断面の根拠が無い」事実と「人が立てた要レビュー」は消さない
        needs_review = CASE WHEN {HUMAN_REVIEW_PREDICATE}
                                 OR {SCHEDULE_GAP_PREDICATE}
                                 OR ({INPUT_REVIEW_PREDICATE}) THEN TRUE ELSE FALSE END,
        review_reason = CASE WHEN {HUMAN_REVIEW_PREDICATE} THEN review_reason
                             WHEN {INPUT_REVIEW_PREDICATE}
                             THEN ai_extracted->>'input_review_reason'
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
    -- B値が無い部材（未計算・積算式だけの型）は触らない。未計算を 0 に置き換えず、積算式の値も消さない
    UPDATE members m
    SET effective_area = m.formwork_area_sfcgal
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :pid
      AND m.formwork_area_sfcgal IS NOT NULL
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

# 床板と柱・壁の取り合い: 床の立体（net_geometry）は相手で切られるので底面が減っている。
# 通則(2)2) で 1 か所 1.0㎡ 以下は「欠除はない」ため、切られた面積を補正層が足し戻す。
# 体積は切られたまま（優先順位の規則は変えない）。
# 梁・基礎と重なる範囲は(2)2)・(4)1) の内法の扱いで常に底面から除くので、面積に入れない。
# 床の底面の高さを相手が実際に横切っている時だけが対象（上に載るだけの相手は底面を切らない）。

# === Cluster Recalculation ===
# 編集した部材と立体の外接箱が交わる部材。減算・接触の相手と同じ階の条件（floor_pair_sql）。
# 階をまたぐ判定が有効なら、別の階の部材も作り直す（下の階の柱を動かすと上の階の梁が変わる）。
IDENTIFY_VICTIM_MEMBERS = text(f"""
    SELECT v.id FROM members v
    JOIN floors fv ON fv.id = v.floor_id
    JOIN members e ON e.id = :mid
    JOIN floors fe ON fe.id = e.floor_id
    WHERE v.id != e.id
      AND {partner_floor_sql("fv", "fe")}
      AND v.solid_geometry &&& e.solid_geometry
""")

# 裏の形状更新をやめる条件。net_geometry は面積の材料で、3D 表示の元でもある。
#   (a) 再計算が待機中か走行中。開口切り抜きの後に solid_geometry へ戻されると、開口の控除が
#       消えたまま面積が保存される（順序を強制した実測で壁 32.00㎡ が 36.0㎡）。
#       POST /calculation/recalc は Celery へ投入する前に PENDING を commit する。
#   (b) 要再計算の印が無い。再計算がこの編集を取り込み終えた後なので、作り直す必要がなく、
#       作り直すと開口の切り抜きが消える（保存済みの数量は変わらないが、3D 表示が次の全面
#       再計算まで開口なしになる）。編集は印を立ててから裏の処理を予約する。
# 再計算は印を下ろしてから完了にするので、(a) と (b) の間に隙間はない。
# 裏の処理は READ COMMITTED なので、文ごとに最新の状態を読める。
_REFRESH_IS_SUPERSEDED_SQL = """(
    EXISTS (
        SELECT 1 FROM background_tasks t
        WHERE t.name = :calc_task_name AND t.status IN ('PENDING', 'RUNNING')
    )
    OR NOT EXISTS (
        SELECT 1 FROM projects p
        WHERE p.id = :pid AND p.calculation_stale_at IS NOT NULL
    )
)"""

REFRESH_IS_SUPERSEDED = text(f"SELECT {_REFRESH_IS_SUPERSEDED_SQL}")

INIT_NET_GEOMETRY_FOR_CLUSTER = text(f"""
    UPDATE members SET net_geometry = solid_geometry
    WHERE id = ANY(:ids) AND solid_geometry IS NOT NULL AND {MEMBER_WRITABLE_PREDICATE}
      AND NOT {_REFRESH_IS_SUPERSEDED_SQL}
""")

# 減算相手の条件は本計算の差分（spatial_calculation_service_v2 の pick_subs）と揃える。
FIND_CLUSTER_SUBTRAHEND_IDS = text(f"""
    SELECT s.id FROM members s
    JOIN floors fs ON fs.id = s.floor_id
    JOIN members t ON t.id = :tid
    JOIN floors ft ON ft.id = t.floor_id
    WHERE {partner_floor_sql("fs", "ft")}
      AND {member_order_kind_sql("s")} = ANY(CAST(:types AS varchar[]))
      AND s.id != :tid
      AND {same_type_filter_sql("s", "t")}
      AND {solid_dimensions_valid_sql("s")}
      AND COALESCE(s.is_deleted, false) = false
      AND s.solid_geometry IS NOT NULL
      AND s.solid_geometry &&& (SELECT net_geometry FROM members WHERE id = :tid)
    ORDER BY s.id
""")

# 先に施工する箱形壁の実体部分。直交する矩形開口を順に抜き、
# 互いに重ならない直方体で後続の箱差・体積照合にそのまま渡す。
CREATE_WALL_CUT_PARTS_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.wall_cut_parts(wall geometry, holes geometry[])
RETURNS geometry[] AS $$
DECLARE
    parts geometry[] := ARRAY[wall]; next_parts geometry[]; hole geometry; part geometry; cell record;
    x0 float; x1 float; y0 float; y1 float; z0 float; z1 float;
    a float; b float; c float; d float; e float; f float;
BEGIN
    IF cardinality(holes) = 0 OR NOT pg_temp.is_axis_aligned_box(wall) THEN RETURN parts; END IF;
    FOREACH hole IN ARRAY holes LOOP
        IF NOT pg_temp.is_axis_aligned_box(hole) THEN CONTINUE; END IF;
        next_parts := ARRAY[]::geometry[];
        FOREACH part IN ARRAY parts LOOP
            x0 := ST_XMin(part); x1 := ST_XMax(part); y0 := ST_YMin(part); y1 := ST_YMax(part);
            z0 := ST_ZMin(part); z1 := ST_ZMax(part);
            a := greatest(x0,ST_XMin(hole)); b := least(x1,ST_XMax(hole));
            c := greatest(y0,ST_YMin(hole)); d := least(y1,ST_YMax(hole));
            e := greatest(z0,ST_ZMin(hole)); f := least(z1,ST_ZMax(hole));
            IF a>=b OR c>=d OR e>=f THEN
                next_parts := array_append(next_parts,part); CONTINUE;
            END IF;
            -- 左右、残った幅の前後、最後に開口の下と上。重なりも内部の空きも数えない。
            FOR cell IN SELECT * FROM (VALUES
                (x0,a,y0,y1,z0,z1),(b,x1,y0,y1,z0,z1),
                (a,b,y0,c,z0,z1),(a,b,d,y1,z0,z1),
                (a,b,c,d,z0,e),(a,b,c,d,f,z1)
            ) r(l,rgt,front,back,bottom,top)
            WHERE l<rgt AND front<back AND bottom<top LOOP
                next_parts := array_append(next_parts,ST_MakeSolid(ST_Extrude(ST_Translate(
                    ST_Force3D(ST_MakeEnvelope(cell.l,cell.front,cell.rgt,cell.back,ST_SRID(wall))),
                    0,0,cell.bottom),0,0,cell.top-cell.bottom)));
            END LOOP;
        END LOOP;
        parts := next_parts;
    END LOOP;
    RETURN parts;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

# s は同一案件・優先順位・対象範囲の照合済み部材。開口面積の下限は接続面の規約とそろえる。
CUT_PARTS_JOIN = """
    CROSS JOIN LATERAL unnest(CASE WHEN s.type='WAL' THEN pg_temp.wall_cut_parts(
        s.solid_geometry, ARRAY(SELECT o.geometry FROM openings o WHERE o.member_id=s.id
          AND o.geometry IS NOT NULL AND COALESCE(o.shape,'rectangle') <> 'circle'
          AND COALESCE(o.area,o.width*o.height)>:cut_threshold ORDER BY o.id))
        ELSE ARRAY[s.solid_geometry] END) WITH ORDINALITY piece(geom,n)
"""


DIFF_CLUSTER_MEMBER = text(f"""
    UPDATE members SET net_geometry = pg_temp.iterative_3d_diff(
        net_geometry,
        ARRAY(SELECT piece.geom FROM members s {CUT_PARTS_JOIN} WHERE s.id = ANY(:s_ids) ORDER BY s.id,piece.n)
    ) WHERE id = :tid AND {MEMBER_WRITABLE_PREDICATE}
      AND NOT {_REFRESH_IS_SUPERSEDED_SQL}
""").bindparams(cut_threshold=SMALL_OPENING_THRESHOLD)

# 人が1部材を直した直後の再生成。GENERATE_SOLIDS と同じ Z 規約でなければならない
# （ここだけ elevation を足し忘れると、編集した部材だけが 1F の高さへ落ちる）。
# 単体編集は寸法変更直後なので旧矩形の寸法一致は要求しない。ただし明示された
# 非矩形/穴付き輪郭は採用入力そのもの。確認操作のbackgroundで矩形化しない。
# 面積 0 の輪郭（寸法なしで作った部材）は形として採用されたものではなく、ST_IsValid が偽で
# 矩形の判定を通らない。3 寸法が揃った時に作り直さないと、立体を作れないまま残る。
_MEMBER_EDIT_FOOTPRINT_SQL = f"""
CASE WHEN m.geometry IS NULL OR ST_Area(m.geometry) = 0 OR ({_AXIS_ALIGNED_RECTANGLE_SQL})
     THEN {_CURRENT_PARAMETER_ENVELOPE_SQL}
     ELSE m.geometry END
""".strip()

# 人の編集と同じ取引で 2D 輪郭を確定する。2D 輪郭は採用値の入力なので、裏の処理の
# 成否に任せない（式は下の UPDATE_MEMBER_GEOMETRY_FROM_PARAMS の geometry と同じ）。
# 3 寸法が揃わない部材（片寸法 0 の特殊型枠など）は触らない。
UPDATE_MEMBER_FOOTPRINT_FROM_PARAMS = text(f"""
    UPDATE members m SET geometry = {_MEMBER_EDIT_FOOTPRINT_SQL}
    WHERE m.id = ANY(CAST(:ids AS uuid[])) AND {solid_dimensions_valid_sql()}
""")

# 立体は全件の生成（GENERATE_SOLIDS）と同じ generated_solid_sql で作る（2026-11-11 まで式を
# 複製していて、0.5mm 格子への輪郭の吸着と座標の揃え方が全件の生成と食い違い得た）。
# 輪郭が吸着で空になる部材は、全件の生成と同じく立体を作らない（前の立体を残す）。
UPDATE_MEMBER_GEOMETRY_FROM_PARAMS = text(f"""
    UPDATE members m SET
        geometry = {_MEMBER_EDIT_FOOTPRINT_SQL},
        solid_geometry = CASE
            WHEN ST_IsEmpty({snapped_footprint_sql(_MEMBER_EDIT_FOOTPRINT_SQL)}) THEN m.solid_geometry
            ELSE {generated_solid_sql("m", "f", footprint_sql=_MEMBER_EDIT_FOOTPRINT_SQL)} END
    FROM floors f
    WHERE m.floor_id = f.id AND m.id = :mid
      AND {solid_dimensions_valid_sql()}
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
AND ({solid_dimensions_valid_sql()})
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
      AND ({solid_dimensions_valid_sql()})
      -- 立体計算できなかった部材（立体はあるのに減算後の立体が無い。下の LIST_GEOMETRY_FAILED_MEMBERS）
      -- には印を保存しない。保存すると次回は「計算済み」と判定され、失敗が隠れる
      AND NOT (m.solid_geometry IS NOT NULL AND m.net_geometry IS NULL)
""")

# 立体計算できなかった部材（2026-11-11）。立体はあるのに、減算後の立体が無い部材。
# 減算の初期化（BATCH_INIT_NET_GEOMETRY）は立体のある全部材へ net_geometry を入れるので、
# これが空なのは「その部材の立体差分が失敗し、_mark_member_uncalculated が空にした」時だけ。
# 人が数量を固定した部材（ロック・承認）は、幾何の数量を使わないので数えない。
LIST_GEOMETRY_FAILED_MEMBERS = text(f"""
    SELECT m.id, m.name, m.type, f.name AS floor_name
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND ({_GEOMETRY_CACHE_MEMBER_SCOPE_SQL})
      AND ({solid_dimensions_valid_sql()})
      AND m.solid_geometry IS NOT NULL
      AND m.net_geometry IS NULL
      AND {MEMBER_WRITABLE_PREDICATE_M}
    ORDER BY f.elevation, m.type, m.name, m.id
""")

GEOMETRY_FAILED_REVIEW_REASON = "立体計算できませんでした（形状・重複・空洞を確認して再計算してください）"

# 立体計算できなかった部材を要レビューにする。人が書いた理由文は上書きしない
FLAG_GEOMETRY_FAILED_MEMBERS = text(f"""
    UPDATE members m
    SET needs_review = TRUE,
        review_reason = CASE WHEN {HUMAN_REVIEW_PREDICATE_M} THEN m.review_reason
                             ELSE :reason END
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = :pid
      AND m.id = ANY(:member_ids)
      AND {MEMBER_WRITABLE_PREDICATE_M}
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
# 相手は同じ案件の部材で、立体の外接箱が交わり（&&&・GiST nd 索引）、階の条件（floor_pair_sql）を
# 満たすもの。2026-11-11 まで同じ階に限っていた（別の階に登録した梁と壁の重なりを両方で数えた）。
BATCH_DIFF_BY_TYPE_SAFE = text(f"""
    WITH targets AS (
        SELECT m.id, m.type, m.bottom_face_policy, m.solid_geometry, m.net_geometry, m.floor_id,
               {floor_elevation_sql("f")} AS floor_elevation
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :project_id
          AND {member_order_kind_sql("m")} = :target_type
          AND {solid_dimensions_valid_sql()}
          AND m.solid_geometry IS NOT NULL
          AND COALESCE(m.is_deleted, false) = false
    ),
    subtrahends AS (
        SELECT m.id, m.type, m.bottom_face_policy, m.solid_geometry, m.floor_id,
               {floor_elevation_sql("f")} AS floor_elevation
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :project_id
          AND {member_order_kind_sql("m")} = ANY(:subtrahend_types)
          AND {solid_dimensions_valid_sql()}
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
                        array_agg(piece.geom ORDER BY s.id,piece.n)
                    )
                END as raw_net
        FROM targets t
        LEFT JOIN (subtrahends s {CUT_PARTS_JOIN})
            ON {floor_pair_sql("s.floor_id", "s.floor_elevation", "t.floor_id", "t.floor_elevation")}
            AND s.id <> t.id
            AND {same_type_filter_sql("s", "t")}
            AND s.solid_geometry &&& t.net_geometry
        GROUP BY t.id, t.net_geometry
    )
    UPDATE members m
    SET net_geometry = d.raw_net
    FROM diffs d
    WHERE m.id = d.id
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



# 開口を持つ箱形壁の計測面を、保存された面分割から独立させる。
# 法線/面積は平面上の領域から求め、内部リングを面積に含めない。
CREATE_PLANAR_FACE_METRICS_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.planar_face_metrics(face geometry)
RETURNS TABLE(normal geometry, area double precision) AS $$
DECLARE
    pts geometry[]; origin geometry; p geometry; projected geometry;
    ax float; ay float; az float; bx float; by_ float; bz float;
    cx float; cy float; cz float; norm2 float; largest float := 0;
    nx float; ny float; nz float; sx float:=0; sy float:=0; sz float:=0; scale float; i int;
BEGIN
    IF GeometryType(face) NOT IN ('POLYGON','TRIANGLE') THEN
        RAISE EXCEPTION 'Wall calculation face is not a polygon';
    END IF;
    SELECT array_agg(d.geom ORDER BY d.path) INTO pts
      FROM ST_DumpPoints(face) d WHERE GeometryType(face)='TRIANGLE' OR d.path[1]=1;
    IF COALESCE(cardinality(pts),0)<4 THEN RAISE EXCEPTION 'Wall calculation face has no ring'; END IF;
    origin:=pts[1];
    -- 面積による除外を法線計算へ持ち込まない。最も大きい外積で桁落ちを避ける。
    FOR i IN 2..cardinality(pts)-1 LOOP
        ax:=ST_X(pts[i])-ST_X(origin); ay:=ST_Y(pts[i])-ST_Y(origin); az:=ST_Z(pts[i])-ST_Z(origin);
        bx:=ST_X(pts[i+1])-ST_X(origin); by_:=ST_Y(pts[i+1])-ST_Y(origin); bz:=ST_Z(pts[i+1])-ST_Z(origin);
        cx:=ay*bz-az*by_; cy:=az*bx-ax*bz; cz:=ax*by_-ay*bx;
        sx:=sx+cx; sy:=sy+cy; sz:=sz+cz;
        norm2:=cx*cx+cy*cy+cz*cz;
        IF norm2>largest THEN largest:=norm2; nx:=cx; ny:=cy; nz:=cz; END IF;
    END LOOP;
    IF largest=0 THEN RAISE EXCEPTION 'Wall calculation face is degenerate'; END IF;
    -- 凹外周では最大のfan三角形が逆向きになり得る。向きは外周全体の有向和で決める。
    IF nx*sx+ny*sy+nz*sz<0 THEN nx:=-nx; ny:=-ny; nz:=-nz; END IF;
    scale:=sqrt(largest); nx:=nx/scale; ny:=ny/scale; nz:=nz/scale;
    FOR p IN SELECT d.geom FROM ST_DumpPoints(face) d LOOP
        IF abs(nx*(ST_X(p)-ST_X(origin))+ny*(ST_Y(p)-ST_Y(origin))+nz*(ST_Z(p)-ST_Z(origin)))>1e-9 THEN
            RAISE EXCEPTION 'Wall calculation face is not planar';
        END IF;
    END LOOP;
    IF GeometryType(face)='TRIANGLE' THEN face:=ST_MakePolygon(ST_MakeLine(pts)); END IF;
    IF abs(nx)>=abs(ny) AND abs(nx)>=abs(nz) THEN
        projected:=ST_Force2D(ST_Affine(face,0,1,0,0,0,1,1,0,0,0,0,0)); scale:=abs(nx);
    ELSIF abs(ny)>=abs(nz) THEN
        projected:=ST_Force2D(ST_Affine(face,1,0,0,0,0,1,0,1,0,0,0,0)); scale:=abs(ny);
    ELSE projected:=ST_Force2D(face); scale:=abs(nz); END IF;
    IF NOT ST_IsValid(projected) THEN RAISE EXCEPTION 'Wall calculation face has an invalid ring'; END IF;
    normal:=ST_MakePoint(nx,ny,nz); area:=ST_Area(projected)/scale;
    IF area<=0 THEN RAISE EXCEPTION 'Wall calculation face has no positive area'; END IF;
    RETURN NEXT;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

CREATE_WALL_PLANAR_FACES_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.wall_planar_faces(mesh geometry, solid geometry)
RETURNS TABLE(face_geom geometry, face_area double precision, outward_normal geometry) AS $$
DECLARE
    patch geometry; p geometry; raw_normal geometry; anchor geometry; projected geometry; region geometry;
    normals geometry[]:=ARRAY[]::geometry[]; anchors geometry[]:=ARRAY[]::geometry[];
    -- 二項ST_Collectの反復は深いGeometryCollectionになるため、各追記でPolygonへ平坦化する。
    regions geometry[]:=ARRAY[]::geometry[]; source_faces geometry[]:=ARRAY[]::geometry[];
    nx float; ny float; nz float; gx float; gy float; gz float; plane_offset float;
    area_value float; dominant int; group_id int; j int;
BEGIN
    IF mesh IS NULL OR ST_IsEmpty(mesh) THEN RETURN; END IF;
    FOR patch IN SELECT d.geom FROM ST_Dump(mesh) d LOOP
        SELECT metrics.normal,metrics.area INTO raw_normal,area_value FROM pg_temp.planar_face_metrics(patch) metrics;
        nx:=ST_X(raw_normal); ny:=ST_Y(raw_normal); nz:=ST_Z(raw_normal);
        -- 逆向き面を消し込まない。閉境界の表/裏は別の計測領域として保つ。
        SELECT d.geom INTO anchor FROM ST_DumpPoints(patch) d ORDER BY d.path LIMIT 1;
        group_id:=0;
        FOR j IN 1..COALESCE(cardinality(normals),0) LOOP
            IF normals[j] IS NULL THEN CONTINUE; END IF;
            gx:=ST_X(normals[j]); gy:=ST_Y(normals[j]); gz:=ST_Z(normals[j]);
            IF abs(nx-gx)>1e-10 OR abs(ny-gy)>1e-10 OR abs(nz-gz)>1e-10 THEN CONTINUE; END IF;
            -- 近いだけの平行面は結合しない。軸面は座標そのものが一致すること、
            -- 斜面は元の3D頂点を共有することを要求する（距離許容だけで潰さない）。
            IF gy=0 AND gz=0 THEN
                IF ST_X(anchor)<>ST_X(anchors[j]) THEN CONTINUE; END IF;
            ELSIF gx=0 AND gz=0 THEN
                IF ST_Y(anchor)<>ST_Y(anchors[j]) THEN CONTINUE; END IF;
            ELSIF gx=0 AND gy=0 THEN
                IF ST_Z(anchor)<>ST_Z(anchors[j]) THEN CONTINUE; END IF;
            ELSIF NOT EXISTS (SELECT 1 FROM ST_DumpPoints(patch) p CROSS JOIN ST_DumpPoints(source_faces[j]) q
                WHERE ST_X(p.geom)=ST_X(q.geom) AND ST_Y(p.geom)=ST_Y(q.geom) AND ST_Z(p.geom)=ST_Z(q.geom)) THEN
                CONTINUE;
            END IF;
            IF EXISTS (SELECT 1 FROM ST_DumpPoints(patch) d WHERE
                abs(gx*(ST_X(d.geom)-ST_X(anchors[j]))+gy*(ST_Y(d.geom)-ST_Y(anchors[j]))
                    +gz*(ST_Z(d.geom)-ST_Z(anchors[j])))>1e-9) THEN CONTINUE; END IF;
            IF group_id=0 THEN group_id:=j;
            ELSE
                regions[group_id]:=ST_CollectionExtract(ST_Collect(regions[group_id],regions[j]),3);
                source_faces[group_id]:=ST_CollectionExtract(ST_Collect(source_faces[group_id],source_faces[j]),3);
                normals[j]:=NULL;
            END IF;
        END LOOP;
        IF group_id>0 THEN
            dominant:=CASE WHEN abs(ST_X(normals[group_id]))>=abs(ST_Y(normals[group_id]))-1e-10
                AND abs(ST_X(normals[group_id]))>=abs(ST_Z(normals[group_id]))-1e-10 THEN 1
                WHEN abs(ST_Y(normals[group_id]))>=abs(ST_Z(normals[group_id]))-1e-10 THEN 2 ELSE 3 END;
        ELSE dominant:=CASE WHEN abs(nx)>=abs(ny)-1e-10 AND abs(nx)>=abs(nz)-1e-10 THEN 1 WHEN abs(ny)>=abs(nz)-1e-10 THEN 2 ELSE 3 END; END IF;
        IF GeometryType(patch)='TRIANGLE' THEN
            SELECT ST_MakePolygon(ST_MakeLine(array_agg(d.geom ORDER BY d.path))) INTO patch FROM ST_DumpPoints(patch) d;
        END IF;
        projected:=CASE dominant WHEN 1 THEN ST_Force2D(ST_Affine(patch,0,1,0,0,0,1,1,0,0,0,0,0))
            WHEN 2 THEN ST_Force2D(ST_Affine(patch,1,0,0,0,0,1,0,1,0,0,0,0)) ELSE ST_Force2D(patch) END;
        IF group_id=0 THEN
            normals:=array_append(normals,ST_MakePoint(nx,ny,nz)); anchors:=array_append(anchors,anchor);
            regions:=array_append(regions,projected);
            source_faces:=array_append(source_faces,patch);
        ELSE
            regions[group_id]:=ST_CollectionExtract(ST_Collect(regions[group_id],projected),3);
            source_faces[group_id]:=ST_CollectionExtract(ST_Collect(source_faces[group_id],patch),3);
        END IF;
    END LOOP;
    FOR j IN 1..COALESCE(cardinality(normals),0) LOOP
        IF normals[j] IS NULL THEN CONTINUE; END IF;
        nx:=ST_X(normals[j]); ny:=ST_Y(normals[j]); nz:=ST_Z(normals[j]);
        plane_offset:=nx*ST_X(anchors[j])+ny*ST_Y(anchors[j])+nz*ST_Z(anchors[j]);
        FOR region IN SELECT d.geom FROM ST_Dump(ST_UnaryUnion(regions[j])) d LOOP
            IF GeometryType(region)<>'POLYGON' OR NOT ST_IsValid(region) THEN
                RAISE EXCEPTION 'Wall calculation plane union is invalid';
            END IF;
            IF abs(nx)>=abs(ny)-1e-10 AND abs(nx)>=abs(nz)-1e-10 THEN
                face_geom:=ST_Affine(ST_Force3D(region),-ny/nx,-nz/nx,0,1,0,0,0,1,0,plane_offset/nx,0,0);
                face_area:=ST_Area(region)/abs(nx);
            ELSIF abs(ny)>=abs(nz)-1e-10 THEN
                face_geom:=ST_Affine(ST_Force3D(region),1,0,0,-nx/ny,-nz/ny,0,0,1,0,0,plane_offset/ny,0);
                face_area:=ST_Area(region)/abs(ny);
            ELSE
                face_geom:=ST_Affine(ST_Force3D(region),1,0,0,0,1,0,-nx/nz,-ny/nz,0,0,0,plane_offset/nz);
                face_area:=ST_Area(region)/abs(nz);
            END IF;
            -- 開口内面の外向きは空洞側。元solid重心で反転すると逆を向くので、
            -- 閉境界の元ringの方向を保持する（Z平行移動や接続状態にも依存しない）。
            outward_normal:=ST_MakePoint(nx,ny,nz);
            RETURN NEXT;
        END LOOP;
    END LOOP;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
""")

CREATE_PLANAR_CONTACT_AREA_FUNC = text(f"""
CREATE OR REPLACE FUNCTION pg_temp.safe_planar_contact_area(face geometry,nx float,ny float,nz float,other_solid geometry)
RETURNS float AS $$
DECLARE intersection geometry; patch geometry; area_value float; total float:=0;
    gap float; step float;
BEGIN
    gap:={contact_gap_sql("face", "nx", "ny", "nz", "other_solid")};
    -- 面を外へ CONTACT_PROBE_M（0.25mm）押し出して測り、接続が無ければ届く距離 CONTACT_REACH_M（2.25mm）でもう 1 回
    -- 測る（読取の誤差の 2mm 以下のすき間・2026-11-13 計画の追記 10。safe_contact_area・contact_reach_sql と同じ判定）。
    -- 相手の外接の箱が届く距離より遠ければ測らない。箱が 0.25mm より離れていれば 0.25mm では当たらないので、
    -- 届く距離の 1 回だけ測る（箱でない相手は、箱が面に掛かっていても前に出た所が離れていることがあるので 2 回）
    IF gap > {CONTACT_REACH_M} THEN RETURN 0; END IF;
    step:=CASE WHEN gap > {CONTACT_PROBE_M} THEN {CONTACT_REACH_M} ELSE {CONTACT_PROBE_M} END;
    LOOP
        intersection:=ST_3DIntersection(ST_Translate(face,nx*step,ny*step,nz*step),ST_MakeSolid(other_solid));
        total:=0;
        IF intersection IS NOT NULL AND NOT ST_IsEmpty(intersection) THEN
            FOR patch IN SELECT d.geom FROM ST_Dump(intersection) d LOOP
                IF GeometryType(patch) IN ('POLYGON','TRIANGLE') THEN
                    SELECT metrics.area INTO area_value FROM pg_temp.planar_face_metrics(patch) metrics;
                    total:=total+area_value;
                END IF;
            END LOOP;
        END IF;
        IF total > 0 OR step = {CONTACT_REACH_M} THEN RETURN total; END IF;
        step:={CONTACT_REACH_M};
    END LOOP;
EXCEPTION WHEN OTHERS THEN RETURN -1;
END;
$$ LANGUAGE plpgsql;
""")

# === Formwork Calculation v5.0（第2段: 積算基準補正層） ===
# 面と隣接部材の「実接触面積」を SFCGAL で算出する。
# 面を外向き法線方向に CONTACT_PROBE_M（0.25mm・2026-11-12 まで 1mm）押し込んでから上位部材ソリッドと 3D 交差を取ることで、
# 「面一(つらいち)接触」（体積重なりゼロ）でも接触領域が安定して得られる。
# 失敗時は -1（判定不能マーカー）を返し、呼び出し側 Python で安全側（控除なし）に倒す。
CREATE_CONTACT_AREA_FUNC = text(f"""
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
    gap float;   -- 軸に平行な面から相手の外接の箱の近い側までのすき間（斜めの面は NULL）
    step float;
BEGIN
    gap := {contact_gap_sql("face_geom", "nx", "ny", "nz", "other_solid")};
    -- 面を外へ CONTACT_PROBE_M（0.25mm＝座標の格子 0.5mm の半分）押し出して測る（2026-11-12・計画の追記 7）。
    -- 接続が無ければ、届く距離 CONTACT_REACH_M（2.25mm）でもう 1 回測る（読取の誤差の 2mm 以下のすき間・2026-11-13
    -- 計画の追記 10。contact_reach_sql と同じ判定）。相手の外接の箱が届く距離より遠ければ測らない。箱が 0.25mm より
    -- 離れていれば 0.25mm では当たらないので、届く距離の 1 回だけ測る（箱でない相手は、箱が面に掛かっていても
    -- 前に出た所が離れていることがあるので 2 回。レビューの指摘）
    IF gap > {CONTACT_REACH_M} THEN
        RETURN 0;
    END IF;
    step := CASE WHEN gap > {CONTACT_PROBE_M} THEN {CONTACT_REACH_M} ELSE {CONTACT_PROBE_M} END;
    LOOP
        nudged := ST_Translate(face_geom, nx * step, ny * step, nz * step);
        inter := ST_3DIntersection(nudged, ST_MakeSolid(other_solid));
        total := 0;
        IF inter IS NOT NULL AND NOT ST_IsEmpty(inter) THEN
            FOR g IN SELECT (ST_Dump(inter)).geom LOOP
                total := total + pg_temp.calc_3d_polygon_area(g);
            END LOOP;
        END IF;
        IF total > 0 OR step = {CONTACT_REACH_M} THEN
            RETURN total;
        END IF;
        step := {CONTACT_REACH_M};
    END LOOP;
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
# 0.25mm（CONTACT_PROBE_M・2026-11-12 まで 1mm）押し込んだ矩形と相手ソリッドの交差面積は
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
CREATE_AXIS_BOX_DIFF_FUNC = text("""
CREATE OR REPLACE FUNCTION pg_temp.axis_box_difference(target geometry,cuts geometry[],measurement_grid numeric DEFAULT NULL)
RETURNS TABLE(result_geometry geometry,gross_volume_exact numeric,remaining_volume_exact numeric) AS $$
DECLARE
    shape geometry; cut geometry;
    shape_wkb bytea; shape_volume float;
    xs float[]; ys float[]; zs float[]; occupied jsonb:='{}'::jsonb;
    faces geometry[]:=ARRAY[]::geometry[]; points geometry[];
    nx int; ny int; nz int; i int; j int; k int; direction int; key text; occupied_count int:=0;
    exact_x numeric[]; exact_y numeric[]; exact_z numeric[];
    grid_x numeric[]; grid_y numeric[]; grid_z numeric[];
    grid_gross numeric; grid_remaining numeric:=0;
    v_target_wkb bytea; v_cuts_wkb bytea[]; cache_key text; cached record;
    covered boolean; neighbour text; x0 float; x1 float; y0 float; y1 float; z0 float; z1 float;
BEGIN
    IF measurement_grid IS NOT NULL AND measurement_grid<>0.0005 THEN RAISE EXCEPTION 'Invalid generation grid'; END IF;
    v_target_wkb:=ST_AsEWKB(target);
    SELECT COALESCE(array_agg(ST_AsEWKB(g) ORDER BY ord),ARRAY[]::bytea[]) INTO v_cuts_wkb
        FROM unnest(COALESCE(cuts,ARRAY[]::geometry[])) WITH ORDINALITY p(g,ord);
    cache_key:=md5(v_target_wkb::text||v_cuts_wkb::text);
    CREATE TEMP TABLE IF NOT EXISTS axis_box_results (
        key text PRIMARY KEY, target_wkb bytea NOT NULL, cuts_wkb bytea[] NOT NULL,
        geom geometry NOT NULL, gross_raw numeric NOT NULL, remaining_raw numeric NOT NULL,
        gross_grid numeric NOT NULL, remaining_grid numeric NOT NULL);
    SELECT c.* INTO cached FROM pg_temp.axis_box_results c WHERE c.key=cache_key
        AND c.target_wkb=v_target_wkb AND c.cuts_wkb=v_cuts_wkb;
    IF FOUND THEN
        result_geometry:=cached.geom;
        gross_volume_exact:=CASE WHEN measurement_grid IS NULL THEN cached.gross_raw ELSE cached.gross_grid END;
        remaining_volume_exact:=CASE WHEN measurement_grid IS NULL THEN cached.remaining_raw ELSE cached.remaining_grid END;
        RETURN NEXT; RETURN;
    END IF;
    -- 同じ柱・梁が複数の相手を切る。妥当性を確認した6面の箱に限り、同じ取引内で
    -- 再利用する。主キーは面の向き・頂点順まで含む EWKB 自体。立体フラグは
    -- 検査時に必ず ST_MakeSolid で付ける。差分の計算・検算の測り直しは別に行う。
    IF to_regclass('pg_temp.validated_axis_boxes') IS NULL THEN
        CREATE TEMP TABLE validated_axis_boxes(wkb bytea PRIMARY KEY) ON COMMIT DELETE ROWS;
    END IF;
    -- A box classification alone has a tolerance. Exact corners plus closed-solid
    -- validation prevent a near-box, reversed face or bowtie from being repaired.
    FOREACH shape IN ARRAY array_prepend(target,COALESCE(cuts,ARRAY[]::geometry[])) LOOP
        IF shape IS NULL THEN RAISE EXCEPTION '3D difference operand is missing'; END IF;
        IF GeometryType(shape)<>'POLYHEDRALSURFACE' THEN RETURN NEXT; RETURN; END IF;
        shape_wkb:=ST_AsEWKB(shape);
        IF EXISTS(SELECT 1 FROM pg_temp.validated_axis_boxes WHERE wkb=shape_wkb) THEN CONTINUE; END IF;
        IF NOT pg_temp.is_axis_aligned_box(shape) THEN RETURN NEXT; RETURN; END IF;
        IF EXISTS(SELECT 1 FROM ST_DumpPoints(shape) p WHERE
            ST_X(p.geom) NOT IN (ST_XMin(shape),ST_XMax(shape)) OR
            ST_Y(p.geom) NOT IN (ST_YMin(shape),ST_YMax(shape)) OR
            ST_Z(p.geom) NOT IN (ST_ZMin(shape),ST_ZMax(shape))) THEN RETURN NEXT; RETURN; END IF;
        shape_volume:=ST_Volume(ST_MakeSolid(shape));
        IF shape_volume<=0 THEN RAISE EXCEPTION 'Invalid box solid orientation'; END IF;
        IF shape_volume>0 THEN
            INSERT INTO pg_temp.validated_axis_boxes(wkb) VALUES(shape_wkb);
        END IF;
    END LOOP;
    xs:=ARRAY[ST_XMin(target),ST_XMax(target)]; ys:=ARRAY[ST_YMin(target),ST_YMax(target)];
    zs:=ARRAY[ST_ZMin(target),ST_ZMax(target)];
    FOREACH cut IN ARRAY COALESCE(cuts,ARRAY[]::geometry[]) LOOP
        IF ST_XMax(cut)<=xs[1] OR ST_XMin(cut)>=xs[2] OR ST_YMax(cut)<=ys[1] OR ST_YMin(cut)>=ys[2]
           OR ST_ZMax(cut)<=zs[1] OR ST_ZMin(cut)>=zs[2] THEN CONTINUE; END IF;
        xs:=xs||ARRAY[greatest(ST_XMin(target),ST_XMin(cut)),least(ST_XMax(target),ST_XMax(cut))];
        ys:=ys||ARRAY[greatest(ST_YMin(target),ST_YMin(cut)),least(ST_YMax(target),ST_YMax(cut))];
        zs:=zs||ARRAY[greatest(ST_ZMin(target),ST_ZMin(cut)),least(ST_ZMax(target),ST_ZMax(cut))];
    END LOOP;
    SELECT array_agg(DISTINCT v ORDER BY v) INTO xs FROM unnest(xs) v;
    SELECT array_agg(DISTINCT v ORDER BY v) INTO ys FROM unnest(ys) v;
    SELECT array_agg(DISTINCT v ORDER BY v) INTO zs FROM unnest(zs) v;
    nx:=cardinality(xs)-1; ny:=cardinality(ys)-1; nz:=cardinality(zs)-1;
    IF nx::bigint*ny*nz>20000 THEN RETURN NEXT; RETURN; END IF;
    SELECT array_agg(v::text::numeric ORDER BY ord),array_agg(round(v::text::numeric/0.0005)*0.0005 ORDER BY ord)
        INTO exact_x,grid_x
        FROM unnest(xs) WITH ORDINALITY p(v,ord);
    SELECT array_agg(v::text::numeric ORDER BY ord),array_agg(round(v::text::numeric/0.0005)*0.0005 ORDER BY ord)
        INTO exact_y,grid_y
        FROM unnest(ys) WITH ORDINALITY p(v,ord);
    SELECT array_agg(v::text::numeric ORDER BY ord),array_agg(round(v::text::numeric/0.0005)*0.0005 ORDER BY ord)
        INTO exact_z,grid_z
        FROM unnest(zs) WITH ORDINALITY p(v,ord);
    gross_volume_exact:=(exact_x[nx+1]-exact_x[1])*(exact_y[ny+1]-exact_y[1])*(exact_z[nz+1]-exact_z[1]);
    grid_gross:=(grid_x[nx+1]-grid_x[1])*(grid_y[ny+1]-grid_y[1])*(grid_z[nz+1]-grid_z[1]);
    remaining_volume_exact:=0;
    FOR i IN 1..nx LOOP FOR j IN 1..ny LOOP FOR k IN 1..nz LOOP
        covered:=false;
        FOREACH cut IN ARRAY COALESCE(cuts,ARRAY[]::geometry[]) LOOP
            IF xs[i]>=ST_XMin(cut) AND xs[i+1]<=ST_XMax(cut)
               AND ys[j]>=ST_YMin(cut) AND ys[j+1]<=ST_YMax(cut)
               AND zs[k]>=ST_ZMin(cut) AND zs[k+1]<=ST_ZMax(cut) THEN covered:=true; EXIT; END IF;
        END LOOP;
        IF NOT covered THEN
            key:=i||','||j||','||k; occupied:=jsonb_set(occupied,ARRAY[key],'true');
            occupied_count:=occupied_count+1;
            remaining_volume_exact:=remaining_volume_exact+
                (exact_x[i+1]-exact_x[i])*(exact_y[j+1]-exact_y[j])*(exact_z[k+1]-exact_z[k]);
            grid_remaining:=grid_remaining+
                (grid_x[i+1]-grid_x[i])*(grid_y[j+1]-grid_y[j])*(grid_z[k+1]-grid_z[k]);
        END IF;
    END LOOP; END LOOP; END LOOP;
    IF occupied_count=0 THEN
        result_geometry:=ST_GeomFromText('GEOMETRYCOLLECTION Z EMPTY',ST_SRID(target));
    ELSIF occupied_count=nx*ny*nz THEN result_geometry:=target;
    ELSE
    FOR i IN 1..nx LOOP FOR j IN 1..ny LOOP FOR k IN 1..nz LOOP
        IF NOT occupied ? (i||','||j||','||k) THEN CONTINUE; END IF;
        x0:=xs[i]; x1:=xs[i+1]; y0:=ys[j]; y1:=ys[j+1]; z0:=zs[k]; z1:=zs[k+1];
        FOR direction IN 1..6 LOOP
            neighbour:=CASE direction WHEN 1 THEN (i-1)||','||j||','||k WHEN 2 THEN (i+1)||','||j||','||k
                WHEN 3 THEN i||','||(j-1)||','||k WHEN 4 THEN i||','||(j+1)||','||k
                WHEN 5 THEN i||','||j||','||(k-1) ELSE i||','||j||','||(k+1) END;
            IF occupied ? neighbour THEN CONTINUE; END IF;
            points:=CASE direction
              WHEN 1 THEN ARRAY[ST_MakePoint(x0,y0,z0),ST_MakePoint(x0,y0,z1),ST_MakePoint(x0,y1,z1),ST_MakePoint(x0,y1,z0)]
              WHEN 2 THEN ARRAY[ST_MakePoint(x1,y0,z0),ST_MakePoint(x1,y1,z0),ST_MakePoint(x1,y1,z1),ST_MakePoint(x1,y0,z1)]
              WHEN 3 THEN ARRAY[ST_MakePoint(x0,y0,z0),ST_MakePoint(x1,y0,z0),ST_MakePoint(x1,y0,z1),ST_MakePoint(x0,y0,z1)]
              WHEN 4 THEN ARRAY[ST_MakePoint(x0,y1,z0),ST_MakePoint(x0,y1,z1),ST_MakePoint(x1,y1,z1),ST_MakePoint(x1,y1,z0)]
              WHEN 5 THEN ARRAY[ST_MakePoint(x0,y0,z0),ST_MakePoint(x0,y1,z0),ST_MakePoint(x1,y1,z0),ST_MakePoint(x1,y0,z0)]
              ELSE ARRAY[ST_MakePoint(x0,y0,z1),ST_MakePoint(x1,y0,z1),ST_MakePoint(x1,y1,z1),ST_MakePoint(x0,y1,z1)] END;
            faces:=array_append(faces,ST_SetSRID(ST_MakePolygon(ST_MakeLine(points||points[1])),ST_SRID(target)));
        END LOOP;
    END LOOP; END LOOP; END LOOP;
    -- Keep the conforming grid boundary for the solid: every shared 3D edge has
    -- identical endpoints on both neighbouring faces. Coplanar union belongs to
    -- quantity measurement, where it cannot introduce a T-junction in this shell.
    result_geometry:=pg_temp.solid_components(ST_Collect(faces));
    END IF;
    INSERT INTO pg_temp.axis_box_results VALUES(cache_key,v_target_wkb,v_cuts_wkb,result_geometry,
        gross_volume_exact,remaining_volume_exact,grid_gross,grid_remaining)
    ON CONFLICT ON CONSTRAINT axis_box_results_pkey DO UPDATE SET target_wkb=EXCLUDED.target_wkb,cuts_wkb=EXCLUDED.cuts_wkb,
        geom=EXCLUDED.geom,gross_raw=EXCLUDED.gross_raw,remaining_raw=EXCLUDED.remaining_raw,
        gross_grid=EXCLUDED.gross_grid,remaining_grid=EXCLUDED.remaining_grid;
    IF measurement_grid IS NOT NULL THEN
        gross_volume_exact:=grid_gross; remaining_volume_exact:=grid_remaining;
    END IF;
    RETURN NEXT;
END;
$$ LANGUAGE plpgsql;
""")

CREATE_FAST_CONTACT_FUNC = text(f"""
CREATE OR REPLACE FUNCTION pg_temp.fast_contact_area(
    face_geom geometry,
    nx float, ny float, nz float,
    other_solid geometry
) RETURNS float AS $$
DECLARE
    d1 float;
    d2 float;
BEGIN
    -- 面の外側 0.25mm〜2.25mm の区間に相手がいるか（contact_reach_sql・safe_contact_area と同じ判定・2026-11-13）
    IF ABS(nx) > 0.999999 THEN
        IF NOT {contact_reach_sql("ST_XMin(face_geom)", "nx", "ST_XMin(other_solid)", "ST_XMax(other_solid)")} THEN
            RETURN 0;
        END IF;
        d1 := LEAST(ST_YMax(face_geom), ST_YMax(other_solid))
            - GREATEST(ST_YMin(face_geom), ST_YMin(other_solid));
        d2 := LEAST(ST_ZMax(face_geom), ST_ZMax(other_solid))
            - GREATEST(ST_ZMin(face_geom), ST_ZMin(other_solid));
    ELSIF ABS(ny) > 0.999999 THEN
        IF NOT {contact_reach_sql("ST_YMin(face_geom)", "ny", "ST_YMin(other_solid)", "ST_YMax(other_solid)")} THEN
            RETURN 0;
        END IF;
        d1 := LEAST(ST_XMax(face_geom), ST_XMax(other_solid))
            - GREATEST(ST_XMin(face_geom), ST_XMin(other_solid));
        d2 := LEAST(ST_ZMax(face_geom), ST_ZMax(other_solid))
            - GREATEST(ST_ZMin(face_geom), ST_ZMin(other_solid));
    ELSIF ABS(nz) > 0.999999 THEN
        IF NOT {contact_reach_sql("ST_ZMin(face_geom)", "nz", "ST_ZMin(other_solid)", "ST_ZMax(other_solid)")} THEN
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
WITH opening_faces AS MATERIALIZED (
    -- 円形の開口solid全体を面ごとに3D交差すると同じ多数面を繰り返し処理する。
    -- 開口境界を一度展開し、bboxが重なる同一平面だけで被覆を確認する。
    SELECT m.id AS member_id, o.id AS opening_id, d.geom
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    JOIN openings o ON o.member_id = m.id
    CROSS JOIN LATERAL ST_Dump(o.geometry) d
    WHERE :include_mlit_contacts AND m.type = 'WAL'
      AND f.project_id = :project_id
      AND ({own_filter})
      AND COALESCE(m.is_deleted, false) = false
      AND o.geometry IS NOT NULL
),
scope_members AS MATERIALIZED (
    -- 面を測る部材（own）と、その相手になり得る別の階の部材（2026-11-11）。
    -- 案件まるごとの版は全部が own。階ごとの版は、その階の部材と立体の外接箱が交わり（&&&・
    -- GiST nd 索引）、階の条件（floor_pair_sql: 判定が有効で高さが違う階）を満たす別の階の部材を足す。
    -- 相手の判定は下で面ごとに floor_pair_sql で行う。ここは候補の絞り込み（必要な相手を落とさない上位集合）。
    SELECT m.id, m.floor_id, {floor_elevation_f} AS floor_elevation, ({own_filter}) AS is_own
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND COALESCE(m.is_deleted, false) = false
      AND m.solid_geometry IS NOT NULL
      AND {solid_dimensions_valid}
      AND (({own_filter}) OR ({cross_floor} AND EXISTS (
          SELECT 1 FROM members o JOIN floors fo ON fo.id = o.floor_id
          WHERE ({own_filter_o}) AND fo.project_id = :project_id
            AND COALESCE(o.is_deleted, false) = false
            -- 2mm 以下のすき間で向き合う別の階の部材も相手（読取の誤差・2026-11-13）
            AND o.solid_geometry &&& {reach_m_solid}
            AND {floor_elevation_fo} <> {floor_elevation_f})))
),
box_flags AS MATERIALIZED (
    -- 接触相手が軸平行の直方体かを **部材ごとに1回だけ** 判定する。
    -- 面×相手のペアごとに判定すると回数が2桁増え（基準案件で 157回 vs 2,244回）、
    -- 判定コスト自体が高速化の効果を食い潰す。
    -- MATERIALIZED を外すと PostgreSQL が下の LATERAL へインライン展開でき、
    -- ペアごとの評価に戻り得るため明示している
    SELECT m.id, sm.floor_id, sm.floor_elevation, sm.is_own,
        pg_temp.is_axis_aligned_box(m.solid_geometry) AS is_box,
        -- 先側追加と後側抑止は同じ資格を共有する。切除後/三角形分割の片側だけで
        -- 規則が効くと、どちらの側からも接続面が引かれなくなる。
        (pg_temp.is_axis_aligned_box(COALESCE(m.net_geometry, m.solid_geometry))
         AND ABS(ST_XMin(COALESCE(m.net_geometry, m.solid_geometry)) - ST_XMin(m.solid_geometry)) <= 1e-6
         AND ABS(ST_XMax(COALESCE(m.net_geometry, m.solid_geometry)) - ST_XMax(m.solid_geometry)) <= 1e-6
         AND ABS(ST_YMin(COALESCE(m.net_geometry, m.solid_geometry)) - ST_YMin(m.solid_geometry)) <= 1e-6
         AND ABS(ST_YMax(COALESCE(m.net_geometry, m.solid_geometry)) - ST_YMax(m.solid_geometry)) <= 1e-6
         AND ABS(ST_ZMin(COALESCE(m.net_geometry, m.solid_geometry)) - ST_ZMin(m.solid_geometry)) <= 1e-6
         AND ABS(ST_ZMax(COALESCE(m.net_geometry, m.solid_geometry)) - ST_ZMax(m.solid_geometry)) <= 1e-6
        ) AS is_uncut_box
    FROM scope_members sm
    JOIN members m ON m.id = sm.id
),
{insertion_pairs_ctes},
member_face_sources AS MATERIALIZED (
    -- 面を集計するのは own の部材だけ（最後の WHERE sf.is_own）。別の階の梁・床板の面は、
    -- 梁と床板の先側の規則（mlit_side_regions〜mlit_shared_contacts）で相手の側の面を見るために作る。
    -- これで階ごとの版を全部の階について連結した結果が、案件まるごとの版と行として一致する。
    SELECT m.*, bf.is_own, bf.floor_elevation, ((m.type='WAL' AND bf.is_box AND EXISTS (
        SELECT 1 FROM openings o WHERE o.member_id=m.id AND o.geometry IS NOT NULL
    )) OR (bf.is_box AND m.net_geometry IS NOT NULL
        AND ST_AsEWKB(m.net_geometry)<>ST_AsEWKB(m.solid_geometry)
        AND NOT EXISTS(SELECT 1 FROM ST_DumpPoints(m.solid_geometry) p WHERE
            ST_X(p.geom) NOT IN (ST_XMin(m.solid_geometry),ST_XMax(m.solid_geometry)) OR
            ST_Y(p.geom) NOT IN (ST_YMin(m.solid_geometry),ST_YMax(m.solid_geometry)) OR
            ST_Z(p.geom) NOT IN (ST_ZMin(m.solid_geometry),ST_ZMax(m.solid_geometry)))
        AND NOT EXISTS(SELECT 1 FROM ST_Dump(m.net_geometry) d WHERE
            GeometryType(d.geom) NOT IN ('POLYGON','TRIANGLE') OR NOT (
                ST_XMin(d.geom)=ST_XMax(d.geom) OR ST_YMin(d.geom)=ST_YMax(d.geom)
                OR ST_ZMin(d.geom)=ST_ZMax(d.geom))))) AS normalize_wall_faces
    FROM members m JOIN box_flags bf ON bf.id=m.id
    WHERE bf.is_own
       OR (:include_mlit_contacts AND m.type IN ('GIR','BEM','FGB','SLB','SLA'))
),
face_dump AS (
    SELECT
        m.id,
        m.floor_id,
        m.is_own,
        m.floor_elevation,
        m.type,
        -- face_idx は元の面片または結合面の連番（部材内で常に一意）。
        -- 旧 d.path[1] は入れ子ジオメトリでピース番号に潰れ、複数の面が同一キーに
        -- 畳まれて面積が過小になり得た（2026-07-31 敵対レビュー・現行格納形では等価）
        row_number() OVER (PARTITION BY m.id) AS face_idx,
        d.face_geom,
        d.merged_area,
        d.merged_normal,
        m.normalize_wall_faces,
        m.width,
        m.depth,
        m.bottom_face_policy,
        m.solid_geometry as solid
    FROM member_face_sources m
    CROSS JOIN LATERAL (
        SELECT w.face_geom, w.face_area AS merged_area, w.outward_normal AS merged_normal
        FROM pg_temp.wall_planar_faces(CASE WHEN m.normalize_wall_faces
            THEN COALESCE(m.net_geometry,m.solid_geometry) END,m.solid_geometry) w
        UNION ALL
        SELECT d.geom, NULL::double precision, NULL::geometry FROM ST_Dump(
            CASE WHEN NOT m.normalize_wall_faces
                THEN ST_Force3D(COALESCE(m.net_geometry,m.solid_geometry)) END) d
    ) d
),
valid_faces AS (
    SELECT * FROM face_dump fd
    WHERE ST_GeometryType(fd.face_geom) IN ('ST_Polygon', 'ST_Triangle')
      AND CASE WHEN fd.normalize_wall_faces THEN fd.merged_area>0
          ELSE pg_temp.calc_3d_polygon_area(fd.face_geom)>0.0001 END
),
face_props AS (
    SELECT
        fd.id,
        -- 接触相手の階の条件（floor_pair_sql）に階IDと高さを最後まで持ち回る（下の LATERAL で使う）
        fd.floor_id,
        fd.floor_elevation,
        fd.is_own,
        fd.type,
        fd.face_idx,
        fd.face_geom,
        -- 小口判定に長手方向が要るため部材の平面寸法を持ち回る
        fd.width,
        fd.depth,
        fd.solid,
        fd.normalize_wall_faces,
        bf.is_box,
        bf.is_uncut_box,
        fd.bottom_face_policy,
        -- 切断面/凹面は元solidの重心から見て外向きとは限らない。
        -- 検証済み閉殻の有向リングを使い、控除相手側へのnudgeを保つ。
        COALESCE(fd.merged_normal,
            (SELECT normal FROM pg_temp.planar_face_metrics(fd.face_geom))) as outward_normal,
        COALESCE(fd.merged_area,pg_temp.calc_3d_polygon_area(fd.face_geom)) as face_area
    FROM valid_faces fd
    JOIN box_flags bf ON bf.id = fd.id
),
side_faces AS (
    SELECT
        fp.id,
        fp.floor_id,
        fp.floor_elevation,
        fp.is_own,
        fp.type,
        fp.face_idx,
        fp.face_geom,
        fp.outward_normal,
        fp.face_area,
        fp.solid,
        fp.normalize_wall_faces,
        fp.is_box,
        fp.is_uncut_box,
        -- 区分の順序（底盤の印の床板は順序の区分 BSE）を接続の先後で比べるため持ち回る（2026-11-12）
        fp.bottom_face_policy,
        CASE WHEN ST_Z(fp.outward_normal) < -0.9 THEN 'bottom' ELSE 'side' END as face_kind,
        -- 小口（こぐち）＝部材の「端部の見付け面」。積算の補正層が次のように扱う
        -- （公共建築数量積算基準 第4編第2章第2節。案件ごとの選択は無い）:
        --   床板: 外周の厚み部分。(4)2)「型枠の数量は、コンクリートの底面の面積」なので拾わない
        --   梁・基礎梁・壁: 長手方向の両端にある面（法線が長手軸と平行）。
        --     他の部材に接している部分は拾わず、空いている部分は拾う
        --   柱: 4側面はいずれも型枠であって小口ではない
        CASE
            WHEN ST_Z(fp.outward_normal) < -0.9 THEN false
            WHEN fp.type IN ('SLB', 'SLA') THEN true
            WHEN fp.type IN ('GIR', 'BEM', 'FGB', 'WAL') THEN
                CASE WHEN COALESCE(fp.width, 0) >= COALESCE(fp.depth, 0)
                     THEN ABS(ST_X(fp.outward_normal)) > 0.9
                     ELSE ABS(ST_Y(fp.outward_normal)) > 0.9 END
            ELSE false
        END as is_edge_face,
        -- 底面を集計から外す部材。'exclude' は人が部材ごとに選ぶ（耐圧盤・土間など）。
        -- 基礎梁は基準 (1)3)②「型枠の数量は、コンクリートの側面の面積とする。
        -- なお、必要があるときは基礎梁の底面型枠を計測・計算の対象とする」により、
        -- 'include' を指定した部材だけ拾う。NET/DIFF は基準の補正層を使わない
        CASE
            WHEN ST_Z(fp.outward_normal) < -0.9
                 AND (fp.bottom_face_policy IN ({excluded_bottom_policies})
                      OR (:include_mlit_contacts AND fp.type = 'FGB'
                          AND fp.bottom_face_policy IS DISTINCT FROM 'include'))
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
    WHERE (fp.normalize_wall_faces OR face_area > 0.0001)
      AND (
        ABS(ST_Z(outward_normal)) < 0.9
        OR (
            ST_Z(outward_normal) < -0.9
            AND type IN ('GIR', 'BEM', 'SLA', 'SLB', 'FGB')
        )
      )
      AND ST_Z(outward_normal) < 0.9
),
mlit_side_regions AS MATERIALIZED (
    -- A column cut does not remove the beam/slab first-side rule. Measure the
    -- surviving boundary, not the original slab envelope alone. The normal and
    -- plane key keep opposite sides and non-contacting planes separate（梁の面の外側 2mm を超えて
    -- 離れた面は接していない。2mm 以下は読取の誤差のすき間として接している・2026-11-13）.
    SELECT sf.*, g.axis, g.plane, g.direction, g.region,
        -- 面の穴（内側の輪）は、穴がすべて先の部材（この部材から引かれる箱の形の部材で、面の平面を貫く物）の外接の箱で
        -- 覆われる時だけ信用する（2026-11-21 優先表 C1 (3)・岐阜の 1 階の小梁 b70。交差する先の小梁が梁の高さの中を通ると
        -- 側面に穴が開き、その面に載る床板の接続が判定不能〈引かずに知らせる〉になっていた）。説明のつかない穴は今までどおり
        (sf.is_uncut_box OR sf.normalize_wall_faces)
            AND (ST_NumInteriorRings(sf.face_geom)=0
                 OR (holes.cover IS NOT NULL AND NOT EXISTS (
                        SELECT 1 FROM generate_series(1, ST_NumInteriorRings(g.region)) hole(n)
                        WHERE NOT ST_Covers(holes.cover, ST_MakePolygon(ST_InteriorRingN(g.region, hole.n))))))
            AND NOT EXISTS(SELECT 1 FROM openings o WHERE o.member_id=sf.id)
            AS supported
    FROM side_faces sf
    CROSS JOIN LATERAL (
        SELECT
            CASE WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom) THEN 'x' ELSE 'y' END AS axis,
            CASE WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom)
                 THEN ST_XMin(sf.face_geom) ELSE ST_YMin(sf.face_geom) END AS plane,
            CASE WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom)
                 THEN sign(ST_X(sf.outward_normal)) ELSE sign(ST_Y(sf.outward_normal)) END AS direction,
            CASE WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom)
                 THEN ST_Force2D(ST_Affine(sf.face_geom,0,1,0,0,0,1,1,0,0,0,0,0))
                 ELSE ST_Force2D(ST_Affine(sf.face_geom,1,0,0,0,0,1,0,-1,0,0,0,0)) END AS region
    ) g
    LEFT JOIN LATERAL (
        -- 先の部材の外接の箱を面の平面の 2 次元座標（region と同じ軸）へ写した和。座標の丸めの分 1µm 広げる
        SELECT ST_UnaryUnion(ST_Collect(
            CASE WHEN g.axis='x' THEN ST_MakeEnvelope(ST_YMin(e.solid_geometry)-1e-6,ST_ZMin(e.solid_geometry)-1e-6,
                 ST_YMax(e.solid_geometry)+1e-6,ST_ZMax(e.solid_geometry)+1e-6,ST_SRID(sf.solid))
                 ELSE ST_MakeEnvelope(ST_XMin(e.solid_geometry)-1e-6,ST_ZMin(e.solid_geometry)-1e-6,
                 ST_XMax(e.solid_geometry)+1e-6,ST_ZMax(e.solid_geometry)+1e-6,ST_SRID(sf.solid)) END)) AS cover
        FROM members bm
        JOIN members e ON e.id<>bm.id
                      AND COALESCE(e.is_deleted,false)=false
                      AND e.solid_geometry IS NOT NULL
                      AND {cutter_dimensions_valid}
        JOIN box_flags eb ON eb.id=e.id AND eb.is_box
        WHERE bm.id=sf.id AND ST_NumInteriorRings(sf.face_geom)>0
          AND {hole_cutter_precedes}
          AND CASE WHEN g.axis='x'
                   THEN ST_XMin(e.solid_geometry)<g.plane-1e-9 AND ST_XMax(e.solid_geometry)>g.plane+1e-9
                   ELSE ST_YMin(e.solid_geometry)<g.plane-1e-9 AND ST_YMax(e.solid_geometry)>g.plane+1e-9 END
    ) holes ON true
    WHERE :include_mlit_contacts AND sf.is_box AND sf.face_kind='side'
      AND sf.type IN ('GIR','BEM','FGB','SLB','SLA')
      AND ((ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom) AND ABS(ST_X(sf.outward_normal))>0.999999)
        OR (ST_YMin(sf.face_geom)=ST_YMax(sf.face_geom) AND ABS(ST_Y(sf.outward_normal))>0.999999))
),
mlit_beam_contacts AS MATERIALIZED (
    SELECT b.id AS beam_id, b.face_idx, b.solid AS beam_solid, s.id AS slab_id,
           b.axis, b.plane, b.direction, b.supported, clipped.geom
    FROM mlit_side_regions b
    JOIN members s ON s.type IN ('SLB','SLA')
                  AND COALESCE(s.is_deleted,false)=false
    -- 床板は梁と同じ階か、別の階との判定が有効で高さが違う階（2026-11-11 まで同じ階だけ）。
    -- どちらかが own の組だけを作る（両方とも別の階の組は、その階の版で作る）。
    JOIN box_flags sb ON sb.id=s.id AND sb.is_box
                     AND (b.is_own OR sb.is_own)
                     AND {floor_pair_sb_b}
    CROSS JOIN LATERAL (
        SELECT ST_CollectionExtract(ST_Intersection(b.region,
            CASE WHEN b.axis='x' THEN ST_MakeEnvelope(ST_YMin(s.solid_geometry),ST_ZMin(s.solid_geometry),
                 ST_YMax(s.solid_geometry),ST_ZMax(s.solid_geometry),ST_SRID(b.solid))
                 ELSE ST_MakeEnvelope(ST_XMin(s.solid_geometry),ST_ZMin(s.solid_geometry),
                 ST_XMax(s.solid_geometry),ST_ZMax(s.solid_geometry),ST_SRID(b.solid)) END),3) AS geom
    ) clipped
    WHERE b.type IN ('GIR','BEM','FGB') AND NOT b.is_edge_face
      -- Only an original long outside face; a notch/cut face is not certified.
      AND ((b.axis='x' AND b.plane=CASE WHEN b.direction>0 THEN ST_XMax(b.solid) ELSE ST_XMin(b.solid) END)
        OR (b.axis='y' AND b.plane=CASE WHEN b.direction>0 THEN ST_YMax(b.solid) ELSE ST_YMin(b.solid) END))
      AND s.solid_geometry &&& {reach_b_face}
      -- The slab must occupy the outward side. A gap or mere line contact is
      -- neither a deduction nor an undetermined-contact warning.
      -- 2mm 以下のすき間（読取の誤差）は接している（接しているかの判定 contact_reach_sql・2026-11-13）
      AND CASE WHEN b.axis='x' THEN {slab_reach_x} ELSE {slab_reach_y} END
      AND ST_Area(clipped.geom)>0
),
mlit_beam_contact_groups AS MATERIALIZED (
    SELECT beam_id, slab_id, axis, plane, direction,
           (array_agg(beam_solid))[1] AS beam_solid,
           bool_and(supported) AS supported,
           ST_UnaryUnion(ST_Collect(geom)) AS beam_region
    FROM mlit_beam_contacts
    GROUP BY beam_id, slab_id, axis, plane, direction
),
mlit_shared_contacts AS MATERIALIZED (
    SELECT b.*, slab.geom AS slab_region,
           ST_CollectionExtract(ST_Intersection(b.beam_region,slab.geom),3) AS shared_region,
           slab.supported AS slab_supported
    FROM mlit_beam_contact_groups b
    LEFT JOIN LATERAL (
        SELECT ST_UnaryUnion(ST_Collect(clipped.geom)) AS geom,
               bool_and(s.supported) AS supported
        FROM mlit_side_regions s
        CROSS JOIN LATERAL (
            SELECT ST_CollectionExtract(ST_Intersection(s.region,
                CASE WHEN b.axis='x' THEN ST_MakeEnvelope(ST_YMin(b.beam_solid),ST_ZMin(b.beam_solid),
                     ST_YMax(b.beam_solid),ST_ZMax(b.beam_solid),ST_SRID(b.beam_solid))
                     ELSE ST_MakeEnvelope(ST_XMin(b.beam_solid),ST_ZMin(b.beam_solid),
                     ST_XMax(b.beam_solid),ST_ZMax(b.beam_solid),ST_SRID(b.beam_solid)) END),3) AS geom
        ) clipped
        -- 床板の側の面は梁の面と同じ平面か、梁の面の外側 2mm 以内（読取の誤差のすき間・2026-11-13）。梁の中へ入った
        -- 床板の面は今までどおり外す（梁は床板より先で床板を切るので、重なっても床板の面は梁の面の上に来る）
        WHERE s.id=b.slab_id AND s.axis=b.axis AND s.direction=-b.direction
          AND (s.plane-b.plane)*b.direction BETWEEN -1e-9 AND {contact_reach}
          AND ST_Area(clipped.geom)>0
    ) slab ON true
),
mlit_verified_contacts AS MATERIALIZED (
    -- 接続部は梁の面と床の帯の交わり。床が他の梁で切られていれば床の側の面で測り、床の端が梁の中へ入っていて
    -- （床を通り芯から通り芯で入力した通常の形）床の側に同じ面が無ければ、床の外形の帯で測る。
    -- 外形の帯からは、床板を切る先の部材（減算の鎖と同じ先後 precedes_sql・案件の設定に従う）が梁の面のすぐ外
    -- （面を CONTACT_PROBE_M 押し出した所）を占める範囲を除く。床板が直交する梁などに切られて梁の面に届いていない
    -- 所は、梁と床板の接続ではない（読み 2・2026-11-12 計画の追記 7 の確認 I・岐阜薬科大学の照合）。
    -- 床の側に面がある時（通常の経路）も、同じ先の部材が占める範囲を除く（v18・2026-11-14。それまでは通常の経路は
    -- そのままで、岐阜の増打ち 1 本が 0.38㎡ になっていた。手計算 0.388・試験 14）。
    -- 梁の面に開口がある時や不整形の時（supported=false）だけ判定不能にする。
    SELECT c.beam_id,c.slab_id,c.axis,c.plane,c.direction,c.beam_solid,c.supported,c.beam_region,c.slab_region,
        c.slab_supported,
        outline.region AS shared_region,
        COALESCE(c.supported AND ST_Area(outline.region)>0,false) AS verified,
        -- 床の外形の帯で測ったか（代わりの経路の印・見張りの段 3・2026-11-12）。数量には使わない。根拠に残すだけ
        (c.shared_region IS NULL) AS outline_band
    FROM mlit_shared_contacts c
    LEFT JOIN LATERAL (
        SELECT CASE WHEN cut.geom IS NULL THEN COALESCE(c.shared_region,c.beam_region)
                    ELSE ST_CollectionExtract(ST_Difference(COALESCE(c.shared_region,c.beam_region),cut.geom),3)
               END AS region,
               cut.geom AS cut
        FROM (
            SELECT ST_UnaryUnion(ST_Collect(
                CASE WHEN c.axis='x' THEN ST_MakeEnvelope(ST_YMin(e.solid_geometry),ST_ZMin(e.solid_geometry),
                     ST_YMax(e.solid_geometry),ST_ZMax(e.solid_geometry),ST_SRID(c.beam_solid))
                     ELSE ST_MakeEnvelope(ST_XMin(e.solid_geometry),ST_ZMin(e.solid_geometry),
                     ST_XMax(e.solid_geometry),ST_ZMax(e.solid_geometry),ST_SRID(c.beam_solid)) END)) AS geom
            FROM members s
            JOIN floors fs ON fs.id=s.floor_id
            JOIN members e ON e.id NOT IN (c.beam_id,c.slab_id)
                          AND COALESCE(e.is_deleted,false)=false
                          AND e.solid_geometry IS NOT NULL
                          AND {cutter_dimensions_valid}
                          AND e.solid_geometry &&& {reach_c_beam}
            -- 箱の形の部材だけ（外接の箱で除くので、L 字・斜めの部材で除き過ぎない。箱でない部材は今までどおり除かない）
            JOIN box_flags eb ON eb.id=e.id AND eb.is_box
            JOIN floors fe ON fe.id=e.floor_id
            WHERE s.id=c.slab_id
              AND {slab_cutter_floor}
              AND {slab_cutter_precedes}
              -- 梁の面の外側 0.25mm〜2.25mm を占める部材（接しているかの判定 contact_reach_sql・2026-11-13）
              AND CASE WHEN c.axis='x' THEN {cutter_reach_x} ELSE {cutter_reach_y} END
        ) cut
    ) outline ON true
    -- 床板が梁の面に届いていない組（接続の範囲が先の部材で全部除かれた組）は梁と床板の接続ではないので外す。
    -- 残すと verified が偽になって「判定不能」に落ちる。外せば、その床板は 1.0㎡ の判定の接続として扱う。
    -- 梁の面に開口がある・不整形の組（supported が偽）は、帯を信用できないので今までどおり残す（判定不能の知らせ）。
    -- 浮動小数点の極小の残り（1e-9㎡ 以下）は 0 とみる
    -- 床の側に面がある組で、先の部材に何も除かれなかった組は今までどおり残す（面積が 0 の組は判定不能の知らせのまま）。
    -- 床の側の取り合いの面が初めから空（面積 0）の組も、近くに先の部材があるかによらず残す（判定不能の知らせ。v18 の前と
    -- 同じ。無関係な部材の有無で知らせが消えないように・2026-11-14 レビュー）
    WHERE NOT c.supported OR ST_Area(outline.region) > 1e-9
       OR (c.shared_region IS NOT NULL AND (outline.cut IS NULL OR ST_Area(c.shared_region) <= 1e-9))
),
insertion_inside AS MATERIALIZED (
    -- 差し込み（T の取り合い・v18・2026-11-14）: 差し込む側（先の部材 a）の面のうち、後の部材 b の元の外形の中にある範囲
    -- （面の平面の 2 次元座標・接触の矩形と同じ軸）。面の内側の点（a の中へ少し入った点）が、b の箱（a の端の側だけ 2mm
    -- 広げた箱）の中にある面だけを見る（手計算 handcalc_general.py の inside_through と同じ）。補正層がこの範囲を
    -- 面積によらず数えない（相手との接続の中・基準の内法）。三角形の面は多角形に直してから測る
    SELECT r.id, r.face_idx,
           json_agg(json_build_object('b_id', r.b_id, 'b_name', r.b_name, 'b_type', r.b_type,
                                      'geom', ST_AsGeoJSON(r.region, 15)::json, 'area', ST_Area(r.region))
                    ORDER BY r.b_id) AS regions
    FROM (
        SELECT sf.id, sf.face_idx, ip.b_id, ip.b_name, ip.b_type,
               ST_CollectionExtract(ST_Intersection(flat.geom, flat.box), 3) AS region
        FROM side_faces sf
        JOIN insertion_pairs ip ON ip.a_id = sf.id
        CROSS JOIN LATERAL (
            SELECT CASE WHEN GeometryType(sf.face_geom) = 'TRIANGLE'
                        THEN ST_MakePolygon(ST_MakeLine(ARRAY(
                            SELECT d.geom FROM ST_DumpPoints(sf.face_geom) d ORDER BY d.path)))
                        ELSE sf.face_geom END AS face
        ) poly
        CROSS JOIN LATERAL (
            SELECT CASE
                WHEN ABS(ST_X(sf.outward_normal)) > 0.999999 AND (
                    (ST_X(sf.outward_normal) > 0 AND ST_XMin(poly.face) > ip.ex0 + 1e-9 AND ST_XMin(poly.face) <= ip.ex1 + 1e-9)
                    OR (ST_X(sf.outward_normal) < 0 AND ST_XMin(poly.face) >= ip.ex0 - 1e-9 AND ST_XMin(poly.face) < ip.ex1 - 1e-9))
                    THEN ST_Force2D(ST_Affine(poly.face,0,1,0,0,0,1,1,0,0,0,0,0))
                WHEN ABS(ST_Y(sf.outward_normal)) > 0.999999 AND (
                    (ST_Y(sf.outward_normal) > 0 AND ST_YMin(poly.face) > ip.ey0 + 1e-9 AND ST_YMin(poly.face) <= ip.ey1 + 1e-9)
                    OR (ST_Y(sf.outward_normal) < 0 AND ST_YMin(poly.face) >= ip.ey0 - 1e-9 AND ST_YMin(poly.face) < ip.ey1 - 1e-9))
                    THEN ST_Force2D(ST_Affine(poly.face,1,0,0,0,0,1,0,-1,0,0,0,0))
                WHEN ABS(ST_Z(sf.outward_normal)) > 0.999999 AND (
                    (ST_Z(sf.outward_normal) > 0 AND ST_ZMin(poly.face) > ip.ez0 + 1e-9 AND ST_ZMin(poly.face) <= ip.ez1 + 1e-9)
                    OR (ST_Z(sf.outward_normal) < 0 AND ST_ZMin(poly.face) >= ip.ez0 - 1e-9 AND ST_ZMin(poly.face) < ip.ez1 - 1e-9))
                    THEN ST_Force2D(poly.face)
            END AS geom,
            CASE WHEN ABS(ST_X(sf.outward_normal)) > 0.999999
                     THEN ST_MakeEnvelope(ip.ey0, ip.ez0, ip.ey1, ip.ez1, ST_SRID(sf.solid))
                 WHEN ABS(ST_Y(sf.outward_normal)) > 0.999999
                     THEN ST_MakeEnvelope(ip.ex0, ip.ez0, ip.ex1, ip.ez1, ST_SRID(sf.solid))
                 ELSE ST_MakeEnvelope(ip.ex0, ip.ey0, ip.ex1, ip.ey1, ST_SRID(sf.solid))
            END AS box
        ) flat
        WHERE sf.is_own AND flat.geom IS NOT NULL
    ) r
    WHERE ST_Area(r.region) > 1e-9
    GROUP BY r.id, r.face_idx
)
SELECT
    sf.id AS member_id,
    sf.type AS member_type,
    sf.face_idx,
    sf.face_kind,
    -- 差し込む側の面のうち相手の元の外形の中の範囲（v18。無ければ NULL）
    ins.regions AS insertion_inside,
    sf.is_edge_face,
    sf.is_excluded_bottom,
    sf.face_area,
    -- 面の高さの範囲（最下階の柱の延びた分・基礎柱の分を高さで分けて根拠に残す・2026-11-14）
    ST_ZMin(sf.face_geom) AS face_zmin,
    ST_ZMax(sf.face_geom) AS face_zmax,
    -- 軸に沿う面の向きの軸と平面の位置。相手の壁の開口の空きを接続から除くのに使う（opening_voids.py・2026-11-19）
    CASE WHEN ABS(ST_X(sf.outward_normal)) > 0.999999 THEN 'x'
         WHEN ABS(ST_Y(sf.outward_normal)) > 0.999999 THEN 'y'
         WHEN ABS(ST_Z(sf.outward_normal)) > 0.999999 THEN 'z' END AS face_axis,
    CASE WHEN ABS(ST_X(sf.outward_normal)) > 0.999999 THEN ST_XMin(sf.face_geom)
         WHEN ABS(ST_Y(sf.outward_normal)) > 0.999999 THEN ST_YMin(sf.face_geom)
         WHEN ABS(ST_Z(sf.outward_normal)) > 0.999999 THEN ST_ZMin(sf.face_geom) END AS face_plane,
    sf.normalize_wall_faces AS is_planar_wall_face,
    -- 箱形壁の元外周だけは三角片を同じ接続面として判定する。
    -- 面の向き/位置をmember内の4境界に固定し、別平面を合算しない。
    CASE WHEN :include_mlit_contacts AND sf.normalize_wall_faces THEN
        CASE WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom) THEN
                'x:'||ST_XMin(sf.face_geom)::text||':'||sign(ST_X(sf.outward_normal))::text
             WHEN ST_YMin(sf.face_geom)=ST_YMax(sf.face_geom) THEN
                'y:'||ST_YMin(sf.face_geom)::text||':'||sign(ST_Y(sf.outward_normal))::text
             WHEN ST_ZMin(sf.face_geom)=ST_ZMax(sf.face_geom) THEN
                'z:'||ST_ZMin(sf.face_geom)::text||':'||sign(ST_Z(sf.outward_normal))::text
        END
    WHEN :include_mlit_contacts AND sf.type='WAL' AND sf.is_box AND sf.face_kind='side' THEN
        CASE WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom)
                  AND ST_XMin(sf.face_geom)=ST_XMin(sf.solid) THEN 'x:min'
             WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom)
                  AND ST_XMin(sf.face_geom)=ST_XMax(sf.solid) THEN 'x:max'
             WHEN ST_YMin(sf.face_geom)=ST_YMax(sf.face_geom)
                  AND ST_YMin(sf.face_geom)=ST_YMin(sf.solid) THEN 'y:min'
             WHEN ST_YMin(sf.face_geom)=ST_YMax(sf.face_geom)
                  AND ST_YMin(sf.face_geom)=ST_YMax(sf.solid) THEN 'y:max'
        END
    -- それ以外の面も、同じ平面×同じ相手を 1 か所として 1.0㎡ を判定する。面は三角形に分割される
    -- ことがあり、断片ごとに判定すると引くべき接続を引かない（2026-11-06 反証。丸柱に切られた梁の
    -- 底×壁 1.04㎡ が 12 個の断片に分かれ、どれも 1.0㎡ 以下になった）。NET/DIFF はこの列を使わない
    WHEN :include_mlit_contacts THEN
        'n:'||round(ST_X(sf.outward_normal)::numeric,3)::text||':'
            ||round(ST_Y(sf.outward_normal)::numeric,3)::text||':'
            ||round(ST_Z(sf.outward_normal)::numeric,3)::text||':'
            ||round((ST_X(sf.outward_normal)*ST_X(ST_StartPoint(ST_ExteriorRing(sf.face_geom)))
                     +ST_Y(sf.outward_normal)*ST_Y(ST_StartPoint(ST_ExteriorRing(sf.face_geom)))
                     +ST_Z(sf.outward_normal)*ST_Z(ST_StartPoint(ST_ExteriorRing(sf.face_geom))))::numeric,3)::text
    END AS contact_plane,
    -- 開口見込は外周の小口とは別（MLIT 第4編第2章第2節1(2)3）。
    -- 開口solidに面全体が含まれ、元の部材外周面ではない切断面だけを対象にする。
    -- 外から壁端へ接するだけの開口で、元の外周を誤って除外しない。
    CASE WHEN :include_mlit_contacts AND sf.type = 'WAL'
        AND EXISTS (
            SELECT 1 FROM opening_faces oface
            WHERE oface.member_id = sf.id AND oface.geom &&& sf.face_geom
            GROUP BY oface.opening_id
            HAVING SUM(pg_temp.coplanar_overlap_area(sf.face_geom, oface.geom))
                  >= sf.face_area - 1e-8
        ) THEN COALESCE((
            SELECT SUM(pg_temp.coplanar_overlap_area(sf.face_geom, original.geom))
            FROM ST_Dump(sf.solid) original
            WHERE original.geom &&& sf.face_geom
        ), 0) < sf.face_area - 1e-8
    ELSE false END AS is_opening_reveal,
    m2.id AS other_id,
    m2.type AS other_type,
    -- 相手の順序の区分（底盤の印の床板は BSE・2026-11-12）。補正層が「相手を先に切った部材」を選ぶのに使う
    {other_order_kind} AS other_order_kind,
    -- 相手の同じ種類どうしの順の鍵。同一幅の柱と梁で、梁を先に切った同じ種類の部材を選ぶのに使う（2026-11-21）
    CASE WHEN m2.id IS NOT NULL THEN {other_order_key} END AS other_order_key,
    -- 相手の符号（C1・G12 等）。人が控除を検算するとき「何と接触して引かれたか」は
    -- 部材種別(COL/GIR)だけでは特定できず、図面と突き合わせられない（2026-08-03 段階3-4）
    m2.name AS other_name,
    m2.deduction_rule,
    m2.outline_band,
    -- 矩形接触は面内の2軸へ射影し、Python側で和集合を取る。
    -- 面積を単純加算すると重なる床板を同じ梁面から二重に控除してしまう。
    CASE WHEN sf.is_axis_rect AND m2.is_box THEN
        CASE WHEN ABS(ST_X(sf.outward_normal)) > 0.999999 THEN ARRAY[
            GREATEST(ST_YMin(sf.face_geom), ST_YMin(m2.solid_geometry)),
            GREATEST(ST_ZMin(sf.face_geom), ST_ZMin(m2.solid_geometry)),
            LEAST(ST_YMax(sf.face_geom), ST_YMax(m2.solid_geometry)),
            LEAST(ST_ZMax(sf.face_geom), ST_ZMax(m2.solid_geometry))]
        WHEN ABS(ST_Y(sf.outward_normal)) > 0.999999 THEN ARRAY[
            GREATEST(ST_XMin(sf.face_geom), ST_XMin(m2.solid_geometry)),
            GREATEST(ST_ZMin(sf.face_geom), ST_ZMin(m2.solid_geometry)),
            LEAST(ST_XMax(sf.face_geom), ST_XMax(m2.solid_geometry)),
            LEAST(ST_ZMax(sf.face_geom), ST_ZMax(m2.solid_geometry))]
        ELSE ARRAY[
            GREATEST(ST_XMin(sf.face_geom), ST_XMin(m2.solid_geometry)),
            GREATEST(ST_YMin(sf.face_geom), ST_YMin(m2.solid_geometry)),
            LEAST(ST_XMax(sf.face_geom), ST_XMax(m2.solid_geometry)),
            LEAST(ST_YMax(sf.face_geom), ST_YMax(m2.solid_geometry))]
        END
    END AS contact_rectangle,
    ST_AsGeoJSON(COALESCE(m2.mlit_contact_polygon,wall_contact.geom),15) AS contact_polygon,
    -- どちらの方法で接触面積を出したかを残す（2026-08-06）。
    -- 高速経路から外れた面・相手がどれだけ出たかを呼び出し側がログに出せるようにする。
    -- 黙って遅い経路へ落ちていると、性能が戻った理由を後から追えない
    CASE WHEN m2.id IS NULL THEN NULL
         WHEN m2.mlit_contact_polygon IS NOT NULL OR wall_contact.geom IS NOT NULL THEN 'fast'
         WHEN sf.is_axis_rect AND m2.is_box THEN 'fast'
         ELSE 'sfcgal'
    END AS contact_method,
    -- 面から相手の外接の箱の近い側までのすき間（m）。0.25mm を超えて接続になった組は、読取の誤差のすき間を
    -- 接続とみなした印を根拠に残す（2026-11-13 計画の追記 10。数量には使わない）。外接の箱で測るので、斜めの面と、
    -- 箱が面に掛かる箱でない相手（前に出た所だけが離れている L 字など）には印が付かない（数量は SFCGAL の測り直しで
    -- 正しく出る。印が少なめに出るだけ）
    CASE WHEN m2.id IS NOT NULL THEN {contact_gap} END AS contact_gap,
    CASE
        WHEN m2.id IS NULL THEN NULL
        WHEN m2.deduction_rule='mlit_beam_slab_unverified' THEN -1
        WHEN m2.mlit_contact_polygon IS NOT NULL THEN ST_Area(m2.mlit_contact_polygon)
        WHEN wall_contact.geom IS NOT NULL THEN ST_Area(wall_contact.geom)
        -- 軸平行の矩形面 × 軸平行の直方体は区間の重なりで厳密に解ける（3D交差は不要）
        WHEN sf.is_axis_rect AND m2.is_box THEN pg_temp.fast_contact_area(
             sf.face_geom,
             ST_X(sf.outward_normal), ST_Y(sf.outward_normal), ST_Z(sf.outward_normal),
             m2.solid_geometry
         )
        WHEN sf.normalize_wall_faces THEN pg_temp.safe_planar_contact_area(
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
    SELECT m2.id, m2.type, m2.bottom_face_policy, m2.name, m2.solid_geometry, bf.is_box,
           rules.deduction_rule,
           CASE WHEN verified.verified THEN verified.geom END AS mlit_contact_polygon,
           COALESCE(verified.verified AND verified.outline_band, false) AS outline_band
    FROM members m2
    JOIN box_flags bf ON bf.id = m2.id
    LEFT JOIN LATERAL (
        SELECT p.verified, p.outline_band, ST_CollectionExtract(ST_Intersection(p.shared_region,
            CASE WHEN p.axis='x' THEN ST_Force2D(ST_Affine(sf.face_geom,0,1,0,0,0,1,1,0,0,0,0,0))
                 ELSE ST_Force2D(ST_Affine(sf.face_geom,1,0,0,0,0,1,0,-1,0,0,0,0)) END),3) AS geom
        FROM mlit_verified_contacts p
        WHERE ((sf.id=p.beam_id AND m2.id=p.slab_id AND EXISTS (
                    SELECT 1 FROM mlit_beam_contacts b WHERE b.beam_id=sf.id AND b.slab_id=m2.id
                        AND b.face_idx=sf.face_idx AND b.axis=p.axis AND b.plane=p.plane AND b.direction=p.direction))
            -- 床板の側の面は梁の面と同じ平面か、梁の面の外側 2mm 以内（読取の誤差のすき間・2026-11-13）
            OR (sf.id=p.slab_id AND m2.id=p.beam_id AND
                ((p.axis='x' AND ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom)
                    AND (ST_XMin(sf.face_geom)-p.plane)*p.direction BETWEEN -1e-9 AND {contact_reach}
                    AND sign(ST_X(sf.outward_normal))=-p.direction)
                 OR (p.axis='y' AND ST_YMin(sf.face_geom)=ST_YMax(sf.face_geom)
                    AND (ST_YMin(sf.face_geom)-p.plane)*p.direction BETWEEN -1e-9 AND {contact_reach}
                    AND sign(ST_Y(sf.outward_normal))=-p.direction))))
    ) verified ON true
    CROSS JOIN LATERAL (
        -- MLIT R5 第4編第2章第2節1(2)2。1㎡免除は「その他」の接続だけ。
        -- 体積切除のpriorityは変更せず、確認できる軸平行の側面接触だけ追加する。
        -- 壁式構造かどうかは推測しない（案件の設定 :wall_structure だけで決める）。不整形の同幅も推測しない。
        SELECT CASE
            -- (5)2)「階段スラブによる壁の型枠の欠除はないものとする」。面積によらず引かない
            WHEN sf.type = 'WAL' AND m2.type = 'STR' THEN 'mlit_stair_wall'
            -- さきの部分に切られてできた面は、部材の外形の面ではなく接続部そのもの。面積によらず拾わない。
            -- 「相手があとの部分ではない」（同じ順位を含む）は区分の順序と案件の設定で決める（type_precedes_sql）
            WHEN sf.is_box AND NOT {sf_precedes_m2}
                 AND ((ABS(ST_X(sf.outward_normal)) > 0.999999
                       AND ABS(ST_XMin(sf.face_geom)-ST_XMin(sf.solid)) > 1e-6
                       AND ABS(ST_XMax(sf.face_geom)-ST_XMax(sf.solid)) > 1e-6)
                   OR (ABS(ST_Y(sf.outward_normal)) > 0.999999
                       AND ABS(ST_YMin(sf.face_geom)-ST_YMin(sf.solid)) > 1e-6
                       AND ABS(ST_YMax(sf.face_geom)-ST_YMax(sf.solid)) > 1e-6)
                   OR (ABS(ST_Z(sf.outward_normal)) > 0.999999
                       AND ABS(ST_ZMin(sf.face_geom)-ST_ZMin(sf.solid)) > 1e-6
                       AND ABS(ST_ZMax(sf.face_geom)-ST_ZMax(sf.solid)) > 1e-6))
                THEN 'mlit_cut_face'
            -- 床板の底面に、下の大梁・小梁・基礎梁・基礎の天端が重ならずに接する所（2mm 以下のすき間・座標の格子の
            -- 半分 0.5mm までの食い込みを含む）は「梁と床板」の接続（通則(2)2)）。面積によらず床板の底から引く。
            -- 仕様 2.3「梁・基礎と重なる範囲は常に底面から除きます」の、重ならずに接する形（2026-11-14・反省の台帳 14）。
            -- 梁が床板に食い込む形は床板が梁に切られるので、この行は出ない（今までどおり）。「小梁天端 = スラブ下端」の
            -- 小梁と、基礎梁と床板の間の増打ち（FGB）がこの形。底盤（'base'）は床板ではないので当てない（今までどおり）
            WHEN sf.type IN ('SLB','SLA') AND m2.type IN ('GIR','BEM','FGB','FND')
                 AND ST_Z(sf.outward_normal) < -0.999999
                 AND sf.bottom_face_policy IS DISTINCT FROM '{base_slab_policy}'
                 AND ST_ZMin(sf.face_geom) - ST_ZMax(m2.solid_geometry) BETWEEN -0.000501 AND {contact_reach}
                THEN 'mlit_slab_on_beam_top'
            -- 大梁・小梁と底盤（底面の扱い 'base'）は「梁と床板」ではない（1.0㎡ の判定・2026-11-12）。
            -- 基礎梁と底盤は通則(2)2)「基礎梁等と底盤」のとおり面積によらず引く
            WHEN sf.type IN ('GIR','BEM','FGB') AND m2.type IN ('SLB','SLA') AND verified.verified IS NOT NULL
                 AND NOT (sf.type IN ('GIR','BEM') AND m2.bottom_face_policy IS NOT DISTINCT FROM '{base_slab_policy}')
                THEN CASE WHEN verified.verified THEN 'mlit_beam_slab_first' ELSE 'mlit_beam_slab_unverified' END
            WHEN sf.type IN ('SLB','SLA') AND m2.type IN ('GIR','BEM','FGB') AND verified.verified
                 AND NOT (m2.type IN ('GIR','BEM') AND sf.bottom_face_policy IS NOT DISTINCT FROM '{base_slab_policy}')
                THEN 'mlit_later_part'
            -- 壁式構造（案件設定 structure_type='wall'・2026-11-11）。通則(2)2)「壁式構造における壁と床板の
            -- 接続部」は面積によらず「さきの部分」（壁）で引く。床板は壁の内法（第2節 (4)1) 但し書き）なので、
            -- 壁に載る床板の底面も面積によらず除く。接続の範囲は補正層で、床板（壁）を先に切った部材
            -- （小梁など）の接続を除いてから引く（相手の立体は元の形なので、切られた所を含むため）
            -- 底盤（底面の扱い 'base'）は床板ではないので当てない（1.0㎡ の判定・2026-11-12）
            WHEN {wall_structure} AND sf.type IN ({wall_types}) AND m2.type IN ({slab_types})
                 AND m2.bottom_face_policy IS DISTINCT FROM '{base_slab_policy}'
                THEN 'mlit_wall_slab_first'
            WHEN {wall_structure} AND sf.type IN ({slab_types}) AND m2.type IN ({wall_types})
                 AND sf.bottom_face_policy IS DISTINCT FROM '{base_slab_policy}'
                THEN 'mlit_wall_slab_inner'
            -- 相手の梁が柱で切られていても（梁を柱芯まで入力）元の立体の幅で同幅を判定する
            WHEN sf.is_axis_rect AND sf.is_box AND bf.is_box
                         AND sf.is_uncut_box
                         AND sf.face_kind = 'side' THEN
            CASE
            -- 同一幅の柱と梁等（通則(2)2)）。基礎梁と柱の取り合いで柱を通す時（:column_through・既定）は
            -- 柱が基礎梁の「さきの部分」なので、同じ幅の基礎梁も「梁等」として面積によらず柱で引く
            WHEN sf.type = 'COL' AND (m2.type IN ('GIR', 'BEM') OR ({column_through} AND m2.type = 'FGB')) AND (
                (ST_XMax(m2.solid_geometry) - ST_XMin(m2.solid_geometry)
                     >= ST_YMax(m2.solid_geometry) - ST_YMin(m2.solid_geometry)
                 AND ABS(ST_X(sf.outward_normal)) > 0.999999
                 AND ABS(ST_YMin(sf.solid) - ST_YMin(m2.solid_geometry)) <= 1e-6
                 AND ABS(ST_YMax(sf.solid) - ST_YMax(m2.solid_geometry)) <= 1e-6)
                OR (ST_YMax(m2.solid_geometry) - ST_YMin(m2.solid_geometry)
                         > ST_XMax(m2.solid_geometry) - ST_XMin(m2.solid_geometry)
                    AND ABS(ST_Y(sf.outward_normal)) > 0.999999
                    AND ABS(ST_XMin(sf.solid) - ST_XMin(m2.solid_geometry)) <= 1e-6
                    AND ABS(ST_XMax(sf.solid) - ST_XMax(m2.solid_geometry)) <= 1e-6))
                THEN 'mlit_equal_width_column_beam_first'
            WHEN sf.type IN ('GIR', 'BEM') AND m2.type = 'COL' AND sf.is_edge_face AND (
                (ABS(ST_X(sf.outward_normal)) > 0.999999
                 AND ABS(ST_YMin(sf.solid) - ST_YMin(m2.solid_geometry)) <= 1e-6
                 AND ABS(ST_YMax(sf.solid) - ST_YMax(m2.solid_geometry)) <= 1e-6)
                OR (ABS(ST_Y(sf.outward_normal)) > 0.999999
                    AND ABS(ST_XMin(sf.solid) - ST_XMin(m2.solid_geometry)) <= 1e-6
                    AND ABS(ST_XMax(sf.solid) - ST_XMax(m2.solid_geometry)) <= 1e-6))
                THEN 'mlit_later_part'
            END
        END AS deduction_rule
    ) rules
    WHERE
      -- 接触相手は同じ案件の部材（box_flags が案件の部材だけを持つ＝テナント境界）で、
      -- 階の条件（floor_pair_sql）を満たすもの（2026-11-11）。
      -- 2026-08-02 に同じ階だけへ限ったのは、全部の階が同じ高さの帯に重なっていた（Z の規約が
      -- 無かった）ため。立体を絶対座標で作るようになったので、高さの違う階どうしは実際の形で
      -- 接触を判定する（上の階に登録した梁の底と下の階の壁、下の階の壁に載る床板など）。
      -- 高さが同じ階どうしは当時と同じ重なりになるので相手にしない（確定前の確認に出す）。
          {floor_pair_bf_sf}
      AND m2.id != sf.id
      AND COALESCE(m2.is_deleted, false) = false
      AND m2.solid_geometry IS NOT NULL
      AND {other_solid_dimensions_valid}
      -- 外接の箱は届く距離（2.25mm）だけ広げて見る（2mm 以下のすき間で向き合う相手も候補・2026-11-13）
      AND m2.solid_geometry &&& {reach_sf_face}
      -- STANDARD は通則(2)1)2) の「接続部」を部材の順序に関係なく見る。先の部材の面に後の部材が
      -- 接する行も候補にする（柱の面×梁・壁、梁の底×壁など）。1.0㎡ の判定は補正層で行う。
      -- 特殊型枠（面積や延長だけの部材）と「その他」は躯体の接続部ではない。階段は実際の形を持たず
      -- 箱で接触を測るので、相手にすると段スラブの帯でなく箱の面積を引いてしまう（2026-11-06 反証）。
      -- NET/DIFF は従来どおり優先順位の高い相手（さきの部分。区分の順序と案件の設定）だけ。
      -- 階段は区分の順序で「その他」（パラペット・庇等）より先だが（第1章第2節・2026-11-28）、箱の面は
      -- 実際の階段の形でないので、さきの部分としても面の接触の相手にしない（重なりの体積は減算で引く）。
      AND (({m2_precedes_sf} AND m2.type <> 'STR')
           OR (:include_mlit_contacts AND m2.type NOT IN ({special_types_sql}, 'OPN', 'OTH', 'STR')))
) m2 ON true
LEFT JOIN LATERAL (
    -- 同じ箱形壁外周の三角片と、箱形相手の接触は2D輪郭を保持する。
    -- 別相手同士が部分的に重なる場合、面積の和/面全体clampでは二重控除を防げない。
    SELECT CASE WHEN (:include_mlit_contacts OR sf.normalize_wall_faces)
                     AND (sf.normalize_wall_faces OR (sf.type='WAL' AND sf.face_kind='side'))
                     AND sf.is_box AND m2.is_box THEN
        CASE WHEN ST_XMin(sf.face_geom)=ST_XMax(sf.face_geom)
                  AND (sf.normalize_wall_faces OR ST_XMin(sf.face_geom) IN (ST_XMin(sf.solid),ST_XMax(sf.solid)))
                  AND {wall_reach_x} THEN
            ST_Intersection(ST_Force2D(ST_Affine(sf.face_geom,0,1,0,0,0,1,1,0,0,0,0,0)),
                            ST_MakeEnvelope(ST_YMin(m2.solid_geometry),ST_ZMin(m2.solid_geometry),
                                            ST_YMax(m2.solid_geometry),ST_ZMax(m2.solid_geometry),ST_SRID(sf.solid)))
             WHEN ST_YMin(sf.face_geom)=ST_YMax(sf.face_geom)
                  AND (sf.normalize_wall_faces OR ST_YMin(sf.face_geom) IN (ST_YMin(sf.solid),ST_YMax(sf.solid)))
                  AND {wall_reach_y} THEN
            ST_Intersection(ST_Force2D(ST_Affine(sf.face_geom,1,0,0,0,0,1,0,-1,0,0,0,0)),
                            ST_MakeEnvelope(ST_XMin(m2.solid_geometry),ST_ZMin(m2.solid_geometry),
                                            ST_XMax(m2.solid_geometry),ST_ZMax(m2.solid_geometry),ST_SRID(sf.solid)))
             WHEN sf.normalize_wall_faces AND ST_ZMin(sf.face_geom)=ST_ZMax(sf.face_geom)
                  AND {wall_reach_z} THEN
            ST_Intersection(ST_Force2D(sf.face_geom),
                            ST_MakeEnvelope(ST_XMin(m2.solid_geometry),ST_YMin(m2.solid_geometry),
                                            ST_XMax(m2.solid_geometry),ST_YMax(m2.solid_geometry),ST_SRID(sf.solid)))
        END
    END AS geom
) wall_contact ON true
LEFT JOIN insertion_inside ins ON ins.id = sf.id AND ins.face_idx = sf.face_idx
-- 集計に出すのは own の部材の面だけ（別の階の梁・床板の面は上の規則の材料）
WHERE sf.is_own
"""


# 差し込み（T の取り合い・v18・2026-11-14）で見分けに使う幅（m）。手計算 handcalc_general.py の GAP と同じ 2mm
# （読取の誤差のすき間 CONTACT_GAP_M と同じ値）
INSERTION_GAP_M = CONTACT_GAP_M
INSERTION_TYPES = ('GIR', 'BEM', 'FGB', 'WAL')


def _insertion_pairs_ctes() -> str:
    """差し込みの組の CTE（insertion_boxes・insertion_pairs）。box_flags（id・floor_id・floor_elevation・is_own・is_box）が要る。

    先の部材 a の長さの向きの端の 1 つが後の部材 b の元の外形の中（2mm の幅を含む）にあり、もう 1 つは 2mm を超えて外。
    b は a の両側へ 2mm を超えて続く。長さの向き（平面の長い方・X の幅が Y の幅以上なら X）が直交し、高さの向きに重なる。
    十字・L・平行・斜め（箱でない）は差し込みでない（手計算 handcalc_general.py の is_insertion と同じ見分け）。
    組は大梁・小梁・基礎梁・壁（種類の違う組も・見張りで作った増打ちの基礎梁も）。先後は減算の鎖と同じ（precedes_sql）。
    ex0〜ez1 は b の元の外形を、a の端のある側（b の反対の面）だけ 2mm 広げた箱。
    """
    gap = INSERTION_GAP_M
    types = ", ".join(f"'{kind}'" for kind in INSERTION_TYPES)
    pair = floor_pair_sql("b.floor_id", "b.floor_elevation", "a.floor_id", "a.floor_elevation")
    return f"""insertion_boxes AS MATERIALIZED (
    SELECT m.id, m.type, m.name, m.bottom_face_policy, m.solid_geometry, bf.floor_id, bf.floor_elevation, bf.is_own,
           ST_XMin(m.solid_geometry) AS x0, ST_XMax(m.solid_geometry) AS x1,
           ST_YMin(m.solid_geometry) AS y0, ST_YMax(m.solid_geometry) AS y1,
           ST_ZMin(m.solid_geometry) AS z0, ST_ZMax(m.solid_geometry) AS z1,
           (ST_XMax(m.solid_geometry) - ST_XMin(m.solid_geometry)
            >= ST_YMax(m.solid_geometry) - ST_YMin(m.solid_geometry)) AS along_x
    FROM box_flags bf
    JOIN members m ON m.id = bf.id
    WHERE :include_mlit_contacts AND bf.is_box AND m.type IN ({types})
),
insertion_pairs AS MATERIALIZED (
    SELECT a.id AS a_id, b.id AS b_id, b.name AS b_name, b.type AS b_type,
           CASE WHEN a.along_x AND e.in_lo THEN b.x0 - {gap} ELSE b.x0 END AS ex0,
           CASE WHEN a.along_x AND NOT e.in_lo THEN b.x1 + {gap} ELSE b.x1 END AS ex1,
           CASE WHEN NOT a.along_x AND e.in_lo THEN b.y0 - {gap} ELSE b.y0 END AS ey0,
           CASE WHEN NOT a.along_x AND NOT e.in_lo THEN b.y1 + {gap} ELSE b.y1 END AS ey1,
           b.z0 AS ez0, b.z1 AS ez1
    FROM insertion_boxes a
    JOIN insertion_boxes b ON b.id <> a.id AND b.along_x <> a.along_x
         AND b.solid_geometry &&& {reach_box_sql("a.solid_geometry")}
         AND a.z0 < b.z1 AND a.z1 > b.z0
    CROSS JOIN LATERAL (
        SELECT CASE WHEN a.along_x THEN a.x0 ELSE a.y0 END AS al0, CASE WHEN a.along_x THEN a.x1 ELSE a.y1 END AS al1,
               CASE WHEN a.along_x THEN b.x0 ELSE b.y0 END AS bl0, CASE WHEN a.along_x THEN b.x1 ELSE b.y1 END AS bl1,
               CASE WHEN a.along_x THEN a.y0 ELSE a.x0 END AS aw0, CASE WHEN a.along_x THEN a.y1 ELSE a.x1 END AS aw1,
               CASE WHEN a.along_x THEN b.y0 ELSE b.x0 END AS bw0, CASE WHEN a.along_x THEN b.y1 ELSE b.x1 END AS bw1
    ) k
    -- 2mm ちょうどは中（手計算と同じ「以下」）。座標は 0.5mm 格子の 2 進の値なので 1e-9 の幅で比べる
    CROSS JOIN LATERAL (
        SELECT k.bl0 - {gap} - 1e-9 <= k.al0 AND k.al0 <= k.bl1 + {gap} + 1e-9 AS in_lo,
               k.bl0 - {gap} - 1e-9 <= k.al1 AND k.al1 <= k.bl1 + {gap} + 1e-9 AS in_hi
    ) e
    WHERE e.in_lo <> e.in_hi
      AND (NOT e.in_lo OR k.al1 > k.bl1 + {gap} + 1e-9)
      AND (NOT e.in_hi OR k.al0 < k.bl0 - {gap} - 1e-9)
      AND k.bw0 < k.aw0 - {gap} - 1e-9 AND k.bw1 > k.aw1 + {gap} + 1e-9
      AND {pair}
      AND {precedes_sql("a", "b")}
)"""


# 差し込まれる側（後の部材 b）の切り欠き（v18・2026-11-14）。b の測る面のうち、差し込む部材 a が面のすぐ内側を占める所。
# 面ごと・相手ごとの面積を返し、補正層が「1.0㎡ 以下なら足し戻す・超えれば引いたまま」を当てる（通則(2)2) の後段。
# 手計算の notch と同じ）。a より先の部材（柱など）が占める所は、その部材に切られた所なので切り欠きに入れない。
# 面は b の長い側面（a の長さの向きに垂直な 2 面）と、底面（大梁・小梁と、底面を「計上する」の基礎梁だけ。壁は底面を数えない）。
# 2 次元の矩形の軸は接触の矩形と同じ（X の面は (Y, Z)・Y の面は (X, Z)・Z の面は (X, Y)）。
# 範囲（region・GeoJSON）と面の向き・平面の位置も返す。a・b の壁の開口の空きは箱の外形では見えないので、補正層が
# 範囲から除く（開口の空きの高さでは a は面を切っていない・2026-11-23 第 87 回・v22）。
INSERTION_NOTCHES = text(f"""
WITH box_flags AS MATERIALIZED (
    SELECT m.id, m.floor_id, {floor_elevation_sql("f")} AS floor_elevation, TRUE AS is_own,
           pg_temp.is_axis_aligned_box(m.solid_geometry) AS is_box
    FROM members m
    JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :project_id
      AND COALESCE(m.is_deleted, false) = false
      AND m.solid_geometry IS NOT NULL
      AND {solid_dimensions_valid_sql()}
),
{_insertion_pairs_ctes()},
notch_faces AS (
    SELECT p.a_id, p.b_id, a.name AS a_name, a.type AS a_type, f.plane_key, f.normal_axis, f.inside_at,
           ST_MakeEnvelope(f.u0, f.v0, f.u1, f.v1, ST_SRID(b.solid_geometry)) AS rect
    FROM insertion_pairs p
    JOIN insertion_boxes a ON a.id = p.a_id
    JOIN insertion_boxes b ON b.id = p.b_id
    CROSS JOIN LATERAL (VALUES
        -- 長い側面の lo の面（外向きは -）。内側の点は面の少し内（+ の向き）
        (CASE WHEN a.along_x THEN 'x:min' ELSE 'y:min' END, CASE WHEN a.along_x THEN 'x' ELSE 'y' END,
         CASE WHEN a.along_x THEN b.x0 + 1e-6 ELSE b.y0 + 1e-6 END,
         CASE WHEN a.along_x THEN GREATEST(a.y0, b.y0) ELSE GREATEST(a.x0, b.x0) END, GREATEST(a.z0, b.z0),
         CASE WHEN a.along_x THEN LEAST(a.y1, b.y1) ELSE LEAST(a.x1, b.x1) END, LEAST(a.z1, b.z1),
         CASE WHEN a.along_x THEN a.x0 < b.x0 + 1e-6 AND a.x1 > b.x0 + 1e-6
              ELSE a.y0 < b.y0 + 1e-6 AND a.y1 > b.y0 + 1e-6 END),
        -- 長い側面の hi の面（外向きは +）。内側の点は面の少し内（- の向き）
        (CASE WHEN a.along_x THEN 'x:max' ELSE 'y:max' END, CASE WHEN a.along_x THEN 'x' ELSE 'y' END,
         CASE WHEN a.along_x THEN b.x1 - 1e-6 ELSE b.y1 - 1e-6 END,
         CASE WHEN a.along_x THEN GREATEST(a.y0, b.y0) ELSE GREATEST(a.x0, b.x0) END, GREATEST(a.z0, b.z0),
         CASE WHEN a.along_x THEN LEAST(a.y1, b.y1) ELSE LEAST(a.x1, b.x1) END, LEAST(a.z1, b.z1),
         CASE WHEN a.along_x THEN a.x0 < b.x1 - 1e-6 AND a.x1 > b.x1 - 1e-6
              ELSE a.y0 < b.y1 - 1e-6 AND a.y1 > b.y1 - 1e-6 END),
        -- 底面（外向きは -Z）。測るのは大梁・小梁（底面を拾わない指定を除く）と、底面を「計上する」の基礎梁だけ
        ('z:min', 'z', b.z0 + 1e-6,
         GREATEST(a.x0, b.x0), GREATEST(a.y0, b.y0), LEAST(a.x1, b.x1), LEAST(a.y1, b.y1),
         a.z0 < b.z0 + 1e-6 AND a.z1 > b.z0 + 1e-6
         AND ((b.type IN ('GIR', 'BEM') AND b.bottom_face_policy IS DISTINCT FROM 'exclude')
              OR (b.type = 'FGB' AND b.bottom_face_policy = 'include')))
    ) f(plane_key, normal_axis, inside_at, u0, v0, u1, v1, crosses)
    WHERE f.crosses AND f.u1 - f.u0 > 1e-9 AND f.v1 - f.v0 > 1e-9
)
SELECT n.b_id, n.a_id, n.a_name, n.a_type, n.plane_key, n.normal_axis, n.inside_at,
       ST_Area(r.region) AS area,
       ST_AsGeoJSON(r.region, 15) AS region
FROM notch_faces n
LEFT JOIN LATERAL (
    -- a より先の部材（箱の形）が面のすぐ内側を占める所は、その部材に切られた所（手計算の owner_in が a でない所）
    SELECT ST_UnaryUnion(ST_Collect(ST_Intersection(n.rect,
        CASE n.normal_axis
            WHEN 'x' THEN ST_MakeEnvelope(ST_YMin(e.solid_geometry), ST_ZMin(e.solid_geometry),
                                          ST_YMax(e.solid_geometry), ST_ZMax(e.solid_geometry), ST_SRID(e.solid_geometry))
            WHEN 'y' THEN ST_MakeEnvelope(ST_XMin(e.solid_geometry), ST_ZMin(e.solid_geometry),
                                          ST_XMax(e.solid_geometry), ST_ZMax(e.solid_geometry), ST_SRID(e.solid_geometry))
            ELSE ST_MakeEnvelope(ST_XMin(e.solid_geometry), ST_YMin(e.solid_geometry),
                                 ST_XMax(e.solid_geometry), ST_YMax(e.solid_geometry), ST_SRID(e.solid_geometry))
        END))) AS geom
    FROM insertion_boxes a
    JOIN insertion_boxes b ON b.id = n.b_id
    JOIN box_flags eb ON eb.is_box
    JOIN members e ON e.id = eb.id
    WHERE a.id = n.a_id
      AND e.id NOT IN (n.a_id, n.b_id)
      AND e.solid_geometry &&& {reach_box_sql("b.solid_geometry")}
      AND {floor_pair_sql("eb.floor_id", "eb.floor_elevation", "b.floor_id", "b.floor_elevation")}
      AND {precedes_sql("e", "a")}
      AND CASE n.normal_axis
              WHEN 'x' THEN ST_XMin(e.solid_geometry) < n.inside_at AND ST_XMax(e.solid_geometry) > n.inside_at
              WHEN 'y' THEN ST_YMin(e.solid_geometry) < n.inside_at AND ST_YMax(e.solid_geometry) > n.inside_at
              ELSE ST_ZMin(e.solid_geometry) < n.inside_at AND ST_ZMax(e.solid_geometry) > n.inside_at
          END
) cut ON true
CROSS JOIN LATERAL (
    SELECT CASE WHEN cut.geom IS NULL THEN n.rect
                ELSE ST_CollectionExtract(ST_Difference(n.rect, cut.geom), 3) END AS region
) r
""")


def _calc_face_contacts_sql(own_filter: str, own_filter_o: str) -> str:
    return _CALC_FACE_CONTACTS_TEMPLATE.format(
        insertion_pairs_ctes=_insertion_pairs_ctes(),
        own_filter=own_filter, own_filter_o=own_filter_o,
        cross_floor=CROSS_FLOOR_SQL,
        floor_elevation_f=floor_elevation_sql("f"),
        floor_elevation_fo=floor_elevation_sql("fo"),
        floor_pair_sb_b=floor_pair_sql("sb.floor_id", "sb.floor_elevation",
                                       "b.floor_id", "b.floor_elevation"),
        floor_pair_bf_sf=floor_pair_sql("bf.floor_id", "bf.floor_elevation",
                                        "sf.floor_id", "sf.floor_elevation"),
        solid_dimensions_valid=solid_dimensions_valid_sql(),
        other_solid_dimensions_valid=solid_dimensions_valid_sql("m2"),
        special_types_sql=_SPECIAL_TYPES_SQL,
        # 接続の先後は順序の区分で比べる（底盤の印の床板は BSE・2026-11-12）。面の規則は種類のまま
        sf_precedes_m2=type_precedes_sql(member_order_kind_sql("sf"), member_order_kind_sql("m2")),
        m2_precedes_sf=type_precedes_sql(member_order_kind_sql("m2"), member_order_kind_sql("sf")),
        other_order_kind=member_order_kind_sql("m2"),
        other_order_key=same_type_order_key_json_sql("m2"),
        excluded_bottom_policies=", ".join(f"'{policy}'" for policy in BOTTOM_FACE_EXCLUDED_POLICIES),
        base_slab_policy=BASE_SLAB_POLICY,
        wall_structure=WALL_STRUCTURE_SQL,
        column_through=COLUMN_THROUGH_SQL,
        wall_types=", ".join(f"'{kind}'" for kind in WALL_STRUCTURE_WALL_TYPES),
        slab_types=", ".join(f"'{kind}'" for kind in WALL_STRUCTURE_SLAB_TYPES),
        # 接しているかの判定（contact_reach_sql・fast_contact_area・safe_contact_area と同じ・2026-11-13 計画の追記 10）。
        # 面の外側 0.25mm〜2.25mm に相手がいれば接している（2mm 以下のすき間は読取の誤差）
        contact_reach=CONTACT_REACH_M,
        reach_m_solid=reach_box_sql("m.solid_geometry"),
        reach_b_face=reach_box_sql("b.face_geom"),
        reach_c_beam=reach_box_sql("c.beam_solid"),
        reach_sf_face=reach_box_sql("sf.face_geom"),
        slab_reach_x=contact_reach_sql("b.plane", "b.direction",
                                       "ST_XMin(s.solid_geometry)", "ST_XMax(s.solid_geometry)"),
        slab_reach_y=contact_reach_sql("b.plane", "b.direction",
                                       "ST_YMin(s.solid_geometry)", "ST_YMax(s.solid_geometry)"),
        cutter_reach_x=contact_reach_sql("c.plane", "c.direction",
                                         "ST_XMin(e.solid_geometry)", "ST_XMax(e.solid_geometry)"),
        cutter_reach_y=contact_reach_sql("c.plane", "c.direction",
                                         "ST_YMin(e.solid_geometry)", "ST_YMax(e.solid_geometry)"),
        wall_reach_x=contact_reach_sql("ST_XMin(sf.face_geom)", "ST_X(sf.outward_normal)",
                                       "ST_XMin(m2.solid_geometry)", "ST_XMax(m2.solid_geometry)"),
        wall_reach_y=contact_reach_sql("ST_YMin(sf.face_geom)", "ST_Y(sf.outward_normal)",
                                       "ST_YMin(m2.solid_geometry)", "ST_YMax(m2.solid_geometry)"),
        wall_reach_z=contact_reach_sql("ST_ZMin(sf.face_geom)", "ST_Z(sf.outward_normal)",
                                       "ST_ZMin(m2.solid_geometry)", "ST_ZMax(m2.solid_geometry)"),
        contact_gap=contact_gap_sql("sf.face_geom", "ST_X(sf.outward_normal)", "ST_Y(sf.outward_normal)",
                                    "ST_Z(sf.outward_normal)", "m2.solid_geometry"),
        # 床の外形の帯から除く「床板を切る先の部材」（減算の鎖と同じ先後・同じ案件で階の条件を満たすもの）
        slab_cutter_floor=partner_floor_sql("fe", "fs"),
        slab_cutter_precedes=precedes_sql("e", "s"),
        hole_cutter_precedes=precedes_sql("e", "bm"),
        cutter_dimensions_valid=solid_dimensions_valid_sql("e"))


# 試験・ベンチが直接実行する時の既定値（案件設定の既定と同じ）。積算は案件の値を必ず渡す。
_FACE_CONTACT_DEFAULTS = dict(include_mlit_contacts=True, cross_floor=True,
                              wall_structure=False, column_through=True, ns_first=False)

# 案件まるごと1回で引く版（単発の検証・ベンチで使う）。既定値は案件設定の既定と同じ
# （cross_floor=true・ラーメン構造・柱を通す）。積算は下の階ごとの版に案件の値を必ず渡す。
CALC_FACE_CONTACTS = text(_calc_face_contacts_sql("TRUE", "TRUE")).bindparams(**_FACE_CONTACT_DEFAULTS)

# 階を1つだけ引く版（2026-08-02 段階2-4）。
# 面を測るのはその階の部材だけで、相手は scope_members が別の階の候補も含めて持つ
# （2026-11-11 に階をまたぐ判定を入れた）。全階ぶんを順に引いて連結した結果は
# CALC_FACE_CONTACTS の結果と行集合として等しい（tests/test_cross_floor_quantities.py で照合）。
# 分ける目的は数量ではなく **進捗を階単位で出せるようにすること**（5階の実測で
# この段階だけ286〜344秒かかり、その間ずっと無更新だった）。
CALC_FACE_CONTACTS_ONE_FLOOR = text(_calc_face_contacts_sql(
    "m.floor_id = CAST(:floor_id AS uuid)",
    "o.floor_id = CAST(:floor_id AS uuid)")).bindparams(**_FACE_CONTACT_DEFAULTS)

# 階の一覧（下から順・名前つき）。階単位に分けて回す側が使う
LIST_FLOORS_ORDERED = text("""
    SELECT id, name FROM floors
    WHERE project_id = CAST(:project_id AS uuid)
    ORDER BY COALESCE(elevation, 0), name
""")
