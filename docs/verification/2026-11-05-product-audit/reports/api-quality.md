# Backend の作り・性能・可観測性・テスト監査（担当キー: api-quality）

対象: `/home/syou/Projects/formwork-cad` の作業ツリー（branch `codex/cad-preflight-bottom-audit`）。修正はしていません。
言い換え（初出のみ）: イベントループ＝非同期サーバーが 1 本で全要求を順に回す仕組み／接続プール＝データベース接続を使い回す枠（既定は常設 5 本＋追加 10 本）／相関副問い合わせ＝部材 1 件ごとに実行される問い合わせ／索引＝表の検索を速める目次／Celery＝裏で重い処理を行う実行役／SSE＝サーバーから進捗を流し続ける接続方式／ORM＝表の行をプログラムの物へ変換する部品／N+1＝一覧の件数分だけ問い合わせが増える形。

## 概要

- 通常の小規模な操作は速く（300 部材案件の `GET /api/projects/{id}` は約 100 ミリ秒）、テストも 2,212 件通過・失敗 0 です。一方、**テストが素通りしている経路に、利用者から見えない不具合が集中**しています。
- 重要なのは 3 点です。(1) 「通り芯から 10mm 以内を吸着」の実処理が 100mm 以内で、ロック部材も動かし、記録も要再計算の印も残しません。(2) 部材編集の後に裏で走る再計算は、差分工程の SQL が**記録上 53 回中 53 回失敗**しており、失敗はログに出ず、接続を漏らします（監査中に全要求が 12 秒止まる事象を観測）。(3) `calculation_reasons` に索引がなく、部材 3,397 件規模では根拠を引く部分だけで 18.9 秒かかります（索引を付けると 0.034 秒）。公開経路の 30 秒打ち切りに近づきます。
- 他の領域（Celery の時間制限・進捗行・ログ形式）は基礎ができています。足りないのは「失敗に気づける仕組み」（相関番号・例外監視）と、規模が増えた時の読み取りの作りです。

## 良い点（根拠つき）

- **テストは実 PostGIS（SFCGAL 拡張込み）で動く**: 2,212 passed / 18 skipped / 失敗 0（`test-backend.log`）。スキップのうち 16 件はリポジトリ全体が見える環境で通過（`test-backend-ai-config-repo.log`、53 passed）。`tests/conftest.py:103` が `postgis_sfcgal` を有効化し、モック（テスト用の代役）を使うファイルは 122 中 43 件に留まります。
- **Celery の事象ループの扱いが明確**: タスク単位で `asyncio.run` し、エンジンの生成から破棄までをその中に閉じています（`tasks/calculation_tasks.py:652` の注記・`661`）。処理時間の上限もタスク別です（積算 1800/2100 秒 `:351-352`、取込 3600/3660 秒 `:705`）。`worker_prefetch_multiplier=1`（`celery_app.py`）で先取りもしません。
- **二重計算の防止が DB で効いている**: 部分一意索引 `uq_background_tasks_active_calculation_per_org_name`（`docker exec fwaudit-db` の `pg_indexes` で確認）。DB ログにも重複拒否 2 件を確認しました。投入失敗の後始末 `_resolve_calculation_dispatch_failure`（`api/calculation.py:203`）もあります。
- **重いファイル入出力はスレッドへ逃がしている**: `services/drawing_service.py:145-226` の `asyncio.to_thread`、`api/import_routes.py:214,345`、`api/member_schedules.py:141`、`api/drawings.py:108,139` の `run_in_threadpool`。
- **案件詳細は N+1 ではない**: `api/projects.py:452-454` の `selectinload` で、ログ上も floors / grids / members / openings が各 1 回の SELECT です。
- **未処理例外の応答に内部情報を出さない**: `core/error_handlers.py` の `unhandled_exception_handler` は固定文言のみ返します。ログは JSON 形式で、要求ごとに method・path・status・所要時間が残ります（`main.py:89-127`）。
- **人の入力の操作記録は厚い**: 部材 5/5・開口 4/4・通り芯 4/4・補助項目 2/2 の書込経路が同じトランザクションで記録します（`log_operation(s)`・`build_entry` の出現を AST で確認）。補助項目の上書きは理由が必須です（`api/auxiliary_items.py:61`）。
- **確認して問題なかった点**: `main.py` に未使用 import はありません（ruff F401 は 0 件。ただし E402 あり）。`/uploads` の静的公開は撤去済みで、`main.py` に `StaticFiles` がありません。bare `except:` は 0 件です。本物の TODO は 1 件（`api/admin.py:283`）で、残り 20 件の「暫定」等は値が仮であることの明示コメントです。`update_ai_prompt` は保存したふりをせず 501 を返します（`api/admin.py`）。

## 指摘（重大度順）

### api-quality-01【high・code-read】「通り芯から 10mm 以内を吸着」の実処理は 100mm 以内で、ロック部材も動かし、記録も要再計算の印も残さない

