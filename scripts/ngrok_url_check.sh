#!/usr/bin/env bash
# ngrok 公開URLの変更検知（2026-07-29 固定ドメインなし運用・翔さん決定を受けて新設）
#
# 固定ドメインを使わないため、ngrok 再起動（Windows Update・Docker再起動・停電）で
# URL が変わる。変わったら Windows のダウンロードフォルダに気づける形で通知を置く。
# 登録: crontab（15分毎）。期待URLは state ファイルに保持。
set -uo pipefail

STATE="${HOME}/.formwork-ngrok-url"
ALERT="/mnt/c/Users/syou/Downloads/【要対応】型枠CADのURLが変わりました.txt"

current=$(curl -s --max-time 10 http://localhost:4041/api/tunnels \
    | grep -oE '"public_url":"https://[^"]+"' | head -1 | cut -d'"' -f4)

# トンネル停止中（PC起動直後等）は判定しない
[ -z "${current}" ] && exit 0

if [ ! -f "${STATE}" ]; then
    echo "${current}" > "${STATE}"
    exit 0
fi

expected=$(cat "${STATE}")
if [ "${current}" != "${expected}" ]; then
    {
        echo "型枠積算CAD の公開URLが変わりました（ngrok が再起動されたため）。"
        echo ""
        echo "旧: ${expected}"
        echo "新: ${current}"
        echo ""
        echo "対応: Claude に「ngrokのURLが変わったのでシートを作り直して」と伝えてください。"
        echo "      ご利用開始案内PDFを新URLで再発行し、ダウンロードフォルダに置き直します。"
        echo "      檀社長へは新しいPDFをLINEで再送すればOKです。"
        echo ""
        echo "検知日時: $(date '+%Y-%m-%d %H:%M')"
    } > "${ALERT}"
    echo "${current}" > "${STATE}"
fi
exit 0
