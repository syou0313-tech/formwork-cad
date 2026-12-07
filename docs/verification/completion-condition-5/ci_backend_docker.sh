#!/bin/bash
# CI（.github/workflows/ci.yml の backend-test）と同じ手順を使い捨ての DB・Redis で流す。
# 使い方: bash ci_backend.sh <作業ツリー> <ラベル>   出力: .claude/autorun-local/logs/ci-<ラベル>.log
set -u
WT="$1"; L="$2"; N="fwci-$L"; LOG=/home/dan1/formwork-local/formwork-cad-20261207-1005/.claude/autorun-local/logs/ci-$L.log
IMG=formwork-local-backend:latest
cleanup(){ docker rm -f $N-db $N-redis >/dev/null 2>&1; docker network rm $N >/dev/null 2>&1; }
cleanup; trap cleanup EXIT
docker network create --internal $N >/dev/null
docker run -d --name $N-db --network $N -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=formwork_ci postgis/postgis:17-3.5 >/dev/null
docker run -d --name $N-redis --network $N redis:7-alpine >/dev/null
for i in $(seq 60); do docker exec $N-db pg_isready -U postgres -d formwork_ci >/dev/null 2>&1 && break; sleep 2; done
sleep 3
docker run --rm --network $N -v "$WT:/repo" -w /repo/backend \
  -e DATABASE_URL=postgresql+asyncpg://postgres:postgres@$N-db:5432/formwork_ci \
  -e REDIS_URL=redis://$N-redis:6379/0 -e JWT_SECRET_KEY=test-secret-key-for-ci-only -e DEBUG=true -e GEMINI_API_KEY= \
  -e ANTHROPIC_API_KEY= -e PYTHONDONTWRITEBYTECODE=1 --entrypoint "" $IMG sh -c "
set -e
alembic upgrade head 2>&1 | tail -3
python - <<'PY'
import psycopg2
c=psycopg2.connect(host='$N-db',user='postgres',password='postgres',dbname='formwork_ci'); c.autocommit=True
c.cursor().execute('CREATE DATABASE formwork_test_ci'); c.close(); print('fixture db created')
PY
python -m pytest -p no:cacheprovider tests/ -v --tb=short -x
" > "$LOG" 2>&1
echo "exit=$?" >> "$LOG"
