# formwork-cad（型枠積算CAD）

株式会社 Three-Piece の自社製品。公共建築数量積算基準（R5）を参照し、図面（JWW/PDF/画像/DXF）から AI が部材候補を抽出→人が原図と照合して確認→式で型枠面積・コンクリート体積を計算し、計算根拠を保存する SaaS。試用顧客は檀社長（型枠工事業）。Backend: FastAPI + SQLAlchemy 2.0 async + Alembic + Celery/Redis + PostgreSQL 17/PostGIS 3.5。Frontend: Next.js 15 + React 19 + TypeScript + Three.js + Fabric.js 7 + Zustand。AI: Anthropic（dev 稼働中。設定既定は Gemini）。他案件のコードや顧客データを混ぜない。

## 必要な知識の入口

| 作業 | 参照先 |
|---|---|
| 課題管理・週次確認 | `docs/ISSUE_INDEX.md` → GitHub Issue が状態の正本。規則は `docs/ISSUE_MANAGEMENT.md`。引き継ぎ書と作業板には該当Issue番号を付ける。 |
| 継続・現在の状態 | `~/worktrees/formwork-cad/wall-bands/HANDOFF.md` の「現在地」→ 最新の項目 → 対応する検証記録。作業の順番と範囲は司令塔から渡された板の項目が正。自走ループの割り当ては `~/.claude/autorun/board/NEXT-trunk.md`、効いている決定は `~/.claude/autorun/state/formwork/current-decisions.md`。引き継ぎの担当が変わったら、この行と本体の `HANDOFF.md` 冒頭の参照先を更新する。 |
| 完成の線（何が終われば完成か・作業の選び方） | `docs/COMPLETION_LINE.md`（6 条件と線を守る決まり）、`docs/SECOND_VERSION_LIST.md`（第 2 版の一覧）、`HANDOFF.md` 先頭の 6 条件の達成状況 |
| 反省と描き方の知識（**開発の最初に読む**） | `docs/LESSONS.md`（反省の台帳。閉じていない反省には守りを作る）、`docs/DRAWING_CONVENTIONS.md`（図面の描き方の知識。新しく分かった描き方はここに足す） |
| 拾う物の一覧（部位ごとに型枠の計算に要る数字・載る図面・今の得方） | `docs/PICKUP_LIST.md`（拾いこぼしの見張りはこの `P-` の番号で数える） |
| 数量計算・丸め・控除（仕様正典） | `docs/formwork_calculation_explanation.md`、`docs/bottom-formwork-area.md`、対象 service（`backend/src/services/estimation_service.py` 等）と test |
| 2D/3D の位置・選択・通り芯 | `docs/anchor-system-design.md`、`frontend/src/store/useProjectStore.ts`、FabricCanvas / ThreeCanvas |
| 図面の読取 | 旧の読取のハーネス（段 0〜段 4・W4/W5・`docs/verification/2026-11-24-reading-harness/`）と v2（`~/reports/autorun/formwork-cad/handoff-20261130/harness_v2/` の設計書・`backend/src/services/harness_v2/`）は別の作り。新しい読取の作業は v2 で進める。 |
| 旧の取込の道（頁の仕分け・符号の一覧を使う伏図の読取・梁の区画からの床板） | `docs/verification/2026-11-11-real-reading/README.md`、`backend/src/services/label_anchored_extraction_service.py`・`drawing_text_reading.py`・`slab_bays.py` |
| 型枠の区分（面ごと）・部材になっていない符号の受け皿・階の位置合わせ | `docs/verification/2026-11-11-real-reading/README.md`「計画の追記 2 の確認 3」、`backend/src/services/face_classes.py`・`unplaced_labels.py`・`floor_origin_alignment.py`・`grid_positions.py` |
| AI 提供元・キー解決 | `docs/anthropic-ai-configuration.md`、`backend/src/config.py` |
| 本番構成・公開（ngrok）・バックアップ復旧 | `docs/production-deploy.md`、`docs/backup-restore.md`、`scripts/db_backup.sh` |
| 受領資料・顧客向け成果物 | 配布物は `docs/customer-materials/`。則武2図面等の原本・監査データは repo 外の Windows `output/` 配下（HANDOFF 該当項目に経路） |
| 必須検証（CI 正典） | `.github/workflows/ci.yml` |

## 起動と環境

