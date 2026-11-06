#!/usr/bin/env bash
# 稼働の AI キーを反映する（計画 A-3）。キーの値は表示しない。
# 前提: 翔さんが backend/.env.anthropic の 2 行（ANTHROPIC_API_KEY と ANTHROPIC_API_KEY_EXPIRES_AT）を書き換えた後に実行する。
#   --check を付けると、キーの確認までで止まり、稼働には何も触らない。
# キーが使えない時と実行中のタスクがある時は、コンテナに触る前に止まる。
set -euo pipefail
cd /home/syou/Projects/formwork-cad
COMPOSE="docker compose -f docker-compose.dev.yml"
CHECK_ONLY="${1:-}"
Q() { docker exec formwork-db-dev psql -U postgres -d formwork_dev -At -c "$1"; }

echo "== キーの確認（値は表示しません）=="
python3 - <<'EOF'
import datetime, json, os, re, sys, tempfile, urllib.error, urllib.request

path = 'backend/.env.anthropic'
raw = open(path, 'rb').read()
# Windows のメモ帳で保存すると先頭の印と行末の CR が付く。キーの末尾に CR が残ると認証に失敗する
text = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
if text.encode() != raw:
    fd, tmp = tempfile.mkstemp(dir='backend', prefix='.env.anthropic.tmp')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    print('行末の形式を直しました（値は変えていません）')
os.chmod(path, 0o600)

def one(name):
    found = re.findall(rf'(?m)^{name}=(.*)$', text)
    if len(found) != 1:
        sys.exit(f'{name} の行が 1 件ではありません（{len(found)} 件）')
    return found[0].strip().strip('"\'')

key = one('ANTHROPIC_API_KEY')
expires = one('ANTHROPIC_API_KEY_EXPIRES_AT')
if not key:
    sys.exit('ANTHROPIC_API_KEY が空です。書き換えてから実行してください')
if expires:
    try:
        when = datetime.datetime.fromisoformat(expires)
    except ValueError:
        sys.exit('ANTHROPIC_API_KEY_EXPIRES_AT の形式が読めません（例: 2027-02-06T15:00:00+09:00）')
    if when.tzinfo is None:
        sys.exit('ANTHROPIC_API_KEY_EXPIRES_AT に時差がありません（例: 2027-02-06T15:00:00+09:00）')
    left = when - datetime.datetime.now(datetime.timezone.utc)
    if left.total_seconds() <= 0:
        sys.exit(f'期限 {expires} は過ぎています。キーと期限を書き換えてから実行してください（何も変更していません）')
    print(f'期限 {expires}（残り {left.days} 日）')
else:
    print('期限は未設定です（期限切れの自動停止は働きません）')

req = urllib.request.Request('https://api.anthropic.com/v1/models?limit=100',
                             headers={'x-api-key': key, 'anthropic-version': '2023-06-01'})
try:
    with urllib.request.urlopen(req, timeout=20) as res:
        status, body = res.status, json.load(res)
except urllib.error.HTTPError as e:
    sys.exit(f'キーの確認に失敗しました（応答 {e.code}）。401 はキーが無効です。稼働には触っていません')
except urllib.error.URLError as e:
    sys.exit(f'Anthropic へ接続できません（{e.reason}）。稼働には触っていません')
ids = {m.get('id') for m in body.get('data', [])}
print(f'キーの確認: 応答 {status}')
for model in ('claude-fable-5-1', 'claude-sonnet-5-5'):
    print(f'  モデル {model}:', '利用可' if model in ids else '一覧に無い')
missing = [m for m in ('claude-fable-5-1', 'claude-sonnet-5-5') if m not in ids]
if missing:
    sys.exit('製品の既定モデルがこのキーで使えません。稼働には触っていません')
EOF
stat -c '%a %n' backend/.env.anthropic
if [ "$CHECK_ONLY" = "--check" ]; then echo "確認だけで終了します（稼働には触っていません）"; exit 0; fi

