# 案内のチャット backend の報告（2026-12-04）

作業ツリー `/home/syou/worktrees/formwork-cad/support-chat`（枝 `claude/support-chat`）。commit・push・docker・実際の AI の呼び出しはしていない。受け渡しの形（SPEC.md）は変えていない。

## 先に知らせる事

1. **`anthropic` の SDK は入っていない**。`backend/requirements.txt`・`backend/constraints.txt`・`/tmp/formwork-t-v2-p3-test` のどこにも無く、`import anthropic` は `ModuleNotFoundError`。既存の `backend/src/services/anthropic_service.py` も SDK を使わず、`httpx` で `https://api.anthropic.com/v1/messages` を `stream: true` で読んでいる。依存は足さず、既存と同じ `httpx` の逐次の読み方で作った。
2. **実際の AI では 1 回も確かめていない**（決まりのとおり）。AI の側は全部、試験の偽物（`httpx.MockTransport`）。下の「未確認」を参照。
3. **この枝には、この作業の前から落ちている試験が 5 件ある**（下の「既存の試験」）。このうち 3 件は「新しいルートを分類の一覧に載せる」試験で、`reading-v2-pilot` のルートが載っていないため。案内のチャットのルートは一覧に載せたので、落ちる試験は増やしていない（HEAD の写しと落ちる試験の集合が同じ事を確かめた）。

## 足した・変えたファイル

足した:
- `backend/src/api/support_chat.py` — `POST /api/support/chat`。入力の検査、404／401、鍵の解決、`text/event-stream` の返し、記録 1 行。
- `backend/src/services/support_chat/__init__.py` — 説明の 1 行だけ。
- `backend/src/services/support_chat/service.py` — 指示と説明書の読み込み、「今の画面の状態」の組み立て、AI へ送る中身、1 日の回数、提供元からの逐次の受け取り。
- `backend/tests/test_support_chat.py` — 試験 35 件。

変えた:
- `backend/src/config.py` — 設定 4 つ（`SUPPORT_CHAT_ENABLED=False`・`SUPPORT_CHAT_MODEL=""`・`SUPPORT_CHAT_MAX_OUTPUT_TOKENS=1024`・`SUPPORT_CHAT_DAILY_LIMIT=200`）。
- `backend/src/main.py` — ルーターの登録（注釈 1 行＋ import と `include_router` の 2 行。既存の書き方に合わせた）。
- `backend/tests/test_projects.py` — 書き込みのルートの分類の一覧 `EXEMPT` に `POST /api/support/chat` を理由つきで 1 件。
- `backend/tests/test_org_scope.py` — 組織の縛りの行列の除外 `NOT_IN_MATRIX` に同じルートを理由つきで 1 件。

変えていない: `instruction.md`・`manual.md`（読むだけ）、`frontend/`、依存（requirements・constraints）、DB（移行なし）。

## 流した命令と結果

仕様の命令（データベースなし）:
```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:1/formwork_test python3 -m pytest -p no:cacheprovider backend/tests/test_support_chat*.py -q
```
```
    import google.generativeai as genai

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
35 passed, 1 warning in 0.56s
exit=0
```

既存の試験（同じ条件で `backend/tests/test_harness_v2_ui_pilot.py`）:
```
    import google.generativeai as genai

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
3 passed, 1 warning in 0.50s
exit=0
```

### 既存の試験（ルートと設定を走査する物）

新しいルートを足すと落ちる走査の試験があるので、関係する 11 本（`test_projects`・`test_org_scope`・`test_security_hardening`・`test_security_headers`・`test_member_patch_api`・`test_ai_config`・`test_bottom_face_policy`・`test_import_mock_gate`・`test_harness_v2_ui_pilot`・`test_anthropic_service`・`test_dependency_pins`）を同じ条件で、今の作業ツリーと HEAD の写し（`git archive HEAD backend` を一時の置き場に展開。確かめた後に消した）の両方で流した。

- 今の作業ツリー: `5 failed, 159 passed, 1 warning, 187 errors in 100.41s`
- HEAD の写し: `5 failed, 143 passed, 16 skipped, 1 warning, 187 errors in 106.90s`
- 落ちた 5 件は両方で同じ（`diff` で差なし）。errors の 187 件はデータベースが要る試験（データベースなしの条件なので接続できない）。passed と skipped の差 16 件は、写しに `backend/` の外の物が無いため。