- 起動はリポジトリ直下で `docker compose -f docker-compose.dev.yml up -d`（WSL ネイティブ docker-ce。Docker Desktop 不使用）。この全体の `up -d` は初回と全停止後だけ。公開中は使わない（下の「反映の注意」。止まったコンテナを起こすだけなら `start`）。`-f` を省くと SQLite 時代の legacy `docker-compose.yml` を拾う。
- サービス/port: db 5434（`formwork_dev`、test は `formwork_test_dev`）、redis 6379、backend 8800（`/api/health`・`/docs`）、frontend 3800（CAD 画面 `/projects/<id>`）、ngrok 4041。container 名は `formwork-{db,redis,backend,celery,frontend,ngrok}-dev`。
- .env: `backend/.env.anthropic`（AI キー。backend と celery-worker だけが読む・権限600）、`backend/.env`（ngrok の env_file）、`.env.prod`（本番。雛形 `.env.prod.example`）。値はどこにも書かない。
- ホットリロード無し: backend/celery-worker は `./backend` を bind mount するが uvicorn に `--reload` が無い。コード反映は `docker compose -f docker-compose.dev.yml restart backend celery-worker`（worker を忘れると取込・積算だけ旧コードで動く。restart は entrypoint で `alembic upgrade head` も走る）。env 変更は `up -d --no-deps backend celery-worker`。frontend は image に COPY（mount 無し）。公開中は別タグでビルドして確認してから `:latest` を付け替え、`up -d --no-deps --no-build frontend`（`--build` で直接入れ替えると未確認のビルドがそのまま公開される）。
- 反映の注意（2026-11-10 に処理担当が約 10 時間止まった時の教訓。経緯は `docs/verification/2026-11-10-trial-live-recovery/README.md`）: サービス名を付けない `up -d` と `--remove-orphans` は使わない（ngrok が作り直される）。イメージを入れ替える時は、検証したイメージ ID に `:latest` を付けて `up -d --no-deps --no-build <サービス>` を 1 つずつ（処理担当 → API → 画面）。付け先は `formwork-cad-backend:latest` と `formwork-cad-celery-worker:latest` の両方（画面は `formwork-cad-frontend:latest`）。片方だけだと処理担当が作り直されず、API と依存の版が食い違う。入替後に `docker inspect` で各コンテナのイメージ ID を確かめる。Python の依存は `backend/constraints.txt` で間接依存まで固定している（`pip install -r requirements.txt -c constraints.txt`）。依存を上げる・足す手順は `backend/constraints.txt` の冒頭（該当行を先に直してビルド → 全体試験と Redis 経由の通し確認 → そのイメージの `pip freeze` で全件を置き換える。`-c` を外したビルドはしない）。隔離コンテナは公開中の db・redis のイメージ ID から作らない（compose のラベルが焼き込まれていて公開側と取り違える。`postgis/postgis:17-3.5`・`redis:7-alpine` を使う）。
- コードだけの反映（依存・DB の移行・compose の定義が変わらない時。2026-11-11）: 処理担当の待ち 0 と直近の利用を確かめ、DB を退避してから、API → 処理担当の順に `stop` → 本体の作業ツリーを早送り統合 → `start celery-worker`（`depends_on` で API が先に起き、健全になってから処理担当が起きる）。止めずに統合すると、動いている処理が新旧のコードを混ぜて読み得る。実例と事前・事後の確認は `docs/verification/2026-11-11-quantity-options/deploy.py`（API の停止 46.7 秒）。
- DB の移行を含む反映（2026-11-12）: API と処理担当は、起動のたびに entrypoint で `alembic upgrade head` を実行する。移行が済んだ後にコードだけを前の版へ戻すと、前の版の alembic が DB の版を知らずに落ち、どちらも起動しない（公開環境の控えの複製で確かめた）。起こす順は API → 処理担当（API の起動で移行が走る）。戻す時は、移行のファイルだけ残してコードを戻す → 起動 → 足した列に値が無ければ `alembic downgrade <前の版>` → 残したファイルを外す、の順。予行と道具は `docs/verification/2026-11-11-real-reading/rollback_rehearsal.py`・`deploy_face_classes.py`。
- この dev スタックは ngrok 固定ドメインで檀社長の試用 URL として公開中（全サービス `restart: unless-stopped`）。`stop`/`down` は公開 URL を落とし、`down -v` は DB と図面原本（`backend/uploads`）を消す。cron: `scripts/db_backup.sh`（@reboot と毎日12:00・`~/backups/formwork-cad/`・14世代）、`scripts/ngrok_url_check.sh`（15分毎・公開 URL と処理担当の応答を見張り、2 回続けて応答が無いと Windows のダウンロードフォルダへ通知を置く・自動復旧しない）。cron は `bash <スクリプト>` で呼ぶ（実行権限が外れても動くように）。

