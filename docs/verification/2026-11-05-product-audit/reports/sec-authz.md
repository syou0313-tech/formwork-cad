# 権限・組織分離の総点検（担当キー: sec-authz）

対象: formwork-cad（型枠積算CAD） 作業ツリー `codex/cad-preflight-bottom-audit`
隔離環境: 画面 http://127.0.0.1:3811 ／ API 直 http://127.0.0.1:8811 ／ 使用組織 e・f ／ X-Forwarded-For 198.51.100.12
検証スクリプト: `/tmp/claude-1000/-home-syou/<id>/scratchpad/audit/work/sec-authz/`（lib.py / xorg.py / xref.py / xsnap.py / roles.py / escalate.py / userdel.py / sse.py 他）

## 概要

組織分離（他組織の資源への越権）は、API 約120経路のうち代表 92 経路を組織 f の利用者（member/owner）と未認証から実測した結果、**全経路が期待どおり 404／401 を返し、組織 e のデータは 1 バイトも変化しなかった**。ID を受け取る経路（project/floor/member/grid/opening/snapshot/drawing/schedule/task）の親子検証、管理系の自組織スコープ、AI キー・単価の組織別分離、監査ログのテナント境界、転籍招待のブルートフォース抑止は、いずれも着実に作り込まれている。コード内コメントが主張する「是正済み」事項の多くは、現在の実装でも実際に効いていることを実測で確認した。

一方で、**組織分離そのものの前提である「ログイントークンの真正性」が、本番（試用）スタックでは成立していない**。稼働スタックは `DEBUG=true` のため本番設定検証が発火せず、JWT 署名鍵が `config.py` の開発既定値のまま（＝ソースに平文で載っている公開値）で動いている。この鍵は全利用者・全組織・全インストールで共通の定数なので、トークン署名の検証は事実上機能しておらず、権限・組織分離の層全体がその上に乗っている。これを最上位の指摘とする。これに加えて、管理者による owner 招待での役割昇格、スナップショット復元経由の数量値の検証迂回、設定保存者を削除できない 500、進捗ストリームの DB 接続滞留を指摘する。

積算式・丸め・控除・DB スキーマ・稼働反映に触れる調整案は「承認と計画が要る領域」と明記した。

## 良い点（根拠つき）

- **横断的な組織分離（越権不可）**: `xorg.py` で member-f / owner-f / 未認証から e の 92 経路を実測。全件が期待ステータス（他組織 404・未認証 401）で、攻撃前後の e の指紋（project_sha・snapshots 2・drawings 1・schedules 1・oplogs 8・task COMPLETED）は完全一致。`deps.py` の `get_current_org_id` が JWT のクレームではなく毎回 DB の `current_user.organization_id` を使い、各 service が親子 JOIN（floor→project→org、member→floor→project→org 等）で絞っているため。
- **ID の親子検証**: `members.verify_grid_refs` が「他組織どころか別階の通り芯」すら弾く（`xref.py` A/B で 404）。部材の出所図面（`_verify_source`）、開口一括の member_id（`xref.py` E で 400「部材が見つかりません」）、対の案件 `related_project_id`（他組織は 404）も同一組織・同一案件に閉じている。
- **役割の分離**: `roles.py` で viewer-e の書込 54 経路すべてが 403、viewer-e・member-e の管理系 20 経路すべてが 403、member-e の他人作成案件への承認/削除/取消が 403。承認・取消ロールの段差（作成者 or admin / owner）も実測どおり。
- **BackgroundTask のテナント境界**: `spatial-calc/tasks/{id}`（照会）と `/cancel`（中止）は自組織の行だけに 404 を返す（`xorg.py`）。モデルコメントが述べる「A 社トークンで B 社タスクを FAILED にできた」旧欠陥は是正済み。
- **AI キー・単価の組織別分離と秘匿**: `aiconfig.py` で e が登録した偽キーは f の応答に出ず、API 応答・`docker logs`（backend/celery とも 0 件）・DB の `organization_settings.value_encrypted`（Fernet 暗号文 `gAAAA…`・平文一致 false）のいずれにも平文が出ない。取得時はマスク表示（末尾4文字）のみ。単価も組織ごとに独立（e=4321 円 / f=null）。
- **AI エージェントのトークン検証**: 確認トークンは発行者本人（user_id 一致）・自組織（project org 再検証）に縛られ、f が e のトークンで execute → 404、viewer-e の restore → 403（`aiagent` 検証）。
- **転籍受諾のブルートフォース抑止**: 未認証の accept-transfer は slowapi 5回/分/IP ＋ 招待1枚あたり5回で二段に縛られ、実測で 5 回目に 429（`transfer.py`）。
- **自分自身・owner の削除保護**: owner の自己削除 400、admin による利用者削除 403、owner 削除 400（`userdel.py`）。