**根拠**
- 画面の確認文: `frontend/src/app/projects/[id]/page.tsx:89` `'通り芯から10mm以内の部材を吸着させますか？'`。API の説明も `api/spatial_calc.py` の `apply_nudge` に `Snaps members to grids if within 10mm tolerance.`。
- 実際の SQL: `backend/src/db/queries/spatial_queries.py:602-607`（Y は `:609-614`）`ABS(members.pos_x - g.coordinate) <= 0.100`。長さの単位はメートルです（DB ログの形状が幅 0.4m を `299.8〜300.2` で表現）。つまり **100mm**。
- 同じ SQL に `is_locked` / `is_locked_by_approval` / `is_deleted` の除外がありません（裏の再計算の Step 6 など、他の書込の一部は `sq.MEMBER_WRITABLE_PREDICATE` で除外しています）。
- `apply_auto_healing`（`services/spatial_calculation_service_v2.py:170-192`）に `mark_stale_if_clear` も `log_operations` もありません（呼び出しは同ファイル 567・1948 行の別経路のみ）。
- 件数の表示は虚偽です: `apply_nudge` は `return 1 if res.get("healed") else 0`（`:198`）で、何件動いても画面は「補正完了: 1個の部材をスナップしました」と出します。
- テストは権限と組織の確認のみです（`tests/test_viewer_cannot_operate.py`、`tests/test_org_scope.py`）。距離の境界を確かめるものはありません。

**影響**: 意図して 50〜100mm ずらした部材（偏心の柱・壁）が、10mm のつもりの操作で通り芯へ移されます。手動ロックも無視されます。保存済み数量はそのままで案件は「計算済み」と表示され続け（印なし）、操作履歴がないので元に戻せません。次の再計算で数量が静かに変わります。承認済み案件は `require_project_editable` で止まります。

**調整案（推奨）**: 吸着を「候補提示 → 人が選ぶ」操作に変えます。(1) 閾値を定数化（10mm＝0.010。正式な値は要確認）し、対象部材と移動量の一覧を先に返す API を足す。(2) 確定時は `MEMBER_WRITABLE_PREDICATE` を付け、`log_operations` で前後を記録（＝undo と要再計算の印が同時に効く）。(3) `RETURNING` の実件数を返す。(4) 境界（9mm・11mm・ロック）のテストを追加。実案件にこの操作が使われたかは、稼働 DB の `is_snapped` を読取で確かめると分かります（未実施）。**数量の入力を動かす領域なので承認と計画が要ります。** 目安: M。

### api-quality-02【high・executed】部材編集の後に裏で走る再計算が、閉じたセッションの上で動き、失敗を誰にも知らせず接続を漏らす

**根拠**
1. **閉じた後のセッションを使っている**: 稼働と同じ FastAPI 0.109.0 では `yield` 依存の後始末が応答送信の前に終わります（`fastapi.routing.get_request_handler` のソースで `async with AsyncExitStack()` を抜けた後に `return response`）。それなのに `api/members.py:776`・`1270`・`869-872`、`api/openings.py:346,474,541,588` が要求の `db` を `background_tasks.add_task(...)` に渡しています。後始末の担当がいないセッションが新しい接続を掴みます。
2. **差分工程が必ず失敗する**: `spatial_queries.py:1065-1069` の `UNNEST(:subs)` に型の指定がなく、`fwaudit-db` のログに `ERROR: function unnest(unknown) is not unique` が 53 件、`FROM UNNEST` を含む失敗文も 53 件。backend ログに残っていた同じ文の実行 48 回は、全て失敗の範囲内です。さらに、この経路は `pg_temp.iterative_3d_diff` を作りません（`CREATE_ITERATIVE_3D_DIFF_FUNC` は同ファイルの 382・1635・1810 行のみ）。型を直しても次で失敗する構造です。
3. **失敗が見えない**: Starlette 0.35.1 の `BaseHTTPMiddleware` は応答本文の送信後に起きた例外を `app_exc` に入れたまま捨てます（`coro` のソースを確認）。確認時点で残っていた backend ログで開始 85 回に対し `[Step 6]` 到達は 49 回ですが、例外の記録は 0 件です。
4. **接続が漏れる**: 例外時に rollback も close もされず、`The garbage collector is trying to clean up non-checked-in connection` が 122 件。ガベージコレクタ（不要物の回収）が動くまで接続が戻りません。同じ系統の SSE の漏れは `sec-authz.md` 指摘 5 が実測済みで、原因は上記 1 と同じです。
5. **全要求の停止を観測**: 05:09:02.5〜05:09:14.46 の 12 秒間 backend のログが完全に止まり、`/api/health` 8,158 ミリ秒、`/api/spatial-calc/tasks/{id}` 12,078 ミリ秒。再開の直前に同じ警告で 5 接続が回収されました。直前 2 秒で裏の再計算が 10 本開始しています。稼働確認の要求は 06.419 に処理を開始しているのでループ自体は動いており、**接続プールの枯渇が有力**です（suspected。確定には再現中の `pg_stat_activity` と `engine.pool.status()` の採取が要ります）。Celery の計算は 05:09:03.7 に終わっており無関係です。
6. **一括追加は全体計算を API の中で実行**: `api/members.py:869-872` が `run_full_pipeline` を裏で起動します。画面の表貼り付け（`SpreadsheetPanel.tsx:779`）から呼ばれ、`background_tasks` の行・中止・進捗・時間制限のいずれもありません。実例: 05:16:33 の一括追加 3 回で 2 本起動し、05:16:45 に DB へ `could not serialize access` が出た後は完了の記録がありません。AGENTS.md の「取込・再計算は HTTP API→Celery worker 経路」と食い違います。
7. **途中の状態が確定する**: Step 3 が `net_geometry = solid_geometry` を `commit` した（`:1053-1056`。書込可否の条件なし）後に Step 5 で失敗します。3D の実形状表示（`ThreeCanvas.tsx:227,304`）は次の全体再計算まで差分なしの形を見せ、手動ロック部材の `net_geometry` も書き換わり得ます（対象の絞り込みと波及は未確認）。編集で要再計算の印は立つため、**帳票の数量が黙って誤る経路は確認できていません**。
8. **利用者には 409 として現れる**: DB ログに `could not serialize access due to concurrent update` が 83 件。`calc-integrity.md` 記録 8 は同一部材の連続 PUT 20 回で 409 が 9 回です。
9. **テストに映らない**: `tests/test_human_input_review.py:88` が裏の処理を代役に差し替え、`tests/conftest.py` の `override_get_db` はセッションを共有します。`DIFF_CLUSTER_MEMBER` を参照するテストは 0 件。直接呼ぶ `test_spatial_calculation_v2.py:780` は柱 1 本で、差分が起きません。