echo "== 実施前の確認 =="
ACTIVE=$(Q "select count(*) from background_tasks where status::text in ('PENDING','RUNNING')")
echo "実行中タスク: $ACTIVE"
if [ "$ACTIVE" != "0" ]; then echo "実行中のタスクがあるので止めます（何も変更していません）"; exit 1; fi
WORKER=$(docker exec formwork-celery-dev celery -A src.celery_app:celery_app inspect active 2>/dev/null | grep -c "empty" || true)
echo "worker の空き確認（empty の数）: $WORKER"
if [ "$WORKER" = "0" ]; then echo "worker が処理中か応答がないので止めます（何も変更していません）"; exit 1; fi
A0=$(Q "select version_num from alembic_version")
DEPS_NOW=$(docker exec formwork-backend-dev sh -c 'pip freeze 2>/dev/null | sha256sum' | cut -c1-16)
DEPS_NEW=$(docker run --rm --entrypoint sh formwork-cad-backend:latest -c 'pip freeze 2>/dev/null | sha256sum' | cut -c1-16)
echo "Python 依存 今: $DEPS_NOW 作り直し後: $DEPS_NEW"
if [ "$DEPS_NOW" != "$DEPS_NEW" ]; then echo "依存が一致しないので止めます（何も変更していません）"; exit 1; fi

echo "== backend を作り直す（環境変数の反映には作り直しが要る。ngrok と画面は触らない）=="
$COMPOSE up -d --no-deps backend 2>&1 | tail -2
S=unknown
for i in $(seq 1 40); do
  S=$(docker inspect -f '{{.State.Health.Status}}' formwork-backend-dev)
  [ "$S" = "healthy" ] && break
  sleep 3
done
echo "backend: $S"
if [ "$S" != "healthy" ]; then
  echo "backend が正常になりません。worker は作り直さず止めます。この出力を Claude に見せてください"
  docker logs --tail 20 formwork-backend-dev 2>&1 | cut -c1-200
  exit 1
fi
echo "== worker を作り直す =="
$COMPOSE up -d --no-deps celery-worker 2>&1 | tail -2
for i in $(seq 1 20); do
  timeout 20 docker exec formwork-celery-dev celery -A src.celery_app:celery_app inspect ping >/dev/null 2>&1 && break
  sleep 3
done

echo "== 確認 =="
curl -s -m 5 -w ' http=%{http_code}\n' http://localhost:8800/api/health
A1=$(Q "select version_num from alembic_version")
[ "$A0" = "$A1" ] && echo "alembic 不変: $A1" || echo "alembic が変わりました: $A0 -> $A1"
echo "Python 依存 作り直し後の実物: $(docker exec formwork-backend-dev sh -c 'pip freeze 2>/dev/null | sha256sum' | cut -c1-16) / worker $(docker exec formwork-celery-dev sh -c 'pip freeze 2>/dev/null | sha256sum' | cut -c1-16)"
for C in formwork-backend-dev formwork-celery-dev; do
  docker exec -i "$C" python - <<EOF 2>&1 | tail -1
from src.config import settings as s
print('$C: 提供元', s.AI_PROVIDER, '/ キーあり', bool(s.ANTHROPIC_API_KEY), '/ 期限', s.ANTHROPIC_API_KEY_EXPIRES_AT or '未設定')
EOF
done
timeout 30 docker exec formwork-celery-dev celery -A src.celery_app:celery_app inspect ping 2>/dev/null | tail -1
echo "== 合成図面で実呼び出し（実図面は送らない。DB は変えない。少額の API 利用が発生する）=="
docker exec formwork-backend-dev python scripts/verify_anthropic_connection.py 2>&1 | tail -1 | cut -c1-500
echo "実呼び出しの終了値: ${PIPESTATUS[0]}"
docker ps --format '{{.Names}} {{.Status}}' | grep -E '^formwork-' | sort
date '+%F %T %Z 完了'
