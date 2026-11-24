#!/bin/bash
# 反映の前の一通りの検査（全体試験・画面の型・静的検査・画面の全試験・ビルド）と反映の予行を、重い処理の鍵 1 回で続けて流す
# （2026-11-21 C7 で作り、2026-11-22 C4 で段の名前と全体試験を足した。段ごとに写しを作らずこの 1 本を使う）。
# 使い方: flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock bash run_all.sh <公開中の commit> <今の commit> <ログの置き場> [段の名前 既定 c7]
# 段の名前が c7 以外なら、予行の結果は docs/verification/<段>-deploy-prep/rehearsal-result.json、
# 非公開の置き場は ~/backups/formwork-cad/<段>-deploy-prep、画面のイメージは formwork-cad-frontend:<段>-<commit>。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
LOGS="$3"
STAGE="${4:-c7}"
mkdir -p "$LOGS"
if [ "$STAGE" != "c7" ]; then
  mkdir -p "$HERE/../$STAGE-deploy-prep"
  export FW_REHEARSAL_RESULT="$HERE/../$STAGE-deploy-prep/rehearsal-result.json"
  export FW_REHEARSAL_PRIVATE="$HOME/backups/formwork-cad/$STAGE-deploy-prep"
  python3 "$HERE/../completion-condition-1/run_ci_backend.py" "${STAGE}full" > "$LOGS/$STAGE-backend.log" 2>&1
  # run_ci_backend.py は試験が落ちても 0 で終わる（結果は最後の JSON の行）。その行の exit_code を出す（2026-11-22 C4）
  echo "backend exit $? tests $(tail -1 "$LOGS/$STAGE-backend.log" | python3 -c 'import json,sys; print(json.loads(sys.stdin.read()).get("exit_code"))' 2>/dev/null)"
fi
FW_FRONT_OUT="$LOGS/$STAGE-frontend" FW_FRONT_TAG="$STAGE-" python3 "$HERE/../2026-11-15-after-v19/run_frontend_checks.py" \
  > "$LOGS/$STAGE-frontend.log" 2>&1
echo "frontend exit $?"
python3 "$HERE/rehearsal.py" "$1" "$2" > "$LOGS/$STAGE-rehearsal.log" 2>&1
echo "rehearsal exit $?"
