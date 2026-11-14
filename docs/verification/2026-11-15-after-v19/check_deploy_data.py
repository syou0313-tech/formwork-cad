"""反映前後の退避を読み、行順を除いて全COPY表が一致するか確認する。

公開DBへ接続しない。既存の公開表比較を再利用し、拡張機能の表も補足する。
結果に行の内容・認証情報は書かず、表の件数と相違した表名だけを残す。
"""
import argparse
import datetime
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path

MAJOR_TABLES = ("projects", "floors", "members", "calculation_reasons", "drawings", "member_schedules")


def inspect_dump(path):
    path = Path(path).resolve(strict=True)
    rows, headers, current, complete = {}, {}, None, False
    # 最後まで読むことでgzipの終端とCRCも検査する。
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if current is not None:
                if line.rstrip("\r\n") == "\\.":
                    current = None
                else:
                    rows[current].append(line)
            elif line.startswith("COPY "):
                assert line.rstrip().endswith(" FROM stdin;"), "未対応のCOPY形式"
                current = line.split()[1]
                assert current not in rows, "COPY表が重複している"
                rows[current] = []
                headers[current] = line.rstrip("\r\n")
                complete = False
            elif line.rstrip("\r\n") == "-- PostgreSQL database dump complete":
                # COPY内のデータに同じ文字があっても終端とは扱わない。
                complete = bool(rows)
    assert current is None, "COPYの終端が無い"
    assert complete, "最後のCOPYの後に退避の終端が無い"
    assert rows and sum(map(len, rows.values())) > 0, "退避に行が無い"
    assert all("public." + name in rows for name in MAJOR_TABLES), "主要6表がそろっていない"
    assert all(rows["public." + name] for name in MAJOR_TABLES), "主要表に行が無い"
    metadata = {
        "file": str(path), "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "gzip_readable": True, "complete": True,
        "copy_tables": len(rows), "row_counts": {name: len(value) for name, value in sorted(rows.items())},
    }
    # 行順による違いは除く。重複した行の数は保持する。
    fingerprints = {name: {"rows": hashlib.sha256("".join(sorted(value)).encode()).hexdigest(),
                          "columns": hashlib.sha256(headers[name].encode()).hexdigest()}
                    for name, value in rows.items()}
    return metadata, fingerprints


def compare_dumps(before, after, expected_before_sha256):
    old, old_hashes = inspect_dump(before)
    new, new_hashes = inspect_dump(after)
    assert old["sha256"] == expected_before_sha256, "固定した反映前退避の指紋が違う"
    source = Path(__file__).resolve().parent.parent / "completion-condition-1/deploy_contact_fixes.py"
    spec = importlib.util.spec_from_file_location("existing_deploy_data_comparison", source)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    public_changed = base.dump_tables_changed(before, after)
    tables = set(old_hashes) | set(new_hashes)
    row_changed = sorted(name for name in tables
                         if old_hashes.get(name, {}).get("rows") != new_hashes.get(name, {}).get("rows"))
    columns_changed = sorted(name for name in tables
                             if old_hashes.get(name, {}).get("columns") != new_hashes.get(name, {}).get("columns"))
    changed = sorted(set(row_changed) | set(columns_changed))
    assert public_changed == [name for name in row_changed if name.startswith("public.")], \
        "既存の公開表比較と全COPY表の比較が食い違う"
    return {
        "checked_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "before": old, "after": new, "changed_tables": changed,
        "row_data_changed_tables": row_changed, "column_layout_changed_tables": columns_changed,
        "existing_public_table_comparison": public_changed, "all_copy_tables_equal": not changed,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--before-sha256", required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    assert not args.result.exists(), "既存の比較結果を上書きしない"
    result = compare_dumps(args.before, args.after, args.before_sha256)
    with args.result.open("x") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps({"result": str(args.result), "changed_tables": result["changed_tables"]}))
    return 0 if result["all_copy_tables_equal"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
