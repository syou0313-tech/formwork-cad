#!/usr/bin/env bash
# 檀社長の試用URLの見張り（15分毎・crontab 登録済み）
#
# 【2026-07-29 初版】固定ドメインなし運用だったため「URL が変わったこと」を検知していた。
# 【2026-08-16 改版】ngrok.yml に固定ドメインを明示したため、故障モードが変わった:
#     旧: 再起動のたび URL が黙って変わる     → 変更検知が要る
#     新: URL は変わらない。代わりに「上がらない／落ちている」が起きる
#   旧版は トンネル停止中を `exit 0` で素通りしていたため、
#   まさにその「公開URLが死んでいる」状態を1件も報せなかった。
#   実際 2026-08-14 に5コンテナが Exited(255) のまま2日間放置され、
#   公開URLは 502 を返し続けたが通知は0件だった（2026-08-16 実測で発覚）。
#
# そこで2つを見る:
#   (A) 公開URLが実際に応答するか（外から見た本当の可用性）
#   (B) URL が変わっていないか（固定ドメイン指定が外れた場合の保険）
#
# 【2026-11-10 追加】(C) 処理担当（worker）が応答するかも見る。
#   このスクリプトは cron から `bash <このファイル>` で呼ぶ（実行権限が外れても動くように。
#   2026-11-06 の書き換えで実行権限が外れ、11-10 まで見張りが止まっていた）。
#
# 通知は Windows のダウンロードフォルダにファイルを置く（翔さんが気づける場所）。
# 自動復旧はしない: Docker の restart: unless-stopped が「勝手に落ちた」場合を既に戻すため、
# ここで docker compose up を打つと「翔さんが意図して止めた」場合に勝手に起こしてしまう。
set -uo pipefail

STATE="${HOME}/.formwork-ngrok-url"
FAILSTATE="${HOME}/.formwork-ngrok-fail"
WORKER_FAILSTATE="${HOME}/.formwork-worker-fail"
# 通知先と対象コンテナは検証の時だけ環境変数で差し替える（通常は既定のまま）
ALERT_DIR="${FORMWORK_ALERT_DIR:-/mnt/c/Users/syou/Downloads}"
BACKEND_CONTAINER="${FORMWORK_BACKEND_CONTAINER:-formwork-backend-dev}"
WORKER_CONTAINER="${FORMWORK_WORKER_CONTAINER:-formwork-celery-dev}"
ALERT_DOWN="${ALERT_DIR}/【要対応】型枠CADが外から見えていません.txt"
ALERT_URL="${ALERT_DIR}/【要対応】型枠CADのURLが変わりました.txt"
ALERT_WORKER="${ALERT_DIR}/【要対応】型枠CADの取込と積算が止まっています.txt"

# 連続失敗がこの回数に達したら通知（15分×2＝30分。再ビルド中の一時的な502で騒がない）
FAIL_THRESHOLD=2

now() { date '+%Y-%m-%d %H:%M'; }