**影響**: 編集のたびに「裏で直ったはず」の処理が失敗し続け、誰も気づきません。編集が連続すると接続が尽き、全利用者の操作が止まります（枠切れは 30 秒後に 500）。修正で差分を通すと Step 6 が編集ごとに案件全体の面積を計算するので（`services/spatial_calculation_service_v2.py:1331` の `compute_formwork_areas`）、3,000 部材では編集 1 回で数十秒の負荷になります。単純に型だけ直すのは逆効果です。

**調整案（推奨）**: 要求の中で動く裏処理をやめ、1 本の経路に統一します。(1) 編集後の再計算を Celery の短時間用の行き先へ移し、案件単位でまとめて実行（連続編集は最後の 1 回）。専用セッションを使い、失敗は `background_tasks` に記録して画面へ出す。(2) 仕事は 3D 表示用の形状更新だけにして、案件全体の面積計算は外す（数量は明示の再計算だけが作る）。(3) 一括追加は `run_full_pipeline` を呼ばず、印を立てる（または既存の投入経路 `api/calculation.py:521` を共用する）。(4) 全ての `add_task` の `db` 渡しを禁止する機械検査をテストに追加し、`pytest.ini` に `error::sqlalchemy.exc.SAWarning` を足す。(5) 応急には、次の指摘 13 の DB 側上限で被害を限定します。`formwork_area_sfcgal` の書込経路を変えるので**承認と計画が要ります**。稼働反映も同様です。目安: M〜L。

### api-quality-03【high・executed（3,397 件は一時表での測定）】`calculation_reasons` に索引がなく、根拠を引く読み取りが「部材数×全案件の根拠行数」で遅くなる

**根拠**
- `docker exec fwaudit-db` の `pg_indexes`: `calculation_reasons` は主キーのみです。`models.py:1006-1008` も索引の指定なし。
- 実行計画（300 部材・表全体 3,220 行）: `Seq Scan on calculation_reasons r (actual rows=5 loops=300)` `Rows Removed by Filter: 3215`、もう 1 系統も同様。**実行 236.9 ミリ秒**。
- 規模の測定: セッション限定の一時表で部材 3,397 件×根拠 7 行＝23,779 行を作り（`ROLLBACK` 済み・共有データ無変更）、同じ形の問い合わせを実行。**18,853.6 ミリ秒 → 複合索引 `(member_id, project_id, calculation_type, created_at DESC, id DESC)` で 33.7 ミリ秒**。
- 同じ形の問い合わせ: `services/calculation_service.py:92-103`（2 本）、`services/calculation_scope_review.py:81-103`（4 本）、`services/estimation_service.py:568-575`（2 本）。
- 実測（300 部材）: `GET .../calculation` 240〜614 ミリ秒、`.../calculation-scope` 1,041 ミリ秒、`.../readiness` 323〜1,013 ミリ秒（`docker logs fwaudit-backend` を集計）。
- 他に索引のない単一列外部キーが計 25 件あります（`pg_constraint` と `pg_index` の照会）。業務に効くのは `grids.floor_id`、`rebars.member_id`、`snapshots.project_id`、`projects.organization_id`、`anchors.project_id`、`refresh_tokens.user_id`、`members.parent_member_id` です。部材削除の連鎖も `calculation_reasons` と `rebars` を全件走査します。

**影響**: 全案件の行を走査するので、顧客と案件が増えるほど全案件が遅くなります。3,397 部材の案件で `/calculation` は問い合わせだけで約 19 秒、4 本ある `/calculation-scope` は単純比例で約 38 秒（推定）となり、Next.js の中継が 30 秒で切る（`sec-input.md` 指摘 06）ため 500 になります。承認と帳票の前に通る経路です。稼働 DB の最大案件の規模と根拠行数は未確認です（読取 SQL 1 本で確定できます）。

**調整案（推奨）**: Alembic で複合索引と `(project_id, calculation_type)` を追加し、`CREATE INDEX CONCURRENTLY` で稼働を止めずに入れます。あわせて上記の外部キーへ索引を足します。将来に備え、問い合わせ本数が固定であることと、3,000 部材の実行時間の上限を確かめる性能試験を 1 本追加します。**DB スキーマなので承認と計画が要ります**（追加のみで既存データに影響しません）。目安: S。

### api-quality-04【medium・executed】案件の読み込みが毎回「全部材」で、一覧は数量合計のために全案件の全部材を読み込む

