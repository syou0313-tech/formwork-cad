# 板 T-K0 の 3〜6 まとまり目と (4)（工区）の反映の 1 枚（2026-11-29・第 182 回・完成の条件 1・2）

**状態: 全体試験が緑・画面の 7 段が緑・実画面 1366／1920 合格・予行が合格（8 項目）・初回の通しが合格。2026-11-30 01:02 に反映済み（`767db57`・API 停止 34.0 秒・事後の確かめ 20／20・DB の版 `20261129_confirmations` 不変・見張り 15 案件 失敗 0〈疑い 34・未解決 30 は前後で同じ〉・記録 `~/backups/formwork-cad/tk0b-deploy/tk0b-result.json`）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `7016802`（以後は記録だけ）。公開中は `dd14509`（2026-11-29 20:01・製品のコードは `6e6e6d3`）。早送りで統合できる。
- 中身（顧客の数量に効く物を先に）:
  1. **工区の決めごとがある案件だけ**、拾う工区で帳票と画面の合計・底受け・補助の項目（壁・基礎の水平延長）が範囲で絞られる（範囲外は入れない・境をまたぐ部材は按分）。**今の公開環境の案件には工区の決めごとが無い**ので、15 案件の数量は変わらない（予行の「帳票の数量が変わらない」で確かめる）。
  2. 最初の 1 問（第 176 回）: 工区の決めごとがある現場で、質問の一覧の先頭と画面「拾う工区」に「拾うのはどちらですか（A・B・両方）・境の線の上の部材はどう扱いますか」。工区の決めごとが無い現場では聞かない。
  3. 帳票（第 177 回）: 全部の帳票の注記に拾う範囲（人が確かめるまで未確定）。工区の決めごとがある時だけ、Excel の別紙「工区ごとの小計」と PDF の別頁。
  4. 取込（第 178・180 回）: 資料の名前に「工区」が入る資料があれば、取込の最初にその頁の画像を AI に読ませ、境の通り芯と工区の側を人の答えの無い決めごとに書く（岐阜の別紙で 7 頁 7 要求 0.14 米ドル）。人が工区を 1 つ選んだ後の取込は、境の向こうの次の通り芯より先の符号を AI に聞かない（岐阜の基礎伏図＋リストで 2.80 → 2.09 米ドル）。
  5. 描き方の知識 57 を製品の一覧に足した（`7016802`・反映の前の全体試験で見つけた足し忘れ）。
- DB の移行 0・依存 0・compose の定義 0・環境変数 0・scripts 0。DB の版 `20261129_confirmations` のまま。計算の版 `geometry-v22-insertion-notch-without-opening-voids` のまま。積算のソースの指紋 `_CODE` は第 174・177 回に更新済み（積算式の関数の差分 0 を確かめた）。
- **画面のイメージを作り直す**: `formwork-cad-frontend:tk0b-7158908`（`sha256:a71c61a4…`・`7158908` の frontend・以後 frontend の差分 0）。今の公開は `formwork-cad-frontend:w5x-b27f956`（`sha256:55047300…`）。API と処理担当のイメージは替えない（`sha256:e5638468…`・コードの早送り＋起動）。

## 顧客に見える所

- 反映しただけ（再計算しない）では、15 案件の帳票の数量は変わらない（予行で確かめる）。帳票の注記に拾う範囲の行が増えるかは予行の文の差で確かめる。
- 画面: 工区の決めごとが無い案件では、拾う工区の窓と問いは出ない。
- 取込: 資料の名前に「工区」が入る資料を登録した時だけ、その頁が外部の AI に送られる（1 頁 約 0.02 米ドル・費用の上限は今までどおり効く）。

## 止まる時間・戻し方

