# 板 T-D0・T-B1・T-P1・T-D2 ほか（基礎の読みの直し）の反映の 1 枚（2026-11-30・第 212 回・完成の条件 1）

**状態: 反映済み（2026-11-30 17:38・第 213 回・本体の main `e08181b2`・事後の確かめ 20 項目 合格・API の停止 20.8 秒）。初回の通しは 1 回目（17:22）が接続の切断 7 件で不合格、同じ commit・同じ画面のイメージで流し直した 2 回目（17:30）が合格。`--apply` の 1 回目は本体の `frontend/tsconfig.tsbuildinfo`（生成物）で統合の後の確かめが止まり自動で戻った（約 30 秒）ので、道具を直して（`e08181b2`）流し直した。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `e2aa4d2f`（以後は記録だけ）。公開中は `767db57`（2026-11-30 01:02・製品のコードは `0cd867d`）。早送りで統合できる（`git merge-base --is-ancestor` で確かめた）。
- 中身（顧客の数量に効く物を先に）:
  1. **底盤の既定（T-D0・決定 27・ER-DRW-18）**: 記号 FS・「耐圧」「底盤」「基礎スラブ」の床板は、計算の前に底盤として扱う（底面を型枠に数えず、接する基礎梁の側面から盤の厚みを引く）。人が底面の扱いを選んだ床板・ロックした部材・承認済みの案件には当てない。**反映しただけでは数量は変わらない。次に計算し直した時に、該当の床板がある案件の数量が変わる**（意味どおりの誤りの直し）。
  2. 取込の読み（次の取込から）: 耐圧版の特記を既定の床板として読む（ER-DRW-04）・大梁と基礎梁の両端を符号の位置と通り芯と柱からコードで決める（T-B1・ER-DRW-36）・支えの無い梁の端を最後に越えた支えで止める（ER-DRW-37）・支えに届かない端を同じ区画の次の支えまで延ばす（ER-DRW-38）・寸法の無い RC の台を頁の画像から計って基礎柱として数える（ER-DRW-39）・1 枚の伏図に載る小さな図の特記をその図の区画にだけ当てる（ER-DRW-40）。
  3. 図ごとの読みの新しい指示（T-P1）は設定の裏で**既定は切り**（黄金の図の組で良くならなかったため。`config.py` の 4 つ・既定は空）。
  4. 画面: 積算準備の底盤の行に既定で当てた事を出す（`ReadinessChips.tsx`・`ReadinessItemDetails.tsx`・`api.ts`）。
- DB の移行 0・依存 0・compose の定義 0・環境変数 0（足した設定は既定値つき）・scripts 0。DB の版 `20261129_confirmations` のまま。計算の版 `geometry-v22-insertion-notch-without-opening-voids` のまま。
- 画面のイメージを作り直す（下の表）。API と処理担当のイメージは替えない（`sha256:e5638468…`・コードの早送り＋起動）。

## 数字（道具の測定・第 210・211 回）

- 岐阜 基礎梁 面積の合う本数 114 → 119／129（差の絶対値 23.49 → 4.36㎡）・基礎柱 か所 72 → 75。
- イエローハット 元請比 0.591 → 0.602・基礎梁 面積 0／24（不変）。
- 黄金の図の組 正しく 21 → 16・黙って 1,615 → 1,700・誤って言い切った 2 → 5。**図ごとの読みで AI へ送る文の指紋が前回と同じ**（指示を変えていない）ので、AI の揺れと判断した（第 211 回・decided.md）。反映の判断も同じ理由で「悪くなっていない」とみる（decided.md 第 212 回）。

## 止まる時間・戻し方

