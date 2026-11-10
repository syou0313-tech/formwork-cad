# 画面側の記録：積算の設定と底盤の提案（2026-11-11）

- 対象: branch `feat/quantity-options`（worktree `/home/syou/worktrees/formwork-cad/quantity-options`）の `frontend/` だけ。`backend/` は別の担当が並行で変更中のため触っていない。
- 計画: `docs/plans/2026-11-11-quantity-options-plan.md` の B（案件ごとの「積算の設定」）と C（底盤）の画面の部分。
- 検証は Node 22（`v22.23.4`）で、CI（`.github/workflows/ci.yml`）と同じ順に行った（結果は「検証」の節）。

## やったこと

### 1. 積算の設定の画面（新設）

| ファイル | 中身 |
|---|---|
| `frontend/src/features/calculation-settings/calculationSettings.ts` | 4 つの設定の選択肢・1 行の説明・基準の箇所・既定の唯一の置き場。今の値の決め方（サーバーの値を優先、無ければ案件の settings、選択肢に無い値・未設定は既定＝サーバーの `resolve_*` と同じ読み方）、保存する内容（変えたキーだけ）、「既定に戻す」で送る内容（null） |
| `frontend/src/features/calculation-settings/CalculationSettingsDialog.tsx` | 画面本体。開閉はストア（`calculationSettingsOpen`） |
| `frontend/src/app/projects/[id]/page.tsx` | CAD 画面に画面を置き、ヘッダーの「その他」に「この案件の数え方 → ⚙ 積算の設定を変える」を足した |
| `frontend/src/features/readiness/ReadinessItemDetails.tsx` | 積算準備の `calculation_settings` 項目の中身（4 つの今の扱い。既定と違うものは「（既定と違う）」）と「積算の設定を開く」 |
| `frontend/src/features/readiness/ReadinessChips.tsx` | チップの詳細に上の中身を出す。ストアの合図（`readinessRevision`）で取り直す。詳細が長くなった時は中で送る（`max-h-[75vh]`） |
| `frontend/src/features/readiness/NextActionGuide.tsx` | 見出しに「積算の設定」の入口。既定と違う設定がある時は「既定と違う積算の設定：構造の種類（壁式構造）」の行を出し、押すと画面を開く |
| `frontend/src/store/useProjectStore.ts` | `calculationSettingsOpen`／`setCalculationSettingsOpen`、`readinessRevision`／`bumpReadiness`。別の案件へ移ったら画面を閉じる（`setProject`） |
| `frontend/src/services/api.ts` | 積算準備の項目の型（`settings`・`members`・`floors`）と設定の値の型 |

画面の動き:

- 4 つの設定（構造の種類／同じ種類の部材が交わる所／基礎梁と柱の取り合い／別の階に登録した部材との重なり）を、指示の文言どおりの選択肢と 1 行の説明（基準の箇所つき）で出す。既定の選択肢に「既定（基準どおり）」の印。4 つ目は指示に基準の箇所が無かったため、計画の表の「基準に階で区切る定めは無い」を「（基準に階で区切る定めはありません）」として添えた。
- 今の値と既定は積算準備の `calculation_settings`（サーバーが計算と同じ関数で決めた値）から読む。読めない時は案件の settings と既定で出す。
- 「保存する」は今の値と違うキーだけを `PUT /api/projects/{id}` の `{"settings": {...}}` で送る。一度変えて戻したキーは送らない。
- 「既定に戻す」は、既定と違うキーと settings に値が書かれているキー（既定と同じ値でも）に `null` を送る（戻した後は既定に従う）。すべて既定で書かれてもいなければ押せない。押すとその場で保存する。
- 保存できたら `refreshProjectStatus` を待ってから積算準備を取り直す（要再計算の印がすぐ出る）。画面の下と通知に「積算の設定を保存しました。次の積算から反映されます」。
- 409（承認済み）は、サーバーの理由をそのまま出し、選びかけの値を捨てて編集を止め、案件の状態を読み直す。承認済みと分かっている案件は最初から変えられない（理由の注記つき）。409 以外の失敗は理由を出し、選んだ値を残してやり直せる。
- Esc・「閉じる」で閉じる（保存の途中は閉じない）。背景の押下では閉じない（`useEscapeToClose` の方針どおり）。
- 配置: 説明は全幅の 1 行、2 つの選択肢は横に並べる（細い列には分けない）。幅は最大 1024px。4 項目と保存の操作が 1 画面に収まる見込み（1366×900 で高さ 600px 前後の見積もり。実画面では未確認）。

