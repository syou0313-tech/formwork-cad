"""CI（.github/workflows/ci.yml の backend-test）と同じ手順を、手元の隔離環境で流す（計画の追記 5 の確認 G の 1）。

CI との対応:
  services postgres（postgis/postgis:17-3.5・DB formwork_ci・パスワード postgres）→ 同じイメージの使い捨てコンテナ
  services redis（redis:7-alpine）→ 同じイメージの使い捨てコンテナ（CI は localhost:6379。ここは REDIS_URL でその名前を渡す）
  Python 3.11・pip install -r requirements.txt -c constraints.txt → 同じ固定のイメージ
      formwork-cad-backend:constraints-check-20261110（公開中と同じ pip freeze を 2026-11-12 に確かめた）
  Run migrations: alembic upgrade head（空の DB へ）
  Create isolated fixture database: formwork_test_ci を作る
  Run tests: pytest tests/ -v --tb=short -x（環境変数 DATABASE_URL・JWT_SECRET_KEY・DEBUG・GEMINI_API_KEY は CI と同じ値）

使い方: python3 run_ci_backend.py <ラベル> [試験の対象 ...]（対象を省くと tests/ 全部＝CI と同じ。2026-11-19 に対象を足せるようにした）
対象はこのファイルを持つ作業ツリーの backend（作業ツリーの今のファイル）。網は --internal で外へ出ない。公開中の
formwork-*-dev には触れない。出力は test-runs/ci-<ラベル>-*.json（*.log は git の対象外）。
2026-11-20 から test-runs/ は丸ごと git の対象外（.gitignore）。結果は 1 行ずつ docs/verification/test-history.tsv に足す
（日時・ラベル・commit・未 commit の変更の有無・終了値・秒・要約の行）。この 1 行を git に残す。
"""
from pathlib import Path
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

from ci_backend_inputs import (
    INPUT_CHANGED_EXIT_CODE, REPO_INPUTS, InputChangedError, changed_inputs, freeze_inputs,
)

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent / "test-runs"
IMAGE = "formwork-cad-backend:constraints-check-20261110"
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
LABEL = sys.argv[1] if len(sys.argv) > 1 else "ci"
TARGETS = sys.argv[2:] or ["tests/"]
assert all(t.startswith("tests/") and all(c.isalnum() or c in "/_.-:[]" for c in t) for t in TARGETS)
assert LABEL.replace("-", "").isalnum()
# 試験が読む構成・道具だけを凍結する。実際の.envや顧客データは複製しない。
CREATE_FIXTURE_DB = """
import psycopg2
connection = psycopg2.connect(host="{db}", user="postgres", password="postgres", dbname="formwork_ci")
try:
    connection.autocommit = True
    with connection.cursor() as cursor:
        cursor.execute("CREATE DATABASE formwork_test_ci")
finally:
    connection.close()
"""