## 指摘（重大度順）

### 1. [critical] 本番スタックの JWT 署名鍵が公開既定値のまま＝トークン偽造で任意利用者・任意組織になりすまし可能

- **根拠（executed + code-read）**:
  - 既取得事実（ハーネス）: 稼働スタックは `DEBUG=true`、JWT 署名鍵は `config.py` の既定値と一致。隔離環境も同一系統（`DEBUG=true`・鍵未設定＝既定値）。
  - `backend/src/config.py:20` `DEFAULT_JWT_SECRET_KEY = "<既定の署名鍵>"`（ソースに平文・リポジトリに存在）。`config.py:139` 本番検証は `if self.DEBUG: return self` で、**DEBUG=true だと既定鍵チェック（`_check_jwt_secret_key`「誰でもログイントークンを偽造できます」）が一切走らない**。
  - `backend/src/core/security.py:109` `jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=["HS256"])`。`deps.get_current_user` は署名検証後 `sub` の user_id で DB を引くだけ。
  - 隔離環境で、既定鍵を使って viewer 権限の利用者が「自組織 owner の user_id を sub に持つアクセストークン」を自作し、cookie に載せたところ、`GET /api/auth/me` が 200 で当該 owner を返し、`GET /api/admin/users` 200（件数4）、owner 限定の `PUT /api/organizations/current`（組織名変更）が 200 で通った。有効期限 10 年のトークンも 200。署名を 4 文字壊したトークンだけが 401（`escalate.py` の 2 節）。
  - user_id は `GET /api/organizations/current/users`（全ロールが呼べる）で自組織の owner まで列挙でき、`DEBUG=true` の SQL エコーで UUID・JWT・bcrypt ハッシュ・招待トークンがコンテナログに平文で出る（backend ログに `eyJhbGci…` 72 行、`$2b$` 16 行を確認）。
  - 派生被害: `backend/src/core/crypto.py` は Fernet 鍵を JWT_SECRET_KEY から SHA-256 で導出する。鍵が公開既定値である以上、DB ダンプを得た者は保存済み AI API キー（他社契約のキー）を復号できる。
