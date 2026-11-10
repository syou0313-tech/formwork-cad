# 実画面の確認：積算の設定と底盤の提案（2026-11-11）

- 担当: 実画面の確認だけ。製品のコード（`frontend/src`・`backend/src`）は変えていない。commit していない。
- 実施: 2026-11-11 05:29〜06:00（日本時間）。同じ機械で主担当のサーバーの全体試験が並行していた（待ちは長めにした）。
- 公開中の環境（`formwork-*-dev`、ポート 3800・8800・5434・6379・4041、`:latest` のタグ）には触れていない。`docker compose` は使っていない。

## 1. 結論（数）

| 項目 | 結果 |
|---|---|
| 対象の commit | `20211d8`（`20211d8ab5266f87bae29410962860cfc9e8002a`。ALL_DONE の 1 行目）。frontend の木 `57e2837e73297bbe217908549c53a174c461c861` |
| 画面イメージ | `formwork-cad-frontend:quantity-options-20211d8` ＝ `sha256:61652cab9108238cee0e5aeebd22914d9710878649f8779228a0d83e2b0dd124`（05:33:38 作成・328,593,972 バイト・BUILD_ID `Ty5WNjo932P7Sab3KYU0E`・Next 15.5.29＝package-lock と同じ）。タグは残してある |
| API・処理担当・DB | `isolated_stack.py up 20211d8`（画面の確認は stack `7010f5e8`、回帰の確認は `c78115d5`）。どちらも alembic は head・処理担当は pong・片付けは `clean: true` |
| 画面の確認 1366×900 | 19 件中 19 件成功 |
| 画面の確認 1920×900 | 19 件中 19 件成功 |
| page error | 0（両幅） |
| 意図しない書込要求 | 0（両幅）。許可した書込は各幅 11 件で、方法・パス・本文がすべて期待どおり・応答はすべて 200 |
| API の 400 以上 | 0（両幅）。console error 0・外への要求 0（Google Fonts の CSS は空で返した。各幅 4 回） |
| 横のはみ出し | 無し（各幅 6 場面で `scrollWidth <= innerWidth`） |
| 回帰（底受けタブ・入力確認・取込の画面・/admin） | 8 件中 8 件成功（各幅 4 件）。書込はログインだけ・page error 0・API の 400 以上 0 |
| 合成データの確認（HTTP API） | 13 件成功（回帰の環境でも 13 件成功）。確認の前に初めの状態へ戻す確認 6 件 × 2 回成功 |
| 画面の検証の入口（CI と同じ順） | 型検査 0（型の誤り 0）／静的検査 0（誤り 0・警告 59）／試験 0（2 回目: 72 ファイル中 71 成功・1 skip、1020 件中 1015 成功・5 skip、未処理のエラー 0）／ビルド 0（11 ページ）。試験の 1 回目の 2 件失敗は私の取り出し方の不足（6 章） |

結果の JSON は `ui-results.json`（まとめ）、`browser-1366.json`・`browser-1920.json`（画面の確認）、`regression.json`（回帰）、`data.json`・`data-regression.json`（合成データ）、`gates.json`（検証の入口）、`image.json`（画面イメージ）、`stack.json`・`stack-regression.json`（隔離環境）。

## 2. 環境とやり方

