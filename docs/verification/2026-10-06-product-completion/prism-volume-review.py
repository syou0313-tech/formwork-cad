"""Independent synthetic qualification checks; no business tables or live DB access."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "backend/src/db/queries/spatial_queries.py"
DATABASE = "formwork_test_performance_checks_20261006"
CONTAINER = "cad-completion-db-20261006"


def live_sql():
    tree = ast.parse(SOURCE.read_text())
    names = {"WALL_PRISM_CACHE_DDL", "CREATE_WALL_OPENING_DIFF_FUNC", "CREATE_IS_AXIS_BOX_FUNC"}
    module = ast.Module(body=[node for node in tree.body if isinstance(node, ast.Assign)
                             and any(isinstance(target, ast.Name) and target.id in names
                                     for target in node.targets)], type_ignores=[])
    namespace = {"text": lambda value: value}
    exec(compile(module, str(SOURCE), "exec"), namespace)
    return namespace


VERTICES = [(0, 0, 0), (5, 0, 0), (5, .2, 0), (0, .2, 0),
            (0, 0, 3), (5, 0, 3), (5, .2, 3), (0, .2, 3)]
FACES = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4],
         [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]


def shape(faces):
    patches = []
    for face in faces:
        points = [" ".join(map(str, VERTICES[index])) for index in face + [face[0]]]
        patches.append("((" + ",".join(points) + "))")
    return "ST_GeomFromText('POLYHEDRALSURFACE Z (" + ",".join(patches) + ")')"


def box(x1, y1, x2, y2, z, height):
    return f"ST_Extrude(ST_Translate(ST_Force3D(ST_MakeEnvelope({x1},{y1},{x2},{y2})),0,0,{z}),0,0,{height})"


def main():
    sql = live_sql()
    statements = ["SET statement_timeout=5000; SET client_min_messages=ERROR;",
                  "DO $$ BEGIN IF current_database() <> '" + DATABASE +
                  "' THEN RAISE EXCEPTION 'Wrong review database'; END IF; END $$;",
                  sql["CREATE_IS_AXIS_BOX_FUNC"], sql["WALL_PRISM_CACHE_DDL"] + ";",
                  sql["CREATE_WALL_OPENING_DIFF_FUNC"], """
CREATE OR REPLACE FUNCTION pg_temp.review_target(label text, target geometry, opening geometry)
RETURNS TABLE(fixture text,result_status text,proof_count bigint,proof_volume float,result_is_empty bool)
AS $$
DECLARE output geometry;
BEGIN
    TRUNCATE pg_temp.wall_prism_results;
    fixture:=label;
    BEGIN
        output:=pg_temp.subtract_wall_openings(target,ARRAY[opening]);
        result_status:='returned'; result_is_empty:=ST_IsEmpty(output);
    EXCEPTION WHEN OTHERS THEN result_status:='rejected:'||SQLSTATE;
    END;
    SELECT count(*),max(volume) INTO proof_count,proof_volume FROM pg_temp.wall_prism_results;
    RETURN NEXT;
END; $$ LANGUAGE plpgsql;
"""]
    reversed_face = [face[:] for face in FACES]
    reversed_face[1] = reversed_face[1][::-1]
    bowtie = [face[:] for face in FACES]
    bowtie[1] = [4, 6, 5, 7]
    opening = box(1, -.5, 2, .7, 1, 1)
    fixtures = [
        ("valid", shape(FACES), opening, 1, 2.8),
        ("one_reversed_face", shape(reversed_face), opening, 0, None),
        ("bowtie_face", shape(bowtie), opening, 0, None),
        ("all_faces_reversed", shape([face[::-1] for face in FACES]), opening, 0, None),
        ("missing_face", shape(FACES[:-1]), opening, 0, None),
        ("empty_result", shape(FACES), box(-1, -.5, 6, .7, -1, 5), 1, 0),
        ("split_result", shape(FACES), box(1, -.5, 2, .7, -1, 5), 1, 2.4),
        ("partial_depth", shape(FACES), box(1, 0, 2, .1, 1, 1), 0, None),
        ("y_axis_wall", box(0, 0, .2, 5, 0, 3), box(-.5, 1, .7, 2, 1, 1), 1, 2.8),
    ]
    for name, target, hole, _, _ in fixtures:
        statements.append(f"SELECT row_to_json(r) FROM pg_temp.review_target('{name}',{target},{hole}) r;")
    # Last successful fixture leaves only its exact generated geometry in the temporary proof table.
    statements.append("""
WITH proof AS (SELECT * FROM pg_temp.wall_prism_results LIMIT 1),
variants AS (
  SELECT geometry_hash, geometry_wkb, ST_AsEWKB(ST_Translate(ST_GeomFromEWKB(geometry_wkb),.001,0,0)) AS changed
  FROM proof
)
SELECT json_build_object('fixture','exact_ewkb',
  'original_matches',EXISTS(SELECT 1 FROM pg_temp.wall_prism_results p,variants v
    WHERE p.geometry_hash=md5(v.geometry_wkb::text) AND p.geometry_wkb=v.geometry_wkb),
  'changed_matches',EXISTS(SELECT 1 FROM pg_temp.wall_prism_results p,variants v
    WHERE p.geometry_hash=md5(v.changed::text) AND p.geometry_wkb=v.changed),
  'forced_same_hash_matches',EXISTS(SELECT 1 FROM pg_temp.wall_prism_results p,variants v
    WHERE p.geometry_hash=v.geometry_hash AND p.geometry_wkb=v.changed));
""")
    process = subprocess.run([
        "docker", "exec", "-i", CONTAINER, "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
        "-U", "postgres", "-d", DATABASE,
    ], input="\n".join(statements), text=True, capture_output=True, timeout=60, check=True)
    rows = [json.loads(line) for line in process.stdout.splitlines() if line.startswith("{")]
    assert len(rows) == len(fixtures) + 1, rows
    for row, fixture in zip(rows, fixtures):
        name, _, _, expected_count, expected_volume = fixture
        assert row["fixture"] == name and row["proof_count"] == expected_count, row
        if expected_volume is not None:
            assert abs(row["proof_volume"] - expected_volume) < 1e-10, row
        if name == "empty_result":
            assert row["result_is_empty"] is True, row
    assert rows[-1] == {"fixture": "exact_ewkb", "original_matches": True,
                        "changed_matches": False, "forced_same_hash_matches": False}, rows[-1]
    result = {"passed": True, "synthetic_only": True, "business_tables_touched": False,
              "database": DATABASE, "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
              "cases": rows}
    destination = Path(__file__).with_suffix(".json")
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
