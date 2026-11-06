#!/usr/bin/env bash
# 第 4 項（数量を基準どおりにする）を稼働へ反映する（翔さんの承認の後に実行する）。
#   --check を付けると、実施前の確認だけで止まり、稼働には何も触らない。
# 順序: 確認 → 作業ツリーを早送り → backend と worker を再起動 → 画面を作り直す → 確認。
# 古い画面と新しい backend の組み合わせでも動く（PUT は残してある）。ngrok は再起動しないので公開 URL は変わらない。
set -euo pipefail
cd /home/syou/Projects/formwork-cad
COMPOSE="docker compose -f docker-compose.dev.yml"
TARGET=__TARGET__
CHECK_ONLY="${1:-}"
Q() { docker exec formwork-db-dev psql -U postgres -d formwork_dev -At -c "$1"; }

echo "== 実施前の確認 =="
OLD=$(git rev-parse HEAD)
echo "今の commit: $(git rev-parse --short HEAD) / 反映する commit: $(git rev-parse --short $TARGET) / branch: $(git rev-parse --abbrev-ref HEAD)"
git merge-base --is-ancestor HEAD "$TARGET" || { echo "早送りできないので止めます（何も変更していません）"; exit 1; }
DIRTY=$(git status --porcelain --untracked-files=no | wc -l)
[ "$DIRTY" = "0" ] || { echo "作業ツリーに未コミットの変更が $DIRTY 件あるので止めます（何も変更していません）"; git status --short --untracked-files=no | head; exit 1; }
if ! git diff --quiet HEAD "$TARGET" -- backend/alembic backend/requirements.txt backend/Dockerfile; then
  echo "スキーマか Python の依存に差があるので止めます（この手順の前提と違います。何も変更していません）"; exit 1
fi
echo "スキーマと Python の依存の差: なし"
ACTIVE=$(Q "select count(*) from background_tasks where status::text in ('PENDING','RUNNING')")
echo "実行中タスク: $ACTIVE"
[ "$ACTIVE" = "0" ] || { echo "実行中のタスクがあるので止めます（何も変更していません）"; exit 1; }
WORKER=$(docker exec formwork-celery-dev celery -A src.celery_app:celery_app inspect active 2>/dev/null | grep -c "empty" || true)
echo "worker の空き確認（empty の数）: $WORKER"
[ "$WORKER" != "0" ] || { echo "worker が処理中か応答がないので止めます（何も変更していません）"; exit 1; }
A0=$(Q "select version_num from alembic_version")
echo "alembic: $A0"
FRONT_IMAGE=$(docker inspect -f '{{.Image}}' formwork-frontend-dev)
if [ "$CHECK_ONLY" = "--check" ]; then echo "確認だけで終了します（稼働には触っていません）"; exit 0; fi

STAMP=$(date +%Y%m%d-%H%M)
docker tag "$FRONT_IMAGE" "formwork-cad-frontend:before-editing-fix-$STAMP"
echo "戻し先: commit $OLD / 画面の image formwork-cad-frontend:before-editing-fix-$STAMP"

echo "== 作業ツリーを早送りする =="
git merge --ff-only "$TARGET" 2>&1 | tail -1

echo "== backend と worker を再起動する =="
$COMPOSE restart backend celery-worker 2>&1 | tail -2
S=unknown
for i in $(seq 1 40); do
  S=$(docker inspect -f '{{.State.Health.Status}}' formwork-backend-dev)
  [ "$S" = "healthy" ] && break
  sleep 3
done
echo "backend: $S"
if [ "$S" != "healthy" ]; then
  echo "backend が正常になりません。画面は作り直さず止めます。この出力を Claude に見せてください"
  docker logs --tail 20 formwork-backend-dev 2>&1 | cut -c1-200
  exit 1
fi

echo "== 未承認の案件へ要再計算の印を立てる（数量は変えない）=="
docker exec formwork-backend-dev python scripts/mark_rule_change_stale.py 2>&1 | tail -2

echo "== 画面を作り直す（3〜4 分）=="
$COMPOSE up -d --build --no-deps frontend 2>&1 | tail -1
for i in $(seq 1 40); do
  [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://localhost:3800/login)" = "200" ] && break
  sleep 3
done

echo "== 確認 =="
curl -s -m 5 -w ' http=%{http_code}\n' http://localhost:8800/api/health
A1=$(Q "select version_num from alembic_version")
[ "$A0" = "$A1" ] && echo "alembic 不変: $A1" || echo "alembic が変わりました: $A0 -> $A1"
for path in /login /terms /privacy; do echo "画面 $path: $(curl -s -m 5 -o /dev/null -w '%{http_code}' http://localhost:3800$path)"; done
echo "未ログインの PATCH（401 なら経路あり）: $(curl -s -m 5 -o /dev/null -w '%{http_code}' -X PATCH -H 'Content-Type: application/json' -d '{}' http://localhost:8800/api/members/00000000-0000-0000-0000-000000000000)"
timeout 30 docker exec formwork-celery-dev celery -A src.celery_app:celery_app inspect ping 2>/dev/null | tail -1
[ -x scripts/ngrok_url_check.sh ] && { bash scripts/ngrok_url_check.sh 2>&1 | tail -2 | cut -c1-200 || true; }
docker ps --format '{{.Names}} {{.Status}}' | grep -E '^formwork-' | sort
echo "戻す時: git reset --hard $OLD の後、backend と worker を restart し、画面の image を上の戻し先へ"
date '+%F %T %Z 完了'