- **元ソース**: 作業の途中で worktree に他の担当の未コミットの変更が入った（e3bcb16 の後）。worktree を混ぜないよう、`git archive 20211d8 frontend` を作業用の場所へ取り出し、各ファイルが commit と同じこと（273 ファイル・差 0）を確かめてから使った。ビルドの文脈は、20211d8 の worktree の `frontend/` と同じ中身（git の無視対象で `.dockerignore` に無いファイルは無い）。
- **画面イメージ**: `docker build -t formwork-cad-frontend:quantity-options-20211d8 <取り出し先>/frontend`（build arg なし・compose の frontend と同じ Dockerfile）。apk と `npm ci` の層は以前のビルドの再利用、`npm run build` は 205 秒。イメージに compose のラベルは無い。
- **API・処理担当・DB**: `FWQO_STATE_DIR=<作業用の場所>/fwqo-ui-stack`（権限 700）で `python3 -I isolated_stack.py up 20211d8 --record ui/stack.json`。backend は 20211d8 の `backend/` を凍結したもの（木 `be61fd1…`）を `formwork-cad-backend:constraints-check-20261110` で動かす。公開は API の 127.0.0.1:8831 だけ。
- **画面コンテナ** `fwqo-ui-frontend`: isolated_stack の内部ネットワーク（外へ出られない）につなぎ、`--add-host backend:<API の内部の IP>`（Next の rewrites が `/api/*` を `http://backend:8000` へ中継するため）。環境変数は compose と同じ 3 つ（`NEXT_PUBLIC_API_URL=http://localhost:8800`・`BACKEND_URL`・`BACKEND_INTERNAL_URL`）、メモリ 1536m（compose と同じ）・CPU 1。ポートは公開せず、ホストからコンテナの内部の IP:3000 へ届いた（`/login` 200、中継の `/api/health` は healthy）。コンテナから外へは `Network unreachable`。確認の後に削除した。
- **ブラウザ**: worktree の `frontend/node_modules` の `@playwright/test` と chrome-headless-shell 1217（時刻帯 Asia/Tokyo）。ログインは画面のログイン画面から合成の所有者で（パスワード等の値は記録していない）。非 GET 要求は、その操作の間だけ許可した形（方法・パス・本文）に合うものだけ通し、ほかは止めて失敗に数える仕組み。外への要求は止め、Google Fonts の CSS だけ空で返す。
- **元ソースの指紋**: 画面の部品 13 ファイル（回帰は 7 ファイル）の sha256 を確認の前後で取り、確認の間に変わらないこと・commit の中身と同じことを確かめた（`source_unchanged`・`matches_commit` とも真）。

## 3. 合成データ（`ui_data.py seed`・HTTP API・顧客のデータは無し）

| 案件 | 中身 | 確かめたこと（API） |
|---|---|---|
| P「画面確認 積算の設定と底盤（合成）」 | 1F（0m）: FS1 床板（6×6×0.3、下端 -0.300m）・W1 壁（FS1 の上に立つ）・C1・C2 柱／1F-B（0m）: GB1 大梁（1F の W1 と立体が重なる）・S1B 床板（`on_ground=true`）・DS1 土間（`on_ground=true`）／2F（3m）: S2 床板（上に W2 が立つだけ）・G1 大梁・W2 壁 | 積算（HTTP→処理担当）の後、積算準備に `calculation_settings`（4 つとも既定）・`base_slab_candidates`（FS1・S1B の 2 件。土間 DS1・壁が立つだけの S2 は出ない）・`floors_share_elevation`（1F・1F-B）。FS1 の理由は「案件の床板で最も低く、高さ 0m（1 階の床の高さ）以下にあります（下端 -0.300m）」「名前に「FS」を含みます」「上に壁が立っています（W1）」、S1B は「取込で地盤上の床と判定されています」。柱があるので「柱が0本です」は出ない。既定と同じ値を書く・外すだけでは要再計算にならない（5.1） |
| Q「画面確認 承認済み（合成）」 | 1F: FS9 床板・C9 柱 | 積算→対応範囲（確定を妨げる項目 0）→承認 200。承認済みの積算の設定の PUT は 409（「承認（確定）済みのため変更できません…」）で値は変わらない |
| R「画面確認 柱の無い案件（合成）」 | 1F: 壁 2 枚だけ | ラーメン構造のままで「柱が0本です」（「壁式構造なら「積算の設定」で壁式構造を選んでください。そうでなければ拾い漏れの可能性があります。図面と見比べてください」） |

「高さが同じ階があります」は積算の前の積算準備には出ず、積算の後に出た（`data.json` の `seed.main_before_recalc`）。部材の立体が積算で作られるためで、主担当の指示（積算を回してから確かめる）どおり。

## 4. 確かめたこと（両幅で同じ 19 件・すべて成功）