- API と処理担当を止める → コードを早送り → API を起こす（移行なし）→ 健全 → 処理担当を起こす → 画面のイメージを入れ替える。前回 34.0 秒。
- 戻し方:

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --rollback --plan docs/verification/td2-deploy-prep/deploy-plan.json --target e08181b2051df49b619fdd1d94856cbbd02f7dfa
```

  コードを `767db57` に、画面を `formwork-cad-frontend:tk0b-7158908`（`sha256:a71c61a4…`）に戻す。DB の移行が無いので DB はそのまま。反映の後に計算し直した案件の底盤の既定（`members.bottom_face_policy` と `properties` の出どころ）は前の版でも底盤として読まれる（前の版にも底盤の扱いがある）。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --check  --plan docs/verification/td2-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/td2-deploy-prep/deploy-plan.json --target <反映する commit の hash>
FW_REHEARSAL_RESULT=docs/verification/td2-deploy-prep/rehearsal-result.json flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 docs/verification/c7-deploy-prep/rehearsal.py 767db57 e2aa4d2f <--backup の退避>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/td2-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`td2full1`・`e2aa4d2f`・clean・第 212 回） | **7,387 passed・3 skipped・16 xfailed・終了値 0**（58 分・`test-history.tsv` の 1 行）。skip 3 は隔離での既知（実案件の基準比較・実 asyncpg の口・入れ物に docs が無い時の判断表の写しの照合〈リポジトリの対象試験では読む〉）。xfail 16 は前回の反映と同じ |
| 画面の 7 段（`e2aa4d2f`・Node 22・`run_frontend_checks.py`・`~/reports/autorun/formwork-cad/td2-front/`） | **すべて終了値 0**（型検査・audit・lint・試験 1,506 passed／5 skipped・build `formwork-cad-frontend:td2-e2aa4d2` = `sha256:33a1b89d…`）。画面の差は `cc23409c` の 3 ファイルだけ |
| 予行（`rehearsal.py 767db57 e2aa4d2f`・反映の前の退避 `pre-deploy-20261130-171752.sql.gz`・`rehearsal-result.json`） | **8 項目すべて合格**（alembic 不変・移行なし・起動と帳票で表が変わらない・帳票の全部 200・処理担当の応答・反映で帳票の数量が変わらない・戻すと帳票が同じ・往復）。片付け済み・公開側は不変 |
| 初回の通し（`run_first_run.py e2aa4d2f --image formwork-cad-frontend:td2-e2aa4d2`） | 1 回目（`first-run/2026-11-30T172236-e2aa4d2/`）**不合格**: 20 手・「食い違いの部材の数が違う: 0」・`ERR_CONNECTION_RESET` 7 件（読取確認の頁・計算・部材の一括 PATCH）。1 巡目の「符号も確認」の一括 PATCH が切れて確かめが保存されず（読取確認が 確認済み 0 のまま）、F2 が仮のまま残り、2 巡目に確かめる物が無かった。**2 回目（`first-run/2026-11-30T173016-e2aa4d2/`・第 213 回）合格**: 19 手・入れた数 4・確かめ 1 件・読取確認 確認済み 3・内訳書の Excel まで・page error 0・接続の切断 0（積算の流れの `ERR_ABORTED` 1 件は画面の移動で切る物）・数量 58.80㎡（前回の合格 `d9f3da3` と同じ手順と数量）。製品のコードを変えずに再現しなかったので、1 回目は製品の誤りでなく、流した時の接続の切断とみる（切断の原因は未確認） |
| 反映（`c7_deploy.py --apply --target e08181b2`・退避 `pre-deploy-20261130-173744.sql.gz`・`~/backups/formwork-cad/td2-deploy/td2-result.json`） | **終了値 0・事後の確かめ 20 項目 すべて合格**（DB の版 `20261129_confirmations` のまま・db／redis／ngrok 不変・API と処理担当は同じイメージ・画面は `sha256:33a1b89d…`・往復・見張りが全案件で動く・表の件数 不変）。API の停止 20.8 秒。1 回目の `--apply`（`1ca9bc8e`）は tsbuildinfo で止まり自動で戻した（`767db57`・健全・API の停止 約 30 秒） |