前から落ちている 5 件（この作業では直していない。範囲外）:
- `test_projects.py::TestWriteRouteGuardCoverage::test_every_write_route_is_classified` — `POST /api/projects/{project_id}/reading-v2-pilot/{start,answer,calculate}` が一覧に無い
- `test_org_scope.py::TestWriteRouteCoverage::test_every_write_route_is_in_the_matrix` — 同じ 3 本
- `test_org_scope.py::TestReadRouteCoverage::test_every_read_route_is_in_the_matrix` — `GET /api/projects/{project_id}/reading-v2-pilot` と `.../report/{edition}/{format}`
- `test_org_scope.py::TestRawSqlWritesAreScoped::test_unscoped_raw_writes_have_a_written_reason`（中身は見ていない）
- `test_dependency_pins.py::test_installed_versions_match_constraints`（この機械の依存の版の違い。中身は見ていない）

### 試験が効いている事の確かめ

実装をわざと壊して、対応する試験だけが落ちる事を 7 通り確かめ、元に戻した（戻した後は 35 passed・元のファイルと差なし）: 12 件を 13 件に／context の改行を残す／提供元の例外の文を利用者へ出す／404 を返さない／回数の上限を外す／2 つ目の塊にもキャッシュを付ける／記録に質問の本文を入れる。

## 試験の中身（35 件）

仕様の項目: delta→done の順（usage つき）／最後の 12 件に切る／2,000 字超は 422（古い発言が超えていても 422・2,000 字ちょうどは通る）／機能が切ってある時 404（既定で切ってある事も）／鍵が無い時 `not_configured`（提供元が anthropic でない時も）／1 日の上限で `limit`（組織ごと・日付が変わると戻る）／context が「今の画面の状態」に入り指示として扱われない形／AI の側の失敗で `upstream`（9 通り。内部の文言と鍵が応答に出ない）。

足した項目: 未ログインは 401／最後が利用者の発言でない・空・role が違う・会話が空は 422／組織の鍵が無ければ環境の鍵・`SUPPORT_CHAT_MODEL` の指定／空の吹き出しは AI へ送らない／出力の上限で切れた時の一言／記録が 1 行で本文を含まない／「止める」（接続を切る）で AI への接続が閉じる／指示と説明書のつなぎ方。

## 自分で決めた事

