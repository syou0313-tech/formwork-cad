"""停止の検知の訓練（完成の条件 4・優先表 C10）。

`scripts/ngrok_url_check.sh`（cron が 15 分毎に `bash <このファイル>` で呼ぶ見張り）を、
公開環境に触れずに流し、知らせのファイルが実際に置かれ・直ったら消えることを確かめる。

隔離の仕方（公開中の formwork-*-dev・ngrok・公開 URL・本物の状態ファイルには触れない）:
  - HOME を使い捨ての場所にする（見張りの状態ファイル ~/.formwork-* は本物を読まず書かない）
  - 知らせの置き場は FORMWORK_ALERT_DIR（台本の試験用の設定）で使い捨ての場所にする
  - API と処理担当の入れ物は FORMWORK_BACKEND_CONTAINER / FORMWORK_WORKER_CONTAINER で、
    redis:7-alpine から作った使い捨ての入れ物（網なし・名前 formwork-drill-*）にする。
    API の入れ物の中に、応答を切り替えられる仮の `celery` を置く（本物の docker exec を通る）
  - 台本は ngrok の管理 API（localhost:4041）と公開 URL を固定で呼ぶので、PATH の先頭に
    curl の中継を置く: 管理 API の問い合わせは仮の答え（ファイル）を返し、
    https://formwork-drill-*.invalid は手元の仮のサーバ（127.0.0.1）へ書き換えて本物の curl に渡す
台本そのものは変えない（公開中の本体の main と同じ中身であることを sha256 で記録する）。

使い方: python3 stop_detection_drill.py   （結果は同じ場所の stop-detection-drill-result.json）
本物の知らせの置き場（Windows のダウンロードフォルダ）は、書けるかだけを確かめる
（訓練の名前の空のファイルを作ってすぐ消す。知らせのファイルは置かない）。
"""
from __future__ import annotations

import datetime
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPT = ROOT / "scripts" / "ngrok_url_check.sh"
LIVE_SCRIPT = Path.home() / "Projects" / "formwork-cad" / "scripts" / "ngrok_url_check.sh"
REAL_ALERT_DIR = Path("/mnt/c/Users/syou/Downloads")
IMAGE = "redis:7-alpine"
OUT = HERE / "stop-detection-drill-result.json"

ALERT_DOWN = "【要対応】型枠CADが外から見えていません.txt"
ALERT_URL = "【要対応】型枠CADのURLが変わりました.txt"
ALERT_WORKER = "【要対応】型枠CADの取込と積算が止まっています.txt"

URL_A = "https://formwork-drill-a.invalid"
URL_B = "https://formwork-drill-b.invalid"


class Server:
    """画面（/）と /api/health に、決めた番号を返す仮の公開先。止めると接続できない（000）。"""

    def __init__(self) -> None:
        self.code = 200
        self.httpd: http.server.HTTPServer | None = None
        self.port = 0

    def start(self) -> None:
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(outer.code)
                self.end_headers()
                self.wfile.write(b"drill")

            def log_message(self, format, *args):  # noqa: A002
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", self.port), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


