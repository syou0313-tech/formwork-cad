"""保存済み画面の型・依存監査・静的検査・全試験と、公開候補イメージのビルド。"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
# 別の段から流す時は出力の置き場と画面のイメージの名前の頭を変える（2026-11-21 C7。既定は今までどおり）
OUT = Path(os.environ.get("FW_FRONT_OUT") or HERE / "test-runs")
TAG = os.environ.get("FW_FRONT_TAG") or "after-v19-"
NODE = Path("/home/syou/.nvm/versions/node/v22.23.4/bin/node")
FIXTURE = Path("docs/verification/2026-11-09-independent-review-ui/synthetic-backend-envelopes.json")


def output(command):
    return subprocess.check_output(command, cwd=ROOT, text=True).strip()


def main():
    report = {"checks": [], "exit_code": 1}
    OUT.mkdir(exist_ok=True)
    try:
        assert not output(["git", "status", "--porcelain", "frontend"]), "先に画面の候補を保存する"
        commit = output(["git", "rev-parse", "HEAD"])
        # tsbuildinfoは追跡済みだが生成物なので入力の指紋から除く。型検査ではキャッシュを使わない。
        tracked = [name for name in output(["git", "ls-files", "frontend"]).splitlines()
                   if name != "frontend/tsconfig.tsbuildinfo"]
        digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        source = {name: digest(ROOT / name) for name in tracked}
        workspace = Path(tempfile.mkdtemp(prefix="cad-after-v19-checks-"))
        COPY = workspace / "frontend"
        archive = subprocess.Popen(["git", "archive", commit, "frontend"], cwd=ROOT, stdout=subprocess.PIPE)
        extracted = subprocess.run(["tar", "-x", "-C", str(workspace)], stdin=archive.stdout)
        archive.stdout.close()
        assert archive.wait() == 0 and extracted.returncode == 0
        (workspace / FIXTURE).parent.mkdir(parents=True)
        shutil.copy2(ROOT / FIXTURE, workspace / FIXTURE)
        assert all(digest(COPY / Path(name).relative_to("frontend")) == value for name, value in source.items()), "試験用コピーが候補と違う"
        report.update({"commit": commit, "node_executable": str(NODE), "node_version": output([str(NODE), "--version"]),
                  "workspace": str(COPY), "source_hashes": source,
                  "fixture_sha256": digest(ROOT / FIXTURE)})
        env = {**os.environ, "PATH": str(NODE.parent) + ":" + os.environ["PATH"], "NEXT_TELEMETRY_DISABLED": "1"}

        def check(name, command, cwd=COPY):
            start = time.monotonic()
            with (OUT / f"frontend-{name}.log").open("w") as log:
                result = subprocess.run(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
            record = {"name": name, "command": command, "exit_code": result.returncode,
                      "seconds": round(time.monotonic() - start, 2)}
            report["checks"].append(record)
            print(json.dumps(record), flush=True)
            assert result.returncode == 0, name

        check("install", ["npm", "ci"])
        installed = json.loads((COPY / "node_modules/.package-lock.json").read_text())["packages"]
        expected = json.loads((COPY / "package-lock.json").read_text())["packages"]
        assert all(name in expected and item.get("version") == expected[name].get("version")
                   for name, item in installed.items()), "インストール済み依存の版が固定ファイルと違う"
        report["installed_packages"] = len(installed)
        report["installed_lock_sha256"] = digest(COPY / "node_modules/.package-lock.json")
        for name, command in [
            ("typegen", ["npx", "next", "typegen"]),
            ("typecheck", ["npx", "tsc", "--noEmit", "--incremental", "false"]),
            ("audit", ["npm", "audit", "--omit=dev", "--audit-level=moderate"]),
            ("lint", ["npm", "run", "lint"]),
            ("tests", ["npm", "test", "--", "--run"]),
        ]:
            check(name, command)
        # ビルドにはgitに保存された候補だけを渡す。既存の作業先や公開イメージを上書きしない。
        build = Path(tempfile.mkdtemp(prefix="cad-after-v19-build-"))
        archive = subprocess.Popen(["git", "archive", commit, "frontend"], cwd=ROOT, stdout=subprocess.PIPE)
        extracted = subprocess.run(["tar", "-x", "-C", str(build)], stdin=archive.stdout)
        archive.stdout.close()
        assert archive.wait() == 0 and extracted.returncode == 0
        tag = "formwork-cad-frontend:" + TAG + commit[:7]
        check("build", ["docker", "build", "--pull=false", "--progress=plain", "--tag", tag,
                        "--iidfile", str(build / "image-id"), str(build / "frontend")], cwd=ROOT)
        report["frontend_tag"] = tag
        report["frontend_image"] = (build / "image-id").read_text().strip()
        report["build_workspace"] = str(build)
        assert report["frontend_image"] == output(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
        report["source_unchanged"] = source == {name: digest(ROOT / name) for name in tracked}
        report["copy_unchanged"] = all(digest(COPY / Path(name).relative_to("frontend")) == value for name, value in source.items())
        report["fixture_unchanged"] = report["fixture_sha256"] == digest(ROOT / FIXTURE)
        assert report["source_unchanged"] and report["copy_unchanged"] and report["fixture_unchanged"]
        report["exit_code"] = 0
    except BaseException as error:
        report["exit_code"] = 1
        report["error"] = str(error)
        raise
    finally:
        (OUT / "frontend-result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