### 2. 保存の後に要再計算の印をすぐ出さない不具合（既存 2 か所）

- `frontend/src/components/properties/EmbeddedHardwareSection.tsx`（打込み金物手間）と `frontend/src/components/properties/AdditionalItemsSection.tsx`（別途計上）: 保存できた後に `refreshProjectStatus` を呼ぶ。失敗した時は呼ばない。
- 補足（事実）: backend の `QUANTITY_SETTING_KEYS` に `additional_items` は無い（`embedded_hardware` はある）。別途計上の保存では要再計算の印は立たないので、読み直しても印は変わらない（案件の settings がサーバーの値にそろうだけ）。

### 3. プロパティ欄の床板の底面型枠

- `frontend/src/components/properties/ClassificationSection.tsx`: SLB・SLA・DOM に「底面型枠」の選択を出す。「自動（床板として計上）」＝`null`、「計上しない（底盤・土間など地面に打つもの）」＝`'exclude'`。保存は既存の部材の変更（`updateMember`）。保存できたら積算準備を取り直す（候補から外れる）。一括編集で `'include'` を付けた床板は「計上する（個別に指定済み）」と、その値のまま見せる（自動と言い換えない）。基礎梁の選択はそのまま。
- `frontend/src/constants/calculation.ts`: `SLAB_BOTTOM_TYPES = {'SLB','SLA','DOM'}`。

### 4. 底盤の提案

- `frontend/src/store/useProjectStore.ts` `applyBottomFacePolicy(targets, policy)`: 対象を階で分け（同じ部材は二度送らない）、階ごとに既存の `PATCH /api/floors/{floor_id}/members/bulk-update` へ `{"member_ids": [...], "updates": {"bottom_face_policy": "exclude"}}` を送る。書けた階の部材を読み直し（`membersApi.list` → `setFloorMembers`）、要再計算の印（`refreshProjectStatus`）と積算準備（`bumpReadiness`）を取り直す。1 つの階の失敗で他の階は止めず、理由は通知、件数（書けた・ロックで飛ばされた・失敗）を返す。
- `frontend/src/services/api.ts` `membersApi.bulkUpdate`（画面側にこの呼び出しが無かったので足した）。
- `frontend/src/features/readiness/useBaseSlabActions.ts`: 1 クリックの共通処理と知らせの文言（「N 件を底盤として扱います（底面型枠を計上しません）。次の積算から反映されます」／「N 件はロック中などのため変更していません」）。承認済みでは押せない。
- `frontend/src/features/readiness/ReadinessItemDetails.tsx`: `base_slab_candidates` を「階・符号・理由（サーバーの文を 1 行ずつ）」で並べ、1 件ずつの「底盤として扱う（底面型枠を計上しない）」と、2 件以上の時の「N 件とも底盤として扱う（底面型枠を計上しない）」。`floors_share_elevation` は同じ高さの階を 1 行にまとめて「高さ 0 m：1F・1F（追加）」の形で出す。積算準備のチップの詳細と、サイドバーの「次にすること」の警告一覧の両方で同じ部品を使う。
- `frontend/src/features/reading-review/ReadingReview.tsx`（読取確認）: 表の上に「底盤（地面に直接打つ床板）の可能性があります：FS1・FS2」の欄と、まとめての操作。ほかの階の候補は件数だけ知らせる。各行の理由の欄（既存の「土間の底面を型枠に数える設定です」が出る所）に「底盤の可能性：（理由）」と同じ操作。候補に無くても、その警告（`ON_GROUND`）が付いた床板には操作を出す。ロック中・「計上しない」済み・柱などには出さない。積算準備は案件を読み込んでから読む。

## 約束として前提にした backend の形（モックで固定）