def sh(*args: str, check: bool = True, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, check=check, timeout=timeout)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="formwork-drill-"))
    home, alerts, shim = tmp / "home", tmp / "alerts", tmp / "bin"
    for d in (home, alerts, shim):
        d.mkdir()
    ngrok_answer = tmp / "ngrok-tunnels.json"
    tag = uuid.uuid4().hex[:8]
    api, worker = f"formwork-drill-api-{tag}", f"formwork-drill-worker-{tag}"
    assert not any(n.endswith("-dev") for n in (api, worker))
    server = Server()
    server.start()
    real_curl = shutil.which("curl")
    (shim / "curl").write_text(
        "#!/usr/bin/env bash\n"
        "# 訓練用の curl の中継（stop_detection_drill.py が作る）\n"
        'for a in "$@"; do case "$a" in *localhost:4041/api/tunnels*)\n'
        f'  [ -f "{ngrok_answer}" ] && cat "{ngrok_answer}"; exit 0;; esac; done\n'
        # 置き換えの型は変数で渡す（URL の / が ${a//型/置換} の区切りと読まれないように）
        f"from_a='{URL_A}'; from_b='{URL_B}'; to='http://127.0.0.1:{server.port}'\n"
        "args=()\n"
        'for a in "$@"; do\n'
        '  a="${a//"$from_a"/"$to"}"\n'
        '  a="${a//"$from_b"/"$to"}"\n'
        '  args+=("$a")\n'
        "done\n"
        f'exec {real_curl} "${{args[@]}}"\n'
    )
    (shim / "curl").chmod(0o755)

    env = dict(os.environ)
    env.update(
        HOME=str(home),
        PATH=f"{shim}:{env['PATH']}",
        FORMWORK_ALERT_DIR=str(alerts),
        FORMWORK_BACKEND_CONTAINER=api,
        FORMWORK_WORKER_CONTAINER=worker,
    )

    def tunnel(url: str | None) -> None:
        if url is None:
            ngrok_answer.unlink(missing_ok=True)
        else:
            ngrok_answer.write_text(json.dumps({"tunnels": [{"public_url": url}]}, separators=(",", ":")))

    def celery(reply: str) -> None:
        body = {
            "pong": 'echo "-> celery@drill: OK"; echo "        pong"; exit 0',
            "none": 'echo "Error: No nodes replied within time constraint" >&2; exit 69',
        }[reply]
        sh("docker", "exec", api, "sh", "-c",
           f"printf '#!/bin/sh\\n%s\\n' '{body}' > /usr/local/bin/celery && chmod +x /usr/local/bin/celery")

    def run() -> dict:
        p = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=180)
        files = {f.name: f.read_text() for f in alerts.iterdir()}
        st = {f.name: f.read_text().strip() for f in home.iterdir()}
        return {"exit": p.returncode, "stderr": p.stderr[-300:], "alerts": files, "state": st}

    checks: list[dict] = []

    def check(name: str, ok: bool, detail) -> None:
        checks.append({"項目": name, "合格": bool(ok), "中身": detail})
        print(("合格 " if ok else "不合格 ") + name, flush=True)

    started = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        for name in (api, worker):
            sh("docker", "run", "-d", "--name", name, "--network", "none",
               "--label", "formwork-drill=1", "--entrypoint", "sleep", IMAGE, "infinity")
        celery("pong")
        tunnel(URL_A)

        # 1. 平常: 知らせ 0・状態ファイルは URL だけ
        r = run()
        check("平常で知らせを置かない", r["exit"] == 0 and not r["alerts"]
              and r["state"] == {".formwork-ngrok-url": URL_A}, r)

        # 2. 処理担当が応答しない（API は動く）: 1 回目は置かず、2 回目で置く。直ったら消える
        celery("none")
        r1, r2 = run(), run()
        w = r2["alerts"].get(ALERT_WORKER, "")
        check("処理担当の無応答 1 回目は置かない", not r1["alerts"] and r1["state"].get(".formwork-worker-fail") == "1", r1)
        check("処理担当の無応答 2 回目で知らせを置く",
              list(r2["alerts"]) == [ALERT_WORKER] and worker in w and "2 回連続" in w
              and "状態 running" in w and "No nodes replied" in w, r2)
        celery("pong")
        r = run()
        check("処理担当が戻ると知らせと回数を消す", not r["alerts"] and ".formwork-worker-fail" not in r["state"], r)

        # 3. API と処理担当の入れ物が止まる（docker exec が失敗）: 状態 exited を知らせに書く
        sh("docker", "stop", "-t", "1", api, worker)
        run()
        r = run()
        w = r["alerts"].get(ALERT_WORKER, "")
        check("入れ物の停止 2 回目で知らせを置き、止まった状態を書く",
              ALERT_WORKER in r["alerts"] and "状態 exited" in w and w.count("状態 exited") == 2, r)
        sh("docker", "start", api, worker)
        r = run()
        check("入れ物が起きると知らせを消す", not r["alerts"], r)

        # 4. 公開 URL が 502（アプリが落ちている）
        server.code = 502
        r1, r2 = run(), run()
        d = r2["alerts"].get(ALERT_DOWN, "")
        check("公開 URL の 502 は 1 回目は置かない", not r1["alerts"] and r1["state"].get(".formwork-ngrok-fail") == "1", r1)
        check("公開 URL の 502 は 2 回目で知らせを置く",
              list(r2["alerts"]) == [ALERT_DOWN] and "HTTP 502" in d and URL_A in d and "up -d" in d, r2)
        server.code = 200
        r = run()
        check("公開 URL が戻ると知らせと回数を消す", not r["alerts"] and ".formwork-ngrok-fail" not in r["state"], r)

        # 5. 中継（ngrok）ごと無い: 管理 API が答えず、覚えた URL へ接続できない（000）
        tunnel(None)
        server.stop()
        run()
        r = run()
        d = r["alerts"].get(ALERT_DOWN, "")
        check("中継が無い時は覚えた URL を叩き、2 回目で 000 を知らせる",
              ALERT_DOWN in r["alerts"] and "HTTP 000" in d and URL_A in d, r)
        server.start()
        tunnel(URL_A)
        r = run()
        check("中継が戻ると知らせを消す", not r["alerts"], r)

        # 6. URL が変わる（固定ドメインの指定が外れた）: 1 回で置き、新しい URL を覚える
        tunnel(URL_B)
        r = run()
        u = r["alerts"].get(ALERT_URL, "")
        check("URL が変わると 1 回で知らせを置く",
              ALERT_URL in r["alerts"] and URL_A in u and URL_B in u
              and r["state"].get(".formwork-ngrok-url") == URL_B, r)
    finally:
        server.stop()
        for name in (api, worker):
            sh("docker", "rm", "-f", name, check=False)
        left = sh("docker", "ps", "-a", "--filter", "label=formwork-drill=1", "--format", "{{.Names}}", check=False).stdout.split()
        shutil.rmtree(tmp, ignore_errors=True)

    # 本物の置き場に書けるか（知らせのファイルは置かない）
    probe = REAL_ALERT_DIR / f".formwork-drill-probe-{tag}"
    try:
        probe.write_text("")
        writable = probe.exists()
    except OSError as e:
        writable = f"書けない: {e}"
    finally:
        probe.unlink(missing_ok=True)
    check("本物の知らせの置き場（Windows のダウンロード）に書ける", writable is True, str(REAL_ALERT_DIR))
    check("訓練の入れ物が残っていない", left == [], left)

    result = {
        "開始": started,
        "終了": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "台本": str(SCRIPT.relative_to(ROOT)),
        "台本の sha256": sha(SCRIPT),
        "公開中の本体の台本と同じ": LIVE_SCRIPT.exists() and sha(LIVE_SCRIPT) == sha(SCRIPT),
        "合格": sum(c["合格"] for c in checks),
        "項目": len(checks),
        "確かめ": checks,
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print(f"{result['合格']}/{result['項目']} 合格 → {OUT.name}")
    return 0 if result["合格"] == result["項目"] else 1


if __name__ == "__main__":
    sys.exit(main())