| # | 確認 | 主な中身 |
|---|---|---|
| 1 | 合成の所有者でログインして CAD 画面 `/projects/<P>` | 書込はログインの 1 件だけ |
| 2 | 積算準備のチップ | 「積算の設定」（4 つの今の扱いと「積算の設定を開く」）、「底盤の可能性がある床板」（候補 2 行＝FS1・S1B。理由 4 つ。候補ごとに「底盤として扱う（底面型枠を計上しない）」「床板として扱う（底面型枠を計上する）」、さらに「2 件とも底盤として扱う…」「2 件とも床板として扱う…」）、「高さが同じ階があります」（「高さ 0 m：1F・1F-B」）。土間 DS1・S2・W2 は候補に無い。「柱が0本です」は無い |
| 3 | ヘッダーの「その他」→「⚙ 積算の設定を変える」 | 画面が開き、メニューは閉じる。「すべて既定（基準どおり）です」 |
| 4 | 4 つの設定 | 見出し・選択肢の文言・「既定（基準どおり）」の印（4 つ・既定の選択肢にだけ）・今の値（既定）・基準の箇所。帳票の文言と同じ 3 つ（「柱を通す（基礎梁は柱の面から面まで）」「基礎梁を通す（柱を基礎梁で切る）」「別の階に登録した部材との重なり・接続」）が画面にあり、backend の `QUANTITY_OPTION_TITLES・_LABELS` にもある。積算準備の hint（サーバー）の既定の文言とも一致。保存・既定に戻すは押せない。画面の高さ 603px で 4 項目と保存の操作が 1 画面に収まる（中の送りなし。両幅） |
| 5 | 1 つ変えて保存（PUT） | 「南北方向の部材を先に計る」→「変更 1 件はまだ保存していません…」→保存。PUT の本文は `{"settings":{"same_type_order":"ns_first"}}` だけ。要再計算の印（「⚠ 数字が古くなっています 同じ種類の部材が交わる所の順序の変更」）が押してから 742ms（1366）・2,360ms（1920）で出た。「既定と違う扱いで計算しています」 |
| 6 | 閉じた後の CAD 画面 | 型枠総面積の隣に要再計算の印、次にすることに「既定と違う積算の設定：同じ種類の部材が交わる所（南北方向が先）」 |
| 7 | チップの「積算の設定を開く」から開く | チップに「同じ種類の部材が交わる所：南北方向が先（既定と違う）」と「数字が古くなっています（要再計算）」。押すとチップが閉じて設定の画面が開く |
| 8 | 「既定に戻す」（PUT で null） | 本文は `{"settings":{"same_type_order":null}}`。既定に戻り、押せなくなる。API の settings に 4 つのキーは無く、積算準備の値はすべて既定 |
| 9 | 次の一手の「積算の設定」から開く | 既定に戻ったので「既定と違う…」の行は消えている。画面が開き「すべて既定（基準どおり）です」 |
| 10 | チップで FS1 を「底盤として扱う」 | `PATCH /api/floors/{1F}/members/bulk-update` に `{"member_ids":[FS1],"updates":{"bottom_face_policy":"exclude"}}`（更新 1・飛ばし 0）。知らせ「1 件を底盤として扱います…」。FS1 が候補から外れ、1 行に。API でも `exclude` |
| 11 | チップで S1B を「床板として扱う」 | 同じ一括変更に `include`。知らせ「1 件を床板として扱います（底面型枠を計上します）。底盤の候補から外しました」。候補が 0 件になり項目ごと消える。API でも `include` |
| 12 | FS1 のプロパティ欄 | 底面型枠が「計上しない（底盤など地面に打つもの）」。選択肢は 3 つ（「自動（床板として計上）」「計上する（床板として確認済み）」「計上しない（底盤など地面に打つもの）」）。「数量への反映は次の積算からです」 |
| 13 | プロパティ欄で FS1 を「自動」へ | `PATCH /api/members/{FS1}` の `changes` は `{"bottom_face_policy":null}`（`expected` は `exclude`）。API でも null、候補に戻る |
| 14 | 1F-B のプロパティ欄 | S1B は「計上する（床板として確認済み）」→「自動」へ（`PATCH /api/members/{S1B}`）で候補に戻る（2 行）。土間 DS1 には「底面型枠」の欄が無い |
| 15 | 読取確認 1F | 欄「底盤（地面に直接打つ床板）の可能性があります：FS1」と、1 件なので「底盤として扱う…」「床板として扱う…」の 2 つ、「ほかの階にも 1 件あります（階を切り替えると出ます）」。FS1 の行に「底盤の可能性：…」と 2 つの操作 |
| 16 | 読取確認の欄から FS1 を 1 クリック（exclude） | 一括変更の本文は 10 と同じ。欄が消える。API でも `exclude` |
| 17 | 読取確認 1F-B | 欄は S1B（土間 DS1 は出ない）。S1B の行の「床板として扱う」で `include` を送り、欄が消える。DS1 の行に底盤の操作は出ない |
| 18 | 承認済みの案件 Q（書込なし） | 設定の画面に「この案件は承認（確定）済みのため、積算の設定は変えられません。変えるには先に承認を取り消してください。」、選択肢 8 つとも押せない、保存・既定に戻すも押せない。チップの FS9 の 2 つの操作は押せず、title は「承認（確定）済みの案件は変更できません」 |
| 19 | 柱の無い案件 R | ラーメン構造で「柱が0本です」（積算の設定を案内する文）→壁式構造を保存（PUT `{"settings":{"structure_type":"wall"}}`）すると消え、「構造の種類：壁式構造（既定と違う）」→既定に戻す（PUT `null`）と再び出る |

