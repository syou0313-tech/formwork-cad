# C7 本体への統合と反映の準備の 1 枚（2026-11-21・完成の条件 5）

反映の実行は秘書室（翔さんの許可の後）。ループは隔離環境の予行と、この 1 枚まで。問いは `decisions.md` の `### 問 C-001`。

## 2026-11-24 W3-d: 安全のための応答ヘッダ（条件 4・未反映）

- `codex/guard`。画面とAPIに HSTS（`max-age=31536000`）・`X-Content-Type-Options: nosniff`・`X-Frame-Options: DENY`・`Referrer-Policy: strict-origin-when-cross-origin` を追加し、`x-powered-by` を除去。APIの通常応答・CORSの事前確認・500・ストリームも対象。既存のCORS・Cookieの設定は維持。
- 先行試験はAPIが **終了値1・1 failed**（最初で停止）、画面設定が **終了値1・1 failed / 1 passed**、事後確認が **終了値1・12件、1 failure / 5 errors**。実装後はAPI関連4対象 **終了値0・60 passed・12.43秒**、画面設定 **終了値0・2 passed**、事後確認 **終了値0・12 tests OK**。
- APIの命令: `flock /home/syou/.claude/autorun/heavy.lock python3 /home/syou/reports/autorun/formwork-cad/lanes/guard/W3-cd-run-tests.py guardheadersgreen tests/test_security_headers.py tests/test_auth.py tests/test_health_and_conflicts.py tests/test_error_handling.py`。既存の `run_ci_backend.py` を使い、共通試験履歴の書込先だけ報告先へ転送した。
- 画面の命令: `node --test frontend/next.config.test.mjs`（Node 22.23.4・依存導入不要）。事後確認: 共通ロック下の外部接続なしコンテナで `python -B -m unittest discover -s /repo/docs/verification/c7-deploy-prep -p 'test_*deploy.py'`。この2つは既存の自動試験収集の外なので、幹でも明示実行する。
- `rg -n -i '\biframe\b|\bframeElement\b' frontend/src` は **終了値1・一致0件**。CORSの許可/拒否、複数Cookie、既存ログイン・ログアウト、200/401/404/405/422/500、ストリームの応答を試験した。公開6コンテナの識別子・イメージID・起動時刻・状態は前後一致、今回の隔離コンテナ・ネットワークの残り0。
- `c7_deploy.py` の事後確認は **18→19項目**。追加は `public_security_headers`。公開の `/login` と `/api/health` にHEADを送り、対象ヘッダだけを記録する。GET専用のAPIは405＋`Allow: GET`を許すが、既存のGETの200確認も必須。転送・欠落・重複・誤値・通信失敗・`x-powered-by`の残存は不合格。
- 未検証: 公開URLでの実際のHEAD、統合した画面のビルドと実画面、幹の全体試験・予行・反映。今回は画面設定を読む試験を指定された範囲で実施。公開操作・外部AI送信・課金は行っていない。
- 報告・命令・生の記録: `/home/syou/reports/autorun/formwork-cad/lanes/guard/W3-cd.md` と同じフォルダ。引き継ぎと共通試験履歴への転記は幹へ依頼。

## 2026-11-24 W3-c: 退避の写し（条件 4・未反映）