- `PUT /api/projects/{id}` に `{"settings": {...}}`（浅い上書き）。キーと値: `structure_type` `'rahmen'|'wall'`、`same_type_order` `'ew_first'|'ns_first'`、`foundation_beam_column` `'column_through'|'beam_through'`、`cross_floor_contacts` `true|false`。`null` で既定に戻る。承認済みは 409。変更で要再計算になる。
- `GET /api/projects/{id}/readiness` の `calculation_settings`（`settings: {key: {value, default}}`）、`base_slab_candidates`（`members: [{id, floor_id, floor_name, name, reasons}]`）、`floors_share_elevation`（`floors: [{id, name, elevation}]`）。
- 1 クリックは既存の `bulk-update`（応答 `updated_count`・`skipped_count`）。

照合（読んだだけ・未実行）: 作業中の backend の差分（`backend/src/api/readiness.py`・`backend/src/services/calculation_constants.py`、未コミット）を読み、上の形と一致することを確かめた。候補はサーバー側で `bottom_face_policy` が未設定の床板だけ、理由は「名前に「FS」を含みます」「案件の床板で最も低い位置にあります（下端 …m）」などの文。`floors_share_elevation` は「判定する」の時だけ出る。

気づいた点（判断は主担当へ）:

- 文言の差: 画面の選択肢は指示どおり「柱を通す（基礎梁は柱の面まで）」。backend の帳票用の文言（`QUANTITY_OPTION_LABELS`）は「柱を通す（基礎梁は柱の面から面まで）」で、少し違う。
- `bottom_face_policy` は入力の指紋（`member_input_review.INPUT_FIELDS`）に入っている。底盤として扱うと、その部材の「確認済み」は外れる（既存の一括編集と同じ動き。画面の通知では触れていない）。
- 作業中の backend の `update_project` は `null` のキーを settings から外し、要再計算は保存の前後の settings の違いで決める。既定と同じ値が書かれていたキーを「既定に戻す」と、数量は変わらないが要再計算の印は立つ見込み（読んだだけ・未実行）。

## コミット

| コミット | 内容 |
|---|---|
| `f119453` | fix(frontend): 案件設定の保存の後に要再計算の印をすぐ読み直す（打込み金物・別途計上と試験） |
| `d4c8b73` | feat(frontend): 積算の設定の画面と、積算準備の底盤の提案を加える |
| `6f1c499` | feat(frontend): 床板の底面型枠をプロパティ欄と読取確認で選べるようにする |

途中のコミットも単独で崩れないことを確かめた: `f119453`・`d4c8b73` の中身を作業用の場所へ取り出して `tsc --noEmit` → どちらも終了値 0。`d4c8b73` の時点で関係する試験（`src/features`・`src/store`・`src/components/properties`・別途計上・CAD 画面）→ 27 ファイル・401 件成功、終了値 0。

## 検証（CI と同じ順・frontend/ で実行・最終の状態 = `6f1c499` と同じ内容）

実行: 2026-11-11 03:15〜03:17（Node v22.23.4）。backend の全体試験の容器（`pins-full`・`fwqo`）が動いていないことを実行前に確認。

| 段 | コマンド | 終了値 | 件数 |
|---|---|---|---|
| 型検査 | `npx next typegen && npx tsc --noEmit` | 0 | 型の誤り 0 |
| 静的検査 | `npm run lint` | 0 | 誤り 0・警告 59（自分の変更した行には無し。下の未確認を参照） |
| 試験（全件） | `npm test -- --run` | 0 | 72 ファイル中 71 成功・1 skip、1018 件中 1013 成功・5 skip、未処理のエラー 0（72.1 秒） |
| ビルド | `npm run build` | 0 | 11 ページ生成。`/projects/[id]` 118 kB（初回読込 279 kB）、`/projects/[id]/review` 17.5 kB（178 kB） |

この作業で足した・直した試験（いずれも上の全件に含まれる）:

| ファイル | 件数 | 確かめていること |
|---|---|---|
| `src/features/calculation-settings/CalculationSettingsDialog.test.tsx` | 11 | 閉じている間は出ない／4 つの設定・今の値・既定の印・説明と基準の箇所／変えたキーだけ送り、保存後に印（`calculation_stale_at`）と積算準備を取り直す／「既定に戻す」の null／すべて既定なら押せない／409 は理由を出して編集を止める／409 以外は選んだ値を残してやり直せる／承認済みは最初から変えられない／積算準備を読めない時の代わりの表示／Esc と「閉じる」／別の案件へ移ったら閉じる |
| `src/features/calculation-settings/calculationSettings.test.ts` | 9 | 定義、今の値の決め方（サーバー優先・settings・選択肢に無い値）、送る内容、既定に戻す内容 |
| `src/store/bottomFacePolicy.test.ts` | 5 | 階ごとに 1 回・重複なし／部材・印・積算準備の取り直し／1 つの階の失敗で止めない／ロックで飛ばされた件数／案件なし |
| `src/features/readiness/ReadinessDetails.test.tsx` | 11 | チップ: 候補の表示、1 件ずつ・まとめて（階ごとの送り方）、ロックの件数、1 件ならまとめてを出さない、承認済みは押せない、「積算の設定を開く」、取り直しの合図。次にすること: 警告一覧からの 1 クリック、既定と違う設定の名指し、見出しの入口 |
| `src/features/reading-review/ReadingReview.test.tsx` | +4 | この階の候補とまとめての操作・ほかの階の件数、「土間の底面を…」の行の操作、ロック中・柱には出さない、案件を読み込むまで積算準備を読まない（既存の試験のモックに `readinessApi` を足した） |
| `src/components/properties/standardInputs.test.tsx` | +9 | 床板（SLB・SLA・DOM）の底面型枠の既定と選択肢、柱などには出さない、exclude／null の保存と積算準備の取り直し、失敗時は取り直さない、include のまま見せる、ロック中は変えられない、基礎梁には床板の選択肢を出さない |
| `src/components/properties/EmbeddedHardwareSection.test.tsx` | 2 | 保存後に読み直す／失敗時は読み直さない |
| `src/__tests__/AdditionalItemsSection.test.tsx` | +1 | 保存後に読み直す（既存の試験に確認を追加）／失敗時は読み直さない |
| `src/app/projects/[id]/page.test.tsx` | +1 | 「その他」から設定の画面を開き、メニューを閉じる |

1 回目の全体の検証（03:10〜03:14、候補名の重複なし表示を足す前）では、試験は 1013 件すべて成功したが、`src/__tests__/EditableCell.test.tsx` の後始末の時間差で未処理のエラーが 1 件出て終了値 1 だった（`EditableCell.tsx:587` の 500ms の `setTimeout` が、試験環境が片付いた後に `window` を触った）。私が触っていない部品と試験で、単独で 3 回流すといずれも 83 件成功・エラー無し、最終の全体の検証でも出ていない。既存の時間差の不安定さとみている（推測。HEAD で再現させてはいない）。

## 未確認

- 実画面の確認（1366×900・1920×900、page error 0）はしていない（指示で画面写しは不要。backend と合わせた実画面の確認は計画の手順 5）。配置が 1 画面に収まるかは見積もりで、実測ではない。
- backend とつないだ通しの確認はしていない（backend は並行で実装中）。約束の形はモックで固定した。
- 静的検査の既存の警告 `AdditionalItemsSection.tsx:77`（`react-hooks/exhaustive-deps`、案件が変わった時だけ読み直すために依存を外している所）は、HEAD から変わっていない既存のもので、範囲外のため触っていない。警告 59 件のうち、ほかは変更していないファイル（`src/modules/*.js` など）のもの。
- `EditableCell.tsx` の 500ms の `setTimeout`（`swallowClicks`）が試験環境の片付け後に動き、全体試験が未処理のエラーで終了値 1 になることがある（上の 1 回目）。範囲外のため直していない。直すなら、片付けで止められるようにする（タイマーを部品の外へ残さない）か、試験の最後で時間を進める。主担当の判断と HANDOFF の未確認事項への記載を頼みたい。

## 次の一手

- backend の実装が入った後、隔離環境で「積算の設定」の保存→要再計算の印→再計算、承認済みの 409、底盤の提案の 1 クリック→部材の底面型枠→候補から外れる、を実 HTTP で通す。
- 実画面（1366×900・1920×900）で、設定の画面・チップの詳細・次にすること・読取確認の欄の見え方を確かめる。
