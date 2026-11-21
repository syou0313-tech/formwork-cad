# C4 の反映の準備の 1 枚（2026-11-22・完成の条件 2・1・5）

反映の実行は秘書室（翔さんの許可の後）。ループは隔離環境の予行と、この 1 枚まで。問いは `decisions.md` の `### 問 C-003`。
翔さん向けの 1 枚（HTML）: `~/reports/autorun/formwork-cad/c4-deploy-2026-11-22.html`。

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit（`git log -1`）。製品のコードは `9cc37f3` と同じ（`b005dd7` の後に、描き方の知識の正本の一覧へ 40 番を写した 1 行だけ。それ以後の commit は記録と検証の道具だけ。反映の道具の `--check` が `CODE_SAME_AS..<反映する commit>` の `backend`・`frontend`・`scripts` の差 0 を確かめる）。
- 公開中は本体の `main` の `3850820`（2026-11-21 11:33 の C7）。`3850820` は枝の祖先なので **早送りで統合できる**。
- 差の要点（`git diff --stat 3850820..HEAD`・53 ファイル）:
  - **DB の移行 0・依存（requirements・constraints・package）0・compose の定義 0・`scripts/` 0**。→ C7 と同じ「コードだけの反映」＋画面のイメージの入れ替え。API・処理担当のイメージ（`sha256:e5638468…`）は替えない。
  - 計算の版 `geometry-v20-explained-face-holes` → **`geometry-v21-connection-rest-of-face`**（`d94c148`・岐阜の読み直しで手計算と食い違った 3 部材の誤りの直し。接続の範囲から「ほかの部材の物の所」を除いてから判定・控除する）。見張りの版・文字の読みの版・壁の帯の読みの版は同じ。
  - 読むだけの入口 2 つ: `GET /api/projects/{id}/wall-questions`（壁の区間ごとの質問と軸組図の下書き＝推奨の答え）、`GET /api/projects/{id}/questions`（今ある確かめの結果を聞く順の 7 段に並べる）。どちらも今の入口と同じ組織の範囲の確かめ（他社 404・未ログイン 401。試験あり）。書く入口は増えていない（壁の答えを入れる `PUT /wall-answers` は C7 で反映済みの物を画面から呼ぶ）。
  - 画面: ヘッダーの「その他」に「壁の質問」「📋 質問の一覧（聞く順）」、見張りの壁の答えの疑いに「壁の質問を開く」ボタン。

## 止まる時間

- API の停止は C7 の反映（同じ手順）で **35.4 秒**。予行の起動は API が健全になるまで 5.8〜6.3 秒、処理担当の準備まで 10.3〜13.2 秒（3 回）。
- 画面は、検証したイメージに `:latest` を付けて `up -d --no-deps --no-build frontend`（数秒）。

