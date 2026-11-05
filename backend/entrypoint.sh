#!/bin/bash
# formwork-cad backend entrypoint
#
# - 空DB 検出 → PostGIS 拡張有効化 + create_all + alembic stamp head
# - 非空DB → skip
# - 続いて alembic upgrade head（正規のマイグレーション）
# - exec で CMD を引数として起動（PID 1 を CMD に渡してシグナル伝播を保つ）
set -e

echo "[entrypoint] Checking DB state (bootstrap on empty DB)..."
python -m src.scripts.bootstrap_empty_db

echo "[entrypoint] Running Alembic migrations..."
alembic upgrade head

echo "[entrypoint] Migrations complete. Starting application..."
exec "$@"
