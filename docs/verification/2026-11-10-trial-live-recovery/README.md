# 公開反映の復旧（2026-11-10）

対象は `codex/cad-preflight-bottom-audit` / `3ef8316` と作業ツリーの未コミット差分。コミット・push は行っていない。
前段の公開反映（`../2026-11-10-trial-live/`）が途中で止まった状態を、利用者の指示「前進して復旧」「推奨どおりで実行」に従って完了させた記録。実 AI 送信・課金は行っていない。

## その後の変更（2026-11-10 夜〜11-11）

本書は復旧時点の記録として残す。その後の作業は次の記録にある。

- 公開中のコードを commit・push 済み（`1150a0e`〜`6db38c6`）。「稼働コードは未コミット」は解消。
- 実 AI 試験を 1 回実施し、試験フラグは無効へ戻した: `../2026-11-10-trial-live-run/README.md`。
- 再発防止（依存の全件固定・再発防止の試験・処理担当の見張り・通知文の修正・cron の呼び方）: `../2026-11-10-dependency-pins/README.md`。下の「しないこと」にある「通知文は未修正」は修正済み。
- 実案件の複製で再計算後の数量を手計算と照合: `../2026-11-10-quantity-realdata/README.md`。
- `stability_check.py` の「Traceback 0」は、取込（頁分類・一括取込）が一度でも走ると成り立たない（既存の終了時の Traceback）。翌朝以降の確認は、再起動 0・API から処理担当への ping・health 3 経路で判断する。

## 経緯

- 06:39 利用者が Codex へ公開反映と実 AI 送信を指示。07:27 に `deploy.py --apply` が API を新イメージ（`795c5e1a…`）へ入替、DB を `20261110_local_trial_workflow` へ移行。
- 07:28 処理担当（Celery worker）の入替で起動失敗（`kombu.exceptions.VersionMismatch`）。`deploy.py` は終了 1。画面の入替には到達せず。
- 07:31 Codex が `kombu==5.6.2` を `backend/requirements.txt` に追記し、修正版イメージ（`e5638468…`）を作成。07:32 に週間利用上限で停止。引き継ぎ・記録は未記入。
- 以後 17:32 まで約 10 時間、処理担当は再起動を繰り返し（約 67 秒ごと・800 回超）、API は応答するが処理依頼を投入できない状態だった。この間、実 AI 試験フラグは有効だったが、準備・承認・送信の記録は 0 件。
- この間の API 利用（backend のログと ngrok の接続記録で確認）: 09:22〜09:23 に公開 URL 経由（外部アドレス）のログイン失敗が 3 回（401＝認証情報の不一致。障害ではない。誰の操作かは未確認）、09:37 にログイン成功 1 回（保守用の Demo User）とその後の閲覧。処理依頼の投入は試みられていない（5xx 0 件、GET 以外はログインの 4 件のみ）。

## 原因

`celery[redis]==5.3.6` は kombu に上限 `<6.0` しか付けていない。08-31 以来の再ビルドで kombu 5.7.0 が入り、5.7.0 は redis-py 6.1.0 以上を要求する（固定は 5.0.1）。`pip check` は追加機能（extra）側の要求を見ないため検出しない。公開前の検証（全体試験・受入試験）は Redis へ接続する経路を一度も通しておらず、受入試験は別イメージ（旧ライブラリ・solo プール）で実行されていた。

## 事前検証（公開環境に触れない）

| 確認 | 結果 | 証跡 |
|---|---|---|
| 修正版イメージで処理担当が起動・ping・依頼の受信 | 成功。現行イメージでは依頼投入が `VersionMismatch` で失敗することも再現（API も入替が必要と判明） | `isolated-boot.log` |
| 実 HTTP → Redis → prefork 処理担当 → DB（隔離） | 合格。再計算 3 回 COMPLETED、局所試験（合成応答）1 箇所 3 要求・4 箇所 12 要求。実 AI 送信 0 | `run_e2e_fixed.py`、`e2e-fixed-image-result.json`、`e2e-worker-*.log` |
| 修正版イメージの全体試験（隔離） | **4,750 成功・2 スキップ・失敗 0・終了 0**（28 分 21 秒）。スキップは実案件の基準比較（隔離 DB に実案件なし）と専用 DB 指定時だけ動く 1 件 | `run_full_backend_fixed.py`、`backend-full-fixed-result.json`、`backend-full-fixed-junit.xml` |
| 依存ライブラリの差分（旧 → 修正版） | 39 件が変化（固定していない間接依存）。入替を止める問題なし。新 → 修正版の差は kombu の 1 件だけ | `pip-freeze-{old,new,fixed}.txt` |
| 往復確認の方法（組込みの無処理タスク）の隔離検証 | SUCCESS、結果キーは `forget()` で消える | `isolated-roundtrip.log` |
| 画面イメージの入替可否 | 新旧の実行設定は同一、ソース 216 ファイル一致、API 131 箇所が稼働 API に存在 | 復旧担当の確認（本書） |
| 全体試験 27 件失敗（前段）の修正の妥当性 | 27 件とも試験側の追従で、製品の判定を緩めた変更なし | 前段 `image-tests/`、本書 |