- API と処理担当を止める → コードを早送り → API を起こす（移行なし）→ 健全 → 処理担当を起こす → 画面のイメージを入れ替える。前回 31.7 秒。
- 戻し方:

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --rollback --plan docs/verification/tk0b-deploy-prep/deploy-plan.json --target <反映した commit の hash>
```

  コードを `dd14509` に、画面を `formwork-cad-frontend:w5x-b27f956`（`sha256:55047300…`）に戻す。DB の移行が無いので DB はそのまま。反映の後に AI が書いた工区の決めごと（表 `estimating_conventions` の鍵 `work_zone`）は前の版でも読まれ、拾う工区の合計（第 174 回の分）は前の版にもある。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --check  --plan docs/verification/tk0b-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/tk0b-deploy-prep/deploy-plan.json --target <反映する commit の hash>
FW_REHEARSAL_RESULT=docs/verification/tk0b-deploy-prep/rehearsal-result.json flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 docs/verification/c7-deploy-prep/rehearsal.py dd14509 7016802 <--backup の退避>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/tk0b-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`tk0full4`・`7158908`・clean） | **1 failed・1,114 passed で止まった**（`test_drawing_conventions.py::test_document_lists_the_same_numbers_and_titles`＝第 178 回に描き方の知識 57 を文書にだけ足した）。`7016802` で直し、対象 `r182dc` 25 passed |
| 全体試験（隔離・`tk0full5`・`7016802`・clean） | **1 failed・5,515 passed で止まった**（`test_reading_knowledge.py::test_every_drawing_convention_is_sent_or_has_a_reason`＝同じ 57 の足し忘れ）。`0cd867d` で直し、対象 `r182kn` 43 passed・15 xfailed |
| 全体試験（隔離・`tk0full6`・`0cd867d`・clean・第 183 回） | **7,231 passed・2 skipped・16 xfailed・終了値 0**（72 分・`test-history.tsv` の 1 行）。xfail 16 は前回の反映と同じ 2 ファイル。`0cd867d` の後の差は記録と確かめの道具だけ |
| 画面の 7 段（`7158908`・Node 22・`run_frontend_checks.py`） | **すべて終了値 0**（型検査・audit・lint・試験 1,506 passed／5 skipped・build `formwork-cad-frontend:tk0b-7158908` = `sha256:a71c61a4…`）。`7158908` の後の frontend の差 0 |
| 実画面（`screen.sh`・岐阜の計算後の写し＋AI が読んだ形の仮の工区の決めごと・`d9f3da3`＋画面 `tk0b-7158908`・写真は `~/reports/autorun/formwork-cad/visual/tk0b-screen/`） | **1366×900 と 1920×1080 とも合格**: 質問の一覧の段 1 の先頭に「この現場は A 工区・B 工区に分かれています（境は XA7…）。拾うのはどちらですか…」・行のボタンから拾う工区の窓（窓は画面の中・縦の送り無し）・小計 A 16,809.80／B 19,338.16／またぐ 73 部材 1,522.36／両方 36,147.96㎡（A＋B＝両方）。1920 で 2 つ目の選択肢を選んで保存 → 「拾う工区を保存しました…」・保存後の一覧の先頭は次の問い（構造の種類）。ページの誤り 0・書込は PUT /work-zones の 1 件だけ（意図した物）。**1366 の最初の 1 回だけ、読み込み直後のメニューの押下で質問の一覧が開かず、押し直しで開いた**（2 回の流しとも同じ・1920 は 1 回で開いた。推測: 読み込み直後の「次にすること」の描き直しと重なる。今回変えていないメニューの動き） |
| 予行（`rehearsal.py dd14509 0cd867d`・反映の前の退避 `pre-deploy-20261130-004254.sql.gz`・`rehearsal-result.json`） | **8 項目すべて合格**（alembic 不変・移行なし・起動と帳票で表が変わらない・帳票の全部 200・処理担当の応答・反映で帳票の数量が変わらない・戻すと帳票が同じ・往復）。片付け済み・公開側は不変 |
| 初回の通し（取込と質問の一覧に触ったので・隔離・AI は代役・`d9f3da3`＋画面 `tk0b-7158908`・`first-run/result.json`） | **合格**（終了値 0・押した数 19・入れた数 4・知らない AI の要求 0・137 秒・入れ物の残り 0） |
