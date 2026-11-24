"""SQL の記録は DEBUG に連動せず、明示した SQL_ECHO だけで有効になる。"""
import json
import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("debug", [None, "true", "false"])
@pytest.mark.parametrize("sql_echo", [None, "false", "true"])
def test_sql_echo_settings_and_all_session_engines(debug, sql_echo, tmp_path):
    # 別プロセス・.env の無い場所で設定を読み、共有のエンジンやロガーを汚さない。
    from pathlib import Path

    env = dict(os.environ)
    for name, value in (("DEBUG", debug), ("SQL_ECHO", sql_echo)):
        env.pop(name, None)
        if value is not None:
            env[name] = value
    env.update(
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
        JWT_SECRET_KEY="sql-echo-test-only-" + "x" * 32,
        CORS_ORIGINS="https://example.invalid",
        # 本番設定の検査も通す。接続には試験環境の DATABASE_URL を使う。
        REDIS_URL="redis://unused-test-redis:6379/0",
        LOG_LEVEL="INFO",
    )
    result = subprocess.run(
        [sys.executable, "-c", '''
import asyncio
import json
from sqlalchemy import text
from src.config import settings
from src.core.logger import setup_logging
from src.db.session import engine, heavy_engine, background_engine

setup_logging()
engines = (engine, heavy_engine, background_engine)
async def main():
    for item in engines:
        try:
            async with item.connect() as connection:
                assert (await connection.execute(text("SELECT :probe"), {"probe": "sql-echo-probe"})).scalar_one() == "sql-echo-probe"
        finally:
            await item.dispose()
asyncio.run(main())
print(json.dumps({"debug": settings.DEBUG, "sql_echo": settings.SQL_ECHO,
                  "engines": [item.echo for item in engines]}))
'''],
        env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    state = json.loads(result.stdout.splitlines()[-1])
    expected = sql_echo == "true"
    assert state == {
        "debug": debug != "false", "sql_echo": expected, "engines": [expected] * 3,
    }
    log = "\n".join(result.stdout.splitlines()[:-1]) + result.stderr
    assert ("sqlalchemy.engine" in log) is expected
    assert ("sql-echo-probe" in log) is expected