## この案件で守ること

- **完成の線（2026-11-11 翔さん承認・`docs/COMPLETION_LINE.md`。原典 `~/.company/ceo/decisions/2026-11-11-formwork-cad-completion-line.md`）に従う**。6 条件（数量が正しい／質問に答えるだけで帳票まで通る／既存の案件が新しい式になっている／止まらない・失わない／枝が 1 本／顧客が自力で使えた）がそろったら開発を止める。照合用の 3 案件は「基準の 157 部材」「岐阜薬科大学の構造図一式」「壁の多い排水処理棟」（2026-11-12 に則武の基礎と入れ替え）。線を守る決まり:
  1. 作業の依頼は「条件◯番を満たす」の形にする。どの条件にも当たらない作業は始めない。
  2. 途中で思いついた改善、見つけた範囲外の問題は、直さずに重複確認してIssueへ登録し、「第 2 版の一覧」（`docs/SECOND_VERSION_LIST.md`）へIssue番号付きで1行を足す。登録だけで第1版の範囲や着手許可を変えない。
  3. 途中で入れてよい例外は 3 つだけ: 数量の誤り、顧客が作業を続けられない不具合、データを失う危険。
  4. 検証は条件に対応するものだけを行う。証拠は条件 1 つにつき 1 か所にまとめる。
  5. 引き継ぎ書の先頭に、6 条件の達成状況（済・未）を毎回書く。
  6. 6 条件がそろったら完成を宣言し、開発を止める。続きは一覧から選び、第 2 版の線を引いてから始める。
- **条件 1 は、部材別の一致に加えて、ソフトが正解を見ずに読めていない所・足りない所を自分で判断して示せること**（2026-11-12 の決定・`docs/COMPLETION_LINE.md` の追記）。照合用の 3 案件の部材別がそろっても、それだけでは済にしない。
- **学びを残す決まり（2026-11-12 翔さん・計画の追記 8）**:
  1. 大きな作業の終わりに「答えの棚・反省の台帳・描き方の知識に何を足したか」を報告する。無ければ「使った費用は学びになっていない」と書く。
  2. 不一致を 1 つ直したら、同じ種類をソフトが次から自分で見つけられるかを計画に書く。
  3. 回ごとの使い捨ての照合の道具を作らない。答えの棚に足す。
  4. 報告は、正解との差（不足の㎡ と %）と、そのうちソフトが自分で指摘できた分を最初に書く。足りない理由が分かっているものを「済」の外に置かない。