**根拠**
- `api/projects.py:296`: 一覧が `selectinload(Project.floors).selectinload(Floor.members)` で組織の全部材を ORM へ展開し、Python で合計します。件数の上限はありません。`models.py` に `deferred` がなく、`solid_geometry` / `net_geometry` も読み込まれます。
- 案件詳細の大きさ: `fwaudit-backend` で `MemberResponse` を 3,397 件作って測定。**3.13MB（1 部材 922 バイト・最小の値でこの大きさ）**。生成は 0.26 秒。backend に GZip がありません（`grep GZip` 0 件）。Next.js の中継で圧縮されるかは未確認です。
- 再取得: `fetchProject` の呼び出しが 15 箇所以上（`useProjectStore.ts`、`Sidebar.tsx`、`useCalculation.ts`、`useUndoRedo.ts`、`ImportWizard.tsx` ほか）。
- 件数上限のない一覧: `/floors/{id}/members`（`members.py:672`）、`/projects/{id}/snapshots`（`snapshots.py:91`、`select(Snapshot)` で JSON の本体 `data` まで読み込み）、`/admin/users` など。
- `/readiness` は 1 回の表示で 2 回呼ばれます（ログ 05:16:34・35、05:17:31 が 2 回、05:17:35・36）。

**影響**: 大きい案件は 1 操作ごとに 3MB 超が流れます。ngrok 無料枠の月 1GB（`infra-ops.md` 指摘 08）は、3,397 部材なら再読込約 340 回で尽きます。一覧を開くたびに全案件の形状がメモリに載り、案件が増えるほど遅くなります。

**調整案（推奨）**: (1) 一覧は SQL の集計 1 本へ（集計の正典は指摘 11 の service に一本化）し、`limit` / `offset` を付ける。(2) 詳細は「案件情報＋階の一覧」と「階ごとの部材」に分け、編集後は変わった部材だけ差し替える。(3) `GZipMiddleware` を追加（SSE の経路は除外）。(4) スナップショット一覧は `data` を除外（`defer`）。(5) readiness の取得を画面で 1 回に共有。目安: M（画面側のストア変更を含むと L）。

### api-quality-05【medium・code-read】操作記録が抜ける書込経路がある

**根拠**: 書込ハンドラと、呼び先 service の両方で `log_operation(s)`・`log_org_event`・`OperationLog(` を検索しました（検索に基づくもので、全経路を実行した確認ではありません）。記録が見当たらない経路: `floors.py` の create / update / duplicate（階の高さは数量と単価区分を変えます。印は立てます）、`member_schedules.py` 6 本すべて、`import_routes.py` の DXF 取込、`spatial_calc.py` の nudge（指摘 01）、`snapshots.py` の create / delete、`admin.py` の設定・単価・AI 設定 8 本、`organizations.py` の利用者削除、`invitations.py` 4 本、`calculation_detail.py` 3 本。`log_org_event` の呼び出しは `projects.py` の案件削除だけで、`/api/audit/organizations/audit-events` にはほぼ案件削除しか載りません。

**影響**: 「誰がいつ単価を変えたか」「階高を変えたか」「利用者を外したか」を後から追えません。`calc-integrity.md` 記録 8 のとおり提出版スナップショットも削除でき、その記録も残りません。

**調整案（推奨）**: 数量と金額に効く順に足します: 階 → 符号表 → 単価・設定 → DXF 取込 → スナップショット削除。組織の操作（利用者・招待・AI 設定）は `log_org_event` へ。あわせて「書込ルートは記録するか、記録不要の明示リストに載る」ことを AST で検査するテストを 1 本置きます。目安: M。

### api-quality-06【medium・code-read】エラーの統一形式に穴があり、サーバーの理由が画面に届かない経路が多い

**根拠**
- `main.py` が登録するのは `AppError`・`HTTPException`・`Exception` のみです。`RequestValidationError` と Starlette の `HTTPException`（ルート無しの 404・405）は未登録で、422 は `{"detail":[...]}` のままです。`apiErrorMessage`（`frontend/src/services/api.ts:851-860`）は `detail` が文字列の時だけ使うので、**入力エラーでどの項目が悪いかが出ず固定文になります**。監査中の 422 は 22 件ありました。
- 逆に `HTTPException` は `{"error":{...}}` へ包まれるので、`.detail` だけを読む画面には理由が届きません。`Sidebar.tsx:137,153,183,199`、`FabricCanvas.tsx:699`、`AIVisionImportPanel.tsx:130,188`、`AccuracyCheckModal.tsx:78`、`importTaskWatcher.ts:228` の 9 箇所は常に固定文になります（例: 階の削除が拒否された理由）。
- 429 は slowapi 標準の `{"error":"Rate limit exceeded..."}` で、`error` が文字列です（`main.py:55`）。
- `_status_to_code` は表にない 410・413・415・501・503 をすべて `INTERNAL_ERROR` にします（`error_handlers.py`）。`http_exception_handler` は `exc.headers` を捨てます。
- 例外文字列をそのまま返す箇所: `api/snapshots.py:310` `f"復元エラー: {str(e)}"`、`api/audit.py:42`。SQLAlchemy の例外なら SQL 文と値が含まれ得ます。`str(e)` を `detail` にする箇所は計 20 件（多くは入力系の `ValueError`）。
- 同時更新の競合（SQLSTATE 40001）を 409 にするのは `members.py` の 2 ルート（`:891,:1379`）と `projects.py:995` だけです。既定が `REPEATABLE READ`（同時更新で失敗を返す分離レベル、`session.py:21`）なので、開口・階・図面などの競合は 500 です（DB ログに `DELETE FROM drawings` の 40001 あり）。

