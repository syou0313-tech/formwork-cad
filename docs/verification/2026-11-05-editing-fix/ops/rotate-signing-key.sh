#!/usr/bin/env bash
# 稼働の署名鍵を交換する（計画 A-1。翔さんが手元で実行する）。鍵の値は表示しない。
# 何度実行しても安全: 既に既定値でなければ何もせず止まる。
set -euo pipefail
cd /home/syou/Projects/formwork-cad
COMPOSE="docker compose -f docker-compose.dev.yml"
Q() { docker exec formwork-db-dev psql -U postgres -d formwork_dev -At -c "$1"; }

echo "== 実施前の確認 =="
ACTIVE=$(Q "select count(*) from background_tasks where status::text in ('PENDING','RUNNING')")
echo "実行中タスク: $ACTIVE"
if [ "$ACTIVE" != "0" ]; then echo "実行中のタスクがあるので止めます"; exit 1; fi
WORKER=$(docker exec formwork-celery-dev celery -A src.celery_app:celery_app inspect active 2>/dev/null | grep -c "empty" || true)
echo "worker の空き確認（empty の数）: $WORKER"
if [ "$WORKER" = "0" ]; then echo "worker が処理中か応答がないので止めます"; exit 1; fi
A0=$(Q "select version_num from alembic_version")

echo "== 鍵の置き換え =="
python3 - <<'EOF'
import os, re, secrets, tempfile, sys
p = 'backend/.env'
s = open(p, encoding='utf-8').read()
m = re.findall(r'(?m)^JWT_SECRET_KEY=(.*)$', s)
if len(m) != 1:
    sys.exit(f'JWT_SECRET_KEY の行が 1 件ではありません: {len(m)}')
default = re.search(r'DEFAULT_JWT_SECRET_KEY\s*=\s*"([^"]+)"', open('backend/src/config.py', encoding='utf-8').read()).group(1)
if m[0].strip().strip('"\'') != default:
    sys.exit('既に既定値ではありません（交換済みと判断して止めます）')
new = secrets.token_hex(32)
s2 = re.sub(r'(?m)^JWT_SECRET_KEY=.*$', 'JWT_SECRET_KEY=' + new, s)
fd, tmp = tempfile.mkstemp(dir='backend', prefix='.env.tmp')
with os.fdopen(fd, 'w', encoding='utf-8') as f:
    f.write(s2)
os.chmod(tmp, 0o600)
os.replace(tmp, p)
os.chmod('.env', 0o600)
print('置き換え 1 件')
EOF
stat -c '%a %n' .env backend/.env backend/.env.anthropic

echo "== backend と worker の再起動（ngrok は再起動しない）=="
$COMPOSE restart backend celery-worker 2>&1 | tail -4
for i in $(seq 1 40); do
  S=$(docker inspect -f '{{.State.Health.Status}}' formwork-backend-dev)
  [ "$S" = "healthy" ] && break
  sleep 3
done
echo "backend: $S"

echo "== 確認 =="
curl -s -m 5 -w ' http=%{http_code}\n' http://localhost:8800/api/health
A1=$(Q "select version_num from alembic_version")
[ "$A0" = "$A1" ] && echo "alembic 不変: $A1" || echo "alembic が変わりました: $A0 -> $A1"
docker exec -i formwork-backend-dev python - <<'EOF' 2>&1 | tail -3
from datetime import datetime, timedelta
from jose import jwt
from src.config import settings, DEFAULT_JWT_SECRET_KEY as K
from src.core.security import verify_token
print('backend: 既定鍵と一致 =', settings.JWT_SECRET_KEY == K, '/ 長さ', len(settings.JWT_SECRET_KEY))
t = jwt.encode({'sub': '00000000-0000-0000-0000-000000000001', 'org_id': '00000000-0000-0000-0000-000000000001', 'role': 'owner', 'exp': datetime.utcnow() + timedelta(days=1), 'type': 'access'}, K, algorithm='HS256')
print('既定鍵で作ったトークンの検証結果 =', verify_token(t))
EOF
docker exec -i formwork-celery-dev python - <<'EOF' 2>&1 | tail -1
from src.config import settings, DEFAULT_JWT_SECRET_KEY as K
print('worker: 既定鍵と一致 =', settings.JWT_SECRET_KEY == K)
EOF
timeout 30 docker exec formwork-celery-dev celery -A src.celery_app:celery_app inspect ping 2>/dev/null | tail -1
docker ps --format '{{.Names}} {{.Status}}' | grep -E '^formwork-' | sort
date '+%F %T %Z 完了'