def run(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def tree_hash(folder):
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(str(path.relative_to(folder)).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def main():
    OUT.mkdir(exist_ok=True)
    for tag in (IMAGE, DB_IMAGE, REDIS_IMAGE):
        labels = json.loads(run(["docker", "image", "inspect", tag, "--format", "{{json .Config.Labels}}"])) or {}
        assert "com.docker.compose.project" not in labels, f"{tag} carries a compose label"
    workspace = Path(tempfile.mkdtemp(prefix="fwc1-ci-src-"))
    source = workspace / "backend"
    shutil.copytree(ROOT / "backend", source,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "uploads", ".env*"))
    (source / "uploads").mkdir(exist_ok=True)
    # 試験が読む文書（描き方の知識の写し）も凍結して指紋を取り、その写しを見せる（流している間の書き換えを入れない）
    conventions = workspace / "docs" / "DRAWING_CONVENTIONS.md"
    conventions.parent.mkdir()
    shutil.copy2(ROOT / "docs" / "DRAWING_CONVENTIONS.md", conventions)
    # 拾う物の一覧（2026-11-20・試験 test_watch_pickup が番号と名前のずれを見る）も同じく凍結して見せる
    pickup_list = workspace / "docs" / "PICKUP_LIST.md"
    shutil.copy2(ROOT / "docs" / "PICKUP_LIST.md", pickup_list)
    repo_input_hashes = freeze_inputs(ROOT, workspace, REPO_INPUTS)
    prefix = "fwc1-ci-" + LABEL + "-" + uuid.uuid4().hex[:6]
    network, db, redis, test = prefix + "-net", prefix + "-db", prefix + "-redis", prefix + "-test"
    report: dict = dict(started_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), label=LABEL, targets=TARGETS,
                  git_head=run(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
                  git_branch=run(["git", "-C", str(ROOT), "rev-parse", "--abbrev-ref", "HEAD"]),
                  git_dirty=[line for line in run(["git", "-C", str(ROOT), "status", "--porcelain", "backend",
                                                   "docs/DRAWING_CONVENTIONS.md", "docs/PICKUP_LIST.md",
                                                   *REPO_INPUTS]).splitlines() if line],
                  image_id=run(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"]),
                  source_tree_sha256=tree_hash(source),
                  conventions_doc_sha256=hashlib.sha256(conventions.read_bytes()).hexdigest(),
                  pickup_doc_sha256=hashlib.sha256(pickup_list.read_bytes()).hexdigest(),
                  repo_input_sha256=repo_input_hashes,
                  repo_inputs_missing=[name for name, digest in repo_input_hashes.items() if digest is None],
                  exit_code=1, steps=[])
    log_path = OUT / f"ci-{LABEL}.log"
    try:
        run(["docker", "network", "create", "--internal", network])
        run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", db, "--network", network,
             "-e", "POSTGRES_DB=formwork_ci", "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=postgres", DB_IMAGE])
        run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", redis, "--network", network, REDIS_IMAGE])
        for _ in range(90):
            if subprocess.run(["docker", "exec", db, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                              capture_output=True).returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("DB not ready")
        time.sleep(3)
        env = [f"DATABASE_URL=postgresql+asyncpg://postgres:postgres@{db}:5432/formwork_ci",
               "JWT_SECRET_KEY=test-secret-key-for-ci-only", "DEBUG=true", "GEMINI_API_KEY=",
               f"REDIS_URL=redis://{redis}:6379/0"]
        script = ("set -e; alembic upgrade head; "
                  f"python - <<'PY'\n{CREATE_FIXTURE_DB.format(db=db)}\nPY\n"
                  f"pytest {' '.join(TARGETS)} -v --tb=short -x --junitxml=/proof/ci-{LABEL}-junit.xml")
        cmd = ["docker", "run", "--rm", "--pull", "never", "--name", test, "--network", network,
               "--mount", f"type=bind,source={source},target=/app",
               "--mount", f"type=bind,source={OUT},target=/proof",
               # CI はリポジトリ全体を取り出す。試験が読む文書（描き方の知識の写し・凍結した写し）だけを同じ相対の位置に見せる
               "--mount", f"type=bind,source={conventions},target=/docs/DRAWING_CONVENTIONS.md,readonly",
               "--mount", f"type=bind,source={pickup_list},target=/docs/PICKUP_LIST.md,readonly",
               "--mount", f"type=bind,source={workspace},target=/repo,readonly",
               "--workdir", "/app"]
        for value in env:
            cmd += ["-e", value]
        cmd += ["--entrypoint", "sh", IMAGE, "-c", script]
        report["env_names"] = [value.split("=", 1)[0] for value in env]
        print(json.dumps({"event": "started", "label": LABEL, "log": str(log_path),
                          "repo_inputs_missing": report["repo_inputs_missing"]}), flush=True)
        start = time.monotonic()
        with log_path.open("w") as log:
            process = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, text=True, timeout=7200)
        report["exit_code"] = process.returncode
        report["test_exit_code"] = process.returncode
        report["seconds"] = round(time.monotonic() - start, 1)
        text = log_path.read_text(errors="replace")
        report["alembic_ran"] = "Running upgrade" in text
        report["summary_line"] = next((line for line in reversed(text.splitlines())
                                       if " passed" in line or " failed" in line or " error" in line), None)
        junit = OUT / f"ci-{LABEL}-junit.xml"
        if junit.exists():
            report["test_suites"] = [dict(s.attrib) for s in ET.parse(junit).getroot().iter("testsuite")]
        report["source_unchanged_in_worktree"] = tree_hash(ROOT / "backend") == report["source_tree_sha256"] \
            if not report["git_dirty"] else None
        changed = changed_inputs(repo_input_hashes, ROOT, workspace)
        report["repo_inputs_unchanged"] = not changed
        if changed:
            outcome = "試験は通ったが" if process.returncode == 0 else "試験の失敗に加え"
            raise InputChangedError(f"{outcome}、試験入力が実行中に変わった: {', '.join(changed)}")
    except Exception as error:  # noqa: BLE001
        report["error"] = f"{type(error).__name__}: {error}"
        report["exit_code"] = (INPUT_CHANGED_EXIT_CODE if isinstance(error, InputChangedError)
                               else report.get("exit_code") or 1)
    finally:
        for name in (test, db, redis):
            subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True)
        subprocess.run(["docker", "network", "rm", network], capture_output=True)
        shutil.rmtree(workspace, ignore_errors=True)
        report["cleaned"] = not [n for n in run(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()
                                 if n.startswith(prefix)]
        report["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (OUT / f"ci-{LABEL}-result.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
        history = ROOT / "docs" / "verification" / "test-history.tsv"
        line = "\t".join(str(v) for v in (
            report["finished_at_utc"][:19], LABEL, str(report.get("git_head") or "")[:7],
            "dirty" if report.get("git_dirty") else "clean", report.get("exit_code"), report.get("seconds"),
            (report.get("error") or report.get("summary_line") or "").strip("= ")))
        with history.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        print(json.dumps({k: report.get(k) for k in ("exit_code", "test_exit_code", "seconds", "summary_line",
                                                    "repo_inputs_missing", "cleaned", "error")},
                         ensure_ascii=False), flush=True)
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