**影響**: 利用者は「失敗しました」だけを見て直し方が分からず、問い合わせが増えます。競合は「再読込すれば直る」のに内部エラーに見えます。

**調整案（推奨）**: (1) `RequestValidationError` と Starlette の例外に統一ハンドラを追加し、項目名と日本語の理由を `details` に載せる。(2) 40001 / 40P01 を全体ハンドラで 409 へ。`_translate_member_conflict` は不要になります。(3) 画面は全箇所 `apiErrorMessage` に統一し、422 の `details` を表示する。(4) `str(e)` の 500 は固定文に。(5) コード対応表を補い、`headers` を引き継ぐ。目安: M。

### api-quality-07【medium・code-read】計算と AI 取込が同じ 1 本の行列・2 枠を共有し、AI 取込 2 本で計算が最長 1 時間待つ

**根拠**: `celery_app.py` に `task_routes` / `task_queues` がなく（`grep` 0 件）、`docker-compose.dev.yml:82`・本番用 `docker-compose.prod.yml:102` はともに `--concurrency=2`。取込は `soft_time_limit=3600`（`calculation_tasks.py:705,1067`）。他に、`worker_max_tasks_per_child` 未設定（`sec-input.md` 指摘 08 のメモリ残留が解放されません）、`broker_transport_options` の `visibility_timeout` 未設定（一般的には Redis の既定は 1 時間で、取込の上限 3660 秒より短く、遅延確認 `task_acks_late=True` と組むと再配送が起きます。再配送は `claim` で無視されるため実害は小さいと読みました・未実行）、定期実行（beat）がなく、固まった行の回収や一時ファイルの掃除を定期的に行う手段がありません（`sec-input.md` 指摘 07）。結果の保存（`result_expires`）は `AsyncResult` の利用が 0 件で読まれていません。全体既定の 300/600 秒が効くのは呼び出し元のない `export_project_excel` だけです。

**影響**: 多頁の AI 取込が 2 本走ると、別の利用者の再計算が「待機中」のまま動きません。画面の 35 分の打ち切りとも重なり、失敗に見えます。

**調整案（推奨）**: 行列を分けます（`interactive`＝積算・指摘 02 の更新、`ai`＝取込・頁分類）。ワーカーも 2 つに分け、`ai` は同時 1〜2、`interactive` は同時 2。`worker_max_tasks_per_child=20` 前後、`visibility_timeout=7200`、`task_ignore_result=True`、回収処理用に beat を追加します。**稼働反映の手順に触れるので承認と計画が要ります。** 目安: S〜M。

### api-quality-08【medium・code-read（ログイン時間は executed）】非同期の処理内に同期の重い処理があり、単一プロセスの全利用者が待つ

**根拠**: `backend/Dockerfile:32` は `uvicorn` を `--workers` なしで起動します。次の処理がイベントループ上で実行されます。
- `api/export.py:342-366` の `ExportService.export_csv/excel/pdf/dxf`。`await` の先の `InternalBreakdownExportService` / `AuditReportService` も、`services` 内のスレッド退避は `drawing_service.py` だけなので、Excel 組み立ての Python 処理はループ上です（300 部材の帳票要求は 401〜446 ミリ秒。DB と Python の内訳は未測定）。
- `api/auth.py:122` の `verify_password`（bcrypt）: `POST /api/auth/login` 10 回の中央値 259 ミリ秒。ログインのたびに全員がこの時間止まります。招待受諾の `get_password_hash` も同じ形です。
- `api/calculation.py:521` ほかの `apply_async`: 同期の Redis 通信です。Redis が止まっている間は再試行の分ループを塞ぎます（未実行）。
- DXF と寸法照合（`sec-input.md` 指摘 09 で実測済み）。

**影響**: 帳票を出している間、他の利用者の保存や稼働確認も止まります。部材が増えるほど長くなり、稼働確認の 3 秒判定を超えると不健全の扱いになります。

**調整案（推奨）**: (1) CPU を使う部分を `asyncio.to_thread` または `run_in_threadpool` へ（bcrypt、Excel 組み立て、DXF）。(2) 大きな帳票は Celery の非同期帳票へ移し、完成したら取りに行く形に（`sec-input.md` 指摘 06 の 30 秒問題も解消）。(3) `apply_async` もスレッド経由に。(4) 本番は `--workers 2` 以上（slowapi の保存先を Redis にしてから）。目安: M。

### api-quality-09【medium・executed】障害に気づき追跡する手段が足りない

**根拠**
- 相関番号: `request_id|correlation|X-Request-ID|trace_id` は `grep` で 0 件。1 つの操作のログと裏の処理を結び付けられません。
- 接続元: `client_ip` は `192.168.112.5`（Next.js のコンテナ）が 643 件、`127.0.0.1` が 468 件、`192.168.112.1` が 6 件で、実利用者の接続元はログに残りません。
- 例外監視: `config.py:57` の `SENTRY_DSN` を読むコードがなく、`requirements.txt` にも Sentry はありません。設定しても効きません。
- 裏の処理の失敗はログに出ません（指摘 02）。
- `monitoring.py` の参照は `dev_tools/check_logging.py` だけで、製品からは使われていません。
- 開発設定の SQL 全文（`session.py:20,27` の `echo=settings.DEBUG`・`sec-input.md` 指摘 15 ほか）で、隔離環境は 10MB×3 の上限（`docker inspect`）により 6 時間分で過去のログが消えました（05:06 以降のみ残存）。`docker-compose.dev.yml` には `logging:` の指定がなく、稼働環境の上限は別途未確認です。
- GC 回収時のログ出力が標準出力と衝突し、`RuntimeError: reentrant call inside <_io.BufferedWriter name='<stdout>'>` が 5 件。
- `print` 52 件、`traceback.print_exc` 4 件が JSON ログの外へ出ます。`CustomJsonFormatter` は `datetime.now()` に `Z` を付けます（時刻帯の誤表示の恐れ）。
- 生存確認の浅さは `infra-ops.md` 指摘 09 を参照。

