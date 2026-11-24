#!/bin/bash
# 反映の前の一通りの検査（全体試験・画面の型・静的検査・画面の全試験・ビルド）と反映の予行を、重い処理の鍵 1 回で続けて流す
# （2026-11-21 C7 で作り、2026-11-22 C4 で段の名前と全体試験を足した。段ごとに写しを作らずこの 1 本を使う）。
# 使い方: flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock bash run_all.sh <公開中の commit> <今の commit> <ログの置き場> [段の名前 既定 c7]
# 段の名前が c7 以外なら、予行の結果は docs/verification/<段>-deploy-prep/rehearsal-result.json、
# 非公開の置き場は ~/backups/formwork-cad/<段>-deploy-prep、画面のイメージは formwork-cad-frontend:<段>-<commit>。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
LOGS="$3"
STAGE="${4:-c7}"
mkdir -p "$LOGS"
# 終了値に加えて、今回の結果が実際に書かれたことを確かめる。
check_result() {
  python3 - "$1" "$2" <<'PY'
import json
from pathlib import Path
import sys
result = json.loads(Path(sys.argv[1]).read_text())
kind = sys.argv[2]
if kind == "rehearsal":
    ok = result.get("passed") is True
else:
    ok = type(result.get("exit_code")) is int and result["exit_code"] == 0
    if kind == "backend":
        ok = ok and result.get("cleaned") is True and result.get("evidence_complete") is True
    else:
        ok = ok and bool(result.get("checks")) and all(item.get("exit_code") == 0 for item in result["checks"])
ok = ok and not result.get("error") and not result.get("cleanup_errors")
if not ok:
    raise SystemExit(f"{kind}: 結果が成功していない")
PY
}
if [ "$STAGE" != "c7" ]; then
  mkdir -p "$HERE/../$STAGE-deploy-prep"
  export FW_REHEARSAL_RESULT="$HERE/../$STAGE-deploy-prep/rehearsal-result.json"
  export FW_REHEARSAL_PRIVATE="$HOME/backups/formwork-cad/$STAGE-deploy-prep"
  python3 "$HERE/../completion-condition-1/run_ci_backend.py" "${STAGE}full" > "$LOGS/$STAGE-backend.log" 2>&1
  check_result "${FW_TEST_OUTPUT:-$HERE/../completion-condition-1/test-runs}/ci-${STAGE}full-result.json" backend
  echo "backend exit 0"
fi
FW_FRONT_OUT="$LOGS/$STAGE-frontend" FW_FRONT_TAG="$STAGE-" python3 "$HERE/../2026-11-15-after-v19/run_frontend_checks.py" \
  > "$LOGS/$STAGE-frontend.log" 2>&1
check_result "$LOGS/$STAGE-frontend/frontend-result.json" frontend
echo "frontend exit 0"
python3 "$HERE/rehearsal.py" "$1" "$2" > "$LOGS/$STAGE-rehearsal.log" 2>&1
check_result "${FW_REHEARSAL_RESULT:-$HERE/rehearsal-result.json}" rehearsal
echo "rehearsal exit 0"