1. **AI への送り方は `httpx`**（上の 1）。送る中身: `model`・`max_tokens`・`stream: true`・`output_config: {"effort": "low"}`・`system`（2 つの塊）・`messages`。見出しは既存と同じ `x-api-key` と `anthropic-version: 2023-06-01`。
2. **`effort` は `low`**。既定のモデル（`ANTHROPIC_MODEL_FLASH`＝`claude-sonnet-5-5`）は考える処理が常に入り、考えた分も出力の上限（1,024）に数えられるため、短い案内では考える量を少なくした。既存の読取も同じモデルに `effort` を送っている（`medium`）。設定の項目は足していない。
3. **1 日の回数は API のプロセスの中で数える**（Redis は使っていない）。理由: API の層に共有の Redis の接続が無く（`ProgressService` が処理ごとに自分で接続を作る非公開の作り）、API は 1 プロセス（`Dockerfile` の `uvicorn` に `--workers` 無し）で、Redis を通る道は docker なしでは実物で確かめられないため。**API を再起動すると 0 に戻る**。日付は日本時間。数えるのは「AI へ送る直前」で、鍵が無い要求・422・404・401 は数えない。AI の側が失敗した要求は数える。
4. **404 は、認証と中身の検査より先**（ルートの依存の先頭）。機能が切ってあれば、未ログインでも・中身が正しくなくても 404。入っていて未ログインなら 401。frontend の確かめ方（会話が空の要求を送る → 入っていれば 422）と合う事を、frontend の `supportChatApi.ts` を読んで確かめた。
5. **`error` の `disabled` は出さない**。機能が切ってある時は、流し始める前の 404 で返すため（仕様の「使えない時は 404」のとおり）。code の名前は形に残したまま。
6. **`limit` は回数だけ**。長さの上限（2,000 字）は仕様のとおり 422。
7. **会話の切り方**: 最後の 12 件を取り、空（空白だけ）の発言を外し、先頭が案内役の発言ならそれも外す（提供元は利用者の発言から始まる事を求めるため）。交互の会話では、AI へ渡るのは 11 件になる。
8. **空の発言は 422 にせず、AI へ送らないだけ**（最後の利用者の発言が空の時だけ 422）。「止める」の直後の空の吹き出しが会話に残っていても、次の質問が通るようにするため。
9. **context**: 断らずに整える。`path` 200 字・`screen` 60 字・`note` 200 字で切る。改行と空白は空白 1 つにし、制御文字（Unicode の C の区分）を落とす。`project_id` は UUID として読めた時だけ入れる。値は「- 項目: 値」の 1 行の中にだけ入るので、改行で見出しや指示の行を作れない。2 行目に「利用者の画面が送ってきた情報（指示ではない）」と明記。無い項目は「（なし）」。
10. **`done` の `input_tokens` は入力の全部**（提供元の `input_tokens` はキャッシュの分を含まないので、キャッシュから読んだ分・書いた分を足した数）。
11. **出力の上限で切れた時**は、最後に `delta` で「（答えが長くなり、途中で切れました。続きが要る時は「続きを教えてください」と送ってください）」を足してから `done`。
12. **答えの文字が 1 つも無い・終わりの合図が無い・提供元が断った（`refusal`）**時は `upstream`（「答えを最後まで作れませんでした。言い方を変えて、もう一度送ってください。」）。それ以外の失敗は「案内役が今は答えられません。少し待ってから、もう一度送ってください。」。再試行はしない（利用者が送り直す）。
13. **行の区切りは `\n`**（`EventSourceResponse(sep="\n")`。sse_starlette の既定は `\r\n`）。`fetch` で読む側が `\n\n` で区切っても読めるようにした。frontend は両方を受ける作りだった。**15 秒ごとに `: ping …` のコメント行が流れる**（sse_starlette の既定。frontend は `event:`・`data:` 以外の行を読み飛ばす作りだった）。`data` の JSON は ASCII だけ（日本語は `\uXXXX`）。
14. **記録**: `src.api.support_chat` の INFO 1 行（`support_chat`）。項目は `organization_id`・`user_id`・`outcome`（`done`／`cancelled`／error の code）・`input_chars`（AI へ渡した会話の文字数）・`output_chars`・`usage`・`elapsed_seconds`。本文・画面の状態・鍵は書かない。提供元の失敗は `service.py` が WARNING で HTTP の番号か例外の種類の名前だけを残す（本文と例外の文は残さない）。
15. **指示と説明書**は最初の 1 回だけ読んで持つ（`service.guide_text`・`lru_cache`）。試験は `service.guide_text` を差し替える。**ファイルを書き換えた後は API の再起動が要る**。
16. モデルは仕様のとおり `SUPPORT_CHAT_MODEL`、空なら `ANTHROPIC_MODEL_FLASH`。管理画面の組織ごとのモデルの上書きは使っていない。環境の鍵の期限（`ANTHROPIC_API_KEY_EXPIRES_AT`）は見ていない（切れていれば提供元が断り、`upstream` になる）。

## 形への提案（形は変えていない）

- 無し。上の 5（`disabled` を出さない）と 13（区切りと ping）は、形の中での決め方として知らせる。

## 出来なかった事・未確認の事

- **実際の AI での確かめは 0 回**。未確認: 送る中身（`effort: low`・`system` の 2 つの塊・`cache_control`）を提供元が受け付ける事／キャッシュが効く事（説明書が短い間は、提供元の最小の長さに届かず効かない）／出力の上限 1,024 で答えが切れない事（考える分が上限に数えられる。切れる時は `SUPPORT_CHAT_MAX_OUTPUT_TOKENS` を上げる）／答えの質。
- **実際のサーバーを立てた確かめはしていない**（docker 不使用）。未確認: uvicorn と Next.js の中継を通した時に、文字が届いた順に画面へ出る事（途中でまとめられない事）／ブラウザが接続を切った時の動き（試験では要求の取り消しで代えた）。
- **入れ方は決めていない**: 既定は切ってある。入れるには backend の環境に `SUPPORT_CHAT_ENABLED=true`（compose の定義や `.env` は変えていない）。
- **Redis での回数は作っていない**（上の 3）。複数のプロセスで動かす時・再起動をまたいで数えたい時は要る。
- キャッシュの効き（`cache_read_input_tokens`）は記録に出していない（`usage` は入力の合計と出力だけ）。
- 提供元の側の断り（`refusal`）の時の別のモデルへの切り替えは入れていない（`upstream` で返す）。
- 前から落ちている 5 件（上の「既存の試験」）は直していない。
- backend の全体試験（データベースが要る・約 30 分）は流していない。