# ------------------------------------------------------------
# (C) 処理担当（Celery worker）の見張り（2026-11-10 追加）
#     /api/health は DB しか見ないので、worker が止まっても公開URLは 200 のままになる。
#     2026-11-10 は worker が起動失敗を繰り返したまま約10時間、通知が1件も出なかった。
#     API のコンテナから worker へ ping する。worker の停止に加えて、API 側から
#     仲介（Redis）へつながらない状態（当日の kombu / redis-py の不整合）も同じ確認で分かる。
#     (A)(B) は途中で exit するので、先にこの確認を済ませる。
# ------------------------------------------------------------
check_worker() {
    local ping state api_state fails
    # コンテナの中でも打ち切る（Redis が固まると celery の確認は戻らず、外側の timeout だけでは
    # API のコンテナ内にプロセスが残り続ける）。docker 自体が固まった時は外側の timeout で戻る。
    if ping=$(timeout 45 docker exec "${BACKEND_CONTAINER}" \
        timeout -k 5 30 celery -A src.celery_app:celery_app inspect ping --timeout 5 2>&1 | tail -n 5) &&
        printf '%s\n' "${ping}" | grep -Eq '^[[:space:]]*pong[[:space:]]*
        rm -f "${WORKER_FAILSTATE}" "${ALERT_WORKER}"
        return 0
    fi
    fails=0
    [ -f "${WORKER_FAILSTATE}" ] && fails=$(cat "${WORKER_FAILSTATE}")
    fails=$((fails + 1))
    echo "${fails}" > "${WORKER_FAILSTATE}"
    if [ "${fails}" -ge "${FAIL_THRESHOLD}" ]; then
        # 状態の取得は失敗・時間切れでも通知を書く（docker が固まっても見張りを止めない）
        state=$(timeout 15 docker inspect -f '状態 {{.State.Status}} ／ 再起動 {{.RestartCount}} 回 ／ 起動 {{.State.StartedAt}}（UTC）' \
            "${WORKER_CONTAINER}" 2>&1 | head -n 1)
        [ -z "${state}" ] && state="状態を取得できません（docker が応答しない可能性）"
        api_state=$(timeout 15 docker inspect -f '状態 {{.State.Status}} ／ 再起動 {{.RestartCount}} 回' \
            "${BACKEND_CONTAINER}" 2>&1 | head -n 1)
        [ -z "${api_state}" ] && api_state="状態を取得できません"
        {
            echo "型枠積算CAD の取込と積算が止まっている可能性があります（図面の取込と積算の実行が終わらない状態）。"
            echo ""
            echo "処理担当（${WORKER_CONTAINER}）: ${state}"
            echo "API（${BACKEND_CONTAINER}）: ${api_state}"
            echo "API からの応答確認: 応答なし（${fails} 回連続・15分毎に確認）"
            echo "確認の出力（末尾）: $(echo "${ping}" | tail -n 2 | tr '\n' ' ' | cut -c1-300)"
            echo ""
            echo "対応: Codexの開発担当に「型枠CADの取込と積算が止まっている」と伝えてください。"
            echo "検知日時: $(now)"
        } > "${ALERT_WORKER}"
    fi
    return 0
}
check_worker

# ------------------------------------------------------------
# (B) URL の変更検知（ローカルの ngrok 管理APIから現在のURLを取る）
# ------------------------------------------------------------
current=$(curl -s --max-time 10 http://localhost:4041/api/tunnels \
    | grep -oE '"public_url":"https://[^"]+"' | head -1 | cut -d'"' -f4)

if [ -n "${current}" ]; then
    if [ ! -f "${STATE}" ]; then
        echo "${current}" > "${STATE}"
    else
        expected=$(cat "${STATE}")
        if [ "${current}" != "${expected}" ]; then
            {
                echo "型枠積算CAD の公開URLが変わりました。"
                echo ""
                echo "旧: ${expected}"
                echo "新: ${current}"
                echo ""
                echo "ngrok.yml で固定ドメインを指定しているので、本来ここは変わりません。"
                echo "変わった＝設定が外れたか、ドメインの予約が失効した可能性があります。"
                echo ""
                echo "対応: Codexの開発担当に「型枠CADのngrokのURLが変わった」と伝えてください。"
                echo "検知日時: $(now)"
            } > "${ALERT_URL}"
            echo "${current}" > "${STATE}"
        fi
    fi
fi

# ------------------------------------------------------------
# (A) 外から見た可用性（公開URLを実際に叩く）
#     期待URLが分からない状態（初回・トンネル未起動）では判定しない
# ------------------------------------------------------------
target="${current}"
[ -z "${target}" ] && [ -f "${STATE}" ] && target=$(cat "${STATE}")
if [ -z "${target}" ]; then
    exit 0
fi