**影響**: 指摘 02 のような不具合が長く残っても気づけません（`git log -S` で `UNNEST(:subs)` の導入は 2026-03-26 です。その時点から失敗していたかは未確認）。顧客から「さっき止まった」と言われても、該当のログを特定できません。

**調整案（推奨）**: (1) 要求番号の中間処理を追加（contextvar→JSON ログ→`X-Request-ID`→画面のエラー表示）し、Celery へも引き継ぐ。(2) `X-Forwarded-For` の信頼設定で実接続元を記録。(3) 外部サービスを使うかは利用者の判断が必要なので、まず「例外を DB の表へ記録して管理画面に出す」自前の仕組みを推奨します（図面名を外へ出さない）。Sentry を選ぶ場合は送信内容の除去を設定します。(4) `/api/health` は軽いまま 503 を返すようにし、詳細版（Redis・ワーカー応答・行列の長さ・プール使用量）を管理者用に追加。目安: M。

### api-quality-10【medium・code-read】テストは多いが、裏の処理・ストリーム・画面通しに盲点があり、CI の守りが薄い

**根拠**
- 分布（ファイル名での目安。122 ファイル）: 計算・積算 38 ファイル 477 件、取込・AI 22 ファイル 341 件、帳票 6 ファイル 193 件、認証・権限・組織 7 ファイル 114 件、基盤・DB・worker 2 ファイル 11 件、その他 47 ファイル 568 件。
- スキップ 18 件: 16 件はリポジトリ根が見えないことが理由で、別途通過。残る 2 件のうち `tests/test_baseline_snapshot.py:467` は実案件が `formwork_ci` にないので **CI では黄金基準の回帰が動きません**。`tests/test_import_task_event_loop.py:201` は専用 DB が前提で、失敗経路が既定で検査されません（Celery のログに `RuntimeError: Event loop is closed` が 11 件）。
- SSE の Backend テストはアクセス制御の確認（`test_org_scope.py:1609`）だけです。画面側は `EventSourceMock` です。実際に通す `frontend/e2e/sse-calculation.spec.ts` は CI 対象外です。
- E2E: 5 本。`.github/workflows/ci.yml` に入っていません。依頼文の既取得事実のとおり、本機では Playwright 1.63.0 のブラウザが未導入で起動しません。`frontend/playwright.config.ts:19` は環境変数名が `PLAYWRTIGHT_BASE_URL`（綴り誤り）です。
- `ci.yml:89` の `-x`（`infra-ops.md` 指摘 15 と同じ）。Backend に ruff・カバレッジがありません（`.coveragerc` なし、`pytest.ini` に `--cov` なし）。
- 未追跡のテストが 29 ファイル（`git ls-files -o`）あり、commit されるまで CI の対象外です。
- `pytest.ini` は `ignore::DeprecationWarning` と `ignore::UserWarning` のみで、`SAWarning` を失敗にしていません。
- 速度: `tests/conftest.py:87-112` が関数ごとに `create_all` / `drop_all`。全件 778 秒（12 分 58 秒）で、AGENTS.md の「約 20 分・2,202 passed」は古い記述です。全 2,230 件で 1 件あたり約 0.35 秒。作り直しが占める割合は未測定です。
- ファイル単位の排他のため、advisory lock で同時 1 プロセスに固定されています。

**影響**: 指摘 01・02 は 2,212 件の通過をすり抜けました。テスト数の多さが安心材料になるぶん、裏の処理の不具合に気づきにくい構造です。

**調整案（推奨）**: (1) ASGI の中間処理ごと通す「要求→裏の処理→DB の状態」のテストを 1 系統作る（代役なし）。SSE も同様。(2) `error::sqlalchemy.exc.SAWarning` を追加。(3) スキーマ作成をセッションで 1 回にして、各テストは `TRUNCATE` で片付ける。`pytest-xdist`＋ワーカー別 DB で並列化し、`--durations=30` で効果を確認する（`pg_temp` と commit を使うテストがあるので `SAVEPOINT` 方式は避ける）。(4) `-x` を外す、ruff の F 系と E2E のスモーク 1 本を CI へ、`--cov`（一般的には SQLAlchemy async では `concurrency=greenlet` が必要）を報告のみで開始。(5) 黄金基準は合成案件へ置き換えて CI で動かす。(6) 綴りを修正。目安: M〜L。

### api-quality-11【medium・code-read】API→service→DB の一方向が守られず、数量の集計と確認処理が重複している