確認の後の状態（`data.json` の `verify:after-*`）も画面の操作どおり（P の設定は既定・FS1 は `exclude`・S1B は `include`・候補 0 件、Q は承認済みで設定なし、R は既定で「柱が0本です」）。各幅の前に `reset` で初めの状態（設定は既定・FS1/S1B は自動・積算済み）へ戻した。

### 許可した書込（各幅 11 件・すべて 200）

`POST /api/auth/login`／`PUT /api/projects/{P}` ×2（ns_first・null）／`PATCH /api/floors/{1F}/members/bulk-update` ×2（チップ・読取確認、exclude）／`PATCH /api/floors/{1F-B}/members/bulk-update` ×2（チップ・読取確認、include）／`PATCH /api/members/{FS1}`・`PATCH /api/members/{S1B}`（プロパティ欄、changes は null だけ）／`PUT /api/projects/{R}` ×2（wall・null）。許可したのに出なかった書込も 0。プロパティ欄の経路は `ClassificationSection` → ストアの `updateMember` → 保存の列 → `membersApi.patch`（`PATCH /api/members/{id}`、本文 `{changes, expected}`）とコードで確かめ、実際の要求も同じだった。

### 回帰の確認（`check-ui-regression.cjs`・両幅・書込はログインだけ）

CAD 画面（「部材一覧 (4)」、入力確認のボタン「選択中の0件の入力を確認」は押せない）／底受けタブ（「案件全体合計：108.00 ㎡」と階別・部材の内訳を読む）／取込の画面（「📚 図面一括取込」を開いて Esc で閉じる、送らない）／`/admin` の統計と AI の設定。8 件すべて成功・page error 0・API の 400 以上 0・横のはみ出し無し。

### 画面写真（合成データだけ）

各場面・各幅で 53 枚（約 12MB）。目で見たもの: `chips-1366/1920`・`settings-default-1366`・`settings-saved-1366`・`cad-stale-1366`・`property-exclude-1366`（1 回目）・`property-dom-1366`・`review-candidates-1366`（1 回目）・`review-floor-1fb-1920`・`approved-settings-1366`・`no-column-rahmen-1920`・`no-column-wall-1366`・`regress-bottom-1366`・`regress-admin-ai-1920`。文字の切れ・重なりは無かった（気づきは 5 章の 4・8）。設定の画面・チップの詳細の中の文字が自分の箱から横にはみ出す要素も 0（`clipped_texts`）。

## 5. 見つけた問題・気づき（直していない。判断は主担当へ）