- `codex/guard`（着手時 `c3e1e8c`）。日次のDB・図面原本の成功後、指定先へ一組で写す。SHA-256照合後に世代を確定し、自分の完成した組だけ14世代を保持。失敗は理由と既存と同じ形式の通知を残し、本体の成功を維持する。
- 設定担当が `/home/syou/.config/formwork-cad/backup.env` に `FORMWORK_BACKUP_MIRROR_DIR="/mnt/c/Users/<Windows の利用者>/formwork-cad-backups"` を1行追加する。環境変数を優先し、未指定は1行記録。cron は変更しない。設定・復元手順と同じPC内である制約は [backup-restore.md](../../backup-restore.md#2-1-wsl-の外への写し任意設定cron-の行は変更不要)。
- 同日再試行は、内容検査の直後に保存した成功確認の指紋を必要とする。名前だけある途中停止の退避は写さない。旧版の退避に印が無ければ、次の正常取得まで写さない。通知の削除だけの失敗は警告として区別する（レビューの2指摘を現物と照合し修正）。
- 先行試験: `test_backup_mirror.py` は **終了値1・9件実行、4 failures / 5 errors**（副試験を含む）。実装後は **終了値0・14 tests OK・1.934秒**。成功、同日再試行、未指定、設定優先、転送不一致、権限・容量不足、通知失敗、14世代、リンク・他の物の保持、途中停止、成功印との不一致、既存破損の保全を確認。
- 命令: `flock /home/syou/.claude/autorun/heavy.lock docker run --rm --pull never --network none --name fwguard-w3-mirror-green --mount type=bind,source=/home/syou/worktrees/formwork-cad/guard,target=/repo,readonly --entrypoint python formwork-cad-backend:constraints-check-20261110 -B -m unittest discover -s /repo/docs/verification/c7-deploy-prep -p test_backup_mirror.py`。`bash -n scripts/db_backup.sh` と `git diff --check` も終了値0。
- 退避本体は合成応答の代役、書込先は一時フォルダ。実物の退避・公開DB・`/mnt/c` は使用していない。実際の写しから隔離DBへ戻す件数照合と所要時間、公開環境の設定・反映は未検証。依存・移行・composeの変更なし。
- 報告・生の記録: `/home/syou/reports/autorun/formwork-cad/lanes/guard/W3-cd.md` と同じフォルダ。引き継ぎと共通試験履歴への転記は幹へ依頼。

## 2026-11-24 W2-c: 止まった仕事の回収（条件 4・未反映）

- `codex/guard`（着手時 `9ef3390`）。取込・積算・頁判定・図面文字読取の実行境界に所有ロックと心拍を追加。処理担当の起動時と30秒ごとに停止した仕事を回収する。業務サービスの中身・数量・計算根拠・図面・費用予約は変更しない。
- 既存の `updated_at` を30秒ごとの心拍に使い、無更新の猶予は300秒（心拍10回分・仕事の時間上限以内）。3つの周期は設定から変更可能。DBとOSの所有ロックで生存処理を保護し、旧版・別コンテナの仕事は強制終了の上限まで保護する。判断は [decided.md](decided.md)。DBの移行・依存・composeの変更はない。
- 既存APIは `FAILED` と `result.status="interrupted"`・`retryable=true`・途中保存の注意を返す。中断は活動中一覧と積算の重複防止から外れ、新しい要求を受け付けられる。自動再送はしない。
- 試験を先行: 隔離の `guardrecoveryred tests/test_task_recovery.py` は **終了値1・1 failed・4.08秒**。別プロセスを強制終了した後も実行中一覧に残ることを再現し、未実装の回収呼出しで失敗した。
- 実装後: `guardrecoveryfirst` で回収と既存の取込・積算・進捗・設定の18対象を指定し、**終了値0・201 passed / 1 skipped・269.00秒**。追加した回収27件は成功。実HTTP→Redis→処理担当で、積算の子の強制終了を定期回収、取込の処理担当全体の停止を再起動時に回収し、それぞれ新しい番号の再要求が完了した。生存中・行の競合・DB接続だけの喪失・子の補充forkも検証した。
- スキップ1件は `test_import_task_event_loop.py::test_real_asyncpg_pool_survives_claim_then_pipeline`（専用の使い捨てDBが未設定）。この経路の専用試験を通したとは扱わない。
- 最初の写しが作られた後に加えたOS再起動識別は `guardrecoveryboot` で別に実行し、**終了値0・2 passed・2.18秒**。同じコンテナの前回起動は短い猶予で回収し、別コンテナは時間上限まで保護する。製品コード・依存・他の試験の同一性と最終写しを指紋で照合した（報告先の `W2-c-source-proof.json`）。
- 実行は既存の `run_ci_backend.py` を共通ロック内で使用。履歴の書込先だけ報告先へ転送し、共通履歴は変更していない。生の試験記録は `test-runs/`（git対象外）。`compileall` と `git diff --check` も終了値0。隔離コンテナ・ネットワークの残り0、公開6コンテナの識別子とイメージ表記は前後一致。
- 未検証: 幹の全体試験、画面の専用表示・ボタン、公開への反映、WSL全体を実際に停止する訓練、顧客図面の数量照合。今回の試験は合成データで、外部AIを呼んでいない。
- 幹への依頼: 中断の表示・案件再取得・再実行の導線、別端末からの中断発見、別台帳の定期回収。起動時に意図して台帳を終端するため、反映予行の全表不変検査は対象行の状態・結果・エラー・更新時刻だけを明示照合する形で扱う（台帳全体を除外しない）。具体的な差分案と現状のファイル・行は報告に記載。
- 報告・実行命令: `/home/syou/reports/autorun/formwork-cad/lanes/guard/W2-c.md`。`HANDOFF.md`・共通試験履歴への転記と公開反映は幹へ引き継ぐ。

## 2026-11-24 W2-a: SQL の記録を DEBUG から分離（条件 4・未反映）

- `codex/guard`（起点 `e513320`）。`Settings.SQL_ECHO` の既定を `False` にし、`session.py` の 3 エンジンはこの設定だけを `echo` に渡す。環境変数 `SQL_ECHO=true` で有効化できる。DEBUG の定義・ほかの用途は変更しない。
- `c7_deploy.py` の事後確認に `api_sql_logging_disabled` を追加（17 → 18 項目）。API の今回の起動時刻以降の標準出力・標準エラーで `sqlalchemy.engine` を含む行が 0 の場合だけ合格。取得失敗も不合格にし、報告には終了値と行数だけを保存する。
- 変更前: 隔離の `run_ci_backend.py guardsqlred tests/test_sql_echo.py` は **終了値 1・1 failed**（最初の失敗で停止）。事後確認の試験は **終了値 1・6 tests、4 failures / 1 error**（副試験を含む）。
- 変更後: 同じ隔離の道具で `tests/test_sql_echo.py`、`test_ai_config.py` の `TestProductionSettingsValidation` と `TestProductionEnvCoverage`、`tests/test_health_and_conflicts.py` を実行し **終了値 0・49 passed・15.44 秒**。設定 9 組 × 3 エンジンで実際に SQL を実行し、記録と束縛値が有効時だけ出ることを確認。
- 事後確認の `test_c7_deploy.py` は外へ接続できない隔離コンテナで **終了値 0・6 tests OK**。実 Docker の補足確認も **終了値 0**（SQL の行が 2 行の起動は不合格、同じコンテナを起動し直した後は 0 行で合格。古い SQL の記録は残っていても今回の検査から除かれる）。
- 重い実行は `flock /home/syou/.claude/autorun/heavy.lock` 内。共通の履歴は持ち場外のため書き換えず、実行器の履歴出力だけを報告フォルダへ転送した。生の試験記録は `test-runs/`（git 対象外）。判断は [decided.md](decided.md)。
- 未検証: 公開環境への反映・反映後の実際の API 記録・全体試験。これらは幹の担当が統合後に行う。全体の反映手順の予行を今回済ませたという意味ではない。
- 報告・再実行の命令: `/home/syou/reports/autorun/formwork-cad/lanes/guard/W2-a.md`。以下の節は以前の C7 の記録。

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit（`git log -1`）。製品のコードは `fa65217` と同じ（それ以後の commit は記録と検証の道具だけ。`git diff --stat fa65217..<反映する commit> -- backend frontend scripts` が空であることを反映の前に確かめる）。
- 本体（公開中）は `main` の `dffb187`（2026-11-15）。`dffb187` は枝の祖先なので **早送りで統合できる**（111 commit 先）。
- 差の要点（`git diff --stat dffb187..HEAD`）:
  - **DB の移行 0・依存（requirements・constraints・package）0・compose の定義 0・`scripts/` 0**。→ 案件の `AGENTS.md` の「コードだけの反映」（API と処理担当の作業ツリーの早送り＋起動）と、画面のイメージの入れ替えで済む。API・処理担当のイメージ（`sha256:e5638468…`）は替えない。
  - 製品のコード `backend/src` 42 ファイル（読取: 壁の帯・軸組図の壁・括弧付きの符号・符号の形の 1 部品化／見張り: 符号の本数の突き合わせ・捨てた物の記録・1 つずつ流す／計算: 壁の厚さを帯の幅に一番近い物に・答えから作った壁・梁の側面の穴の控除）。
  - 計算の版 `geometry-v19-lowest-column` → `geometry-v20-explained-face-holes`。壁の帯の読みの版 3。見張りの版 6・文字の読みの版 5 は同じ。
  - 画面 1 か所（見張りの画面に「壁の帯の読み直しが要る図面 N 件」と、その時も「図面の文字を読む」ボタンを出す）。

## 止まる時間

- API の停止は前回の反映（2026-11-15・同じ手順）で **32.9 秒**。予行の起動は API が健全になるまで 5.9〜7.2 秒、処理担当の準備まで 10.3〜13.2 秒（3 回）。
- 画面は、検証したイメージに `:latest` を付けて `up -d --no-deps --no-build frontend`（数秒）。

## 手順（案件の `AGENTS.md`「コードだけの反映」と「反映の注意」のとおり）

1. 処理担当の active・reserved・scheduled が 0、直近 10 分の利用が 0 を確かめ、DB を退避する。
2. API → 処理担当の順に `stop` → 本体の作業ツリーの `main` を反映する commit へ早送り → `start celery-worker`（`depends_on` で API が先に起きる。起動のたびの `alembic upgrade head` は何もしない＝予行で確かめた）。
3. `curl http://localhost:8800/api/health`、API のコンテナから `celery -A src.celery_app:celery_app inspect ping`、alembic の版が前後で `20261112_reasons_member_index` のまま。
4. 画面: 検証したイメージ `formwork-cad-frontend:c7-792096f`（`sha256:120cf13efb7de9738af1da469ed9ab5e63246db16890f8727accb183973f4aa0`・`792096f` の画面のソース。反映する commit との画面の差が 0 であることを確かめる）に `formwork-cad-frontend:latest` を付け、`up -d --no-deps --no-build frontend`。`docker inspect` で各コンテナのイメージ ID を確かめる。
5. 前回の道具（`docs/verification/2026-11-15-after-v19/deploy_after_v19.py` → `2026-11-13-slab-legend/deploy_slab_legend.py` → `2026-11-11-quantity-options/deploy.py`）を使う時は、その段の比べの記録・計算の版の固定を今回の物に差し替える必要がある（今回の比べの証拠は下の予行の結果）。

## 戻し方（予行で 1 回流した）

- コード: 本体の作業ツリーを `dffb187` に戻し、API・処理担当を起動し直す（前回の道具の `rollback_code` と同じ）。DB の移行が無いので DB はそのまま。予行では、戻した後の起動で表の中身の変化 0・帳票の文が最初と同じ（出力日の時刻を除く）。
- 画面: 今の公開のイメージ `sha256:569aafa6d5ec5d3484a9342a8e756c7b7e7cf9a2d2d5d9d1b5c3f62140a74211` に `:latest` を付け直して `up -d --no-deps --no-build frontend`。
- 再計算を走らせた後に戻すと、その案件の数量は新しい版の値のまま残る（戻すのは再計算の前に限るのが安全）。

## 予行の証拠（`rehearsal-result.json`・道具 `rehearsal.py`・流し方 `run_all.sh`）

隔離の網（`--internal`・`fwc7-`）に、公開環境の退避 `formwork_dev_20261120_120001.sql.gz`（毎日 12:00 の退避）を復元。15 案件（組織のある 14 案件）・3,333 部材。公開中の版 `dffb187` → 反映する版 → `dffb187`（戻す）→ 反映する版、と API と処理担当を入れ替えた（2026-11-21 10:5x〜11:03・重い処理の鍵の中）。

| 確かめた事 | 結果 |
|---|---|
| どの版の起動でも DB の移行が走らない・alembic の版が変わらない | 合格（4 回とも `20261112_reasons_member_index`） |
| 起動と帳票の出力が DB を書かない（全 71 表の行の指紋） | 合格（変わった表 0） |
| 14 案件の Excel・PDF（28 本）がすべて出る | 合格（200 以外 0） |
| **反映しただけでは帳票の数量が変わらない**（帳票の中の小数の数量 計 54,154 個の多重集合） | 合格（消えた 0・増えた 0） |
| 戻すと帳票が最初と同じ | 合格（出力日の時刻を除いて差 0。1 回目の判定は時刻を差に数えて落ちた→判定を直し、保存した文で `recheck`） |
| 処理担当の応答（ping） | 合格（3 回） |
| HTTP → Redis → 処理担当の往復（基準の 157 部材の案件の再計算） | 合格（受付 202・完了・68.4 秒） |
| 片付け（容器・網の残り 0・公開の 6 つの容器が同じ・公開側の不変） | 合格 |

手元の一通りの検査（条件 5 の証拠）:
- 全体試験 `c1full8`（`76a5a97`・製品のコードは今と同じ）**6,286 passed・2 skipped・終了値 0**（`docs/verification/test-history.tsv`）。
- 画面（`792096f`・Node 22・`run_frontend_checks.py`）: 依存の導入・型の生成・型の検査・依存の監査・静的検査・画面の全試験・別タグのビルド **すべて終了値 0**（ログはループの置き場 `logs/c7-frontend/`）。

## 反映後に顧客の画面で変わる所

- **数量は変わらない**（再計算するまで保存済みの値のまま）。公開中の 14 案件のうち部材のある 13 案件は、反映の前から帳票に「再計算待ち」と出ている（写しで数えた）。
- 帳票と見張りの「確かめた項目」に行が増える: 「梁の芯と通り芯」（14 案件）・「拾いこぼし（拾う物の一覧）」（14 案件）・「壁の帯の材料」（1 案件・読み直しが要る図面 1 件）。地上の壁の見張りの文が、長さの比から型枠の面の比に変わる（4 案件）。見落としの疑いの件数は変わらない。
- 見張りの画面: 壁の帯の読み直しが要る図面があると、その件数と「図面の文字を読む（AI は使いません）」のボタンが出る。
- **再計算すると数量が変わる**: 予行で基準の 157 部材の案件を再計算すると 117 部材の値が変わった（公開の値は前の版で数えた物）。15 案件の再計算と差の表・お知らせは C8 で扱う（反映だけでは起きない）。

## まだ直っていない事

- 完成の 6 条件はどれも未。岐阜は元請の内訳比 86.66%（不足 5,869.11㎡・人の答えを入れた状態）。人の答えを入れない率・区分ごとの比・印の付かない差は未測定（C2）。
- 壁の答えの API（`backend/src/api/wall_answers.py`）は画面から呼ばれていない（C4）。
- 画面の変更は単体の試験だけで確かめた。実画面（1920×1080）での確認は、反映の時に別タグのイメージで行う（案件の決まりの手順 4 の前）。
- 予行の再計算で変わった 117 部材が、版 v20 の変更によるのか、公開の値がもっと前の版の物だからかは分けていない（C8 で 2 つの版の再計算を比べる）。

## 反映した（2026-11-21 11:31〜11:33 JST・秘書室が実行）

- 許可: 翔さん「CADも反映して下さい」（2026-11-21 11:2x・`decisions.md` の答 C-001・選択肢 (a)）。実行は秘書室。ループは触れていない。
- 本体の `main` を `dffb187` → `3850820` へ早送り（製品のコードは `fa65217` と同じ）。API の停止 **35.4 秒**。画面は `formwork-cad-frontend:c7-792096f`（`sha256:120cf13e…`）へ付け替え。
- 事前: 処理の待ち 0・直近 10 分の利用 0・退避 `~/backups/formwork-cad/c7-deploy/pre-deploy-20261121-113018.sql.gz`。
- 事後の確かめ **17 項目すべて合格**・終了値 0（DB の版は同じ・表の行数は同じ〈案件 15・部材 3,426〉・計算の版 `geometry-v20-explained-face-holes` を API と処理担当が読み込んだ・公開の入口 200・全 15 案件で見張りの失敗 0・疑い 37 件／未解決 29 件は前後で同じ）。
- 画面: 反映したイメージを隔離環境（合成の組織）で 1920×1080 で開き、ログインと案件の画面・エラー 0。**見張りの画面の新しい表示（壁の帯の読み直しが要る図面 N 件）は実画面で未確認**（合成の空の案件では開けない。C4 の中で 1 回確かめる）。
- 道具と結果の写し: `c7_deploy.py`・`c7-result-public.json`（元は `~/reports/formwork-deploy-2026-11-21/`。秘密の値なし）。