- **黙って捨てない（2026-11-12・計画の追記 9）**: 入力を捨てる・飛ばす処理（閉じない区画・文字で飛ばした区画・部材にならない符号・鉄骨として外した符号・外した柱など）は、件数と面積を取込の記録（`backend/src/services/watches/import_discards.py`・案件の設定 `import_discards`）に残し、見張り（`backend/src/services/watches/`）が見落としの疑いにする。新しく捨てる処理を足す時は、記録に足すか、見張りが同じ量を測ることを試験で示す。見張りは数量の列を書き換えない（答えの棚の速い流し方の対象）。
- 積算の仕様は公共建築数量積算基準（令和5年改定）第4編第2章第2節の条文で決める。実務者へ確認しない。会社や現場で計算方法は変わらない（2026-11-06 翔さん）。基準で決まらない扱い・建物の条件で変わる扱い（構造の種類・底盤・同じ種類の部材の先後の向きなど）は、既定値を基準どおりにしたうえで、利用者が案件ごと（部材ごと）にソフトで選べるようにする（2026-11-11 翔さん「イレギュラーは選択肢としてソフトが選択出来る様に」）。条文で読めない部分は判断と理由を報告する。
- 積算式・単位・丸め（面積 0.01㎡・体積 0.001m³、部材単位で丸めてから合算）・控除条件（開口 0.5㎡超、梁床等の先側接続控除）を変える時は、製品コードを使わない独立期待値を先に作り部材別に照合する。総量の相殺一致や旧 ±3% で容認しない。
- AI 抽出候補／人が確認した入力／式の計算結果を区別し、未確認・不足・対象外・計算失敗を 0 や確定済みに置き換えない。集計・帳票でもその状態を保持し、推定値で補完しない。
- `estimation_service.py`・`calculation_constants.py`・`bottom_formwork.py`・`formwork_result.py`・`utils/jis_round.py` を変えたら、`geometry_quantity_bridge.py` の `_CODE`（見直した計算のソースの指紋）を、積算式の関数が変わっていないことを確かめたうえで更新し、理由を残す。更新しないと、孤立した直方体の数量の照合が数量を出さなくなる（意図した守り。全体試験で 35 件が落ちる。2026-11-11 に集計だけの変更で見落とした）。
- 計算結果は `calculation_reasons` の根拠と共に保存する（根拠なしの上書き禁止）。`members.pos_x/pos_y/pos_z` は DB トリガ計算の READ-ONLY。スキーマ変更は `backend/alembic/` のみ（手書き SQL 禁止）。API→service→DB の一方向、フロントは `services/api.ts` と `useProjectStore` 経由（直接 fetch 禁止）。
- 実案件（利用者 DB・承認済み数量・手動ロック）を検証で変更しない。再計算・検証は隔離 DB／使い捨てコンテナで `-p <名前>` を付けて行い、既存 container 名・port・volume を並行 worktree 間で共有しない。
- 顧客図面原本を外部 AI へ送る前に明示判断を得る（試用顧客の檀社長の図面は 2026-11-05 に翔さんが送信可と判断済み）。Anthropic と Gemini の組織別キー・モデルを相互流用しない。キー値をソース・文書・HANDOFF に書かない。
- 公開中のコードは本体の作業ツリーの `main`。v2 は既存の作業枝 `feat/wall-bands` で続ける。通常は `main` から作業枝を切り、公開環境への反映は本体の作業ツリーの `main` を早送りして行う。完成の条件 5 の記録は `docs/verification/completion-condition-5/README.md`。commit/push/本番配備は指示がある時だけ（commit は `fix(export):` 形式の Conventional Commits）。
- ルートに `*.py` を置かない（`backend/scripts/` へ）。検証の証跡は `docs/verification/<日付>-<件名>/README.md` に残す。

## 検証の入口（＝完了条件）

- Backend: `docker compose -f docker-compose.dev.yml exec backend pytest tests/<対象>`（ホストに venv 無し）。conftest は DATABASE_URL の `formwork`→`formwork_test` を使い関数ごとに create_all/drop_all、advisory lock で同時1プロセス。中断した pytest が lock を残すと次が無言で待つ（最大30分）。全件は隔離で約 30 分（ほかの重い処理と同時なら約 50 分。直近記録 2026-11-11: 4,885 passed / 3 skipped。隔離 DB では実案件の基準比較・Redis 接続・取込の専用 DB の 3 件が skip）。
- Frontend（`frontend/` で・Node 22）: `npm test -- --run <対象>`、型検査 `npx next typegen && npx tsc --noEmit`、`npm run lint`、`npm run build`。CI と同順。
- 数量変更は独立期待値との部材別一致、取込・再計算は HTTP API→Celery worker 経路（`python -c` 直叩きは完了条件にしない）、帳票は Excel/PDF を実出力して確認。
- 計算の決まりを変えた時は、答えの棚で全部を再計算する（`docs/verification/answer-shelf/`・計画の追記 8）。
- UI: CAD 画面 `/projects/<id>`（底受けタブ・入力確認・取込監視）と `/admin` を 1366×900 と 1920×900 で実画面確認（1440 幅の折返しは既知）。page error 0・意図しない書込要求 0。
- Playwright E2E は `.github/workflows/ci.yml` の Chromium 工程に定義された spec を CI で実行する（2026-12-15、現行workflowとの不一致を修正）。CI の合成案件による検証と、実AI・実図面の通し・利用者本人の受入は区別する。
- 稼働反映は worker の active/reserved/scheduled 0 を確認してから。反映後 `curl http://localhost:8800/api/health`、alembic head が前後で不変。`/api/health` は DB しか見ないので、処理担当は API のコンテナから `celery -A src.celery_app:celery_app inspect ping` で別に確かめる。
- 依存・イメージを変えた時は、反映するイメージそのもので処理担当を起動し、実 HTTP → Redis → 処理担当の通し確認を隔離環境で行う（実例 `docs/verification/2026-11-10-trial-live-recovery/run_e2e_fixed.py`）。全体試験が見るのは依存の版の不整合まで（`tests/test_dependency_pins.py`）。処理担当の起動と依頼の往復は通し確認でしか分からない。

### 読取のハーネス v2

