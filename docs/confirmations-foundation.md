# 確かめの土台（板 T-Q0）

2026-11-29 翔さん「イレギュラーがあった時の仕組みのデータベースと裏の部分は作っておくべき」・決定 21（AI が判断し、決まらない所だけ画面で確かめる）・図面の質疑もソフトの仕事。
この文書は T-Q0 の (1) 突き合わせ（今の答えの置き場と、新しい表への対応）と、(2)(3) で足した 2 つの表の決まりを書く。
(4) の 1（書く入口と状態の移り方・API）は済（第 166 回）。(4) の残り（読取が作る確かめ・画面・答えを計算へ渡す・図面の質疑の帳票）と (5)〜(7) は未。

## 1. 今の答えの置き場（2026-11-29 の `feat/wall-bands` のコードを読んだ結果）

人の答え・決めごとは、どれも案件の設定（`projects.settings` の JSON）の保護するキーにあり、専用の入口だけが書く（`api/projects.py` の `protected_key` の並び。画面が設定の全体を送り返すので、古い写しで黙って戻らないように）。
DB の表として答えを持つ所は無い。見張りの疑いは開くたびに作り直し、保存しない（`watches/core.py`）。値の契約（`value_contract.py`）は部材の `properties.value_contract` にあり、表は無い。

| 今の置き場（設定のキー） | 書く入口 | 中身 | 新しい置き場 | 移す段 |
|---|---|---|---|---|
| `watch_answers` | `PUT /projects/{id}/watch/answers`（`api/watch.py`） | 見張りの疑いの鍵 → {answer（選択肢の値）・fingerprint（答えた時の材料の指紋）・理由・誰・いつ}。`threshold:<名前>` は見張りの区切りの値の直し | 疑いへの答え → `confirmations`（種類 reading か drawing_query・出どころ `watch:<種類>`・target_key＝疑いの鍵・basis_digest＝今の fingerprint）。`threshold:*` → `estimating_conventions`（範囲 project・鍵 `watch_threshold:<名前>`） | (5) |
| `wall_answers` | `PUT /projects/{id}/wall-answers`（`api/wall_answers.py`） | 壁の区間の鍵（階｜壁の通り｜両端の通り）→ 種類・腰壁と垂壁の高さ・厚さ・一部だけの壁の長さ・誰・いつ | `confirmations`（reading・出どころ `wall_questions`・target_key＝区間の鍵・fingerprint＝同じ鍵〈通りの名前で作るので版をまたいで付く〉・answer＝今の中身） | (5) |
| `wall_answer_asks` | 計算の前の壁を作る処理だけ | 壁の答えから作れなかった区間の記録（人の答えではない） | 移さない（見張り `wall_answer_asks` が疑いを作り、その答えが `confirmations` へ） | — |
| `dismissed_labels` | 読取確認の「対象外にする」（`unplaced_labels.py`） | 部材にならなかった符号 → 対象外にした理由・誰・いつ | `confirmations`（reading・出どころ `reading:unplaced_label`・answer＝{dismiss: true, reason}） | (5) |
| `input_evidence_resolutions` | 読取確認の根拠の登録（`member_evidence_review.py`） | 部材ごとの根拠の項目 → 人が原図で確かめた値 | `confirmations`（reading・member_id と value_key つき・answer＝確かめた値）。値の契約の状態「答え」の元 | (5) |
| 積算の設定 `structure_type`・`same_type_order`・`foundation_beam_column`・`cross_floor_contacts`・`lowest_column_bottom`・`slab_beam_contact`（`calculation_constants.QUANTITY_OPTION_CHOICES`）と理由 `quantity_rule_reasons` | 案件の設定の更新（監査の記録つき） | 基準で決まらない扱いの案件ごとの選択 | `estimating_conventions`（範囲 project。元請・組織の既定に上げるのは人が選ぶ） | (5) |
| `lowest_column_choice`・`plan_vertical_members` | 案件の設定・積算の設定の画面 | 柱の下端・伏図の柱と壁の階の選択 | `estimating_conventions`（範囲 project） | (5) |
| `formwork_classes`・`face_class_rules` | `PUT /projects/{id}/face-classes` | 型枠の区分の一覧と決まり | 今は移さない（区分の表は帳票の作りで、確かめではない。元請ごとの既定にするかは T-Q0 の後に決める） | — |
| `section_readings` | 取込（`reading/sections.py`） | 頁ごとの図ごとの読み（AI の読みと候補・質問）。人の答えではない | 読みは移さない。読みから出る確かめ（候補の寸法・理由つきの質問）を `confirmations` に作る（proposal＝ContractValue・evidence＝頁と枠と読んだ文字） | (4) |
| `import_discards`・`drawing_words`・`watch_fixes` | 取込・図面の文字・見張りの直す | 記録（捨てた物・文字の手がかり・直した記録）。人の答えではない | 移さない | — |
| `ai_cost_limits` | 設定 | 費用の上限 | 移さない（確かめではない） | — |