1. **既存の不具合（今回の変更の外）: 要再計算の印の時刻が 9 時間ずれて見える。** API は `calculation_stale_at` を時差の印の無い UTC で返す（例 `2026-11-10T20:40:57.753417`）。画面は `new Date(since).toLocaleString('ja-JP')` でそれを日本時間として読むため、印の title が「同じ種類の部材が交わる所の順序の変更（2026/11/10 20:40:57）の後、まだ再計算していません…」となった。その時のブラウザの時刻は 2026/11/11 5:40:59（Asia/Tokyo）。証拠は `browser-*.json` の `measurements.stale_badge_time`。同じ書き方は `frontend/src/features/calculation/RecalcBadge.tsx:40` と `frontend/src/app/projects/page.tsx:137`（一覧の要再計算の印の title）。直すなら API が時差つき（`Z`／`+00:00`）で返すか、画面が UTC として読む。ほかの時刻（`created_at` なども同じ形）を出している所が同じかは未確認。
2. **文言の揺れ**: 要再計算の理由の文（`backend/src/services/calculation_staleness.py` の `QUANTITY_SETTING_KEYS`）は「同じ種類の部材が交わる所の**順序**」「別の階の部材との重なりの**判定**」で、設定の画面・帳票・積算準備の見出し（「同じ種類の部材が交わる所」「別の階に登録した部材との重なり・接続」）と違う。「その他」のメニュー項目と次の一手の「積算の設定」の title も「…・別の階の部材との重なり」と短い。
3. **基準の箇所の書き方**: 「基礎梁と柱の取り合い」だけ「（第4編第1章第2節）」で「基準」が付かない（ほかは「（基準 第4編…）」）。
4. **読取確認の理由の欄が 1366 幅で細い**: 「理由と図面の文字」の欄が約 130px で、底盤の理由と 2 つのボタンが 1 行 7〜8 文字で 10 行ほど縦に折り返す（`review-candidates-1366.png`）。1920 幅では 2 行ほど。「表を広く」で広げられる。読めるが、細い列で縦に長い。
5. **読取確認の種別の表示**: `ReadingReview.tsx` の `TYPE_LABELS` に DOM・SLA が無く、土間の行は「DOM」と記号で出る（ほかは「大梁」「床」。`review-floor-1fb-*.png`）。底盤の候補に入る SLA の行も記号になる見込み（SLA の部材は合成データに無く未確認）。
6. **件数の出し方**: 積算準備の「底盤の可能性がある床板」は件数を数字では出さない（候補の行の数と、2 件以上の時の「N 件とも…」で分かる）。今回は 2 行と「2 件とも…」で件数を確かめた。
7. 「高さが同じ階があります」は積算を回すまで出ない（3 章）。階を足して部材を置いた直後には出ない点は、作りどおりだが利用者には分かりにくいかもしれない。
8. 保存・1 クリックの知らせ（右上）が数秒、プロパティ欄の上端（符号の欄）とヘッダーの右端に重なる（`property-exclude-1366.png`）。一時的。

## 6. 進め方の記録（失敗とやり直し）

- **画面の確認の 1 回目**（`attempt1-browser-1366.json`・`attempt1-fail-5-1366.png`）: 19 件中 18 件成功。失敗の 1 件は、要再計算の理由を私が「…交わる所の変更」と書いたためで、画面は「…交わる所の順序の変更」を出していた（印そのものは出ていた）。page error 0・意図しない書込 0。期待をサーバーの実際の文に直し、両幅を初めの状態からやり直した（上の 19 件 × 2）。
- **検証の入口の試験の 1 回目**: 2 件失敗（`IndependentReviewPreview.adversarial.test.tsx` の 2 件）。この試験は frontend の外の `docs/verification/2026-11-09-independent-review-ui/synthetic-backend-envelopes.json` を読むが、私が frontend だけを取り出したため無かった（ENOENT）。同じ commit からその docs（72 ファイル・差 0）を足し、試験の段だけやり直して 0（型検査・静的検査・ビルドはこのファイルに依らず通っていたので繰り返していない）。
- **`gates.json` の作り直し**: やり直しの前の照合で、1 回目の `tsc --noEmit` が書き換えた追跡対象の生成物 `frontend/tsconfig.tsbuildinfo` が commit と違うと判定され、その時に `run_gates.py` が 1 回目の記録を上書きした（スクリプトの不具合。生成物を照合から外し、やり直しの時は上書きしないよう直した）。1 回目の 4 段の要約は残っていたログから同じ関数で作り直し、終了値と秒数はその実行の出力から写した（`gates.json` の `reconstructed` に明記）。
- 検証の入口を worktree でなく取り出し先で流した理由: worktree に並行の作業が入ることがあり、`tsc` が追跡対象の `frontend/tsconfig.tsbuildinfo` を書き換えるため。node_modules は worktree のものを写した（package-lock は 20211d8 と同じ。導入済みの記録と比べて必須の欠け 0・版の違い 0・余分 0）。
- 以前の全体の試験で出た `EditableCell` の 500ms のタイマーの未処理のエラーは、今回は出なかった。

## 7. 未確認・限界

- 帳票（Excel/PDF）の「積算の扱い」の 1 行（主担当の指示で範囲外）。数量の正しさ（独立期待値との照合）もこの確認の範囲外。底受けタブの数字は表示を読んだだけ。
- 次の一手が「警告を確認する」の時の警告一覧からの 1 クリック: 合成の案件は図面が無く、次の一手が「図面を保管する」になるため届いていない（単体試験 `ReadinessDetails.test.tsx` が見ている）。
- 画面が 409 を受けた時の表示（承認済みは画面が最初から書込を出さないため）。サーバーの 409 は API で別に確かめた（3 章）。
- 1440 幅（既知の折返し）・スマホ幅、実案件・顧客の図面、AI の読み取り・取込の実行、公開中の環境は見ていない。
- CI の `npm audit` は registry への通信が要るので流していない。
- 隔離環境の backend は `formwork-cad-backend:constraints-check-20261110` に 20211d8 の backend を読み取り専用で載せたもの。反映に使う backend のイメージそのものではない。

