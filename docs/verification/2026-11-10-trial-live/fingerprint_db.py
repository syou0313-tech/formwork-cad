"""Read-only table fingerprints; never export rows or credential values."""
import json
import re
import subprocess
import sys
from pathlib import Path


def fingerprint(container, database, tables=None):
    assert container == "formwork-db-dev" or container.startswith("fw-trial-live-")
    assert re.fullmatch(r"[a-z_]+", database)
    command = ["docker", "exec", "-i", container, "psql", "-X", "-q", "-U", "postgres",
               "-d", database, "-At", "-v", "ON_ERROR_STOP=1"]
    if tables is None:
        result = subprocess.run(command, input="BEGIN READ ONLY; SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT IN ('alembic_version','spatial_ref_sys') ORDER BY tablename; COMMIT;",
                                text=True, capture_output=True, check=True)
        tables = result.stdout.splitlines()
    assert tables and all(re.fullmatch(r"[a-z_0-9]+", table) for table in tables)
    queries = ["BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;",
               "SET LOCAL statement_timeout='20s'; SET LOCAL lock_timeout='1s'; SET LOCAL timezone='UTC';"]
    for table in tables:
        # Composite text preserves every stored field, including PostGIS solids
        # which cannot be converted to GeoJSON by row_to_json.
        queries.append(f"SELECT json_build_object('table','{table}','count',count(*),'digest',md5(coalesce(string_agg(digest,'' ORDER BY digest),''))) FROM (SELECT md5(t::text) AS digest FROM public.\"{table}\" t) s;")
    queries.append("COMMIT;")
    result = subprocess.run(command, input="\n".join(queries), text=True, capture_output=True, check=True)
    return {item["table"]: {"count": item["count"], "digest": item["digest"]}
            for line in result.stdout.splitlines() if (item := json.loads(line))}


if __name__ == "__main__":
    tables = list(json.loads(Path(sys.argv[4]).read_text())) if len(sys.argv) > 4 else None
    result = fingerprint(sys.argv[1], sys.argv[2], tables)
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"tables": len(result), "rows": sum(item["count"] for item in result.values())}))
