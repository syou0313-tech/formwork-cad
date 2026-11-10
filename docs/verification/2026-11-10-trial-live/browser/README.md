# 公開反映後のブラウザ確認

主担当の公開反映完了通知後に `check-live.cjs` を実行する。準備段階では実環境へ接続しない。製品ソースは変更しない。

```sh
/home/syou/.nvm/versions/node/v22.23.4/bin/node docs/verification/2026-11-10-trial-live/browser/check-live.cjs --self-check
/home/syou/.nvm/versions/node/v22.23.4/bin/node docs/verification/2026-11-10-trial-live/browser/check-live.cjs /home/syou/backups/formwork-cad/trial-live-20261110-0645/session-private.json /home/syou/backups/formwork-cad/trial-live-20261110-0645/release/browser http://localhost:3800 https://<既存の公開ngrokドメイン>
```

実セッションのCookieを私用ファイルから読み、ローカル・公開URLそれぞれを1366×900と1920×900で確認する。案件と指定階、底受け、部材の原図確認画面を開いて閉じる操作、取込画面の表示と取消、読取確認と原図、管理画面の統計・AI設定を扱う。入力確認の保存、取込実行、設定変更、積算実行は操作しない。

公開URLの1920幅で1回だけ、小1範囲を原図上に指定して版検査・画像保存・費用表示・準備の取消まで行う。ブラウザのPOSTは指定階の `local-trial-preview`、`local-trial-preparations`、`revoke` のみ許可する。承認・実行の経路を含むその他の書込みは遮断し、発生した場合は失敗として記録する。途中で失敗して準備が残った場合も、その試験IDだけを取消する。実AIは主担当だけが実行する。

認証・API・フォントは置換しない。外部通信は既存のGoogle FontsのGETのみを許可する。ngrok確認画面がある場合は私用の画像と判定を別記録し、通常の画面とは区別する。

顧客の原図・部材名・セッション値・画面画像・詳しい失敗内容は、リポジトリ外の指定した `release/browser` に保存する。リポジトリの `results.json` は件数、汎用化した経路、状態、コードとデータの指紋のみ。前回結果を上書きする場合は時刻付きの旧記録を保持する。操作前後の案件・部材データも指紋で照合する。

現時点は実行準備中。公開後の結果は `results.json` と主担当の反映記録で確認する。