# 接続失敗時も curl は %{http_code} に "000" を出すので、`|| echo 000` を足すと
# "000000" と二重に連結される（2026-08-16 の動作確認で実際に出た）。空のときだけ補う。
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 25 \
    -H 'ngrok-skip-browser-warning: 1' "${target}/")
[ -z "${code}" ] && code="000"
# 画面が静的に返っても API が止まっていることがある（接続枯渇の実例あり）ので両方見る
health_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 25 \
    -H 'ngrok-skip-browser-warning: 1' "${target}/api/health")
[ -z "${health_code}" ] && health_code="000"

if [ "${code}" = "200" ] && [ "${health_code}" = "200" ]; then
    rm -f "${FAILSTATE}" "${ALERT_DOWN}"
    exit 0
fi

fails=0
[ -f "${FAILSTATE}" ] && fails=$(cat "${FAILSTATE}")
fails=$((fails + 1))
echo "${fails}" > "${FAILSTATE}"

if [ "${fails}" -ge "${FAIL_THRESHOLD}" ]; then
    {
        echo "型枠積算CAD が外から見えていません（檀社長がURLを開いてもエラーになります）。"
        echo ""
        echo "URL : ${target}"
        echo "応答: 画面 HTTP ${code} ／ /api/health HTTP ${health_code}   （両方 200 なら正常。502＝アプリが落ちている / 000＝トンネル自体が無い / 503＝DB 断または接続上限。backend のログを確認）"
        echo "連続失敗: ${fails} 回（15分毎に確認）"
        echo ""
        echo "対応: Codexの開発担当に「型枠CADの公開URLが落ちている」と伝えてください。"
        echo "      自分で戻す場合は WSL のターミナルで次の1行です（止まったコンテナを起こすだけで、作り直しません）:"
        echo "        cd ~/Projects/formwork-cad && docker compose -f docker-compose.dev.yml start"
        echo "      ※ 「up -d」は使わないでください（中継の ngrok が作り直されます。反映は Codexの開発担当に依頼してください）。"
        echo ""
        echo "検知日時: $(now)"
    } > "${ALERT_DOWN}"
fi
exit 0
; then
        rm -f "${WORKER_FAILSTATE}" "${ALERT_WORKER}"
        return 0
    fi
    fails=0
    [ -f "${WORKER_FAILSTATE}" ] && fails=$(cat "${WORKER_FAILSTATE}")
    fails=$((fails + 1))
    echo "${fails}" > "${WORKER_FAILSTATE}"
    if [ "${fails}" -ge "${FAIL_THRESHOLD}" ]; then
        # 状態の取得は失敗・時間切れでも通知を書く（docker が固まっても見張りを止めない）
        state=$(timeout 15 docker inspect -f '状態 {{.State.Status}} ／ 再起動 {{.RestartCount}} 回 ／ 起動 {{.State.StartedAt}}（UTC）' \
            "${WORKER_CONTAINER}" 2>&1 | head -n 1)
        [ -z "${state}" ] && state="状態を取得できません（docker が応答しない可能性）"
        api_state=$(timeout 15 docker inspect -f '状態 {{.State.Status}} ／ 再起動 {{.RestartCount}} 回' \
            "${BACKEND_CONTAINER}" 2>&1 | head -n 1)
        [ -z "${api_state}" ] && api_state="状態を取得できません"
        {
            echo "型枠積算CAD の取込と積算が止まっている可能性があります（図面の取込と積算の実行が終わらない状態）。"
            echo ""
            echo "処理担当（${WORKER_CONTAINER}）: ${state}"
            echo "API（${BACKEND_CONTAINER}）: ${api_state}"
            echo "API からの応答確認: 応答なし（${fails} 回連続・15分毎に確認）"
            echo "確認の出力（末尾）: $(echo "${ping}" | tail -n 2 | tr '\n' ' ' | cut -c1-300)"
            echo ""
            echo "対応: Codexの開発担当に「型枠CADの取込と積算が止まっている」と伝えてください。"
            echo "検知日時: $(now)"
        } > "${ALERT_WORKER}"
    fi
    return 0
}
check_worker