手順案は 2 名の検証担当が実ファイル・実状態と照合して反証した。反映した主な指摘:

- **公開中の db / redis / ngrok のイメージには compose のラベル（`com.docker.compose.project=formwork-cad`）が焼き込まれている**（11-03 の保守で `docker commit` した像）。このイメージ ID から `docker run` した隔離コンテナは公開スタックの一員として扱われ、`docker compose exec db` が隔離側に入る。適用前後にラベルを持つコンテナが公開 6 個だけであることを確認する処理を入れた。隔離試験はラベルの無い `postgis/postgis:17-3.5` / `redis:7-alpine` を使う。
- 順序を「処理担当 → API → 画面」へ変更（処理担当は元々停止中で公開影響 0。実環境で修正版を先に確かめられる）。
- `scripts/db_backup.sh` は当日分があると何も取らない。`FORMWORK_BACKUP_DIR` で非公開の別ディレクトリへ取り、ダンプの内容が公開 DB と一致することを確認する。
- `up` コマンド自体の失敗も戻しの分岐へ流す。各段階の後に、対象外サービスのコンテナが変わっていないことを確認する。
- 事後確認に、稼働コード（bind mount の作業ツリー）と検証済み固定コピーの再照合、AI 提供元、`backend/.env` の不変、往復確認を追加。

## 適用（17:32:16〜17:34:13 JST）

`python3 recover.py --apply --trial-flag disable`（結果 `recovery-result.json`、終了 0）。

1. 直前の記録と退避: DB 全 33 表の内容指紋（`database-T0.json`）、表定義の指紋、`backend/uploads` 238 ファイルの指紋、`FORMWORK_BACKUP_DIR` 指定のバックアップ（DB・原図とも取得、ダンプの移行版と主要 6 表の行数が公開 DB と一致）。
2. 旧コンテナのログを非公開ディレクトリへ保存。
3. `backend/.env.anthropic` を切替前の内容へ戻した（`LOCAL_TRIAL_LIVE_ENABLED` と `LOCAL_TRIAL_ENV_ORGANIZATION_ID` の 2 行を除去。鍵は不変・権限 600）。
4. `:latest` を修正版（API・処理担当）と新画面へ付け替え、`docker compose -f docker-compose.dev.yml up -d --no-deps --no-build <サービス>` を 1 つずつ実行。

| 段階 | 所要 | 公開影響 |
|---|---|---|
| 処理担当 → 修正版 `e5638468…` | pong まで 11.3 秒、20 秒後も再起動 0 | なし |
| API → 修正版 `e5638468…` | healthy・中継・公開 URL の 200 まで 16.7 秒 | この間 API が応答しない |
| 画面 → `6bc73ce5…` | ログイン画面・中継・公開 URL の 200 まで 4.7 秒 | この間公開 URL が応答しない |

DB・Redis・ngrok のコンテナは作り直していない。DB の downgrade・手書き SQL・実 AI 送信・commit/push は行っていない。

## 事後確認

`recovery-result.json` の 19 項目すべて真:
移行版不変／DB・Redis・ngrok のコンテナ不変／API・処理担当が修正版／画面が検証済みイメージ／再起動 0／compose ラベルを持つコンテナは公開 6 個のみ／認証情報と接続先の指紋不変／AI 提供元不変（anthropic）／試験フラグは両コンテナで無効／env は切替前と同一／`backend/.env` 不変／稼働コード = 固定コピー 627 ファイル／ソースの最終更新がコンテナ起動より前／health 3 経路（8800・3800 の中継・公開 URL）が 200／API コンテナから処理担当へ ping／待ち行列 `celery`・登録 6 タスク／**無処理タスクの往復（投入 → 子プロセスで実行 → 結果取得）SUCCESS**／待機 0／ログに例外なし。

