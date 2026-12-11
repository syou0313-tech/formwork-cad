"""create_initial_admin を疑似端末で動かし、組織名・メール・パスワードを流し込む。
パスワードは環境変数 ADMIN_PASSWORD から受け取り、画面にも記録にも出さない。"""
import os, pty, sys, time
cmd = sys.argv[1:]
org, email, pw = os.environ["ADMIN_ORG"], os.environ["ADMIN_EMAIL"], os.environ["ADMIN_PASSWORD"]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(cmd[0], cmd)
buf = b""
answers = [("組織名".encode(), org), ("メールアドレス".encode(), email),
           ("もう一度".encode(), pw), ("パスワード".encode(), pw)]
sent = set()
deadline = time.time() + 120
while time.time() < deadline:
    try:
        chunk = os.read(fd, 4096)
    except OSError:
        break
    if not chunk:
        break
    buf += chunk
    tail = buf.split(b"\n")[-1]
    for key, val in answers:
        if key in tail and key not in sent:
            if key == "パスワード".encode() and "もう一度".encode() in tail:
                continue
            os.write(fd, (val + "\r").encode()); sent.add(key); break
_, status = os.waitpid(pid, 0)
out = buf.decode(errors="replace").replace(pw, "***")
print(out[-600:])
sys.exit(os.waitstatus_to_exitcode(status))