- **影響**: 認証・認可の土台であるトークン真正性が無効。最低権限の閲覧専用アカウントでも、自組織の owner の user_id を列挙して owner トークンを自作でき、承認・取消・利用者削除・AI キー登録・単価変更まで到達する（＝本監査で確認した組織分離・役割分離の層がすべて迂回される）。公開 URL（ngrok→frontend→/api/* →backend）経由でも、frontend middleware は cookie の有無しか見ず真正性は backend 任せのため、偽造 cookie はそのまま通る。他組織の user_id を入手できれば他組織へのなりすましも成立する。
- **調整案（推奨1案）**: `.env.prod`（稼働スタックの backend/celery が読む env）に `JWT_SECRET_KEY=`（`openssl rand -hex 32` の出力）を設定し、`DEBUG=false` で再起動する。これにより `config.py` の本番検証（既定鍵・空・短すぎを名指しで停止）が発火し、同時に SQL エコー（LOG に秘密が流れる）と `/docs`・`/openapi.json` の無認証公開も止まる。鍵変更で既存の refresh_token は無効化され再ログインが必要、かつ保存済み AI キーは復号不能になり再入力が必要（`crypto.py` の仕様）——檀社長に一度だけ再ログイン・AI キー再登録を依頼する運用で吸収する。`DEBUG=false` にできない事情がある場合でも、`JWT_SECRET_KEY` と `crypto` の鍵分離（専用 env）だけは先に入れる。**稼働反映を伴うため「承認と計画が要る領域」**。既存の秘密（旧トークン・ログに出た値）はローテーション対象として扱う。
- **目安**: M（鍵設定と再起動は短いが、再ログイン/AI キー再入力の段取りと DEBUG=false 化の影響確認を含む）

### 2. [medium] 管理者（admin）が role=owner の招待を発行でき、組織オーナーを自作して昇格できる

- **根拠（executed + code-read）**: `invitations.create_invitation` の権限チェックは `has_permission(role, Role.ADMIN)`（owner/admin 可）のみで、**招待する役割 `data.role` に上限が無い**（`invitations.py:244-258`・`Role(data.role)` の妥当性だけ検証）。`escalate.py` 1 節で、admin の tmpadmin-f が `{"email": "newowner-f@…", "role": "owner"}` の招待を 200 で作成→受諾で role=owner の新規アカウントが成立→その新アカウントで owner 限定の組織名変更が 200。生成された owner は owner 削除保護で元 owner からも消せない（`DELETE …/users/{id}` が 400「オーナーを削除することはできません」）。
- **影響**: 組織内の権限階層（admin < owner）が招待経路で崩れる。招待された admin が、自分の管理下の新規メールで owner を量産・自己昇格でき、しかも元 owner はそれを削除できない。owner と admin の差分（利用者削除・組織名変更・承認取消の一部）を admin が実質取得する。クロステナントではないが、組織運用（誰が最上位権限を持つか）の統制が効かない。
- **調整案（推奨1案）**: `create_invitation` に「招待できる役割は自分の役割以下」の検証を入れる（admin は owner を招待不可＝`has_permission(current_user.role, Role(data.role))` を要求し、owner だけが owner を招待可能にする）。あわせて転籍招待（`allow_transfer=true` の role=owner）にも同じ上限を適用する。UI 側の役割選択肢も呼び出し元の役割で出し分ける。
- **目安**: S

### 3. [medium] スナップショット復元が、通常の部材 API なら弾かれる値を検証なしで取り込み、再計算でも訂正されない数量として確定する

- **根拠（executed + code-read）**: `POST /api/projects/{id}/snapshots` は `data`（クライアントが丸ごと送れる）を保存し、`restore_snapshot`→`SnapshotService.restore_project_data` が `formwork_area`・`concrete_volume`・`is_locked` を含む行をそのまま INSERT する（`snapshot_service.py:306-355`）。`xsnap.py` の 5 節で、組織 f の member が自案件へ `width=900`（通常の部材追加 API は `_validate_dimensions` で 400「0〜5 m」）や `is_locked=true` + `formwork_area=12345.67`（通常は計算で導出され人は直接書けない）を注入し、復元が 200。続く再計算（`ui_snapshot.py`／`xsnap` 後の recalc）でロック部材 FORGED は `MEMBER_WRITABLE_PREDICATE`（ロック除外）により 12345.67 のまま残り、BIG は 3,240,000 m²（900×900 由来）として計算され、`GET …/calculation` の total と `export/internal-breakdown/rows`（柱 3,252,345.67 m²）、案件一覧（calculation_status=calculated）に「計算済み」として流れた。画面の手動スナップショットは `snapshotsApi.create(id, {data: currentProject})`（`SnapshotModal.tsx:53`）で、保存内容がクライアント由来であることを確認。
- **影響**: 他組織の越権ではない（自組織・自案件内）が、重大度基準の「数量が気づかれないまま誤る」に該当する。スナップショット復元が、入口（部材 API の寸法検査・ロック/数量の非直書き）を迂回して任意の面積・ロック・体積を注入できる経路になっており、改ざん値が再計算でも上書きされず「計算済み」バッジ付きで内訳書と提出総量に乗る。クライアント（または通信を細工した者）が送った `data` をサーバが信頼する設計のため、検算の網の外で数量が動く。
- **調整案（推奨1案）**: 復元時に注入される行を、取込経路と同じ検証に通す。具体的には `restore_project_data` が各 member を作る前に `members._validate_dimensions`（寸法上限）を適用し、`formwork_area/formwork_area_sfcgal/concrete_volume/effective_area` は復元時に採用せず「復元後は要再計算（既に `mark_stale` 済み）＝計算が導出する」方針に統一する（＝クライアント由来の数量値を確定値として保存しない）。`is_locked` の復元を許すなら、ロック由来で計算をスキップする前にその面積が計算で裏取りされていることを保証する。**積算値・ロック・DB 書込に触れるため「承認と計画が要る領域」**（期待値の部材別照合が前提）。最小案（スキーマに `restored` 印だけ付ける）は採らない——数量の真正性を回復しないため。
- **目安**: L（仕様判断＋独立期待値での照合を伴う）

### 4. [medium] 設定を保存した利用者／AI 取込を開始した利用者を削除すると 500 になり、利用者を無効化・削除できない

- **根拠（executed + code-read）**: `userdel.py` c 節で、AI モデル名上書きを保存した tmpadmin-f を owner-f が削除→`500 内部エラー`。backend ログに `update or delete on table "users" violates foreign key constraint "organization_settings_updated_by_fkey"`。FK 一覧（読取）で `organization_settings.updated_by → users ondelete=NO ACTION`、`import_sessions.created_by → users ondelete=RESTRICT`。`User` モデルには `organization_settings`／`import_sessions` への relationship が無いため ORM の FK NULL 化が働かず、`organizations.remove_organization_user` は IntegrityError を捕捉しない（`organizations.py:171` `await db.delete(target_user)`）。一方 projects/invitations は User の relationship 経由で created_by/invited_by が NULL 化され、案件を作った tmpmember-f の削除は 200・案件は残り監査ログは「(削除された利用者)」になった（b 節）。
- **影響**: AI キー/モデル/単価を一度でも保存した管理者、または AI 取込を開始した利用者を、管理画面の「利用者削除」から外せない（500 で詰まる）。退職者のアクセス停止という権限運用の主要フローが、設定担当者・取込実行者に対してだけ完了できない。500 は原因が利用者に見えず（「内部エラー」）、自力回復もできない。
- **調整案（推奨1案）**: `organization_settings.updated_by` と `import_sessions.created_by` を `ON DELETE SET NULL`（監査性を保つなら設定は SET NULL、取込セッションは用途次第で SET NULL か、先に当該行を整理）へ揃える alembic を追加し、`updated_by`/`created_by` を nullable 化する。あわせて `remove_organization_user` で IntegrityError を 409（「この利用者は組織設定の更新者として参照されています」等）に翻訳して 500 を潰す。**スキーマ変更を伴うため「承認と計画が要る領域」**（`backend/alembic/` のみ・手書き SQL 禁止の規約に従う）。
- **目安**: M

### 5. [medium] 進捗ストリーム（SSE）が切断・完了後も DB 接続を「トランザクション中」のまま保持し、接続プールを枯渇させうる

- **根拠（executed + code-read）**: `calculation_stream.py` の `event_generator` は毎ループ `await db.commit()` して最新を読むが、REPEATABLE READ では次の `execute` で再びトランザクションが開く。`sse.py` で viewer-e が未計算案件に対し SSE を3本開き10秒で閉じたところ、閉じて4秒後も `pg_stat_activity` に該当3接続が `idle in transaction` のまま残り、139 秒後も解放されず、backend ログに `The garbage collector is trying to clean up non-checked-in connection …`（4件）。通常フロー（recalc→stream を complete まで→閉じる、`sse_normal.py`）でも接続が1本 `idle in transaction` で増えた。隔離環境は小規模プールで、観測時すでに3接続が常時 idle-in-transaction。
- **影響**: CAD 画面の積算は SSE で進捗配信するため、利用者がタブを閉じる・回線が切れる・ウォッチドッグでフォールバックするたびに「トランザクションを抱えたまま返らない接続」が積み上がる。少数の利用者・少数の中断でも Default Lane の接続プールが枯渇し、API 全体が応答不能になりうる（「巨大な要求でサービスを止められないか」に該当）。idle-in-transaction はテーブルの VACUUM 阻害など二次被害も招く。試用は1社だが、複数タブ・再読込の多い実運用で現実的に起きる。
- **調整案（推奨1案）**: SSE ジェネレータが DB セッションを長期保持しない形にする。ループ内はポーリングのたびに短命セッション（`get_db_session()` のような with スコープ）で1クエリだけ実行して即コミット/クローズし、`finally` で確実に解放する。あるいは進捗の配信元を `background_tasks` のポーリングから Redis の進捗キー（`ProgressService`）購読へ寄せ、リクエストスコープの DB セッションを掴み続けない。切断検知（`request.is_disconnected()`）後にセッションが閉じることを `pg_stat_activity` で再確認する。
- **目安**: M

### 6. [low] 管理者は任意の他組織の既存利用者あてに role=owner の転籍招待を作成でき、トークンが応答に直接返る（メール配送不要）

- **根拠（executed + code-read）**: `transfer.py` で admin-f が member-e（他組織）あてに `allow_transfer=true, role=owner` の招待を 200 で作成でき、`invitation_link`（トークン入り）が応答本文に返る。未認証の `verify/{token}` は 200 で `existing_account=true` と**招待元組織名**を返す（＝「このメールがシステムに存在するか」を他社管理者が判定できる存在オラクル）。成立には本人の現在パスワードが必須で、5回/分/IP＋招待5回で抑止。ただし招待の作り直しで招待あたりの試行枠はリセットされる（作り直し後の1回目が「残り4回」）。モデル/ファイルの docstring はこの設計論点（誰が転籍招待を出せるか）が未決であると明記している。
- **影響**: なりすまし成立にはパスワードが要るため直接のアカウント奪取には至らず、slowapi の IP レートで総当たりは抑えられる。残る実害は、(a) 他社利用者の存在確認（メール存在オラクル）、(b) パスワードが弱い場合の（throttle 下での）総当たり標的化、(c) role=owner 転籍が許される点（指摘2 と同根）。
- **調整案**: 指摘2 の役割上限を転籍にも適用し、転籍招待の作成を「移動先組織の owner」に限定、または「移動元の同意（二段承認）」を要件化する（docstring の未決事項の決着）。存在オラクルは 1 メール 1 組織の制約上完全には消せないが、`verify` が招待元組織名を未認証に返すのは絞れる。アーキテクチャ判断を伴うため**計画が要る領域**。
- **目安**: M

## 未確認範囲（not_checked）

- 外部 AI（Anthropic/Gemini）を実際に呼ぶ取込・頁分類・符号表読取の内部挙動。本担当は AI 呼び出し不可のため、mock・存在しない図面 ID・組織スコープのみ実測し、実 AI 経路のテナント混在は静的読解にとどめた。
- 約120経路のうち、役割チェックは viewer の全書込＋全管理系と代表経路を実測。全ロール×全経路の網羅ではない（member→owner 限定操作の一部、admin の案件横断操作の一部は代表確認）。
- `import_sessions`／`import_candidates`／`import_tile_checkpoints` の組織スコープは静的読解（organization_id 列・親子 FK）にとどめ、実データでの越権は未実測。
- 承認・取消・積算タスクの同時実行（競合・二重適用）の実レース。静的には `with_for_update`・冪等トークン・partial unique index を確認したが実測はしていない。
- Redis の進捗キー（`formwork:progress:<task_id>`）を Redis へ直接接続して他組織分を読めるか。API 経由（SSE・task-status）は組織スコープで塞がれていることは確認したが、Redis 直アクセス面（6379 は試用では未公開）は未検証。
- フロントエンド（画面）での権限 UI 出し分けと、実画面での越権操作の見え方（本担当は API 中心に実測）。
- 稼働スタック（3800/8800）そのものでの再現は行っていない（送信禁止）。本報告の実測はすべて隔離環境（3811/8811・同一イメージ/同一ソースの写し/同一設定系統）で行い、設定一致（DEBUG=true・既定鍵）は既取得事実に依拠している。
