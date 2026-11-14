#!/bin/bash
# 反映の後の小さな段: 画面のイメージ → 隔離のスタック（API・処理担当）と画面のコンテナで実画面 1366・1920（合成の案件）
# 画面のコードは 90d886f から変わっていない（画面の検証の入口はその時に通した）
set -uo pipefail
W=/home/syou/worktrees/formwork-cad/after-v19
P=/home/syou/backups/formwork-cad/after-v19-ui
mkdir -m 700 -p $P $P/stuck
cd $W && git checkout -- frontend/tsconfig.tsbuildinfo 2>/dev/null
HEADC=$(git rev-parse --short HEAD)
echo "== build $(date +%T) $HEADC"
DEST=$P/stuck-src-$HEADC
rm -rf "$DEST"; mkdir -m 700 -p "$DEST"
git archive HEAD frontend | tar -x -C "$DEST"
if ! docker image inspect formwork-cad-frontend:av-$HEADC > /dev/null 2>&1; then
  docker build -t formwork-cad-frontend:av-$HEADC "$DEST/frontend" > $P/stuck/image-build-$HEADC.log 2>&1 || { echo "build 失敗"; tail -20 $P/stuck/image-build-$HEADC.log; exit 1; }
fi
IMG=$(docker image inspect formwork-cad-frontend:av-$HEADC --format '{{.Id}}')
echo "image $IMG"
grep -E "Compiled|Generating|✓|Error|error" $P/stuck/image-build-$HEADC.log | tail -5 || true
echo "== stack $(date +%T)"
export FWQO_STATE_DIR=$P/stack-state
mkdir -m 700 -p $FWQO_STATE_DIR
python3 -I docs/verification/2026-11-11-quantity-options/isolated_stack.py up HEAD --port 8838 --record $P/stuck/stack-record.json > $P/stuck/stack-up.log 2>&1 || { echo "stack up 失敗"; tail -20 $P/stuck/stack-up.log; python3 -I docs/verification/2026-11-11-quantity-options/isolated_stack.py down --record $P/stuck/stack-down.json > $P/stuck/stack-down.log 2>&1; exit 1; }
API_NAME=$(python3 -I -c "import json;d=json.load(open('$FWQO_STATE_DIR/state.json'));print(d['names']['api'])")
PUB=$(python3 -I -c "import json;d=json.load(open('$FWQO_STATE_DIR/state.json'));print(d['networks']['published'])")
API_IP=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$PUB\").IPAddress}}" $API_NAME)
echo "api $API_NAME $PUB $API_IP"
docker rm -f fwst-ui-$HEADC > /dev/null 2>&1
docker run -d --name fwst-ui-$HEADC --network $PUB --add-host backend:$API_IP -p 127.0.0.1:3844:3000 $IMG > /dev/null
for i in $(seq 1 90); do curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3844/login | grep -q 200 && break; sleep 2; done
echo "ui up $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3844/login) proxy $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3844/api/health)"
echo "== check $(date +%T)"
PW_CHROMIUM_PATH=/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell timeout 1500 node docs/verification/2026-11-15-after-v19/check-stuck-task-ui.cjs http://127.0.0.1:3844 http://127.0.0.1:8838 $FWQO_STATE_DIR $P/stuck/result.json
echo "check_exit $?"
WORKER_NAME=$(python3 -I -c "import json;d=json.load(open('$FWQO_STATE_DIR/state.json'));print(d['names'].get('worker',''))")
docker logs $API_NAME > $P/stuck/api.log 2>&1; [ -n "$WORKER_NAME" ] && docker logs $WORKER_NAME > $P/stuck/worker.log 2>&1; chmod 600 $P/stuck/*.log
echo "== down $(date +%T)"
docker rm -f fwst-ui-$HEADC > /dev/null 2>&1
python3 -I docs/verification/2026-11-11-quantity-options/isolated_stack.py down --record $P/stuck/stack-down.json > $P/stuck/stack-down.log 2>&1; echo "down_exit $?"
echo "== done $(date +%T)"
