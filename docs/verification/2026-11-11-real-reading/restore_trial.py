#!/usr/bin/env python3
"""隔離環境（live_stack.py）の DB を、別の隔離環境で取った控えで置き換える（2026-11-11・確認 3）。

  python3 restore_trial.py --dump <控えの .sql.gz> --uploads <図面の置き場の控え> --trial-state <trial-state.json>

読み直し（実際の AI・約 80 分）をせずに、読取済み・確認済み・計算済みの試用データで次の検証を続けるための道具。
控えは古い版の DB なので、API を起こした時に DB の移行（alembic upgrade head）が走る。移行の前後の版・
部材の数・数量の合計が変わらないことを記録する（＝実データでの移行の確認を兼ねる）。

やること: API と処理担当を止める → DB を作り直して控えを戻す → 図面の置き場を写す → API を起こす（移行）→
処理担当を起こす → この隔離環境の合成の利用者でログインできるようにパスワードを付け替える（値は表示しない）→
FWRR_PRIVATE_DIR に trial-state.json を置く。

相手は FWQO_STATE_DIR の隔離環境だけ（名前が fwrr-stack- で始まるコンテナ）。公開中のスタックには触れない。
"""
import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path
from urllib import error, request

from read_trial import PRIVATE, STATE_DIR, now

DB_NAME = "formwork_rr"
QUANTITY_SQL = ("SELECT count(*) FILTER (WHERE NOT COALESCE(is_deleted, false)), "
                "round(COALESCE(sum(formwork_area_sfcgal) FILTER (WHERE NOT COALESCE(is_deleted, false)), 0)::numeric, 2), "
                "round(COALESCE(sum(concrete_volume) FILTER (WHERE NOT COALESCE(is_deleted, false)), 0)::numeric, 3), "
                "md5(COALESCE(string_agg(id::text || ':' || COALESCE(formwork_area_sfcgal::text, '') || ':' || "
                "COALESCE(formwork_area::text, '') || ':' || COALESCE(is_confirmed::text, ''), ',' ORDER BY id), '')) "
                "FROM members")


def sh(args, check=True, stdin=None, timeout=900):
    result = subprocess.run(args, capture_output=True, text=True, input=stdin, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"failed: {' '.join(args[:6])} … {result.stderr[-800:]}")
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dump", required=True)
    parser.add_argument("--uploads", required=True)
    parser.add_argument("--trial-state", required=True)
    args = parser.parse_args()
    stack = json.loads((STATE_DIR / "state.json").read_text())
    names = stack["names"]
    assert all(name.startswith("fwrr-stack-") for name in names.values()), names
    dump, uploads = Path(args.dump), Path(args.uploads)
    assert dump.is_file() and uploads.is_dir()

    def psql(sql, database=DB_NAME):
        return sh(["docker", "exec", "-i", names["db"], "psql", "-X", "-q", "-U", "postgres", "-d", database, "-At",
                   "-F", "|", "-v", "ON_ERROR_STOP=1", "-f", "-"], stdin=sql)

    record = {"started_at_utc": now(), "dump": str(dump), "stack": stack["stack_id"], "commit": stack["commit"]}
    sh(["docker", "stop", names["api"], names["worker"]])
    psql(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{DB_NAME}' AND pid <> pg_backend_pid();"
         f"\nDROP DATABASE IF EXISTS {DB_NAME};\nCREATE DATABASE {DB_NAME} TEMPLATE template0;", database="postgres")
    unzip = subprocess.Popen(["gzip", "-dc", str(dump)], stdout=subprocess.PIPE)
    restore = subprocess.run(["docker", "exec", "-i", names["db"], "psql", "-X", "-q", "-U", "postgres", "-d", DB_NAME,
                              "-v", "ON_ERROR_STOP=1"], stdin=unzip.stdout, capture_output=True, timeout=1800)
    unzip.stdout.close()
    assert unzip.wait(timeout=60) == 0 and restore.returncode == 0, restore.stderr.decode("utf-8", "replace")[-600:]
    record["alembic_restored"] = psql("SELECT version_num FROM alembic_version")
    record["quantities_restored"] = psql(QUANTITY_SQL)
    record["class_columns_before"] = psql(
        "SELECT count(*) FROM information_schema.columns WHERE table_name = 'members' "
        "AND column_name IN ('side_class', 'bottom_class')")

    target = Path(stack["work"]) / "uploads"
    for item in uploads.iterdir():
        destination = target / item.name
        if item.is_dir():
            shutil.copytree(item, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(item, destination)
    record["upload_files"] = sum(1 for path in target.rglob("*") if path.is_file())

    sh(["docker", "start", names["api"]])
    health = stack["base"] + "/api/health"
    for _ in range(180):
        try:
            with request.urlopen(health, timeout=2) as response:
                if response.status == 200:
                    break
        except (OSError, error.URLError):
            pass
        if sh(["docker", "inspect", "-f", "{{.State.Running}}", names["api"]], check=False) != "true":
            raise RuntimeError("API が起きません: " + sh(["docker", "logs", "--tail", "30", names["api"]], check=False)[-1200:])
        time.sleep(1)
    else:
        raise RuntimeError("API が健全になりません")
    sh(["docker", "start", names["worker"]])
    record["alembic_after_start"] = psql("SELECT version_num FROM alembic_version")
    record["quantities_after_migration"] = psql(QUANTITY_SQL)
    record["class_columns_after"] = psql(
        "SELECT string_agg(column_name || ':' || data_type || ':' || is_nullable, ', ' ORDER BY column_name) "
        "FROM information_schema.columns WHERE table_name = 'members' AND column_name IN ('side_class', 'bottom_class')")
    record["members_with_classes"] = psql(
        "SELECT count(*) FROM members WHERE side_class IS NOT NULL OR bottom_class IS NOT NULL")
    record["quantities_unchanged_by_migration"] = record["quantities_restored"] == record["quantities_after_migration"]

    # この隔離環境の合成の利用者でログインできるようにする（控えの中の同じメールの利用者のパスワードを付け替える）。
    # パスワードは API のコンテナの標準入力へ渡し、どこにも表示しない
    credentials = json.loads((STATE_DIR / "credentials.json").read_text())
    hashed = sh(["docker", "exec", "-i", names["api"], "python", "-c",
                 "import sys; from src.core.security import get_password_hash; print(get_password_hash(sys.stdin.read()))"],
                stdin=credentials["password"]).splitlines()[-1]
    updated = psql(f"UPDATE users SET hashed_password = '{hashed}', is_active = true "
                   f"WHERE email = '{credentials['email']}' RETURNING 1")
    record["login_user_updated"] = updated.count("1")
    assert record["login_user_updated"] == 1, "控えの中に、この隔離環境の合成の利用者がいません"

    state = json.loads(Path(args.trial_state).read_text())
    state["base"] = stack["base"]
    state["restored_from"] = str(dump)
    PRIVATE.mkdir(parents=True, exist_ok=True)
    PRIVATE.chmod(0o700)
    (PRIVATE / "trial-state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n")
    (PRIVATE / "trial-state.json").chmod(0o600)
    record["finished_at_utc"] = now()
    (PRIVATE / "restore.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n")
    (PRIVATE / "restore.json").chmod(0o600)
    print(json.dumps(record, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