# ------------------------------------------------------------
# (B) URL の変更検知（ローカルの ngrok 管理APIから現在のURLを取る）
# ------------------------------------------------------------
current=$(curl -s --max-time 10 http://localhost:4041/api/tunnels \
    | grep -oE '"public_url":"https://[^"]+"' | head -1 | cut -d'"' -f4)

if [ -n "${current}" ]; then
    if [ ! -f "${STATE}" ]; then
        echo "${current}" > "${STATE}"
    else
        expected=$(cat "${STATE}")
        if [ "${current}" != "${expected}" ]; then
            {
                echo "型枠積算CAD の公開URLが変わりました。"
                echo ""
                echo "旧: ${expected}"
                echo "新: ${current}"
                echo ""
                echo "ngrok.yml で固定ドメインを指定しているので、本来ここは変わりません。"
                echo "変わった＝設定が外れたか、ドメインの予約が失効した可能性があります。"
                echo ""
                echo "対応: Codexの開発担当に「型枠CADのngrokのURLが変わった」と伝えてください。"
                echo "検知日時: $(now)"
            } > "${ALERT_URL}"
            echo "${current}" > "${STATE}"
        fi
    fi
fi

# ------------------------------------------------------------
# (A) 外から見た可用性（公開URLを実際に叩く）
#     期待URLが分からない状態（初回・トンネル未起動）では判定しない
# ------------------------------------------------------------
target="${current}"
[ -z "${target}" ] && [ -f "${STATE}" ] && target=$(cat "${STATE}")
if [ -z "${target}" ]; then
    exit 0
fi

# 接続失敗時も curl は %{http_code} に "000" を出すので、`|| echo 000` を足すと
# "000000" と二重に連結される（2026-08-16 の動作確認で実際に出た）。空のときだけ補う。
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 25 \
    -H 'ngrok-skip-browser-warning: 1' "${target}/")
[ -z "${code}" ] && code="000"
# 画面が静的に返っても API が止まっていることがある（接続枯渇の実例あり）ので両方見る
health_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 25 \
    -H 'ngrok-skip-browser-warning: 1' "${target}/api/health")
[ -z "${health_code}" ] && health_code="000"

if [ "${code}" = "200" ] && [ "${health_code}" = "200" ]; then
    rm -f "${FAILSTATE}" "${ALERT_DOWN}"
    exit 0
fi

fails=0
[ -f "${FAILSTATE}" ] && fails=$(cat "${FAILSTATE}")
fails=$((fails + 1))
echo "${fails}" > "${FAILSTATE}"

if [ "${fails}" -ge "${FAIL_THRESHOLD}" ]; then
    {
        echo "型枠積算CAD が外から見えていません（檀社長がURLを開いてもエラーになります）。"
        echo ""
        echo "URL : ${target}"
        echo "応答: 画面 HTTP ${code} ／ /api/health HTTP ${health_code}   （両方 200 なら正常。502＝アプリが落ちている / 000＝トンネル自体が無い / 503＝DB 断または接続上限。backend のログを確認）"
        echo "連続失敗: ${fails} 回（15分毎に確認）"
        echo ""
        echo "対応: Codexの開発担当に「型枠CADの公開URLが落ちている」と伝えてください。"
        echo "      自分で戻す場合は WSL のターミナルで次の1行です（止まったコンテナを起こすだけで、作り直しません）:"
        echo "        cd ~/Projects/formwork-cad && docker compose -f docker-compose.dev.yml start"
        echo "      ※ 「up -d」は使わないでください（中継の ngrok が作り直されます。反映は Codexの開発担当に依頼してください）。"
        echo ""
        echo "検知日時: $(now)"
    } > "${ALERT_DOWN}"
fi
exit 0