| 確認 | 結果 | 証跡 |
|---|---|---|
| 公開 DB 全 33 表の内容指紋（入替前 → 入替後 → 画面確認後） | 一致。新 5 表は 0 行 | `database-T0.json`〜`database-T3.json` |
| 表定義（`pg_dump --schema-only` の sha256） | 一致 | `schema-T0.sha256`、`schema-T1.sha256` |
| `backend/uploads` 238 ファイルの sha256 | 一致 | 非公開ディレクトリ |
| 実画面（読み取り専用）ローカル 1366×900・1920×900 | 20 項目合格。page error 0、GET 以外の要求 0、API の 4xx/5xx 0 | `browser/results-readonly.json` |
| 実画面（読み取り専用）公開 URL 1366×900・1920×900 | 20 項目合格（`--ngrok-skip-header` 指定） | `browser/results-readonly-public-skip-header.json` |
| 画面確認中のサーバー側の要求 | GET 200 のみ（62 件・60 件） | 本書 |

画面確認の対象: ログイン画面（送信しない）、未ログイン時の転送、CAD 画面と階、底受けタブ、入力確認の開閉（保存しない）、取込画面の開閉（送信しない）、読取確認と局所試験の欄の表示、管理画面の統計と AI 設定（保存しない）、前後の案件・部材の不変。読取確認の欄は「実送信不可・実承認未取得・費用上限未検証」と表示される（目視）。

`browser/results-readonly.json` の公開 URL 側 20 項目の失敗は、ngrok 無料枠の確認画面（Visit Site）を通過できなかったためで、アプリの応答ではない（失敗時の画面を目視）。同じ確認をヘッダー指定で再実行して合格した。初めて開くブラウザでは利用者にも 1 回だけこの確認画面が出る（従来どおり）。

保守用の短期 Cookie は `browser/maintenance_session_readonly.py` で 2 回作成（各 45 分・読み取り専用トランザクション・利用者やログイン記録は不変）し、確認後にファイルを削除した。

## 復旧後の追加検証（17:42〜18:35 JST・隔離環境と読み取りのみ）

### 取込の通し試験（模擬 AI・隔離）: 合格

`run_mock_import_e2e.py`、`mock-import-e2e-result.json`。修正版イメージで `import_ai_layout` / `import_ai_batch` / `classify_drawing_pages` が実 HTTP → Redis → prefork 処理担当 → DB を完走（15 タスクすべて子プロセスで succeeded、WorkerLostError 0、実 AI 送信 0）。製品の模擬（`use_mock`）で通せるのは単頁取込だけのため、一括取込と頁分類は処理担当の外向き通信だけを合成応答に差し替えて本来の経路を通した。

- 頁分類と一括取込は成功しても終了時に「Event loop is closed」の Traceback を 2 個ずつ処理担当のログへ出す（今回の差分の対象外のコード。DB 接続の滞留は実測なし）。公開環境で取込が走ると `stability_check.py` の「Traceback 0」は成り立たなくなる。
- 実際の提供元で未確認: 現行の要求（伏図読取の指示文と出力スキーマが今回変わった）が受理されるか、実モデルの応答が新しいスキーマと検証を通るか、読取結果の変化、所要時間、大判 JWW のタイル読取。

### 実データの複製での表示・再計算・帳票（隔離）

`run_realdata_drift.py`、`realdata-drift-result.json`（UUID と数値のみ。案件名入りの詳細は非公開ディレクトリ）。17:31 のバックアップを使い捨て DB（PostGIS 3.5.2 / SFCGAL 1.3.8 / PostgreSQL 17.5。公開 DB と版が一致）へ復元し、修正版イメージの API と処理担当で 15 案件を測った。公開環境への書込みは 0。

