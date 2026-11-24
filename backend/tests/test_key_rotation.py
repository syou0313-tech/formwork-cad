"""鍵の分離・署名失効・保存値の交換。既存の試験用定数だけを使う。"""
import base64
import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

from cryptography.fernet import Fernet
import psycopg2
from pydantic import ValidationError
import pytest

from src.config import DEFAULT_JWT_SECRET_KEY, Settings, settings
from src.core import crypto
from tests.test_ai_config import GOOD_PRODUCTION_VALUES, _compose_service_block

# 運用に使う鍵を作らない。旧既定値と、既存の本番設定試験のダミーを再利用する。
OLD = DEFAULT_JWT_SECRET_KEY
NEW = GOOD_PRODUCTION_VALUES["JWT_SECRET_KEY"]


def reference_cipher(material):
    """移行前の保存形式を製品の導出関数に頼らず再現する。"""
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest()))


def test_explicit_encryption_key_survives_signing_key_change(monkeypatch):
    values = SimpleNamespace(JWT_SECRET_KEY=OLD, SECRET_ENCRYPTION_KEY=OLD)
    monkeypatch.setattr(crypto, "settings", values)
    saved = reference_cipher(OLD).encrypt(b"saved setting").decode()
    values.JWT_SECRET_KEY = NEW
    assert crypto.decrypt_secret(saved) == "saved setting"
    assert reference_cipher(OLD).decrypt(crypto.encrypt_secret("next setting").encode()) == b"next setting"


def test_unset_encryption_key_keeps_legacy_format(monkeypatch):
    values = Settings(_env_file=None, DEBUG=True, JWT_SECRET_KEY=OLD,
                      SECRET_ENCRYPTION_KEY="")
    monkeypatch.setattr(crypto, "settings", values)
    saved = reference_cipher(OLD).encrypt(b"legacy setting").decode()
    assert crypto.decrypt_secret(saved) == "legacy setting"
    assert reference_cipher(OLD).decrypt(crypto.encrypt_secret("next setting").encode()) == b"next setting"
    # 既存値を暗号用設定に固定してから署名を替える。途中のどの段でも読める。
    values.SECRET_ENCRYPTION_KEY = OLD
    assert crypto.decrypt_secret(saved) == "legacy setting"
    values.JWT_SECRET_KEY = NEW
    assert crypto.decrypt_secret(saved) == "legacy setting"


def test_explicit_encryption_key_does_not_try_signing_key(monkeypatch):
    monkeypatch.setattr(crypto, "settings",
                        SimpleNamespace(JWT_SECRET_KEY=OLD, SECRET_ENCRYPTION_KEY=NEW))
    saved = reference_cipher(OLD).encrypt(b"old setting").decode()
    assert crypto.decrypt_secret(saved) is None
    assert reference_cipher(NEW).decrypt(crypto.encrypt_secret("new setting").encode()) == b"new setting"


def test_encryption_setting_reads_environment_and_can_be_unset(monkeypatch):
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", NEW)
    configured = Settings(_env_file=None, **GOOD_PRODUCTION_VALUES)
    assert bool(configured.SECRET_ENCRYPTION_KEY == NEW)
    monkeypatch.delenv("SECRET_ENCRYPTION_KEY")
    assert Settings(_env_file=None, **GOOD_PRODUCTION_VALUES).SECRET_ENCRYPTION_KEY == ""


def test_optional_key_file_is_only_given_to_api_and_worker():
    root = Path("/repo") if Path("/repo/docker-compose.dev.yml").exists() else Path(__file__).parents[2]
    body = (root / "docker-compose.dev.yml").read_text()
    for service in ["backend", "celery-worker"]:
        block = _compose_service_block(body, service)
        assert "- path: ./backend/.env.keys.local\n        required: false" in block
    assert body.count("./backend/.env.keys.local") == 2
    assert ".env.*.local" in (root / ".gitignore").read_text()
    assert ".env.*" in (root / "backend/.dockerignore").read_text()


@pytest.mark.parametrize("bad", [" ", "short", OLD, "dev-secret-key" + "x" * 64])
def test_production_rejects_weak_explicit_encryption_key_without_values(bad):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, **GOOD_PRODUCTION_VALUES, SECRET_ENCRYPTION_KEY=bad)
    message = str(error.value)
    assert "SECRET_ENCRYPTION_KEY" in message
    assert "input_value=" not in message
    assert "short" not in message and OLD not in message


