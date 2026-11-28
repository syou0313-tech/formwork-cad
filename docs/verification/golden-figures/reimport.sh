#!/usr/bin/env bash
# 板 T-G0 の (4): 今の製品（HTTP → Redis → 処理担当・実際の AI）で、イエローハットと岐阜を 1 つの隔離環境の別々の案件へ
# 取り込み直し、取り込んだままの状態と DB の退避を非公開の場所へ残す（2026-11-29）。
#   reimport.sh <commit> <非公開の置き場>    （flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock の中で流す）
# 取り込み方は前の回と同じ（比べられるように）:
#   イエローハット … 2026-11-24 の import_runs.sh と同じ（階を足さない新しい案件・基礎伏図 1 頁を 1F の伏図として）
#   岐阜           … 2026-11-21 の読み直しと同じ（階 6 つ・構造図 14 頁を 1 回の一括取込で。断面リスト → 柱芯線図 → 伏図）
# 図面のページ画像が外部の AI へ送られ費用が出る（目安 イエローハット 2.7・岐阜 22 米ドル）。送ってよいと判断された図面だけ。
# 途中の 1 つが失敗したら、そこで止める（環境は必ず片付ける）。
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); RR=$HERE/../2026-11-11-real-reading; RH=$HERE/../2026-11-24-reading-harness
COMMIT=$1; OUT=$2
YH_PDF=${YH_PDF:-$HOME/backups/formwork-cad/answer-shelf/drawings/yellowhat/基礎伏図.pdf}
GIFU_PDF=${GIFU_PDF:-$HOME/backups/formwork-cad/intake-20261111/src/02_構造図_260916.pdf}
GIFU_PAGES="48:SCHEDULE 50:SCHEDULE 52:SCHEDULE 53:SCHEDULE 54:SCHEDULE 58:SCHEDULE 59:SCHEDULE 49:COLUMN_KEY
 37:FLOOR_PLAN:基礎 38:FLOOR_PLAN:1F 39:FLOOR_PLAN:2F 40:FLOOR_PLAN:3F 41:FLOOR_PLAN:4F 42:FLOOR_PLAN:RF"
mkdir -p "$OUT"; chmod 700 "$OUT"
export FWQO_STATE_DIR=$OUT/stack; mkdir -p "$FWQO_STATE_DIR"; chmod 700 "$FWQO_STATE_DIR"
finish() { python3 "$RR/live_stack.py" down --record "$OUT/stack-down.json" > "$OUT/down.out" 2>&1; echo "down=$?"; }
trap finish EXIT
date -Is; python3 "$RR/live_stack.py" up "$COMMIT" --record "$OUT/stack-up.json" > "$OUT/up.out" 2>&1 || { echo "up 失敗"; exit 1; }

dump_db() {  # dump_db <出力>: 製品の DB（live_stack.py の iso.DB_NAME＝formwork_rr）を退避し、部材の表が入っているかを確かめる
  # 2026-11-29: 前の版は "$POSTGRES_DB"（容器の既定の postgres）を写し、3.7KB の空の退避になった。片付けで DB は消えるので、
  # 退避が正しいことは片付けの前に確かめる（2026-11-24 の import_runs.sh も同じ行だった）。
  local db
  db=$(docker ps --format '{{.Names}}' | grep -E '^fwrr-stack-[0-9a-f]{8}-db$') || { echo "DB の容器が無い"; return 1; }
  docker exec "$db" pg_dump -U postgres formwork_rr | gzip > "$1" || { echo "pg_dump 失敗"; return 1; }
  local tables; tables=$(zcat "$1" | grep -cE '^COPY public\.(members|projects|drawings) ')
  [ "$tables" = 3 ] || { echo "退避に部材・案件・図面の表が無い（$tables／3）"; return 1; }
  echo "退避の確かめ 部材・案件・図面の表 3／3・部材の行 $(zcat "$1" | awk '/^COPY public\.members /{f=1;next} f&&/^\\\.$/{exit} f{n++} END{print n+0}')"
}
if [ "${REIMPORT_DUMP_ONLY:-}" = 1 ]; then dump_db "$OUT/dump-check.sql.gz"; exit $?; fi   # AI を使わずに退避の手順だけを確かめる

one() {  # one <名前> <setup の引数…> -- <import の引数…>
  local name=$1; shift
  export FWRR_PRIVATE_DIR=$OUT/$name; mkdir -p "$FWRR_PRIVATE_DIR"; chmod 700 "$FWRR_PRIVATE_DIR"
  local setup=(); while [ "$1" != "--" ]; do setup+=("$1"); shift; done; shift
  python3 "$RR/read_trial.py" setup "${setup[@]}" > "$FWRR_PRIVATE_DIR/setup.out" 2>&1 || { echo "$name setup 失敗"; return 2; }
  python3 "$RR/read_trial.py" classify > "$FWRR_PRIVATE_DIR/classify.out" 2>&1; echo "$name classify=$?"
  local t0=$SECONDS
  python3 "$RR/read_trial.py" import "$@" > "$FWRR_PRIVATE_DIR/import.out" 2>&1; local rc=$?
  echo "$name import=$rc 秒=$((SECONDS - t0))"
  python3 "$RH/collect_state.py" "$FWRR_PRIVATE_DIR" > "$FWRR_PRIVATE_DIR/collect.out" 2>&1; echo "$name collect=$?"
  python3 "$RR/read_trial.py" usage > "$FWRR_PRIVATE_DIR/usage.out" 2>&1; tail -1 "$FWRR_PRIVATE_DIR/usage.out"
  return $rc
}

ONLY=${REIMPORT_ONLY:-both}   # both・yellowhat・gifu（1 回の時間に収めるため 1 案件ずつも流せる）
[ "$ONLY" = gifu ] || one yellowhat --plain --name "T-G0 イエローハット取り直し" --pdf "$YH_PDF" -- --page 1 --role FLOOR_PLAN --floor 1F || exit 3
[ "$ONLY" = gifu ] || dump_db "$OUT/after-yellowhat.sql.gz" || exit 5   # 岐阜で止まってもイエローハットを失わない
# shellcheck disable=SC2086
[ "$ONLY" = yellowhat ] || one gifu --name "T-G0 岐阜取り直し" --pdf "$GIFU_PDF" -- --mode replace --pages $GIFU_PAGES || exit 4

dump_db "$OUT/after-import.sql.gz" || exit 5
sha256sum "$OUT/after-import.sql.gz"; date -Is