**根拠**
- API 28 ファイル中 27 ファイルに `select(` / `.execute(` / `.commit(` があります。多いのは `projects.py` 40、`floors.py` 24、`invitations.py` 17、`members.py` 16、`readiness.py` 13。
- **数量の採用規則が API 層にもある**: `api/projects.py` の `list_projects` が `HYBRID_B_TYPES` と `is_locked` で採用面積を決め、丸めずに足して最後に丸めます。画面と帳票の側は部材ごとに丸めます（AGENTS.md の規則）。`calc-integrity.md` 記録 8 の「画面 2.76・一覧 2.75」の不一致はこの差と整合します（原因の確定は未実施）。
- 組織確認の補助関数が 17 定義あります（`verify_project_access` 6、`_verify_project` 5、`_verify_project_org` 2、`verify_floor_access` 2、`verify_member_access` 2）。`MemberResponse` は `api/members.py:393` と `api/projects.py:155` に、`GridResponse` は `api/grids.py:48` と `api/projects.py:213` に重複しています。
- 大きいファイル上位 10: `db/queries/spatial_queries.py` 2,330、`services/spatial_calculation_service_v2.py` 2,058、`services/internal_breakdown_export_service.py` 2,054、`services/estimation_service.py` 1,839、`api/members.py` 1,472、`services/import_pipeline_service.py` 1,455、`db/models.py` 1,397、`api/projects.py` 1,347、`services/tiled_extraction_service.py` 1,321、`tasks/calculation_tasks.py` 1,185。
- API 層の問い合わせループは 3 箇所（`import_routes.py:574`、`openings.py:410`、`spatial_calc.py:275`）。service 層は 24 箇所で、うち 17 が `spatial_calculation_service_v2.py`（Celery 内は影響小。個別評価は未実施）。

**影響**: 一覧と帳票で数字が食い違うと、利用者は製品全体の数字を疑います。権限確認が 17 箇所に散らばると、書き忘れの検査が難しくなります。

**調整案（推奨）**: まず効果の大きい 2 点。(1) 一覧の合計を正典の読み取り service（`quantity_read_service`）へ移す（**数量の集計に触れるので承認と計画が要ります**）。(2) `deps.py` に `get_project_for_org` などの依存を 1 つ作り、17 定義を置き換える。`MemberResponse` は 1 つにする。その後は変更のついでに `members.py` と `projects.py` を業務別に分け、一方向の規則を import 検査（`import-linter` など）で固定します。目安: L。

### api-quality-12【low・code-read】進捗ストリームの残りの作りの問題

**根拠**（接続の漏れは `sec-authz.md` 指摘 5 と指摘 02 の 1 を参照）: `api/calculation_stream.py` の `if not task:` の分岐は `commit` せず `continue` します。`REPEATABLE READ` なので、最初の読み取りのスナップショットが固定され、接続の後に作られたタスクは永久に見えません。ループに上限時間がなく、ワーカーが止まって `RUNNING` が残ると無期限に続きます。`ProgressService` は「SSE/ポーリング両対応」（`progress_service.py:5`）とありますが、SSE は DB を 1 秒ごとに読み続けます。

**影響**: 同時に開くほど接続を占有します。ngrok の転送量にも効きます。

**調整案（推奨）**: 短命セッションで 1 クエリずつ読む形にし、上限 35 分と切断の後始末を入れ、配信元は Redis の進捗へ寄せます。目安: S〜M。

### api-quality-13【low・executed】接続プールと DB 側の上限が未設定

**根拠**: `session.py` の既定レーンは `pool_size` 未指定で、`pool_pre_ping` / `pool_recycle` もなし（`grep` で `bootstrap_empty_db.py` のみ）。`SHOW` の結果は `idle_in_transaction_session_timeout=0`・`statement_timeout=0`・`lock_timeout=0`（隔離環境。稼働も同じ image ですが未確認）です。

**影響**: 漏れた接続や止まった SQL を DB が切ってくれません。一般的には、DB の再起動後は最初の要求群が切れた接続で失敗します（未実行）。

**調整案（推奨）**: `pool_pre_ping=True`、`pool_recycle=1800`、API 用の接続に `server_settings` で `idle_in_transaction_session_timeout=60000` と `statement_timeout=25000`（中継の 30 秒より短く）を設定します。プールの使用量を詳細版の生存確認へ。Celery 側には `statement_timeout` を掛けません。目安: S。

### api-quality-14【low・executed】死んだコードと、説明と実態が食い違う設定

**根拠**
- `backend/src` 直下の `test_analysis.py`、`test_bulk.py`、`test_calc.py`、`test_export.py`、`debug_db.py`、`seed_mansion.py`、`reproduce_pandas.py`、`check_ai_env.py` は参照 0 件ですが、`Dockerfile:19` の `COPY src ./src` で同梱されます（読み込むだけで案件を消すものは `infra-ops.md` 指摘 10）。
- `src/agents` は `__pycache__` のみ。
- `worker.py` の参照は `scripts/check_imports.py` だけ。**`session.py:7-8` は「Heavy Lane: SERIALIZABLE（積算計算の同時実行による値破損を防止）」と書きますが、`get_heavy_db_session` の利用者は `worker.py` だけ、`get_serializable_session` は 0 件です。** Celery の積算は別エンジン（`isolation_level` 指定なし＝一般的には READ COMMITTED）で動きます。
- `export_project_excel`（`calculation_tasks.py:666`）は呼び出し元なし。
- `backend/` 直下の `*_debug.log` 4 個。`auth_debug.log` は git の除外対象を確認しました。
- `services/spatial_calculation_service_v2.py:1121-1122` は `DELETE` の失敗を `except Exception: pass` で握りつぶしています。PostgreSQL では次の文も失敗するので、本当の原因が隠れます。`api/projects.py:_wkt` も形状変換の失敗を `None` にして返します。
- `except Exception` は API 44・service 89・tasks 20（全体 181）。`pass` だけのものは 6 件です（`anthropic_service.py:119`、`calculation_tasks.py:893,898,1064,1185`、`spatial_calculation_service_v2.py:1122`）。
- `main.py` 末尾に `# Forced reload trigger`。
- `google.generativeai` はサポート終了の警告が出ます（`test-backend.log`）。