@pytest.mark.parametrize("debug", [True, False])
async def test_signing_rotation_rejects_access_and_refresh_then_allows_login(
    real_client, test_user, monkeypatch, debug,
):
    # HTTPS cookie jar でも、APIの実際の401が画面の既存の更新→誘導経路へ届く。
    real_client.base_url = "https://test"
    monkeypatch.setattr(settings, "DEBUG", debug)
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", OLD)
    response = await real_client.post("/api/auth/login", json={
        "email": test_user.email, "password": "password123",
    })
    assert response.status_code == 200
    previous = dict(response.cookies)
    assert (await real_client.get("/api/auth/me")).status_code == 200
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", NEW)
    for path in ["/api/auth/me", "/api/projects"]:
        denied = await real_client.get(path)
        assert denied.status_code == 401
        assert denied.json()["error"]["code"] == "UNAUTHORIZED"
        assert denied.headers["www-authenticate"] == "Bearer"
    refresh = await real_client.post("/api/auth/refresh")
    assert refresh.status_code == 401
    assert refresh.json()["error"]["code"] == "UNAUTHORIZED"
    assert not refresh.cookies
    login = await real_client.post("/api/auth/login", json={
        "email": test_user.email, "password": "password123",
    })
    assert login.status_code == 200
    assert (await real_client.get("/api/auth/me")).status_code == 200
    assert (await real_client.post("/api/auth/refresh")).status_code == 200
    real_client.cookies.clear()
    real_client.cookies.update(previous)
    assert (await real_client.get("/api/auth/me")).status_code == 401
    assert (await real_client.post("/api/auth/refresh")).status_code == 401


@pytest.fixture
def rotation_db(async_db_engine, test_organization, other_organization, monkeypatch):
    url = async_db_engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    monkeypatch.setenv("ROTATION_DATABASE_URL", url)
    monkeypatch.setenv("ROTATION_OLD_KEY", OLD)
    monkeypatch.setenv("ROTATION_NEW_KEY", NEW)
    # 交換の道具はアプリの .env や DEBUG の設定を読まない。
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", OLD)
    connection = psycopg2.connect(url)
    rows = [
        (str(test_organization.id), "gemini_api_key", b"provider sample", OLD),
        (str(test_organization.id), "gemini_model_pro", b"model sample", OLD),
        (str(other_organization.id), "anthropic_api_key", b"", NEW),
        (str(other_organization.id), "anthropic_model_pro", "日本語の設定".encode(), OLD),
    ]
    with connection, connection.cursor() as cursor:
        for org, key, value, material in rows:
            cursor.execute(
                "INSERT INTO organization_settings (organization_id, key, value_encrypted) VALUES (%s,%s,%s)",
                (org, key, reference_cipher(material).encrypt(value).decode()),
            )
    yield connection, rows
    connection.close()


def snapshot(connection):
    with connection, connection.cursor() as cursor:
        cursor.execute("SELECT organization_id::text, key, value_encrypted, updated_at, updated_by "
                       "FROM organization_settings ORDER BY organization_id, key")
        return cursor.fetchall()


def cli(*arguments, wrapper=False):
    command = [sys.executable, "-m", "src.core.key_rotation", *arguments]
    if wrapper:
        root = Path("/repo") if Path("/repo/scripts/rotate_encryption_key.sh").exists() else Path(__file__).parents[2]
        command = ["bash", str(root / "scripts/rotate_encryption_key.sh"), *arguments]
    result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    assert "Traceback" not in result.stderr
    # 鍵も接続先も、成功・失敗どちらでも出さない。
    for private in [OLD, NEW, os.environ.get("ROTATION_DATABASE_URL", "")]:
        if private:
            assert private not in result.stdout + result.stderr
    return result.returncode, json.loads(result.stdout)


def test_rotation_dry_run_apply_repeat_and_rollback(rotation_db):
    connection, rows = rotation_db
    before = snapshot(connection)
    code, report = cli(wrapper=True)
    assert code == 0
    assert report == dict(mode="dry-run", total=4, source_count=3, target_count=1,
                          changed=0, verified=4, committed=False)
    assert snapshot(connection) == before
    code, report = cli("--apply", "--expected-count", "4")
    assert code == 0 and report["changed"] == 3 and report["committed"] is True
    after = snapshot(connection)
    expected = {(org, key): value for org, key, value, _ in rows}
    for org, key, encrypted, *_ in after:
        assert reference_cipher(NEW).decrypt(encrypted.encode()) == expected[(org, key)]
    assert [r[:2] + r[3:] for r in after] == [r[:2] + r[3:] for r in before]
    # 既に新鍵の行は再暗号化しない（暗号文も不変）。
    code, report = cli("--apply", "--expected-count", "4")
    assert code == 0 and report["changed"] == 0 and report["target_count"] == 4
    assert snapshot(connection) == after
    code, report = cli("--rollback")
    assert code == 0 and report["source_count"] == 4 and report["committed"] is False
    assert snapshot(connection) == after
    code, report = cli("--rollback", "--apply", "--expected-count", "4")
    assert code == 0 and report["changed"] == 4
    for org, key, encrypted, *_ in snapshot(connection):
        assert reference_cipher(OLD).decrypt(encrypted.encode()) == expected[(org, key)]


