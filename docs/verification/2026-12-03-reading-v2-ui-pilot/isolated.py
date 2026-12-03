"""空の隔離環境と小さな合成図面を作る。接続先と試験用利用者は出力先でのみ保持する。"""

import argparse
from hashlib import sha256
import importlib.util
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from urllib import request
from http.cookiejar import CookieJar

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if len(HERE.parents) > 2 else HERE
FIRST = HERE.parent / "first-run"
IMAGE = "formwork-cad-backend:latest"
FRONTEND_PORT = 3888
SAFE_BYTES = 12 * 1024**3


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def windows(path):
    return subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()


def capacity():
    space = os.statvfs("/mnt/c")
    free = space.f_bavail * space.f_frsize
    print(f"C: free bytes = {free}", flush=True)
    if free < SAFE_BYTES:
        sys.exit("容量保護で停止しました。隔離環境と保存済みの確認記録を保持します。")


def private(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as stream:
        json.dump(data, stream, ensure_ascii=False)


def make_fixture(out):
    from reportlab.pdfgen.canvas import Canvas

    stream = BytesIO()
    pdf = Canvas(stream, pagesize=(360, 280), invariant=True)
    note = "C-PILOT 500 x 600 H=3000"
    pdf.drawString(64, 200, note)
    pdf.rect(65, 120, 50, 60)
    pdf.showPage()
    pdf.save()
    content = stream.getvalue()
    (out / "column.pdf").write_bytes(content)
    private(out / "answer.json", {
        "sha256": sha256(content).hexdigest(), "symbol": "C-PILOT", "source_text": note,
        "width_mm": 500, "depth_mm": 600, "height_mm": 3000, "x_mm": 250, "y_mm": 300,
        "bottom_mm": 0, "isolated": True,
    })


def main(out, resume=False):
    capacity()
    # 保管処理が参照する位置に、隔離した書き込み先をマウントする。
    (ROOT / "backend" / "uploads").mkdir(exist_ok=True)
    if not resume:
        out.mkdir(mode=0o700, parents=True)
        (out / "uploads").mkdir()
        (out / "standin-log").mkdir()
    compose_path = out / "compose.json"
    name_file = out / "project-name.txt"
    name = name_file.read_text().strip() if resume else "fwpilot-" + secrets.token_hex(3)
    if not name.startswith("fwpilot-") or len(name) != 14:
        raise ValueError("隔離環境の名前を確認してください")
    db_password = secrets.token_hex(16)
    environment = {
        "DATABASE_URL": f"postgresql://postgres:{db_password}@db:5432/formwork_pilot",
        "REDIS_URL": "redis://redis:6379/0", "DEBUG": "true", "MIGRATION_ENV": "development",
        "UPLOAD_DIR": "/app/uploads", "JWT_SECRET_KEY": secrets.token_hex(32),
        "AI_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "",
        "CORS_ORIGINS": f"http://localhost:{FRONTEND_PORT}", "SENTRY_DSN": "",
        "PYTHONPATH": "/standin:/app", "PYTHONDONTWRITEBYTECODE": "1",
        "HOME": "/tmp",
    }
    app = {
        "image": IMAGE, "pull_policy": "never", "read_only": True, "tmpfs": ["/tmp"],
        "user": f"{os.getuid()}:{os.getgid()}", "working_dir": "/app", "environment": environment,
        "volumes": [
            f"{ROOT / 'backend'}:/app:ro", f"{out / 'uploads'}:/app/uploads",
            f"{FIRST / 'standin'}:/standin:ro", f"{out / 'standin-log'}:/standin-log",
            f"{out}:/pilot:ro",
        ],
    }
    db = {
        "image": "postgis/postgis:17-3.5", "pull_policy": "never",
        "environment": {"POSTGRES_USER": "postgres", "POSTGRES_PASSWORD": db_password,
                        "POSTGRES_DB": "formwork_pilot"},
        "volumes": ["pilot-db:/var/lib/postgresql/data"],
    }
    redis = {"image": "redis:7-alpine", "pull_policy": "never", "command": ["redis-server", "--save", "", "--appendonly", "no"]}
    config = {"services": {"db": db, "redis": redis, "backend": app, "worker": {
        **app, "command": ["celery", "-A", "src.celery_app:celery_app", "worker", "--loglevel=INFO", "--concurrency=2"],
    }}, "volumes": {"pilot-db": {}}, "networks": {"default": {"internal": True}}}

    if resume:
        config = json.loads(compose_path.read_text())
        environment = config["services"]["backend"]["environment"]
        environment["UPLOAD_DIR"] = "/app/uploads"
        for service in ("backend", "worker"):
            volumes = config["services"][service]["volumes"]
            config["services"][service]["volumes"] = [
                entry.replace(":/pilot-uploads", ":/app/uploads") for entry in volumes
            ]

    def compose(*args, **kwargs):
        return run("docker", "compose", "-p", name, "-f", str(compose_path), *args, **kwargs)

    def wait_for(check, label):
        for _ in range(90):
            if check():
                return
            time.sleep(1)
        raise RuntimeError(label)

    def api_origin():
        container = compose("ps", "-q", "backend", capture_output=True, text=True).stdout.strip()
        address = subprocess.check_output(["docker", "inspect", "-f",
            "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", container], text=True).strip()
        return f"http://{address}:8000"

    def healthy(url):
        try:
            with request.urlopen(f"{url}/api/health", timeout=2) as response:
                return response.status == 200
        except OSError:
            return False

    def postgres_ready():
        return subprocess.run(
            ["docker", "compose", "-p", name, "-f", str(compose_path), "exec", "-T", "db",
             "pg_isready", "-h", "127.0.0.1"], capture_output=True,
        ).returncode == 0

    credentials = out / "credentials.json"
    if not resume:
        private(compose_path, config)
        name_file.write_text(name)
        compose("up", "-d", "db", "redis")

        wait_for(postgres_ready, "隔離データベースが起動しません")
        compose("exec", "-T", "db", "createdb", "-U", "postgres", "formwork_test_pilot")
        compose("exec", "-T", "db", "psql", "-U", "postgres", "-d", "formwork_test_pilot",
                "-qc", "CREATE EXTENSION IF NOT EXISTS postgis")
        compose("up", "-d", "--no-deps", "backend")
        url = api_origin()
        wait_for(lambda: healthy(url), "開発用の受付が起動しません")

        # 既存の通し試験と同じ、隔離データベース専用の利用者を用意する。
        spec = importlib.util.spec_from_file_location("first_run", FIRST / "run_first_run.py")
        first = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(first)
        email, password = f"pilot-{secrets.token_hex(4)}@example.invalid", secrets.token_urlsafe(18)
        compose("exec", "-T", "backend", "python", "-B", "-", input=first.USER_CODE.replace(
            "EMAIL_", json.dumps(email),
        ).replace("PASSWORD_", json.dumps(password)), text=True)
        private(credentials, {"email": email, "password": password})
    else:
        compose("start", "db", "redis")
        wait_for(postgres_ready, "保存済みの隔離データベースが起動しません")
        compose("start", "backend")
        url = api_origin()
        wait_for(lambda: healthy(url), "保存済みの隔離環境を確認できません")
        saved = json.loads(credentials.read_text())
        email, password = saved["email"], saved["password"]
    session = request.build_opener(request.HTTPCookieProcessor(CookieJar()))

    def post(path, values):
        req = request.Request(url + path, data=json.dumps(values).encode(), headers={"Content-Type": "application/json"})
        with session.open(req, timeout=15) as response:
            return json.load(response)

    post("/api/auth/login", {"email": email, "password": password})
    if resume:
        with session.open(url + "/api/projects", timeout=15) as response:
            projects = [p for p in json.load(response)["projects"] if p["name"] == "開発用の柱"]
        if len(projects) != 1:
            raise RuntimeError("保存済みの開発用案件を1件に特定できません")
        project = projects[0]
    else:
        project = post("/api/projects", {"name": "開発用の柱"})
    if not all((out / filename).is_file() for filename in ("column.pdf", "answer.json")):
        compose("exec", "-T", "backend", "python", "-B", "-", "/tmp", "--fixture-only",
                input=Path(__file__).read_text(), text=True)
        for filename in ("column.pdf", "answer.json"):
            data = compose("exec", "-T", "backend", "cat", f"/tmp/{filename}", capture_output=True).stdout
            (out / filename).write_bytes(data)
    foundation = out / "foundation-plan.pdf"
    if not foundation.is_file():
        with foundation.open("wb") as stream:
            run("docker", "run", "--rm", "--network", "none", "--pull", "never", "--entrypoint", "python",
                "-v", f"{FIRST}:/fixture:ro", IMAGE, "-B", "/fixture/make_pdf.py", stdout=stream)

    capacity()
    environment.update({"READING_V2_PILOT_PROJECT": project["id"], "READING_V2_PILOT_REPLY": "/pilot/answer.json"})
    config["services"]["worker"]["environment"].update(environment)
    private(compose_path, config)
    compose("up", "-d", "--no-deps", "backend", "worker")
    url = api_origin()
    wait_for(lambda: healthy(url), "開発用の受付の再起動に失敗しました")
    wait_for(lambda: b" ready." in compose("logs", "--tail", "40", "worker", capture_output=True).stdout,
             "隔離した処理担当が起動しません")
    (out / "api-origin.txt").write_text(url)
    origin = f"http://localhost:{FRONTEND_PORT}"
    common = {"origin": origin, "out": windows(out),
              "playwright": windows(ROOT / "frontend/node_modules/playwright-core/index.mjs")}
    private(out / "pilot.json", {**common, "email": email, "password": password, "project": project["id"],
                                 "pdf": windows(out / "column.pdf")})
    (out / "regression").mkdir(exist_ok=True)
    private(out / "regression.json", {
        **common, "out": windows(out / "regression"), "credentials": windows(credentials),
        "pdf": windows(out / "foundation-plan.pdf"), "fail_flag": windows(out / "standin-log/fail"),
        "playwright": windows(ROOT / "frontend/node_modules/playwright-core"),
    })
    print(f"隔離環境を起動しました（{name}）")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--fixture-only", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.fixture_only:
        make_fixture(args.out)
    else:
        main(args.out.resolve(), args.resume)
