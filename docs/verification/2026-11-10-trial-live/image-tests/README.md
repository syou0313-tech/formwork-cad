# 公開候補イメージの独立サーバー試験

対象イメージ: `formwork-cad-backend:trial-live-20261110`、ID `sha256:795c5e1aa27f5aa6b5825d329fe90b5c46d107cae3294e880a41f624de7ef6f6`。

`run_full_backend.py` は固定したバックエンドのソース・試験・移行・補助スクリプト・設定を一時コピーへ読み取りマウントし、専用PostGISと外向き通信不可の専用ネットワークで実行する。AIキーは空で、公開サービス・公開DBには接続しない。構成検査用の `/repo` は本番compose・環境雛形・配備手順・バックアップスクリプトの4ファイルだけを含む。

## 実行結果

- 初回は収集6エラー、終了2。4件は検証用コピーの `backend/scripts` 欠落、2件は未宣言の `fitz` 依存。`initial-*` に証跡を保存。検証用コピーへscriptsを追加し、主担当がPDF試験を宣言済みpypdf/導入済みpdftotextへ変更した。
- PDF本文置換の限定試験: **9成功、終了0**。`backend-pdf-focused-result.json` / `backend-pdf-focused.log`。
- 全体試験: **4,724成功・27失敗・1スキップ、エラー0、終了1**。所要26分57秒。`backend-full-result.json` / `backend-full.log` / `backend-full-junit.xml`。この記録単独で全体合格とは扱わない。
- 全体終了時の固定・実行コピー・現在の627入力と、構成4ファイル、候補イメージIDは一致。専用試験コンテナ・DB・ネットワークは片付け済み。

27失敗の内訳と実traceは `full-failures.json`。監査PDFの空白差1、固定数量スナップショット1、計算3、帳票15、符号表入力確認1、組織境界の行列/SQL監査一覧4、拾い基準の帳票2。途中の収集順から推定した27件と終了時の実失敗名は一致した。1スキップは専用取込ループDBを指定した場合だけ実行する `test_real_asyncpg_pool_survives_claim_then_pipeline`。

## 長時間実行セッションの再接続

全体48%付近でホストの実行セッションだけが終了143になった。Docker内のpytestは同じPID・コンテナで継続していることを確認し、`recover_full_monitor.py` で `docker logs --follow` と `docker wait` に再接続した。試験の中断・再実行はない。`host-session-loss.json` と `before-host-session-loss.log` がその証跡で、最終結果には同じ実行コンテナID・開始時刻を保存した。

```sh
python3 docs/verification/2026-11-10-trial-live/image-tests/run_full_backend.py
```

長時間のホストセッション制限がある場合は、このコマンドを一時的な監視プロセスとして起動し、同じ試験のログと結果ファイルを追う。実行中のpytestを改善目的で中断しない。