@pytest.mark.parametrize("args,reason", [
    (["--apply"], "expected_count_required"),
    (["--apply", "--expected-count", "3"], "count_mismatch"),
    (["--expected-count", "5"], "count_mismatch"),
    (["--expected-count", "-1"], "invalid_arguments"),
])
def test_rotation_requires_matching_count(rotation_db, args, reason):
    connection, _ = rotation_db
    before = snapshot(connection)
    code, report = cli(*args)
    assert code != 0 and report["error"] == reason
    assert snapshot(connection) == before


@pytest.mark.parametrize("variable", ["ROTATION_DATABASE_URL", "ROTATION_OLD_KEY", "ROTATION_NEW_KEY"])
def test_rotation_missing_environment_fails_without_values(rotation_db, monkeypatch, variable):
    connection, _ = rotation_db
    before = snapshot(connection)
    monkeypatch.delenv(variable)
    code, report = cli("--apply", "--expected-count", "4")
    assert code != 0 and report["error"] == "missing_environment"
    assert snapshot(connection) == before


@pytest.mark.parametrize("replacement", [OLD, " ", "short"])
def test_rotation_rejects_weak_new_key(rotation_db, monkeypatch, replacement):
    connection, _ = rotation_db
    before = snapshot(connection)
    monkeypatch.setenv("ROTATION_NEW_KEY", replacement)
    code, report = cli("--apply", "--expected-count", "4")
    assert code != 0
    assert snapshot(connection) == before


def test_rotation_rejects_same_keys(rotation_db, monkeypatch):
    monkeypatch.setenv("ROTATION_OLD_KEY", NEW)
    code, report = cli("--apply", "--expected-count", "4")
    assert code != 0 and report["error"] == "same_keys"


def test_unreadable_row_prevents_any_write(rotation_db):
    connection, rows = rotation_db
    with connection, connection.cursor() as cursor:
        cursor.execute("UPDATE organization_settings SET value_encrypted=%s WHERE organization_id=%s AND key=%s",
                       ("broken ciphertext", rows[-1][0], rows[-1][1]))
    before = snapshot(connection)
    for args in [[], ["--apply", "--expected-count", "4"]]:
        code, report = cli(*args)
        assert code != 0 and report["error"] == "unreadable_rows" and report["invalid"] == 1
        assert snapshot(connection) == before


def test_killed_process_rolls_back_and_retry_does_not_double_encrypt(rotation_db, tmp_path):
    connection, _ = rotation_db
    before = snapshot(connection)
    marker = tmp_path / "first-write"
    child = r'''
import os, sys, time
from pathlib import Path
import psycopg2
from psycopg2.extensions import cursor
from src.core.key_rotation import main
connect = psycopg2.connect
class PauseAfterWrite(cursor):
    def execute(self, query, vars=None):
        result = super().execute(query, vars)
        if query.strip().startswith("UPDATE organization_settings"):
            Path(os.environ["ROTATION_TEST_MARKER"]).touch()
            time.sleep(30)
        return result
def pause_connect(*args, **kwargs):
    kwargs["cursor_factory"] = PauseAfterWrite
    return connect(*args, **kwargs)
psycopg2.connect = pause_connect
sys.argv = ["rotate", "--apply", "--expected-count", "4"]
raise SystemExit(main())
'''
    process = subprocess.Popen([sys.executable, "-c", child], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE,
                               env={**os.environ, "ROTATION_TEST_MARKER": str(marker)})
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists(), "隔離DBで最初の書込みに到達しなかった"
        process.kill()
        process.communicate(timeout=10)
        assert process.returncode < 0
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=10)
    assert snapshot(connection) == before
    code, report = cli("--apply", "--expected-count", "4")
    assert code == 0 and report["changed"] == 3
    after = snapshot(connection)
    assert cli("--apply", "--expected-count", "4")[1]["changed"] == 0
    assert snapshot(connection) == after


def test_rotation_cannot_run_through_concurrent_write_lock(rotation_db):
    connection, _ = rotation_db
    before = snapshot(connection)
    try:
        with connection.cursor() as cursor:
            cursor.execute("LOCK TABLE organization_settings IN ROW EXCLUSIVE MODE")
        code, report = cli("--apply", "--expected-count", "4")
        assert code != 0 and report["error"] == "database_error"
    finally:
        connection.rollback()
    assert snapshot(connection) == before


def test_rotation_reads_back_and_rolls_back_if_database_ignores_write(rotation_db):
    connection, _ = rotation_db
    before = snapshot(connection)
    module = importlib.import_module("src.core.key_rotation")
    from psycopg2.extensions import cursor

    class IgnoreWrite(cursor):
        def execute(self, query, vars=None):
            if query.strip().startswith("UPDATE organization_settings"):
                # 同じ件数だけを返す、実際には更新しないDB応答を模す。
                query = "SELECT 1 FROM organization_settings WHERE organization_id=%s AND key=%s"
                vars = vars[1:3]
            return super().execute(query, vars)

    connection.cursor_factory = IgnoreWrite
    with pytest.raises(module.RotationError):
        module.rotate(connection, OLD, NEW, apply=True, expected_count=4)
    connection.cursor_factory = None
    assert snapshot(connection) == before
