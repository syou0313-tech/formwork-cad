#!/usr/bin/env python3
"""実際の AI で図面を読ませるための、使い捨ての隔離環境（2026-11-11）。

数量の選択肢の照合で使った隔離環境（../2026-11-11-quantity-options/isolated_stack.py）と同じ作り方で、
次の 3 点だけが違う。

  1. API と処理担当に AI のキーを渡す。本体の作業ツリーの backend/.env.anthropic を docker の --env-file に
     渡すだけで、このスクリプトは値を読まない・表示しない・状態ファイルにも書かない。
  2. 処理担当を、外へ出られるネットワークにもつなぐ（AI の提供元へ送るため）。DB と Redis は内部のまま。
  3. 図面の保管先（/app/uploads）を API と処理担当で共有する（取込は、API が保管した図面を処理担当が読む）。
     置き場は状態ディレクトリの work-<id>/uploads（権限 700）で、down で消える。

  python3 live_stack.py up <commit> [--port 8841] [--worktree <path>] [--record <json>] [--env KEY=VALUE ...]
  python3 live_stack.py status
  python3 live_stack.py down [--record <json>]

この環境へ渡した図面のページ画像は、取込・頁の判定・断面リストの読取を実行した時に外部の AI へ送られる。
顧客の図面を使うのは、送ってよいと判断されたものだけにする（AGENTS.md「この案件で守ること」）。
名前はすべて fwrr-stack-<8 桁>-… 。状態ディレクトリは環境変数 FWQO_STATE_DIR（元のスクリプトと同じ変数名）。
"""
import argparse
import importlib.util
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
BASE_SCRIPT = HERE.parent / "2026-11-11-quantity-options" / "isolated_stack.py"
KEY_FILE = Path(os.environ.get("FWRR_AI_ENV_FILE") or "/home/syou/Projects/formwork-cad/backend/.env.anthropic")
ALLOWED_EXTRA_ENV = {"ANTHROPIC_MAX_OUTPUT_TOKENS", "ANTHROPIC_MODEL_PRO", "ANTHROPIC_MODEL_FLASH",
                     "PDF_TILED_EXTRACTION", "IMPORT_BATCH_TIME_LIMIT_SECONDS"}

_spec = importlib.util.spec_from_file_location("isolated_stack_base", BASE_SCRIPT)
iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iso)

iso.NAME_PREFIX = "fwrr-stack-"
iso.PORT_RANGE = range(8841, 8850)
iso.DB_NAME = "formwork_rr"
iso.ORG_SLUG = "fwrr-reading"
iso.ACCOUNT = "owner-rr@fwrr-reading.example.com"  # 合成アカウント（この使い捨て環境の中にだけある）
iso.DEFAULT_WORKTREE = HERE.parents[2]

EXTRA_ENV: list[str] = []
_base_env_list = iso.env_list


def env_list(state):
    """元の一覧から「キーを空にする」行を外す（キーは --env-file から入る）。ログインは長い実行に合わせて 24 時間。"""
    items = []
    for item in _base_env_list(state):
        if item.startswith("ANTHROPIC_API_KEY="):
            continue
        if item.startswith("ACCESS_TOKEN_EXPIRE_MINUTES="):
            item = "ACCESS_TOKEN_EXPIRE_MINUTES=1440"
        items.append(item)
    return items + EXTRA_ENV


def app_args(state, cpus):
    uploads = Path(state["work"]) / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    uploads.chmod(0o700)
    args = ["--pull", "never", "--cpus", cpus, "--user", f"{os.getuid()}:{os.getgid()}", "--read-only",
            "--tmpfs", "/tmp",
            "--mount", f"type=bind,source={state['frozen']},target=/app,readonly",
            "--mount", f"type=bind,source={uploads},target=/app/uploads",
            "--env-file", str(KEY_FILE), "-w", "/app"]
    for item in env_list(state):
        args += ["-e", item]
    return args


iso.env_list = env_list
iso.app_args = app_args


def key_file_check():
    """キーのファイルがあり、本人だけが読める権限であること（中身は読まない）"""
    if not KEY_FILE.is_file():
        raise SystemExit(f"AI のキーのファイルがありません: {KEY_FILE}")
    mode = KEY_FILE.stat().st_mode & 0o777
    if mode & 0o077:
        raise SystemExit(f"AI のキーのファイルの権限が広すぎます（{oct(mode)}）: {KEY_FILE}")


def connect_worker_outbound(record):
    state = iso.load_state()
    worker, published = state["names"]["worker"], state["networks"]["published"]
    iso.sh(["docker", "network", "connect", published, worker])
    probe = ("import socket\ns = socket.create_connection(('api.anthropic.com', 443), 10)\ns.close()\nprint('ok')\n")
    reach = iso.sh(["docker", "exec", "-i", worker, "python", "-B", "-"], stdin=probe, check=False)
    key_set = iso.sh(["docker", "exec", worker, "python", "-B", "-c",
                      "import os; print(bool(os.environ.get('ANTHROPIC_API_KEY')))"], check=False)
    summary = {"worker_outbound_network": published, "worker_reaches_provider": reach == "ok",
               "worker_has_key": key_set == "True", "key_file": str(KEY_FILE), "extra_env": EXTRA_ENV,
               "uploads_shared": str(Path(state["work"]) / "uploads")}
    state["live"] = summary
    iso.save_state(state)
    if record:
        iso.merge_record(record, {"live": summary})
    print(iso.json.dumps(summary, ensure_ascii=False, indent=1))
    if not (summary["worker_reaches_provider"] and summary["worker_has_key"]):
        raise SystemExit("処理担当から AI の提供元へ届かないか、キーが渡っていません")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_up = sub.add_parser("up")
    p_up.add_argument("commit")
    p_up.add_argument("--port", type=int, default=8841)
    p_up.add_argument("--worktree", default=str(iso.DEFAULT_WORKTREE))
    p_up.add_argument("--record")
    p_up.add_argument("--env", action="append", default=[], help="追加の設定（許した名前だけ）KEY=VALUE")
    sub.add_parser("status")
    p_down = sub.add_parser("down")
    p_down.add_argument("--record")
    args = parser.parse_args()
    if args.command == "up":
        key_file_check()
        for item in args.env:
            name = item.split("=", 1)[0]
            if "=" not in item or name not in ALLOWED_EXTRA_ENV:
                raise SystemExit(f"--env に使える名前は {sorted(ALLOWED_EXTRA_ENV)} だけです: {item}")
            EXTRA_ENV.append(item)
        iso.up(args.commit, args.port, Path(args.worktree), args.record)
        connect_worker_outbound(args.record)
        return 0
    if args.command == "status":
        iso.status()
        return 0
    return iso.down(args.record)


if __name__ == "__main__":
    sys.exit(main())
