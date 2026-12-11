# 通常の図面AI一括取込のログ

受付APIが返すタスクID（処理ID）を指定し、APIとワーカー両方のログを一緒に確認する。

    docker compose -f docker-compose.dev.yml logs --no-color backend celery-worker | grep -F -- "$TASK_ID" | grep -F 'drawing_read '

- accepted: タスクをDBへ保存。queued: キューへの送信処理が正常に戻った。queue_publish_error: 送信処理がエラー。これはワーカーが処理を受け取っていない証明ではない。
- worker_received / worker_started / drawing_validated: ワーカー受信、処理開始、図面データの確認。worker_ignored は重複または既に処理対象外。
- ai_preflight: Anthropicに送る前の確認。キーの出どころだけ（organization、runtime、missing）。組織設定があれば組織設定を優先する。ai_dispatch: 送信を試みた。ai_http_response: 提供元からHTTPステータスを受信。HTTP 200でも応答本文を検査するまでは成功ではない。ai_accepted: 応答を受け入れた。ai_failed: エラーコードと一部の失敗理由。
- request_id はCAD内の照会ID。同一照会で再試行する場合は attempt が進む。ログに秘密値、図面名、図面、指示文、応答本文は出さない。
- worker_success / worker_warning / worker_partial / worker_failed: 一括取込の結果。worker_exception は処理中の例外。ワーカーが先に実行を始め、API側の queued が後に記録されることがある。

対象は通常の一括取込で、外部AIの応答ログはAnthropicのみ。ページ分類、開発用の保存回答再生、Claude Codeのエラーとは別。反映前のログには追加されない。
