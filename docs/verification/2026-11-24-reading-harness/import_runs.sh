#!/usr/bin/env bash
# 段 0 の 3〜5: 同じ頁を今の製品（HTTP → Redis → 処理担当・実際の AI）で N 回、別々の案件へ取り込み、
# 取り込んだままの状態（部材・見張り・質問・値の出どころ・使用量・DB の退避）を非公開の場所へ残す。
#   import_runs.sh <commit> <PDF> <回数> <非公開の置き場>   （flock heavy.lock の中で流す）
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); RR=$HERE/../2026-11-11-real-reading
COMMIT=$1; PDF=$2; RUNS=$3; OUT=$4
mkdir -p "$OUT"; chmod 700 "$OUT"
export FWQO_STATE_DIR=$OUT/stack; mkdir -p "$FWQO_STATE_DIR"; chmod 700 "$FWQO_STATE_DIR"
finish() { python3 "$RR/live_stack.py" down --record "$OUT/stack-record.json" > "$OUT/down.out" 2>&1; echo "down=$?"; }
trap finish EXIT
python3 "$RR/live_stack.py" up "$COMMIT" --record "$OUT/stack-record.json" > "$OUT/up.out" 2>&1 || { echo "up 失敗"; exit 1; }
for n in $(seq 1 "$RUNS"); do
  export FWRR_PRIVATE_DIR=$OUT/run$n
  python3 "$RR/read_trial.py" setup --plain --name "読取の揺れ $n" --pdf "$PDF" || exit 2
  [ "$n" = 1 ] && python3 "$RR/read_trial.py" classify
  python3 "$RR/read_trial.py" import --page 1 --role FLOOR_PLAN --floor 1F > "$OUT/run$n/import.out" 2>&1; echo "run$n import=$?"
  python3 "$HERE/collect_state.py" "$FWRR_PRIVATE_DIR"; echo "run$n collect=$?"
  python3 "$RR/read_trial.py" usage | tail -1
done
DB=$(docker ps --format '{{.Names}}' | grep -E '^fwrr-stack-[0-9a-f]{8}-db$')
# 製品の DB は formwork_rr（容器の既定の postgres を写すと空の退避になる・2026-11-29 に golden-figures/reimport.sh で見つけた）
docker exec "$DB" pg_dump -U postgres formwork_rr | gzip > "$OUT/after-import.sql.gz"; sha256sum "$OUT/after-import.sql.gz"