1. **再計算すると保存値が大きく変わる。ただし今朝の版が原因ではない。** 14 案件を HTTP → 処理担当で再計算（全件 COMPLETED）。12 案件・2,571 部材で採用面積か体積が変化（面積: 不変 1,272・変化 2,060・値→NULL 66）。実利用者のいる組織の案件は面積合計が −9.2%〜−36.1%。同じバックアップをコミット済みコード（HEAD `3ef8316`）で再計算すると、比較した 9 案件 729 部材のうち 663 部材が 4 つの数量列すべて一致し、値が食い違う部材は 0（残り 66 部材は次項）。式の変更は 11-07 のコミット（`f4bd009`、`5719cf3`）に入っており、それ以前に保存された値を計算し直した結果と読める。15 案件すべてに「再計算が必要」の印が付いている。再計算後の値の正否（独立期待値との部材別照合）は今回確認していない。
2. **今朝の版だけが起こす変化は 2 案件。** `a01dc7aa…`（66 部材）は再計算なしで表示が 290.06 ㎡ / 181.552 m³ → 0 になる（66 部材すべて「原図との対応根拠が未解決」で計算対象外）。再計算すると保存値が 66 件とも NULL になる。`a356218a…`（9 部材）は表示が 608.49 ㎡ → 0（体積が未保存）になり帳票 6 種が 409。再計算で 552.31 ㎡ / 126.488 m³ に戻る。どちらも差分のコードと API が返す理由に一致する（未確認・不足を 0 や確定済みに置き換えない方針）。
3. **基準 157 部材（`tests/golden/baseline_uacj_2f_snapshot.csv`）は再計算後に一致しない。** 保存値は基準と一致（3460.96 ㎡）、再計算後は 3190.08 ㎡で 117 部材が相違。コミット済みコードでも同じ値。基準が 11-07 の式変更に追随しておらず、`FORMWORK_BASELINE_RECALC=1` の試験は失敗する（隔離全体試験はこのモードを通っていない）。
4. 帳票（10 種 × 14 案件 × 再計算の前後 = 280 回）: 5xx 0。200 は 250 件（Excel 系は `PK`、PDF は `%PDF`）。200 以外の 30 件はすべて 409 `PROJECT_NOT_CALCULATED`（上記 `a356218a…` の再計算前と、部材 0 件の 2 案件）。中身は見ていない。
5. 面積 0・体積 0 のまま「計算済み」になる部材が 1 件（`b4491018…` の FGB。コミット済みコードでも同じ）。全控除か欠損かは未確認。
6. 再計算のたびに `calculation_reasons` が増える（14 案件で 15,654 → 47,954 行）。

### 稼働状態の反証（公開環境は読み取りのみ）

独立した担当が 17:57〜18:10 に確認し、「検証済みの版で稼働・試験フラグ無効・データ不変」は反証できなかった（イメージ ID と `:latest` の一致、設定ハッシュ、両コンテナからの ping・prefork 子 2・登録 6 タスク、ライブラリの版、Redis のキー、health 3 経路、公開 URL が新ビルドを返すこと、未ログインの GET 51 経路のうち認証を宣言する 47 経路が 401、ログのエラー 0、環境変数に `LOCAL_TRIAL_*` なし、DB 33 表・表定義・uploads の指紋一致）。あわせて次が見つかった。

- **公開 URL の見張り（cron・15 分毎）が 11-06 23:00 頃から動いていなかった。** `scripts/ngrok_url_check.sh` の実行権限が 11-06 22:56 の書き換えで外れ、cron の直接実行が毎回失敗していた（git は `core.fileMode=false` で権限を追わない）。18:37 に `chmod +x` で戻し、手動で 1 回実行して終了 0・通知なしを確認した。
- 新しい画面からの通常のパスワードログインは、復旧後の公開環境で一度も実行されていない（読み取り確認は送信しない）。ログイン画面のソースは 11-09 の修正版と同一（`frontend/src/app/login/page.tsx` の sha256 が修正作業の worktree と一致）。
- 処理担当の停止を検知する仕組みが無い（`/api/health` は DB しか見ない）。

## 入替後の安定性

| 経過 | 結果 | 証跡 |
|---|---|---|
| 6 分・9 分・15 分・69 分 | いずれも再起動 0・同じコンテナ・API コンテナから ping 応答・health 3 経路 200・ログに Traceback 0 | `stability-t-plus-06min.json`、`-09min.json`、`-15min.json`、`-69min.json` |

## 未確認（残存リスク）

1. 実 AI の応答の互換性・読取精度・請求額（局所試験も通常の取込も、実際の提供元へは今回の版で一度も送っていない）。
2. 公開環境の実データでの取込・再計算・帳票の実行（実案件を変えないため実行していない。隔離の複製で代替）。
3. 再計算後の数量の正否（独立期待値との部材別照合）。
4. 新しい画面からのパスワードログイン、セッション更新、保存系の操作、進捗表示、大きな図面の送信。ngrok の確認画面を通る実ブラウザの経路、Windows 実機。
5. 全面的な戻し。保持している戻し用（`/home/syou/backups/formwork-cad/trial-live-20261110-0645/rollback/`）は 08-31 のイメージ内のソースで、切替前に動いていた作業ツリーのコードではない。今回の経路は前進のみ。
6. 次に API・処理担当が再起動した時は、その時点の作業ツリーのコードが載る（稼働コードは未コミット）。
7. 間接依存 39 件の変化（`python-dateutil` 2.9 → 4.0 を含む。pandas 2.1.4 とのタイムゾーン変換は誤値になるが、現在のコードは該当する呼び方をしていない）。次の再ビルドでは別の組合せになる。