## 手順（C7 と同じ・道具 `docs/verification/c7-deploy-prep/c7_deploy.py` を段の値で使う）

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup
python3 docs/verification/c7-deploy-prep/c7_deploy.py --check --plan docs/verification/c4-deploy-prep/deploy-plan.json --target <反映する commit>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply --plan docs/verification/c4-deploy-prep/deploy-plan.json --target <反映する commit>
```

- **`--backup` にも `--plan … --target …` を付ける**（付けないと退避の置き場が C7 の `~/backups/formwork-cad/c7-deploy/` になり、`--check`・`--apply` が求める `~/backups/formwork-cad/c4-deploy/` の 1 時間以内の退避が無いと止まる）。
- `--target` は commit の hash で渡す。道具は本体の作業ツリーで解くので、`HEAD` や枝の名前は公開中の `main` を指す（2026-11-22 に試して取り違えた。hash でない・公開中と同じ commit の時は止まる守りを足した）。
- 段の値（`deploy-plan.json`）: 公開中 `3850820`・試験と予行を通した製品のコード `b005dd7`・画面のイメージを作った commit・DB の版 `20261112_reasons_member_index`・API と処理担当のイメージ・戻し先の画面 `formwork-cad-frontend:c7-792096f`（`sha256:120cf13e…`＝今の公開）・新しい画面のイメージ・計算の版 v21。
- 中身は C7 の README の手順 1〜4 と同じ（待ち 0・直近 10 分の利用 0 → 退避 → API・処理担当を止める → 本体の `main` を早送り → 処理担当を起こす → API → 健全・ping・DB の版・計算の版 v21 の読み込み → 画面の付け替え → 17 項目の事後の確かめ）。

## 戻し方

- コード: 本体の作業ツリーを `3850820` に戻し、API・処理担当を起動し直す（道具の `rollback_code`・予行で 1 回流した）。DB の移行が無いので DB はそのまま。
- 画面: 今の公開のイメージ `formwork-cad-frontend:c7-792096f`（`sha256:120cf13e…`）に `:latest` を付け直して `up -d --no-deps --no-build frontend`。
- 再計算を走らせた後に戻すと、その案件の数量は v21 の値のまま残る（戻すのは再計算の前に限るのが安全）。

## 予行の証拠（`rehearsal-result.json`・道具 `../c7-deploy-prep/rehearsal.py`・流し方 `../c7-deploy-prep/run_all.sh … c4`）

隔離の網（`--internal`・`fwc7-`）に、公開環境の退避 `formwork_dev_20261121_120002.sql.gz`（C7 の反映の後の 12:00 の退避）を復元。15 案件（組織のある 14 案件）・3,426 部材。公開中の版 `3850820` → `45df677` → `3850820`（戻す）→ `45df677`（2026-11-22 02:39〜02:43 JST・重い処理の鍵の中）。

| 確かめた事 | 結果 |
|---|---|
| どの版の起動でも DB の移行が走らない・alembic の版が変わらない | 合格（`20261112_reasons_member_index`） |
| 起動と帳票の出力が DB を書かない（全 71 表の行の指紋） | 合格（変わった表 0） |
| 14 案件の Excel・PDF（28 本）がすべて出る | 合格（200 以外 0） |
| 反映しただけでは帳票の数量が変わらない | 合格（消えた行 0・増えた行 0・小数の増減 0。C7 と違い、文の行の差も 0） |
| 戻すと帳票が最初と同じ | 合格（差 0） |
| 処理担当の応答（ping） | 合格（3 回） |
| HTTP → Redis → 処理担当の往復（基準の 157 部材の案件の再計算） | 合格（受付 202・完了・68.5 秒・117 部材の値が変わった＝C7 の予行と同じ数） |
| 片付け（容器・網の残り 0・公開の 6 つの容器が同じ・公開側の不変） | 合格 |

- 予行は `45df677`（製品のコードは `b005dd7`）で流した。反映する製品のコード `9cc37f3` との差は `drawing_conventions.py` に描き方の知識 40 番を「扱い無し」で足した 1 行だけ。番号で引く所は無い（`grep -rn 'BY_NUMBER\[\|BY_NUMBER.get' backend/src` が 0 件）ので、予行の結果はそのまま使えると判断した（decided.md）。

## 手元の一通りの検査（条件 5 の証拠）

- 全体試験 1 回目 `c4full`（`45df677`）: **1 failed・1,024 passed で止まった（`-x`）**。`test_drawing_conventions.py::test_document_lists_the_same_numbers_and_titles` ＝ 2026-11-21 第 53 回に `docs/DRAWING_CONVENTIONS.md` へ 40 番を足し、正本 `drawing_conventions.py` へ写していなかった。正本へ扱い無し（見分ける所・試験は空。決まりどおり）で写した（`9cc37f3`）。対象の試験 6 件緑（`c4conv`）。
- 全体試験 2 回目 `c4full2`（`9cc37f3` 以後・製品のコードは反映する物と同じ）: **6,306 passed・2 skipped・終了値 0**（3,095 秒）。commit `e5dc1bb`（製品のコードは `9cc37f3` と同じ）（`docs/verification/test-history.tsv`）。
- 画面（`45df677`・Node 22・`run_frontend_checks.py`）: 依存の導入・型の生成・型の検査・依存の監査・静的検査・画面の全試験（**92 ファイル合格・1 skip／1,360 件合格・5 skip**）・別タグのビルド **すべて終了値 0**。イメージ `formwork-cad-frontend:c4-45df677`（`sha256:97cd26efc298ca3e7756214ddba279a6c039974c2faff26f7ab71b4f07e29835`）。ログはループの置き場 `logs/c4-all/`。
- 実画面（隔離の岐阜の写し・1920×1080 と 2560×1440）: 壁の質問 `../2026-11-21-wall-questions-ui/`（読み直し待ち 5/5・答える 21/21・再計算の後 6/6）、質問の一覧 `../2026-11-22-question-list-ui/`（14/14）。page error 0・意図しない書込 0。
- 道具の直し: `run_ci_backend.py` は試験が落ちても終了値 0 で終わる（結果は最後の JSON の行）。`run_all.sh` の 1 回目の表示「backend exit 0」はこのため。`run_all.sh` が結果の行の `exit_code` も出すようにした。

## 反映後に顧客の画面で変わる所

- **数量は変わらない**（再計算するまで保存済みの値のまま）。計算の版が v21 に変わるので、部材のある案件は「計算の版が変わった（再計算待ち）」と出る（C7 の反映の前から 13 案件は再計算待ち）。
- 「その他」に「壁の質問」「質問の一覧（聞く順）」が増える。どちらも読むだけで開け、壁の質問で答えた時だけ設定を書く（今の `PUT /wall-answers`）。
- 見張りの壁の答えの疑いから壁の質問へ移れる。

## まだ直っていない事

- 完成の 6 条件はどれも未。岐阜は人の答えを入れない率 82.1%・入れた率 86.7%（合格の線は合計 98〜102%＋6 群 ±2%。6 群のうち内は断熱兼用だけ）。印の付かない差 0㎡（群 6 つの粗さで）。
- 質問の一覧は今ある確かめを並べるだけで、推奨の無い質問・「その他」の答え・前提のまとめは C5・C6。
- 第 2 版の一覧へ回した物: 部材を外すだけで壁の帯が読み直し待ちになる鍵、案件を読み込む前に「その他」から開くと閉じられる、段 3 の「図面に有る 02F・13F・24F・91F の階」の見張りの読み違いの疑い。

## 反映した（2026-11-22 07:38〜07:48 JST・対話のセッションが実行）

- 許可: 翔さん「お願いします」（`decisions.md` の答 C-003・選択肢 (a)）。実行は対話のセッション。ループは触れていない。
- 反映した commit は `523437b`（予行の範囲・製品のコードは `9cc37f3`）。その後の `7095959`・`b1bcaed`（見張り「床の候補」を上の階へ広げた）は予行の外なので含めていない＝次の反映で出す。
- 事前: 退避 `~/backups/formwork-cad/c4-deploy/pre-deploy-20261122-073724.sql.gz`・事前の確かめで問題 0（処理の待ち 0・DB の版 `20261112_reasons_member_index`）。
- `--apply` の終了値 0。API の停止 **34.4 秒**。事後の確かめ **17 項目すべて合格**（DB の版は同じ・表の行数は同じ〈案件 15・部材 3,426〉・計算の版 `geometry-v21-connection-rest-of-face` を API と処理担当が読み込んだ・処理担当の往復・全 15 案件で見張りの失敗 0・疑い 37／未解決 29）。画面は `formwork-cad-frontend:c4-45df677` のイメージ。
- 結果の置き場: `~/backups/formwork-cad/c4-deploy/c4-result.json`（repo の外。この節の数はその記録から写した・2026-11-22 第 63 回）。