## 8. 再現の手順

```bash
SCR=<作業用の場所>; WT=/home/syou/worktrees/formwork-cad/quantity-options; V=$WT/docs/verification/2026-11-11-quantity-options; UI=$V/ui
# 元ソース（commit と同じことを git hash-object で照合）と画面イメージ
mkdir -p $SCR/fwqo-ui-src-20211d8 && git -C $WT archive 20211d8 frontend | tar -x -C $SCR/fwqo-ui-src-20211d8
docker build --progress=plain -t formwork-cad-frontend:quantity-options-20211d8 $SCR/fwqo-ui-src-20211d8/frontend
# 隔離環境と画面コンテナ（ポートは公開しない）
export FWQO_STATE_DIR=$SCR/fwqo-ui-stack FWQO_UI_SOURCE=$SCR/fwqo-ui-src-20211d8/frontend FWQO_UI_COMMIT=20211d8ab5266f87bae29410962860cfc9e8002a
cd $V && python3 -I -B isolated_stack.py up 20211d8 --record $UI/stack.json
INT=fwqo-stack-<id>-int; API_IP=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$INT\").IPAddress}}" fwqo-stack-<id>-api)
docker run -d --pull never --name fwqo-ui-frontend --network $INT --add-host backend:$API_IP --memory 1536m --cpus 1 \
  -e NEXT_PUBLIC_API_URL=http://localhost:8800 -e BACKEND_URL=http://backend:8000 -e BACKEND_INTERNAL_URL=http://backend:8000 \
  formwork-cad-frontend:quantity-options-20211d8
FE=http://<画面コンテナの内部の IP>:3000
# 合成データ → 各幅（戻す → 画面 → 読む）
cd $UI && python3 -I -B ui_data.py seed $UI/fixture.json --record $UI/data.json --base http://127.0.0.1:8831
for W in 1366 1920; do python3 -I -B ui_data.py reset $UI/fixture.json --record $UI/data.json --label before-$W
  node check-ui.cjs $UI/fixture.json $FE $W $UI/browser-$W.json
  python3 -I -B ui_data.py verify $UI/fixture.json --record $UI/data.json --label after-$W; done
# 片付け（画面コンテナを先に消す）
docker rm -f fwqo-ui-frontend; cd $V && python3 -I -B isolated_stack.py down --record $UI/stack.json
# 回帰（新しい隔離環境で seed → check-ui-regression.cjs → 片付け。記録は stack-regression.json・data-regression.json・regression.json）
# 検証の入口（取り出し先に node_modules と、試験が読む docs/verification/2026-11-09-independent-review-ui を置いてから）
python3 -I -B run_gates.py $UI/gates.json $SCR/fwqo-ui-gate-logs --frontend $SCR/fwqo-ui-src-20211d8/frontend --commit 20211d8
python3 -I -B ui_data.py summarize $UI
```

## 9. 残したもの（`docs/verification/2026-11-11-quantity-options/ui/`）

- スクリプト: `ui_data.py`（合成データの作成・初めの状態へ戻す・読む・まとめ）、`check-ui.cjs`（画面の確認）、`check-ui-regression.cjs`（回帰）、`run_gates.py`（検証の入口）
- 結果: `ui-results.json`、`browser-1366.json`、`browser-1920.json`、`regression.json`、`data.json`、`data-regression.json`、`fixture.json`、`fixture-regression.json`、`gates.json`、`image.json`、`stack.json`、`stack-regression.json`、1 回目の記録 `attempt1-browser-1366.json`
- 画面写真 53 枚（`*-1366.png`・`*-1920.png`、`regress-*`、`attempt1-fail-5-1366.png`）
- 秘密（パスワード・トークン・Cookie の値、合成アカウントのアドレス）は記録に無いことを grep で確かめた。作業用の場所の取り出し先（`fwqo-ui-src-20211d8`、node_modules・ビルドの生成物を含む）とログは repo の外に残してある。