## 記録についての注記

- `recovery-result.json` と `recovery-preflight.json` には実行時に認証情報のハッシュ（塩なし SHA-256）が書かれていたため、実行後に値を除去し、比較した設定名と比較結果（`checks.credentials_and_endpoints_unchanged`）だけを残した。`recover.py` も同じ形で書くよう 1 か所だけ修正した（適用の動作は実行時と同じ）。
- `stability-t-plus-06min.json`・`-09min.json`・`-69min.json` は、取得時の名前（08min・15min・65min）が実際の経過時間と合っていなかったため改名した。

## 実 AI 試験フラグ

復旧と同時に無効へ戻した（利用者の判断）。理由: 有効のままだと、Default Org の有効な owner 2 名（保守用の Demo User と試用顧客の利用者）が、読取確認の画面から自分で承認・実行して課金ありの送信を起こせる。承認を別の人が挟む仕組みと累計の金額上限はコードに無い。
無効時は、画面の欄は表示されるが承認・実行は通らない（準備＝画像の保存までは可能）。

実 AI 試験を行う時:

- `backend/.env.anthropic` に 2 行を戻し、API と処理担当を `up -d --no-deps --no-build` で 1 つずつ再作成する（処理担当の待機 0 を確認してから）。`deploy.py` の `enable_trial()` は再利用できない。
- 試験条件の証拠期限は **2026-11-11 05:10:33 JST**（`backend/src/services/local_trial_policy.py` の `EVIDENCE_VALID_UNTIL`）。期限後は準備の作成も拒否される。延長には条件の再確認とコード変更・再検証・再起動が要る。

## しないこと（この環境で事故になる操作）

- サービス名を付けない `docker compose -f docker-compose.dev.yml up -d`、`--no-deps` なしの `up`、`--build`、`--remove-orphans`。ngrok は設定ハッシュが不一致（11-08 の `backend/.env` 変更）のため作り直され、イメージも保守時の保存像から `ngrok/ngrok:latest` に変わる。`scripts/ngrok_url_check.sh` の通知文はこのコマンドを案内している（未修正）。
- 公開中の db / redis のイメージ ID から隔離コンテナを作ること（上記のラベル継承）。
- 再ビルドでの反映。`requirements.txt` は直接依存しか固定していないので、ビルドのたびに間接依存が変わる。検証したイメージ ID にタグを付けて `--no-build` で入れ替える。
- 作業ツリー `backend/` を公開中に編集・切替すること。API と処理担当は作業ツリーを bind mount しており、再起動（自動再起動を含む）のたびにその時点のコードと移行ファイルが載る。`backend/alembic/versions` に移行ファイルを置くと、次の起動で公開 DB へ適用される。

## 証跡

- 適用: `recover.py`、`recovery-preflight.json`、`recovery-result.json`、`recovery-apply.log`、`apply-*.log`
- 事前検証: `isolated-boot.log`、`isolated-roundtrip.log`、`run_e2e_fixed.py`、`e2e_support.py`、`e2e-*`、`run_full_backend_fixed.py`、`backend-full-fixed-*`、`full-fixed-runner.log`、`pip-freeze-*.txt`
- 不変確認: `database-before-recovery.json`、`database-T0.json`〜`database-T3.json`、`schema-T*.sha256`、`originals-before-recovery.json`
- 画面: `browser/check-readonly.cjs`、`browser/maintenance_session_readonly.py`、`browser/results-readonly*.json`、`browser/maintenance-session-readonly*.json`
- 安定性: `stability_check.py`、`stability-*.json`
- 復旧後の追加検証: `run_mock_import_e2e.py`、`mock_import_support.py`、`mock-import-e2e-*`、`mock-import-request-shape-diff.json`、`run_realdata_drift.py`、`realdata-drift-result.json`
- 非公開（リポジトリ外・権限 700/600）: `/home/syou/backups/formwork-cad/trial-live-recovery-20261110/`（直前バックアップ、旧コンテナのログ、uploads の指紋、画面写真、案件名入りの `realdata-drift-private.json`）

前段の `../2026-11-10-trial-live/` の証跡（`deployment-result.json` は終了 1 のまま）は編集していない。