画面の確かめの部品（`frontend/src`）: 見張り `features/watch/WatchDialog.tsx`、壁の質問 `features/wall-questions/WallQuestionsDialog.tsx`、読取確認 `features/reading-review/*`（部材にならなかった符号 `UnplacedSymbolsBand.tsx`）、根拠の登録 `components/MemberInputEvidence.tsx`、型枠の区分 `features/face-classes/*`。どれも `services/api.ts` 経由。質問の一覧は `services/question_list.py`（7 段に並べるだけで判定はしない）。

## 2. 足した表（`backend/src/db/models.py`・移行 `backend/alembic/versions/20261129_confirmations.py`）

### `confirmations`（確かめ）
| 列 | 意味 |
|---|---|
| project_id | 案件（案件を消すと消える） |
| kind | `reading`＝読みの確かめ（AI の読み違いの恐れ・使う人へ）／`drawing_query`＝図面の質疑（図面どうしが食い違う・図面のとおりだと支えが無いなど・案件の責任者へ）。2 つを混ぜない |
| source | 出どころ（`watch:<見張りの種類>`・`reading:<読取の段>`・`wall_questions` など） |
| stage | 質問の一覧の段（`question_list.STAGES` の 1〜7・無くてもよい） |
| member_id・value_key | 対象の部材と値の契約の項目（部材に寄らない確かめは空。部材を消すと member_id だけ空になり、確かめは残る） |
| target_key | 今の答えの置き場の鍵（見張りの key・壁の区間の鍵）。移す時の対応に使う |
| fingerprint | 図面の版が変わっても同じ物に付く鍵（梁なら階・種類・符号・通りの区間＝`claude/revision-match` の `revision_match.py` の鍵）。**案件・種類・出どころ・指紋の組で 1 行だけ**（同じ確かめを重ねない） |
| basis_digest | 聞いた時の材料（部材・読んだ文字）の指紋。答えた後に変わったら stale にして聞き直す（今の `watch_answers` の fingerprint と同じ働き） |
| question・options | 使う人の言葉の質問と選択肢（はい／いいえ／直す など） |
| proposal | AI の案（`ContractValue` の JSON） |
| evidence | 根拠（図面・頁・枠・読んだ文字の並び）。図面の質疑の一覧（帳票）にそのまま出す |
| status | `open` 未回答／`answered` 答えた／`stale` 古くなった（聞き直す）／`withdrawn` 取り下げ（行は消さない） |
| answer・answered_by・answered_at | 人の答え。`answered` の行は答えと時刻が無いと DB が断る |

### `estimating_conventions`（現場ごとの決めごと）
| 列 | 意味 |
|---|---|
| organization_id | 組織（全部の行が持つ） |
| scope | `organization`（組織全体）／`contractor`（元請ごと・contractor に元請の名前）／`project`（案件ごと・project_id）。範囲に要らない相手を持つ行は DB が断る |
| key・value | 決めごとの鍵（例 `slab_beam_contact`・内訳書の数量の丸め）と値 |
| standard_value | 答えた時の基準の既定（画面で「基準どおりと違う」を出すため）。既定そのものはコードが持つ（行が無ければ基準どおり） |
| reason・confirmation_id | 理由と根拠の答え（確かめを消すと参照だけ外れる） |
| decided_by・decided_at | 決めた人と時刻 |

範囲ごとに鍵 1 つにつき 1 行（部分の一意の索引 3 つ）。引く順は 案件 → 元請 → 組織 → 基準の既定（狭い方が勝つ）。一度答えた決めごとを元請・組織へ上げると、同じ範囲の次の案件で既定になり、同じ質問を繰り返さない（上げるのは人が選ぶ。(4) で作る）。

守り（(4) で入口を作る時に必ず入れる）: 案件の範囲の行の project の組織と organization_id が同じであることは DB の制約で縛れない（表をまたぐ）ので、書く入口で確かめ、`test_org_scope.py` の形の試験を足す。

### 移す時（(5)）と書く入口（(4)）の決まり（2026-11-29 のレビューで決めた）
- 今の答えに質問文が無い時は、出どころごとの定型の文を入れる（質問は NOT NULL）。答えた時刻が無い答えは、案件の設定の更新の時刻ではなく移した時刻を入れ、`answer` に `migrated_without_time: true` を残す（答えの無い「答えた」を作らない守りは緩めない）。
- 見張りの答えで、今は疑いが出ていない物（種類を今の疑いから決められない物）は、鍵の頭（`<見張りの種類>:`）から出どころを決め、種類は `reading` にする。鍵の頭でも決まらない物は移さずに件数を残す（黙って捨てない）。`threshold:*` は確かめでなく決めごと（範囲 project）。
- 指紋が空の疑い（`Suspicion.fingerprint` の既定は空）は、fingerprint に target_key を入れる（空のまま入れると同じ出どころの行が一意で当たる）。鍵は長さの上限を置かない（Text。図面の割り当ての疑いの鍵は階の数だけ伸びる）。
- 元請の範囲の `contractor` は、書く入口で正規化した鍵（NFKC・前後と途中の空白を外す）で持つ。案件にはまだ元請の列が無いので、元請の範囲の決めごとを引く入口は、案件に元請を持たせる時に作る（それまでは組織と案件の範囲だけを引く）。
- 案件の範囲の決めごとと確かめは、書く入口で「案件の組織＝行の組織」「部材がその案件の部材」を確かめ、`test_org_scope.py` の形の試験を足す（DB の複合の外部キーは案件の表の変更が要るので使わない）。
- `updated_at` は ORM の onupdate だけで動く。まとめて SQL で書き換える処理を作る時は自分で入れる。

