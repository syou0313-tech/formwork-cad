"""CI の backend 手順を、外へ接続できない使い捨て環境で実行する。

python3 run_ci_backend.py <ラベル> [tests/... ...]
  [--reset-mode recreate|truncate] [--output <証跡フォルダ>]
  [--history-output <履歴.tsv>] [--snapshot <同じ入力を使う保存先>]

既定は従来の表の作り直し。FW_TEST_DB_RESET_MODE でも選べる。
証跡・履歴の既定は従来どおり。担当の検証では両出力先を必ず指定する。
重い処理の鍵は呼出し元で取得し、FW_TEST_HEAVY_WAIT_SECONDS に待ち秒数を渡せる。
--snapshot は最初の呼出しで秘密・uploads を除いた入力を保存し、次から検証して再利用する。
--probe-source / --probe-conftest は合成の基盤検査専用（比較本体には指定しない）。
公開中のコンテナ・DB は操作しない。失敗・証跡欠落・片付け失敗は終了値を非0にする。
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent / "test-runs"
IMAGE = "formwork-cad-backend:constraints-check-20261110"
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
REPO_INPUTS = ("docker-compose.prod.yml", ".env.prod.example",
               "docs/production-deploy.md", "scripts/db_backup.sh")
DOC_INPUTS = ("docs/DRAWING_CONVENTIONS.md", "docs/PICKUP_LIST.md")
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


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def input_files(folder):
    ignored = {"__pycache__", ".pytest_cache", "uploads"}
    return {str(p.relative_to(folder)): sha256(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and not ignored.intersection(p.relative_to(folder).parts)
            and not p.name.endswith(".pyc") and not p.name.startswith(".env")}


def tree_hash(folder):
    digest = hashlib.sha256()
    for name, value in input_files(folder).items():
        digest.update(name.encode() + b"\0" + bytes.fromhex(value))
    return digest.hexdigest()


def create_snapshot(destination, probe_source=None, probe_conftest=None):
    """新規の保存先だけに入力を凍結する。既存の写しは上書きしない。"""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    source = destination / "backend"
    shutil.copytree(ROOT / "backend", source,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "uploads", ".env*"))
    synthetic = {}
    if probe_source is not None:
        target = source / "tests/test_reset_probe.py"
        if target.exists():
            raise ValueError("合成検査のコピー先が既にある")
        shutil.copy2(probe_source, target)
        synthetic["tests/test_reset_probe.py"] = sha256(target)
    if probe_conftest is not None:
        if probe_source is None:
            raise ValueError("試験基盤の差替えには合成検査の指定が必要")
        shutil.copy2(probe_conftest, source / "tests/conftest.py")
        synthetic["tests/conftest.py"] = sha256(source / "tests/conftest.py")
    for name in (*DOC_INPUTS, *REPO_INPUTS):
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    manifest = {
        "format_version": 1,
        "git_head": run(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
        "git_branch": run(["git", "-C", str(ROOT), "rev-parse", "--abbrev-ref", "HEAD"]),
        "git_dirty": run(["git", "-C", str(ROOT), "status", "--porcelain"]).splitlines(),
        "backend_sha256": tree_hash(source),
        "backend_files": input_files(source),
        "files_sha256": {name: sha256(destination / name) for name in (*DOC_INPUTS, *REPO_INPUTS)},
        "synthetic_inputs": synthetic,
    }
    (destination / "snapshot.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def read_snapshot(snapshot):
    manifest = json.loads((snapshot / "snapshot.json").read_text())
    if manifest.get("format_version") != 1:
        raise ValueError("入力の写しの版が違う")
    if input_files(snapshot / "backend") != manifest["backend_files"] \
            or tree_hash(snapshot / "backend") != manifest["backend_sha256"]:
        raise ValueError("凍結した backend が書き換わった")
    if any(sha256(snapshot / name) != digest for name, digest in manifest["files_sha256"].items()):
        raise ValueError("凍結した文書・構成が書き換わった")
    return manifest


def safe_error(error):
    # subprocess の例外は環境変数を含む命令をそのまま表示するので転記しない。
    if isinstance(error, subprocess.CalledProcessError):
        return f"Command failed (exit {error.returncode})"
    if isinstance(error, subprocess.TimeoutExpired):
        return f"Command timed out ({error.timeout}s)"
    return f"{type(error).__name__}: {error}"


def public_inventory():
    return sorted(run(["docker", "ps", "--no-trunc", "--filter", "name=^/formwork-.*-dev$",
                       "--format", "{{.ID}} {{.Names}} {{.Image}}"]).splitlines())


def check_result(path):
    """呼出し元からも、失敗・欠落・古い不完全な結果を成功にしない。"""
    try:
        report = json.loads(Path(path).read_text())
        return 0 if (type(report.get("exit_code")) is int and report["exit_code"] == 0
                     and report.get("cleaned") is True and report.get("evidence_complete") is True
                     and not report.get("error") and not report.get("cleanup_errors")) else 1
    except (OSError, ValueError, TypeError):
        return 1


def read_evidence(output, label, process_code):
    junit = output / f"ci-{label}-junit.xml"
    evidence_path = output / f"ci-{label}-pytest.json"
    suites = [dict(s.attrib) for s in ET.parse(junit).getroot().iter("testsuite")]
    evidence = json.loads(evidence_path.read_text())
    required = {"exit_code", "collected", "reports", "seconds", "versions", "db_metrics",
                "db_modes", "collection_errors", "schema_events"}
    if not suites or not required.issubset(evidence):
        raise ValueError("試験の証跡が不足している")
    if evidence["exit_code"] != process_code:
        raise ValueError("pytest とコンテナの終了値が違う")
    if process_code == 0:
        collected = evidence["collected"]
        completed = [item["nodeid"] for item in evidence["reports"] if item["when"] == "teardown"]
        if not collected or completed != collected or evidence["collection_errors"]:
            raise ValueError("収集した試験が最後まで実行されていない")
        if any(int(s.get("failures", 0)) or int(s.get("errors", 0)) for s in suites):
            raise ValueError("成功した終了値に失敗の試験が含まれている")
        if sum(int(s["tests"]) for s in suites) != len(collected):
            raise ValueError("収集した件数と JUnit の件数が違う")
    return {"test_suites": suites, "pytest_seconds": evidence["seconds"],
            "pytest_versions": evidence["versions"], "pytest_evidence": str(evidence_path),
            "collected_count": len(evidence["collected"]), "evidence_complete": True}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label", nargs="?", default="ci")
    parser.add_argument("targets", nargs="*", default=["tests/"])
    parser.add_argument("--reset-mode", choices=("recreate", "truncate"),
                        default=os.environ.get("FW_TEST_DB_RESET_MODE", "recreate"))
    parser.add_argument("--output", type=Path, default=Path(os.environ.get("FW_TEST_OUTPUT", OUT)))
    parser.add_argument("--history-output", type=Path,
                        default=Path(os.environ.get("FW_TEST_HISTORY_OUTPUT", ROOT / "docs/verification/test-history.tsv")))
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--probe-source", type=Path)
    parser.add_argument("--probe-conftest", type=Path)
    parser.add_argument("--check-result", type=Path)
    args = parser.parse_intermixed_args(argv)
    if args.check_result:
        return args
    args.targets = args.targets or ["tests/"]
    if args.reset_mode not in ("recreate", "truncate"):
        parser.error("FW_TEST_DB_RESET_MODE は recreate または truncate")
    if not re.fullmatch(r"[A-Za-z0-9-]+", args.label):
        parser.error("ラベルは英数字とハイフン")
    if not all(t.startswith("tests/") and ".." not in t.split("::", 1)[0].split("/")
               and all(c.isalnum() or c in "/_.-:[]" for c in t) for t in args.targets):
        parser.error("試験の対象は tests/ から始まるパスまたは識別子")
    if (args.probe_source or args.probe_conftest) and not args.snapshot:
        parser.error("合成の検査には専用の --snapshot が必要")
    if args.probe_conftest and not args.probe_source:
        parser.error("--probe-conftest は --probe-source と共に指定する")
    return args


def main(argv=None):
    args = parse_args(argv)
    if args.check_result:
        return check_result(args.check_result)
    started = time.monotonic()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    result_path = output / f"ci-{args.label}-result.json"
    # 同じラベルの古い証跡を、新しい実行の成功として拾わない。
    artifacts = (f"ci-{args.label}.log", *(f"ci-{args.label}-{suffix}"
                  for suffix in ("result.json", "junit.xml", "pytest.json")))
    if any((output / name).exists() for name in artifacts):
        print("同じラベルの証跡が既にある。別のラベルまたは出力先を指定する。", file=sys.stderr)
        return 1
    prefix = "fwc1-ci-" + args.label + "-" + uuid.uuid4().hex[:6]
    network, db, redis, test = (prefix + suffix for suffix in ("-net", "-db", "-redis", "-test"))
    workspace = None
    report = {"started_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "label": args.label, "targets": args.targets, "reset_mode": args.reset_mode,
              "exit_code": 1, "cleaned": False, "evidence_complete": False, "timings": {},
              "prefix": prefix, "runner_sha256": sha256(Path(__file__)), "steps": []}
    launched = False
    try:
        wait = os.environ.get("FW_TEST_HEAVY_WAIT_SECONDS")
        report["timings"]["heavy_lock_wait"] = float(wait) if wait is not None else None
        report["public_containers_before"] = public_inventory()
        images = {}
        for role, tag in (("backend", IMAGE), ("db", DB_IMAGE), ("redis", REDIS_IMAGE)):
            labels = json.loads(run(["docker", "image", "inspect", tag, "--format", "{{json .Config.Labels}}"])) or {}
            if "com.docker.compose.project" in labels:
                raise ValueError(f"{tag} carries a compose label")
            images[role] = run(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
        report["image_ids"] = images
        report["image_id"] = images["backend"]
        workspace = Path(tempfile.mkdtemp(prefix="fwc1-ci-src-"))
        snapshot = args.snapshot.resolve() if args.snapshot else workspace / "snapshot"
        if not snapshot.exists():
            create_snapshot(snapshot, args.probe_source, args.probe_conftest)
        elif args.probe_source or args.probe_conftest:
            raise ValueError("合成検査の入力は写しの初回作成時だけ指定する")
        manifest = read_snapshot(snapshot)
        run_root = workspace / "run"
        shutil.copytree(snapshot, run_root)
        source = run_root / "backend"
        (source / "uploads").mkdir(exist_ok=True)
        report.update({key: manifest[key] for key in ("git_head", "git_branch", "git_dirty", "synthetic_inputs")})
        report.update({"snapshot_manifest_sha256": sha256(snapshot / "snapshot.json"),
                       "source_tree_sha256": manifest["backend_sha256"],
                       "conventions_doc_sha256": manifest["files_sha256"][DOC_INPUTS[0]],
                       "pickup_doc_sha256": manifest["files_sha256"][DOC_INPUTS[1]],
                       "repo_input_sha256": {name: manifest["files_sha256"][name] for name in REPO_INPUTS}})
        launched = True  # 途中で起動に失敗しても、固有の名前を片付ける。
        run(["docker", "network", "create", "--internal", network])
        run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", db, "--network", network,
             "-e", "POSTGRES_DB=formwork_ci", "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=postgres", images["db"]])
        run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", redis, "--network", network, images["redis"]])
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
               f"REDIS_URL=redis://{redis}:6379/0", f"FW_TEST_DB_RESET_MODE={args.reset_mode}",
               f"FW_TEST_DB_EVIDENCE=/proof/ci-{args.label}-pytest.json"]
        pytest_command = ["pytest", *args.targets, "-v", "--tb=short", "-x", "--durations=50",
                          f"--junitxml=/proof/ci-{args.label}-junit.xml"]
        script = ("set -e; alembic upgrade head; "
                  f"python - <<'PY'\n{CREATE_FIXTURE_DB.format(db=db)}\nPY\n" + shlex.join(pytest_command))
        cmd = ["docker", "run", "--rm", "--pull", "never", "--name", test, "--network", network,
               # 一時コピーを所有者が片付けられるようにする。両方式を同じ利用者で流す。
               "--user", f"{os.getuid()}:{os.getgid()}",
               "--mount", f"type=bind,source={source},target=/app",
               "--mount", f"type=bind,source={output},target=/proof",
               "--mount", f"type=bind,source={run_root / DOC_INPUTS[0]},target=/{DOC_INPUTS[0]},readonly",
               "--mount", f"type=bind,source={run_root / DOC_INPUTS[1]},target=/{DOC_INPUTS[1]},readonly",
               "--mount", f"type=bind,source={run_root},target=/repo,readonly", "--workdir", "/app"]
        for value in env:
            cmd += ["-e", value]
        cmd += ["--entrypoint", "sh", images["backend"], "-c", script]
        report["env_names"] = [value.split("=", 1)[0] for value in env]
        report["test_user"] = f"{os.getuid()}:{os.getgid()}"
        report["pytest_arguments"] = pytest_command
        log_path = output / f"ci-{args.label}.log"
        print(json.dumps({"event": "started", "label": args.label, "log": str(log_path)}), flush=True)
        report["timings"]["prepare"] = round(time.monotonic() - started, 3)
        test_start = time.monotonic()
        try:
            with log_path.open("w") as log:
                process = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, text=True, timeout=7200)
            report["container_exit_code"] = process.returncode
            report["exit_code"] = process.returncode
        finally:
            report["seconds"] = round(time.monotonic() - test_start, 3)
            report["timings"]["test_container"] = report["seconds"]
        log_text = log_path.read_text(errors="replace")
        report["alembic_ran"] = "Running upgrade" in log_text
        report["summary_line"] = next((line for line in reversed(log_text.splitlines())
                                       if " passed" in line or " failed" in line or " error" in line), None)
        report.update(read_evidence(output, args.label, process.returncode))
        report["snapshot_unchanged"] = read_snapshot(snapshot) == manifest
        report["copy_inputs_unchanged"] = all(sha256(source / name) == digest
                                             for name, digest in manifest["backend_files"].items()) \
            and all(sha256(run_root / name) == digest for name, digest in manifest["files_sha256"].items())
        report["source_unchanged_in_worktree"] = tree_hash(ROOT / "backend") == manifest["backend_sha256"]
        if not report["copy_inputs_unchanged"]:
            raise ValueError("実行中に試験入力が変わった")
    except Exception as error:
        report["error"] = safe_error(error)
        report["exit_code"] = report["exit_code"] or 1
    finally:
        cleanup_started = time.monotonic()
        cleanup_errors = []
        if launched:
            for name in (test, db, redis):
                try:
                    result = subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, text=True)
                    # --rm が既に消した物だけは正常。daemon 障害等は無視しない。
                    if result.returncode and "No such container" not in (result.stderr or ""):
                        cleanup_errors.append(f"container cleanup failed: {name}")
                except Exception as error:
                    cleanup_errors.append(safe_error(error))
            try:
                result = subprocess.run(["docker", "network", "rm", network], capture_output=True, text=True)
                if result.returncode and "not found" not in (result.stderr or ""):
                    cleanup_errors.append("network cleanup failed")
                remaining_containers = [name for name in run(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()
                                        if name.startswith(prefix)]
                remaining_networks = [name for name in run(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines()
                                      if name == network]
                if remaining_containers or remaining_networks:
                    cleanup_errors.append("isolated containers or network remain")
            except Exception as error:
                cleanup_errors.append(safe_error(error))
        if workspace is not None:
            try:
                shutil.rmtree(workspace)
                if workspace.exists():
                    cleanup_errors.append("temporary source remains")
            except Exception as error:
                cleanup_errors.append(safe_error(error))
        report["cleaned"] = not cleanup_errors
        if cleanup_errors:
            report["cleanup_errors"] = cleanup_errors
            report["exit_code"] = report["exit_code"] or 1
        try:
            report["public_containers_after"] = public_inventory()
            report["public_containers_unchanged"] = (
                report.get("public_containers_before") == report["public_containers_after"])
            if not report["public_containers_unchanged"]:
                raise ValueError("公開コンテナの一覧が実行の前後で変わった")
        except Exception as error:
            report["error"] = report.get("error") or safe_error(error)
            report["exit_code"] = report["exit_code"] or 1
        report["timings"]["cleanup"] = round(time.monotonic() - cleanup_started, 3)
        report["timings"]["total"] = round(time.monotonic() - started, 3)
        report["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        result_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        args.history_output.parent.mkdir(parents=True, exist_ok=True)
        line = "\t".join(str(v) for v in (
            report["finished_at_utc"][:19], args.label, str(report.get("git_head") or "")[:7],
            "dirty" if report.get("git_dirty") else "clean", report["exit_code"], report.get("seconds"),
            (report.get("error") or report.get("summary_line") or "").replace("\n", " ").replace("\t", " ").strip("= ")))
        with args.history_output.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        print(json.dumps({k: report.get(k) for k in ("exit_code", "seconds", "summary_line", "cleaned", "error")},
                         ensure_ascii=False), flush=True)
    return report["exit_code"] or check_result(result_path)


if __name__ == "__main__":
    sys.exit(main())
