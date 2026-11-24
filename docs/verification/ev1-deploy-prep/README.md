# 根拠の計画の段 1・段 2 の反映の 1 枚（2026-11-24・第 117 回・完成の条件 1・2）

**状態: 答 C-018（2026-11-24 16:5x・(a)）に従い、比べを予行の道具に入れて予行をやり直し、合格なら反映する（第 119 回）。**

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit。製品のコードは `3347281` と同じ（以後は記録だけ）。公開中は `e5d9e21`（2026-11-24 16:46）。早送りで統合できる。
- 中身: 値の出どころの部品と API（`f7da2f4`）、内訳書 Excel・汎用の Excel・根拠書 PDF の根拠（`00d344d`・`9eb39a8`）、見張り「伏図の頁の断面の図」の質問の文（`92cc283`）。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式と取込の変更 0。画面のイメージは `formwork-cad-frontend:ev1-3347281`（画面の差は質問の欄の文だけ）。
- **増える別紙（反映の前に書いた名前・予行の道具が `added-sheets.json` とこの行を読む）: 「根拠の弱い数量」「人の答えと既定の値」「根拠の一覧」「控除の相手」の 4 枚（汎用の Excel の末尾・この順）。** 内訳書 Excel に増えるのは「控除の相手」を除く 3 枚（予行の対象外）。
- 顧客に見える所: 汎用の Excel に別紙 4 枚、内訳書 Excel に別紙、根拠書 PDF に部材ごとの出どころの行が増える。別紙には入力した人の名前と日時が載る。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 27.8 秒）。戻し方: コードは `e5d9e21`、画面は `formwork-cad-frontend:vq4-b36ecc1`（道具の戻しの手順）。DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/ev1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/ev1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`ev1full`・`3347281`・clean） | **6,596 passed・2 skipped・1 xfailed・終了値 0**（2,997 秒） |
| 画面の 7 段（`3347281`） | すべて終了値 0 |
| 予行（退避 `formwork_dev_20261124_013447.sql.gz`・15 案件・3,398 部材・`8ed6b37` → `3347281`） | **8 項目のうち 7 項目 合格・「帳票の数量が変わらない」が不合格**（`rehearsal-result.json` の `passed` は false のまま） |
| 不合格の中身（28 ファイル） | 消えた行 0・消えた小数 0・増えた行 27,250・増えた小数 43,147（全部 Excel）。汎用の PDF の差 0。戻すと 28 ファイルとも前と同じ |
| 増えた所の確かめ（`compare_sheets.py`・`compare-result.json`） | 14 案件の Excel で、前からある別紙は**全セル同じ・並びも同じ**、増えた別紙は意図した 4 枚だけ。新しい版のセルを 1 つ 0.01 ずらした写しで不合格になることも確かめた |

## 確かめていない物

- 公開の経路（ngrok・画面の転送の 30 秒の待ち上限）での岐阜の Excel（隔離で API から直接 16.7 秒）。
- 内訳書 Excel と根拠書 PDF は予行の対象外（予行は汎用の Excel と PDF だけ）。この 2 つは答えの棚 4 案件で数量の差 0（第 116 回）。
- 増えた別紙の数字そのもの（棚の独立の数え方と 4 案件で違い 0。公開の 14 案件では測っていない）。