- `~/reports/autorun/formwork-cad/handoff-20261130/harness_v2/` の設計書の手を段ごとに試験つきで確かめる。出口の門（D55・D71）はプログラムで数え、上流がずれる時は「進めない」、仮・後回し・問いが正しく残っていて数が足りない時は「仮で進める」として原因と件数を記録する。別の担当が監査（D61〜D63）し、次の段では前段の「直す」への対応を先に行う。
- 実際の AI は `~/.claude/autorun/state/formwork/current-decisions.md` の第 8 節で許可された測りに限る。担当に呼び出しの制限がある間は、代役の答えで検証し、実際の AI は未測定と記録する。
- 正解（期待値）は測る役だけが扱う。Codex の担当（監査役・先回りを含む）に正解を見せたり読ませたりすることを禁止する。答えの棚の測り直しは、段の最後に 1 回、既存の読取や計算を壊していないことの確かめだけに使う。

### 旧の作り（取込の道・見張り）

- 旧の読取や見張りを変えた時は、計算後の隔離 DB の写しに見張りと比較を当て、答えの棚を速い流し方で確かめる。継続的な自動検証には顧客の図面を使わず、部材や頁をわざと抜く試験で見張りを守る。
- 旧の図面の読取を変えた時は、第 8 節の範囲内で、測る役が送信を許可された図面を隔離環境で実際の AI に読ませ、製品から独立して PDF の文字から作った正解と突き合わせる。以前の照合手順は `docs/verification/2026-11-11-real-reading/` の `live_stack.py`・`read_trial.py`・`reading_key.py`・`schedule_key.py`。図面画像を外部に送り費用が発生するため、第 8 節に従い実額を記録する。

## Issueによる課題管理（2026-12-15承認）

- 未解決の対応・検証不足・仕様判断は `docs/ISSUE_MANAGEMENT.md` に従いIssueへ登録・更新する。Open/Closedの両方と安定キーで重複を調べ、人の本文・担当・ラベル・判断を保持する。
- 引き継ぎ書・作業板には `Refs #番号` を記し、順番・実行記録からIssueの完了条件と証拠へ辿れるようにする。作業の優先順は有効なユーザー判断を引き継ぐ。
- 対象版の検証証拠が揃うまでIssueを完了にしない。検証待ちのPRには `Refs` を使い、自動Closeする `Fixes` / `Closes` は使わない。
- 第2版の全記録は `docs/issue-management/backlog-register.json` から対応Issueへ辿る。解消・重複・複合・範囲定義を区別し、古い行を一律に未解決件数へ数えない。

## 引き継ぎ

- `HANDOFF.md` の先頭の「現在地」（今の commit・完成の 6 条件の済と未・段の進み・次の一手・未回答の問いの番号）は、毎回 **20 行以内で書き換える**。
- その下の項目は、検証まで済んだ 1 区切りにつき 1 項目・15 行以内（日時・branch/commit・やったこと・検証と結果・未確認・次の一手。新しい順）。検証や反映だけを行った回は、直前の項目に書き足す。
- 項目が 10 を超えたら、古い物を `docs/history/` へ移す（2026-11-20 までの分は `docs/history/HANDOFF-until-2026-11-20.md`）。
- 区切りが付いたら commit する。記録だけの commit を重ねず、コードの commit に記録を含める。
- 試験の結果の丸ごとの保存（`docs/verification/**/test-runs/`）は git に足さない（`.gitignore`・今ある分は残す）。結果は `docs/verification/test-history.tsv` の 1 行で残す（`docs/verification/completion-condition-1/run_ci_backend.py` が流すたびに足す）。
- `.company` への報告は案件直下 `REPORT.md` 先頭に追記（直接 `.company` を更新してもよい）。
- 証跡 JSON・再現 script は `docs/verification/` に置き、顧客原本は repo に入れない。

## 読まなくていいもの

- `docs/archive/` に残る 1 件。2025-12 SQLite PoC 期の legacy（`DOCKER_GUIDE.md`、ルートの `docker-compose.yml`/`Dockerfile`/`requirements.txt`/`alembic/`/`tests/`、`.agent/`、ルートの `scripts/*.py` の大半）は 2026-11-28 に消した（ルートの `scripts/` に残るのは cron と復旧の手順が呼ぶ `db_backup.sh`・`ngrok_url_check.sh`・`backup_mirror.py`）。
- `docs/history/` の古い引き継ぎ（必要な項だけ grep で引く。Sprint 0〜2 の履歴を含む）、`REPORT.md` 全文、`docs/2026-07-31-product-audit.md`、旧 Architect OS（`~/.claude/docs/architect-os-reference.md`）全文。
