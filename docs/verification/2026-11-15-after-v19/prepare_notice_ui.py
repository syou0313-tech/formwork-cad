"""既存の隔離環境に失敗注入用の処理担当と画面を用意する。秘密を出力しない。"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIVATE = Path.home() / "backups/formwork-cad/after-v19-notice"
os.environ["FWQO_STATE_DIR"] = str(PRIVATE / "stack")
spec = importlib.util.spec_from_file_location("notice_stack", HERE.parent / "2026-11-11-quantity-options/isolated_stack.py")
stack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stack)
state = stack.load_state()
assert state and state["working_copy"] and state["port"] == 8838
assert state["worktree"] == str(HERE.parents[2])
assert state["names"]["worker"].startswith(stack.NAME_PREFIX + state["stack_id"])
control = PRIVATE / "probe-state"
control.mkdir(exist_ok=True, mode=0o700)
(control / "failure.json").write_text('{"fail": false}\n')
# 作ったばかりで依頼の無い隔離処理担当だけを交換する。
stack.sh(["docker", "rm", "-f", state["names"]["worker"]])
stack.sh(["docker", "run", "-d", "--name", state["names"]["worker"], "--network", state["networks"]["internal"]]
         + stack.app_args(state, "1")
         + ["--mount", f"type=bind,source={HERE},target=/probe,readonly",
            "--mount", f"type=bind,source={control},target=/probe-state,readonly",
            "-e", "PYTHONPATH=/probe:/app", stack.IMAGE,
            "celery", "-A", "src.celery_app:celery_app", "worker", "-I", "notice_failure_probe",
            "--loglevel=info", "--concurrency=1"])
front = Path("/tmp/formwork-cad-avnotice-frontend")
assert (front / "node_modules/vitest/vitest.mjs").is_file()
ui_name = stack.NAME_PREFIX + state["stack_id"] + "-notice-ui"
stack.sh(["docker", "run", "-d", "--pull", "never", "--name", ui_name,
          "--network", state["networks"]["published"], "--cpus", "1", "--user", f"{os.getuid()}:{os.getgid()}",
          "-p", "127.0.0.1:3844:3000", "--mount", f"type=bind,source={front},target=/app",
          "--workdir", "/app", "-e", "NEXT_TELEMETRY_DISABLED=1",
          "-e", f"BACKEND_INTERNAL_URL=http://{state['names']['api']}:8000", "node:22-slim",
          "npm", "run", "dev", "--", "--hostname", "0.0.0.0"])
record = {"ui_name": ui_name, "probe_sha256": hashlib.sha256((HERE / "notice_failure_probe.py").read_bytes()).hexdigest(),
          "backend_sha256": state["frozen_sha256"], "ui": "http://127.0.0.1:3844",
          "api": state["base"], "failure_injection": "積算式の保存前", "production_services_touched": False}
(PRIVATE / "notice-ui-setup.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(record, ensure_ascii=False))
