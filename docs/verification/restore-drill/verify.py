"""Verify a plain pg_dump and its companion upload archive without logging row data."""

import gzip
import hashlib
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path


def psql(sql):
    return subprocess.check_output(
        ["docker", "exec", sys.argv[1], "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
         "-U", "postgres", "-d", "restore_drill", "-c", sql],
        text=True,
        stderr=subprocess.DEVNULL,
    ).strip()


expected = {}
expected_versions = []
table = None
with gzip.open("dump.gz", "rt") as dump:
    for line in dump:
        if table is not None:
            if line == "\\.\n":
                table = None
            else:
                expected[table] += 1
                if table == "public.alembic_version":
                    expected_versions.append(line.rstrip("\n"))
        elif line.startswith("COPY "):
            match = re.fullmatch(r"COPY (\w+\.\w+) \(.+\) FROM stdin;\n", line, re.ASCII)
            if match is None or match[1] in expected:
                sys.exit("Unsupported COPY section")
            table = match[1]
            expected[table] = 0

required = {"public." + name for name in ("projects", "members", "drawings", "users", "alembic_version")}
if table is not None or not required <= expected.keys():
    sys.exit("Incomplete COPY inventory")

# pg_dump applies extension configuration predicates, for example to exclude
# built-in coordinate systems that CREATE EXTENSION supplies on restore.
extension_filters = json.loads(psql("""
    SELECT coalesce(json_object_agg(n.nspname || '.' || c.relname, e.extcondition[i]), '{}')
    FROM pg_extension e
    CROSS JOIN LATERAL generate_subscripts(e.extconfig, 1) AS indices(i)
    JOIN pg_class c ON c.oid = e.extconfig[i]
    JOIN pg_namespace n ON n.oid = c.relnamespace
"""))
queries = [
    f"SELECT '{name}', count(*) FROM ONLY {name} {extension_filters.get(name) or ''}"
    for name in sorted(expected)
]
restored = dict(
    (name, int(count)) for name, count in
    (line.split("|") for line in psql(" UNION ALL ".join(queries)).splitlines())
)
if restored != expected:
    sys.exit("Restored row counts differ from COPY inventory")

root = Path("uploads").resolve()
with tarfile.open("uploads.tar.gz") as archive:
    entries = archive.getmembers()
    files = [entry for entry in entries if entry.isfile()]
    if not files or any(not (entry.isfile() or entry.isdir()) for entry in entries):
        sys.exit("Unsupported upload archive entries")
    archive.extractall(root, members=entries, filter="data")
    for entry in files:
        with archive.extractfile(entry) as source, (root / entry.name).open("rb") as target:
            if hashlib.file_digest(source, "sha256").digest() != hashlib.file_digest(target, "sha256").digest():
                sys.exit("Restored file bytes differ from archive")

drawings = json.loads(psql("select coalesce(json_agg(json_build_array(path, size_bytes, content_sha256)), '[]') from drawings"))
for path, size, checksum in drawings:
    relative = path.removeprefix("/app/").removeprefix("./")
    if not relative.startswith("uploads/"):
        sys.exit("Unsupported drawing storage path")
    file = Path(relative).resolve()
    if not file.is_relative_to(root) or not file.is_file() or file.stat().st_size != size:
        sys.exit("Drawing file missing or size differs")
    if checksum:
        with file.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != checksum:
                sys.exit("Drawing checksum differs")

restored_versions = psql("select version_num from alembic_version order by 1").splitlines()
if not expected_versions or restored_versions != sorted(expected_versions):
    sys.exit("Restored Alembic revision differs from COPY data")

print(f"copy_tables={len(expected)} rows={sum(expected.values())} mismatches=0")
for name in sorted(required):
    print(f"{name}={restored[name]}")
print(f"archive_files={len(files)} drawing_files_verified={len(drawings)}")
print(f"postgres_version={psql('show server_version')}")
print(f"alembic_restored={','.join(restored_versions)}")
