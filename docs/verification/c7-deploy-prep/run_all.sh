#!/bin/bash
# C7 の手元の一通りの検査（画面の型・静的検査・試験・ビルド）と反映の予行を、重い処理の鍵 1 回で続けて流す（2026-11-21）。
# 使い方: flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock bash run_all.sh <公開中の commit> <今の commit> <ログの置き場>
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
LOGS="$3"
mkdir -p "$LOGS"
FW_FRONT_OUT="$LOGS/c7-frontend" FW_FRONT_TAG="c7-" python3 "$HERE/../2026-11-15-after-v19/run_frontend_checks.py" \
  > "$LOGS/c7-frontend.log" 2>&1
echo "frontend exit $?"
python3 "$HERE/rehearsal.py" "$1" "$2" > "$LOGS/c7-rehearsal.log" 2>&1
echo "rehearsal exit $?"
