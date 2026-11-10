#!/usr/bin/env bash
# Windows のクリップボードにコピーした Anthropic API キーを backend/.env.anthropic へ入れ、
# 稼働へ反映する。キーの値は画面に出さない。書き込み後にクリップボードを空にする。
set -euo pipefail
ENV=/home/syou/Projects/formwork-cad/backend/.env.anthropic
APPLY=/home/syou/Projects/formwork-cad/docs/verification/2026-11-05-editing-fix/ops/apply-ai-key.sh
KEY=$(powershell.exe -NoProfile -Command Get-Clipboard 2>/dev/null | tr -d '\r\n\t ' | sed 's/^\xEF\xBB\xBF//')
case "$KEY" in
  sk-ant-*) ;;
  *) echo "クリップボードに sk-ant- で始まるキーがありません（何も変更していません）。キー全文をコピーしてから実行してください"; exit 1 ;;
esac
[ "${#KEY}" -ge 60 ] || { echo "キーが短すぎます（${#KEY} 文字）。伏せ字の表示をコピーしていませんか（何も変更していません）"; exit 1; }
umask 077
TMP=$(mktemp "$ENV.XXXX")
awk -v k="$KEY" 'BEGIN{d=0} /^ANTHROPIC_API_KEY=/{print "ANTHROPIC_API_KEY=" k; d=1; next} {print} END{if(!d) print "ANTHROPIC_API_KEY=" k}' "$ENV" > "$TMP"
mv "$TMP" "$ENV"; chmod 600 "$ENV"
powershell.exe -NoProfile -Command 'Set-Clipboard -Value " "' >/dev/null 2>&1 || true
echo "キーを書き込みました（${#KEY} 文字・先頭 ${KEY:0:10}…）。クリップボードは空にしました"
unset KEY
bash "$APPLY" --check
bash "$APPLY"
