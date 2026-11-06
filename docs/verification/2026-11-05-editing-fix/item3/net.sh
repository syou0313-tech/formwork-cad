#!/bin/bash
# 公開経路の上限と待ち時間（隔離環境 3821）。製品コードは変えず、backend を一時停止して遅い応答を作る
UI=http://127.0.0.1:3821; PW='Audit-Local-2026!'; D=$(dirname "$0"); J=$D/cj2.txt; XFF=198.51.100.72
curl -s -c $J -H "X-Forwarded-For: $XFF" -H 'Content-Type: application/json' -d "{\"email\":\"owner-e@audit-e.example.com\",\"password\":\"$PW\"}" $UI/api/auth/login >/dev/null
PID=$(curl -s -b $J -H "X-Forwarded-For: $XFF" -H 'Content-Type: application/json' -d '{"name":"第3項 net"}' $UI/api/projects | python3 -I -c 'import sys,json;print(json.load(sys.stdin)["id"])')
( for i in $(seq 1 40); do docker stats --no-stream --format '{{.MemUsage}}' fwfix-frontend; done | sort -h | tail -1 | sed 's/^/frontend の最大メモリ（アップロード中の標本）: /' ) &
M=$!
for f in small p12_6 p100; do curl -s -o /dev/null -w "$f upload %{http_code} %{size_upload}B %{time_total}s\n" -b $J -H "X-Forwarded-For: $XFF" -F "file=@$D/$f.pdf;type=application/pdf" --max-time 120 $UI/api/projects/$PID/drawings; done
wait $M
echo "--- 遅い応答: backend を 40 秒止める。30 秒で切れないこと"
docker pause fwfix-backend >/dev/null
( curl -s -o /dev/null -w 'health %{http_code} %{time_total}s\n' --max-time 120 -H "X-Forwarded-For: $XFF" $UI/api/health ) &
C=$!
python3 -I -c 'import time;time.sleep(40)'
docker unpause fwfix-backend >/dev/null
wait $C
curl -s -o /dev/null -w 'delete %{http_code}\n' -b $J -H "X-Forwarded-For: $XFF" -X DELETE $UI/api/projects/$PID
docker logs --since 5m fwfix-frontend 2>&1 | grep -ciE 'exceeded 10MB|socket hang up' | sed 's/^/frontend の打ち切りログ件数: /'