## 3. 状態の移り方（(4) で作る裏の仕組みの決まり）

1. 見張り・読取が確かめを作る。同じ（案件・種類・出どころ・指紋）の行があれば、新しく作らずに材料の指紋（basis_digest）と質問・根拠・AI の案を更新する。
2. 答えた行の basis_digest が今の材料と違えば `stale`（聞き直す）。答えは消さずに残し、画面は前の答えを推奨として出す。
3. 疑いが消えた行は `withdrawn`（消さない・答えた記録が残る）。
4. 人の答えは値の契約の状態「答え」（`answer`・誰・いつ）になって計算に渡る。図面を読み直しても fingerprint で答えが付き直る。付き直らない物は `stale`。
5. 図面の質疑（`drawing_query`）は根拠の図（頁と枠）つきの一覧を帳票として出す。外への送信はソフトの外（人が行う）。返事は状態「答え」。

## 4. 戻し方

(2)(3) は表を足すだけで、今の行を変えない。下げる時は `alembic downgrade 20261125_password_resets`（2 つの表と行が消える）。(5) で答えを移した後は、先に読む側を JSON へ戻してから下げる（移す時も読む側は両方を読めるようにしてから切り替える）。

## 5. 確かめた事（2026-11-29 第 165 回）

`backend/tests/test_confirmations_schema.py` 11 件: モデルと移行の値が同じ・移行で作った表の列（型の長さ・既定まで）・制約と索引（DB が持つ式・部分索引の条件まで）・外部キーがモデル（create_all）と同じ（移行から部分索引の条件を 1 つ外すとこの試験が落ちることも確かめた）・上げる → 下げる → 上げる・同じ確かめを重ねない（図面の質疑は別の行）・壊れた行（種類・状態・段・答えの無い「答えた」・時刻の無い答え）を断る・範囲ごとに 1 つの決めごと・範囲の相手の欠け／余りを断る・部材を消すと参照だけ外れ、案件を消すと確かめと案件の範囲の決めごとが消える。隔離環境（`run_ci_backend.py`・空の DB へ `alembic upgrade head` の後）で対象の試験 50 件 passed（レビューの後の直しの後も 50 件 passed）。

## 6. (4) の 1 書く入口と状態の移り方（2026-11-29 第 166 回）

- サービス `backend/src/services/confirmations.py`: `drafts_from_watch`（見張りの疑いのうち人に聞く物〈handling ask・質問あり〉だけ。指紋＝疑いの鍵・材料の指紋＝疑いの fingerprint・段＝`question_list.WATCH_STAGE`・推奨は選択肢の `recommended`）、`sync_confirmations`（第 3 節の 1〜3。出どころの頭ごと。一部の見張りが落ちた時は取り下げない）、`answer_confirmation`（材料の指紋が違う・取り下げ済みは 409、選択肢の外・値の契約の型に合わない値は 422、null は答えを外す）、`contract_answer`（値の項目を持つ確かめの答え → 値の契約の状態「答え」）、`member_belongs`（部材がその案件の物か）、`listing`（段ごと・聞き直す → 未回答 → 答えた）、`drawing_queries`。
- 答えには答えた時の材料の指紋を `answer.basis_digest` に残す。材料が変われば stale、戻れば answered。
- API `backend/src/api/confirmations.py`: `GET /projects/{id}/confirmations`・`GET …/confirmations/drawing-queries`（読むだけ・作らない）、`POST …/confirmations/sync`（今の見張りから作り直す）、`PUT …/confirmations/{cid}/answer`（操作の記録つき）。書く 2 つは MEMBER 以上・承認済みの案件は断る。4 つとも `test_org_scope.py` の行列に載せた。
- この段では、計算と画面は今の置き場（`watch_answers` など）を読む。確かめの答えで数量は変わらない（要再計算の印も付けない）。今の見張りに図面の質疑を作る物は無い（`DRAWING_QUERY_WATCHES` は空。図面の質疑を作る見張りを足す時にここへ）。
- 試験 `backend/tests/test_confirmations.py` 6 件（重ねない・聞き直す・戻る・取り下げ・また出る・出どころの分離・断る形・値の契約の答え・部材の所属・API の作り直しと答えと記録・他組織と他案件と承認済みを断る）。聞き直しの判定を外した版で落ちることを確かめた。
