"""案内のチャットの、手元の確認用の橋渡し。

提供元と同じ形（POST /v1/messages・逐次の応答）で受け、手元の Claude の命令（契約の枠・道具なし・設定なし）に
答えさせて、その応答をそのまま流す。提供元の残高に頼らずに、手元のデモで案内のチャットを動かすための物。
公開環境では使わない（契約の枠は手元の利用者の物。鍵は受け取らない・記録しない）。

使い方: python3 support_chat_local_bridge.py <待ち受ける IP> <番号> [モデル]
        backend 側は SUPPORT_CHAT_UPSTREAM_URL=http://<IP>:<番号>/v1/messages
"""
import json
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = sys.argv[3] if len(sys.argv) > 3 else "haiku"
FORWARD = {"message_start", "content_block_delta", "message_delta"}
WORK = Path(tempfile.mkdtemp(prefix="support-chat-bridge-"))


def prompt_of(messages):
    turns = [(m["role"], m["content"] if isinstance(m["content"], str) else
              "".join(b.get("text", "") for b in m["content"])) for m in messages]
    if len(turns) == 1:
        return turns[0][1]
    past = "\n".join(f'{"利用者" if role == "user" else "案内役"}: {text}' for role, text in turns[:-1])
    return f"これまでの会話:\n{past}\n\n利用者の今の質問:\n{turns[-1][1]}"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/messages":
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        system = "\n\n".join(block["text"] for block in body.get("system") or [])
        system_file = WORK / f"system-{id(self)}.txt"
        system_file.write_text(system, encoding="utf-8")
        command = ["claude", "-p", "--model", MODEL, "--system-prompt-file", str(system_file), "--tools", "",
                   "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                   "--disable-slash-commands", "--effort", "low", "--output-format", "stream-json",
                   "--include-partial-messages", "--verbose"]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        sent = False
        try:
            run = subprocess.Popen(command, cwd=WORK, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
            run.stdin.write(prompt_of(body["messages"]))
            run.stdin.close()
            for line in run.stdout:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                event = row.get("event") if row.get("type") == "stream_event" else None
                if event and event.get("type") in FORWARD:
                    if event["type"] == "content_block_delta" and event["delta"].get("type") != "text_delta":
                        continue
                    self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode())
                    self.wfile.flush()
                    sent = True
            run.wait(timeout=10)
        except Exception as exc:  # 橋渡しの失敗は、提供元の失敗と同じ形で返す
            print("bridge failure:", type(exc).__name__, flush=True)
        finally:
            system_file.unlink(missing_ok=True)
        if not sent:
            self.wfile.write(b'data: {"type": "error"}\n\n')
        print("answered" if sent else "no answer", flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer((sys.argv[1], int(sys.argv[2])), Handler).serve_forever()