**影響**: 読み手が「積算は SERIALIZABLE で守られている」と誤解します。image の攻撃面と調査の手間も増えます。

**調整案（推奨）**: 8 ファイルと `worker.py`・`agents` を削除または `dev_tools` へ（`Dockerfile` は `src` だけを COPY するので `dev_tools` は image に入りません）。`session.py` の説明を実態へ書き直すか、積算に必要な分離レベルを決めて実際に効かせます（**計算の整合に関わるので計画が要ります**）。`pass` は `logger.exception` か再送出へ。目安: S。

### api-quality-15【low・executed】`docs/API_SPEC.md` は現在の API を表していない

**根拠**: 88 行・最終変更 2026-03-26。載っている 3 エンドポイント（`/api/calculation/productivity/calculate-adjustment`、`/api/analysis/productivity-statistics`、`/api/inventory/reserve`）は、実装の 123 ルートと一致 0 件です（`app.routes` を列挙して照合）。`response_model=dict` が 5 件（`grids.py` 2・`openings.py`・`members.py`・`projects.py`）で、一覧 API は機械可読の型がありません。`FastAPI(...)` は `docs_url` を切っていないので本番構成でも `/docs` と `/openapi.json` が開きます。今の公開経路は `/api/*` だけの転送なので、公開 URL からは届きません（`infra-ops.md` の確認と整合）。

**影響**: 新しい開発者や他の AI が誤った仕様を読みます。

**調整案（推奨）**: 手書きの文書を削除し、OpenAPI を唯一の仕様にします。CI で `openapi.json` を成果物として出し、`response_model=dict` を型へ置き換え、`DEBUG=false` では `docs_url=None` にします。目安: S〜M。

### api-quality-16【low・executed】型と静的検査が CI で守られていない

**根拠**: AST 集計で引数の型ヒント 85%（1,835/2,168）、戻り値 73%（632/866）。`pyproject.toml` に ruff の設定はありますが、CI で実行されず、`requirements.txt` にも入っていません。手元の ruff（キャッシュなし）は 1,004 件: E501 517、W293 260、I001 81、**F401 52、F841 9、F811 1**、ほか。mypy はありません。`pyproject.toml` の依存（`pytest ^7.4.4`、`pytest-cov ^4.1.0` など）は実際の image（pytest 8.3.5・pytest-cov 6.0.0）と食い違い、古い Poetry 記述のまま残っています。

**影響**: 未使用変数などの単純な誤りを機械が拾えません。

**調整案（推奨）**: ruff を `requirements-dev` へ入れて F 系 62 件だけ先に直し、CI を必須に。書式系は専用の 1 commit で一括整形します。`pyproject.toml` は ruff の設定だけに縮めます。mypy は `core/` と `api/deps.py` から段階的に。目安: S〜M。

## 未確認範囲

- 稼働スタックには触れていません。稼働 DB の最大案件の部材数、`calculation_reasons` の行数、`is_snapped` の実績は未確認です（読取 SQL で確定できます）。指摘 03 の 3,397 件の値は、一時表の測定と比例計算です。
- 指摘 02 の 12 秒停止は、ログからの推定で再現していません（`pg_stat_activity` の同時採取が必要です）。組織アカウントを使わない担当のためです。編集直後の 3D 表示の崩れは画面では見ていません。
- `backend` のログは回転で 05:06 UTC より前が残っていません。件数はその後の分です。DB ログは 01:03 UTC 以降です。
- 3,000 部材規模の実 API 試験（ORM の展開時間、帳票の Python 処理の時間、Next.js の中継での圧縮有無）は未実施です。
- テスト時間のうちスキーマ作り直しの割合、カバレッジの実数は未測定です（`pytest` を実行しない条件のため）。
- service 層の問い合わせループ 24 箇所の個別評価、全 `except Exception` の個別確認、API_SPEC 以外の文書との乖離は未実施です。
- 認証・権限・組織分離・ファイル取込・依存の既知脆弱性・基盤は担当外で、関係する箇所の参照のみです。

## 付記（隔離環境での操作）

- 稼働環境: `docker inspect formwork-backend-dev` でログ方式の種類（`json-file`）だけを 1 回読みました。応答も設定値も変えない読取ですが、担当欄で個別に許可された操作ではないので明記します。結果は報告の根拠に使っていません。
- 書込: なし。指摘 03 の測定は `fwaudit-db` のセッション限定の一時表で行い、`ROLLBACK` で破棄しました（共有データは無変更）。
- 読取: `docker logs fwaudit-backend / fwaudit-celery / fwaudit-db`、`pg_indexes`・`pg_constraint`・`pg_stat_activity`・`EXPLAIN ANALYZE`（SELECT のみ）、`docker exec fwaudit-backend python` によるソース確認・ルート列挙・応答サイズの計算。HTTP 要求は送っていません。ログインもしていません。
- ruff は `--no-cache` で実行し、作業ツリーへの書込はありません。作業用スクリプトは `/tmp/claude-1000/-home-syou/<id>/scratchpad/audit/work/api-quality/` にあります。
