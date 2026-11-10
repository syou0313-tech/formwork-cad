# 再発防止: 依存の全件固定・処理担当の見張り・通知文の修正（2026-11-10）

2026-11-10 に処理担当（Celery worker）が約 10 時間止まった件（`../2026-11-10-trial-live-recovery/README.md`）の再発防止。利用者の指示「全部着手してください」による。公開環境のイメージ・コンテナは変えていない（公開中のイメージの依存は、今回固定した内容と同一）。

## 何が起きていたか

1. `celery[redis]==5.3.6` の kombu の上限が `<6.0` と緩く、再ビルドで kombu 5.7.0 が入った。5.7.0 は固定していた redis-py 5.0.1 を拒否した。
2. `pip check` はこの不整合を検出しない（kombu の redis 要求は追加機能側の宣言）。全体試験は Redis へ接続する経路を通らない。
3. `/api/health` は DB しか見ないので、処理担当が止まっても公開 URL は正常に見えた。
4. 公開 URL の見張り（cron）は、スクリプトの実行権限が 11-06 に外れてから動いていなかった。
5. 見張りの通知文は、打つと ngrok が作り直される起動コマンドを案内していた。

## 変更

| 対象 | 変更 |
|---|---|
| `backend/constraints.txt`（新規） | 公開中のイメージの `pip freeze` 104 件をそのまま固定。直接依存は `requirements.txt`、実際に入る版は constraints、という分担。冒頭に文字コードの宣言（UTF-8 でない環境の pip 対策）と、依存を上げる・足す具体的な手順 |
| `backend/Dockerfile` | `pip install -r requirements.txt -c constraints.txt`。入った kombu が入った redis-py を受け付けることをビルド時に確認する 1 行を追加 |
| `.github/workflows/ci.yml` | 依存の導入に `-c constraints.txt` を付ける |
| `backend/tests/test_dependency_pins.py`（新規） | (1) kombu が redis-py を受け付ける (2) Redis に届く環境では仲介の接続を実際に開く（依頼は投入しない）(3) 固定した版と入っている版が一致する (4) celery・kombu・redis の直接固定と constraints が一致する (5) requirements.txt からたどれる全パッケージが constraints にある（固定の漏れ。レビューの指摘で追加） |
| `scripts/ngrok_url_check.sh` | 処理担当の見張りを追加（API のコンテナから `celery inspect ping`。2 回続けて応答が無いと通知ファイルを置く）。確認はコンテナの中でも 30 秒で打ち切る。状態の取得にも上限を付け、取得できなくても通知は書く。通知には API の状態と確認の出力も載せる。通知文の復旧コマンドを `docker compose … start`（作り直さない）に変更し、`up -d` を使わない旨を明記 |
| cron | 3 行とも `bash <スクリプト>` で呼ぶ形に変更（実行権限が外れても動く）。git の索引でも 2 つのスクリプトを実行可能として記録。`docs/backup-restore.md`・`docs/production-deploy.md`・`scripts/db_backup.sh` の登録例も同じ形に揃えた |
| `AGENTS.md`、`docs/production-deploy.md` | 反映の注意（全体の `up -d` は初回と全停止後だけ・1 つずつ入れ替える・付け替えるタグは API と処理担当の 2 つ・画面は別タグで確認してから・隔離コンテナのイメージ・依存の固定と更新手順・処理担当の確認方法）を追記。全体試験の件数と所要を更新 |

固定しなかったもの: ベースイメージ（`python:3.11-slim`）と apt パッケージ。今回のビルドでも Python は 3.11.18 で公開中と同じだった。

## 検証

| 確認 | 結果 | 証跡 |
|---|---|---|
| 追加した試験 5 件（ビルドしたイメージ・Redis あり） | 5 passed | `pins-candidate-with-redis.log` |
| 同（公開中のイメージ・Redis あり） | 5 passed | `pins-released-with-redis.log` |
| 同（Redis に届かない環境） | 4 passed / 1 skipped | `pins-candidate-no-redis.log` |
| 同（今朝起動できなかったイメージ `trial-live-20261110`） | **3 failed / 2 passed**（`VersionMismatch` と版のずれ `kombu 5.6.2 → 5.7.0` を検出）＝当時これがあれば反映前に止まった | `pins-broken-image-with-redis.log` |
| 同（constraints から vine の行を除いた写し） | 固定の漏れの試験だけ 1 failed | `pins-omission-check.log` |
| 固定入りの Dockerfile からのビルド | 終了 0。`pip freeze` 104 件が公開中のイメージと完全一致。`pip check` 問題なし。ビルド時の kombu / redis-py の確認も通過 | `build.log`、`pip-freeze-candidate.txt` |
| ビルドしたイメージ | compose のラベルなし。公開中の `:latest` タグは変更なし | 本書 |
| 全体試験（ビルドしたイメージ・隔離。1 回目） | 4,752 passed / 3 skipped / **1 failed**。失敗は既存の試験の不安定さ: 帳票に「999」が出ないことを確かめる試験が、帳票に載る部材の ID（毎回ランダムな UUID）に偶然 999 が含まれると落ちていた。ID を除いてから判定するよう `tests/test_report_input_status_exports.py` を修正（漏れの検出力は維持） | `backend-full-pinned-*` |
| 全体試験（修正後に取り直し） | **4,753 passed / 3 skipped / 失敗 0・終了 0**（22 分 27 秒）。skip は隔離 DB に実案件が無い基準比較・Redis に届かない 1 件・専用 DB 指定時だけの 1 件 | `run_full_backend_candidate.py`、`backend-full-pinned-rerun-*` |
| 見張りスクリプト（通常の実行） | 終了 0・通知なし | 本書 |
| 同（処理担当の応答なしを模擬。通知先と状態ファイルは作業用の場所に差し替え） | 1 回目は通知なし、2 回目で通知ファイルを作成、復帰で通知と状態を削除 | 本書 |
| cron | 変更後の 3 行を `crontab -l` で確認。変更前の内容は非公開ディレクトリに保存 | 本書 |

## 残したもの

- `python-dateutil` 4.0.0 は pandas 2.1.4 の dateutil タイムゾーン変換で誤った値を返す。現在のコードは該当する呼び方をしていないので、公開中と同じ版のまま固定し、constraints の冒頭に注意を書いた。pandas でタイムゾーン変換を使う前に 2.9.0.post0 へ戻して全体試験を通す。
- 処理担当の見張りは 15 分ごと・2 回連続で通知なので、検知まで最長 30 分。通知は Windows のダウンロードフォルダへのファイルで、WSL が止まっている間は見張りも止まる。
- ngrok のコンテナは設定のハッシュが不一致のまま（11-08 の `backend/.env` 変更による）。サービス名なしの `up -d` を打つと作り直される状態は変わっていない（打たない運用で回避。解消するには ngrok を計画的に 1 回作り直す）。
- CI は `main` / `develop` への push と PR でしか動かない。作業ブランチへの push では追加した試験は自動では走らない。
- （既存・今回の差分外）試験の共通設定 `tests/conftest.py` の排他は DB を使わない試験にも掛かる。別のコンテナから同じ試験 DB へ回すと、実行中の全体試験の排他を「保持者が死んでいる」と判定して切り得る。依存の確認の 5 件だけを回す時は、DB に届かない隔離コンテナで回す（本書の実行方法）。
- 変更内容は観点別のレビュー（依存と試験・見張りと運用・記録の正確さ）にかけ、20 件の指摘を反映した。そのうち反証の担当が実行で確かめたのは固定の漏れの 1 件で、他は利用上限で反証が止まったため、主担当が実ファイルと実行で確かめて反映した。
