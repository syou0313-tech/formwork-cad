"""Generate and verify the local JWT signing key without displaying it."""

import argparse
import hashlib
import hmac
import os
import re
import secrets
import stat
import subprocess
import tempfile
from pathlib import Path

KEY_FILE = Path("backend/.env.jwt.local")
SERVICES = ("backend", "celery-worker")
DIGEST_PROBE = """
import hashlib
from src.config import settings, _check_jwt_secret_key

if _check_jwt_secret_key(settings) is not None:
    raise SystemExit(1)
print(hashlib.sha256(settings.JWT_SECRET_KEY.encode()).hexdigest())
"""


def generate(path):
    # Publish the complete file atomically, and fail if any entry already exists.
    with tempfile.NamedTemporaryFile(dir=path.parent) as pending:
        os.fchmod(pending.fileno(), 0o600)
        pending.write(f"JWT_SECRET_KEY={secrets.token_hex(32)}\n".encode("ascii"))
        pending.flush()
        os.fsync(pending.fileno())
        os.link(pending.name, path)


def read_key(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
            raise ValueError
        content = handle.read(256)
    match = re.fullmatch(rb"JWT_SECRET_KEY=([0-9a-f]{64})\n", content)
    if match is None:
        raise ValueError
    return match[1].decode("ascii")


def verify(compose, key):
    expected = hashlib.sha256(key.encode("ascii")).hexdigest().encode("ascii")
    for service in SERVICES:
        result = subprocess.run(
            [*compose, "exec", "-T", service, "python", "-c", DIGEST_PROBE],
            capture_output=True, timeout=30,
        )
        if result.returncode or not hmac.compare_digest(result.stdout.strip(), expected):
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "verify"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--project", default="formwork-cad")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        if args.action == "generate":
            generate(root / KEY_FILE)
            print("署名鍵ファイルを作成しました（権限 600）。")
        else:
            compose = ["docker", "compose", "--project-directory", str(root), "-p", args.project,
                       "-f", str(root / "docker-compose.dev.yml")]
            if not verify(compose, read_key(root / KEY_FILE)):
                raise ValueError
            print("API と処理担当の署名鍵がファイルと一致しました。")
    except FileExistsError:
        print("署名鍵ファイルが既にあります。既存ファイルを保持しました。")
        return 1
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print("署名鍵ファイルの作成または照合に失敗しました。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
