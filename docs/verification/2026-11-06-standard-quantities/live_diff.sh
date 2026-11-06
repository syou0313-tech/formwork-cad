#!/bin/bash
# 稼働の DB を読取で複製し、隔離環境で旧コードと新コードで再計算して部材別に比べる。稼働は読むだけ
S=/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/fix; O=$S/verify/item4; WT=/home/syou/worktrees/formwork-cad/fix-editing; M=/home/syou/Projects/formwork-cad
umask 077
IMG=$(docker inspect fwfix-backend --format '{{.Image}}')
docker exec formwork-db-dev pg_dump -U postgres -Fc formwork_dev > $O/live.dump; echo "dump exit=$? $(du -h $O/live.dump | cut -f1)"
docker exec fwfix-db psql -U postgres -q -c 'DROP DATABASE IF EXISTS formwork_copy' -c 'CREATE DATABASE formwork_copy'
docker exec -i fwfix-db pg_restore -U postgres -d formwork_copy --no-owner --no-privileges < $O/live.dump 2>&1 | tail -2 | cut -c1-120; rm -f $O/live.dump
Q() { docker exec fwfix-db psql -U postgres -d formwork_copy -At -c "$1"; }
OWNER=$(Q "select id from users where role::text='owner' and is_active and organization_id is not null order by email like '%example.com' desc limit 1")
ORG=$(Q "select organization_id from users where id='$OWNER'")
Q "update projects set organization_id='$ORG'" >/dev/null
Q "update background_tasks set status='FAILED' where status::text in ('PENDING','RUNNING')" >/dev/null
rm -rf $O/old; mkdir -p $O/old; git -C $M archive 2cb5a6f backend | tar -x -C $O/old
ENVV="-e DATABASE_URL=postgresql://postgres:fwfix_local_only@db:5432/formwork_copy -e REDIS_URL=redis://redis:6379/3 -e DEBUG=true -e JWT_SECRET_KEY=fwfix-local-only-signing-key-0123456789abcdef -e AI_PROVIDER=gemini -e ANTHROPIC_API_KEY= -e ANTHROPIC_API_KEY_EXPIRES_AT= -e GEMINI_API_KEY= -e PYTHONDONTWRITEBYTECODE=1"
run() { # $1=コードの場所 $2=出力
  docker rm -f fwfix-copy-backend fwfix-copy-celery >/dev/null 2>&1
  docker run -d --name fwfix-copy-backend --network fwfix_default -p 127.0.0.1:8823:8000 $ENVV -v $1:/app --entrypoint uvicorn $IMG src.main:app --host 0.0.0.0 --port 8000 >/dev/null
  docker run -d --name fwfix-copy-celery --network fwfix_default $ENVV -v $1:/app --entrypoint celery $IMG -A src.celery_app:celery_app worker --concurrency=2 --loglevel=warning >/dev/null
  for i in $(seq 1 60); do curl -fsS http://127.0.0.1:8823/api/health >/dev/null 2>&1 && break; sleep 2; done
  docker exec -i fwfix-copy-backend python - > $O/token.txt <<PY
from datetime import datetime, timedelta
from jose import jwt
from src.config import settings
print(jwt.encode({'sub':'$OWNER','org_id':'$ORG','role':'owner','exp':datetime.utcnow()+timedelta(hours=8),'type':'access'}, settings.JWT_SECRET_KEY, algorithm='HS256'))
PY
  python3 -I $O/live_diff.py $O/token.txt $2 2>&1 | tail -16 | cut -c1-100
  docker logs fwfix-copy-celery 2>&1 | grep -ciE 'traceback' | sed 's/^/worker の例外: /'
}
echo "== 旧コード（稼働と同じ 2cb5a6f）"; run $O/old/backend $O/live-old.json
echo "== 新コード（worktree）"; run $WT/backend $O/live-new.json
docker rm -f fwfix-copy-backend fwfix-copy-celery >/dev/null 2>&1; rm -f $O/token.txt; rm -rf $O/old
docker exec fwfix-db psql -U postgres -q -c 'DROP DATABASE IF EXISTS formwork_copy'
echo live-diff-finished; date +%T
