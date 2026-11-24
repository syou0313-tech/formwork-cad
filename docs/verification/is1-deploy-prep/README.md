# 取込を始められない不具合の直しの反映の 1 枚（2026-11-24・第 121 回・完成の条件 2・6）

**状態: 反映した（2026-11-24 20:54・`eee05d0`・下の「反映した」）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `1d5fb81` と同じ（以後は記録だけ）。公開中は `42375b5`（2026-11-24 17:46）。早送りで統合できる。
- 中身: 次の一手・取込の流れ・部材 0 件の案内・開発中の文言（`docs/verification/2026-11-24-import-start/README.md`）。描き方の知識 54 の 1 行（製品は読まない一覧）も一緒に出る。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式と取込の読み方の変更 0。画面のイメージは `formwork-cad-frontend:is1-1d5fb81`。
- 顧客に見える所: 取込の窓（3 段・「読み取りを始める」1 つ・時間の目安）／部材 0 件の案件の真ん中の案内／サイドバーの「次にすること」／読取確認の上の「AI で試す範囲を選ぶ」の欄が消える（使えるようにした環境だけに出る）。止まっている案件は、開くと続きから始められる。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 20.2 秒）。戻し方: コードは `42375b5`、画面は `formwork-cad-frontend:ev1-3347281`（道具の戻しの手順）。DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/is1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/is1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`is1full`・`1d5fb81`・clean） | **6,610 passed・2 skipped・1 xfailed・終了値 0**（3,220 秒） |
| 画面の 7 段（`1d5fb81`・install〜build） | すべて終了値 0 |
| 予行（退避 1 日分の控え・`42375b5` → `1d5fb81` → 戻し・`rehearsal-result.json`） | **8 項目とも合格**（帳票の数量が変わらない・増える別紙なし） |
| 実画面の通し（隔離・Windows の Chrome・前後） | 終了値 0・画面の誤り 0（`2026-11-24-import-start/README.md`） |

## 確かめていない物

- 公開環境で実際に AI が読み終えるまで（費用と顧客の図面を使うので行わない）。「読み取っています」の案内の実画面（隔離では失敗が速く写らない）。

## 反映した（2026-11-24 20:54・自走ループ第 121 回が実行）

`eee05d0`・API の停止 28.8 秒・終了値 0・事後の確かめ 17/17 合格（`~/backups/formwork-cad/is1-deploy/is1-result.json`）。直前の退避 `pre-deploy-20261124-205254.sql.gz`。画面は `is1-1d5fb81`（`docker inspect` で確かめた）。表の件数は前後で同じ。反映の後に 15 案件を読むだけで見て、続きが出るのは部材 0 で判定だけ済んだ 2 件（伏図 1 頁の案件と、伏図と判定できた頁の無い案件）。部材のある案件で目印が出る物は 0。
