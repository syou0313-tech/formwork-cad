# 見た目の段 4（図面の画像の解像度）の反映の 1 枚（2026-11-24・第 112 回・完成の条件 2・6）

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit。製品のコードは `6e260cc`（`b36ecc1` は撮る道具だけの差・以後は記録だけ）。公開中は `8ed6b37`（2026-11-24 12:38・問 C-015）。早送りで統合できる。
- 差（`8ed6b37..b36ecc1`・製品のコード）: API 3 ファイル（`api/drawings.py`・`drawing_service.py`・`drawing_preprocess_service.py`）、画面 4 ファイル（`DrawingImage.tsx`・`drawingImageLevel.ts`〈新〉・`DrawingTraceModal.tsx`・`ReadingDrawing.tsx`）。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式の変更 0・AI に渡す画像の変更 0（取込の `prepare_image` は触っていない）。**反映しただけで数量・帳票は変わらない。**
- 画面のイメージを `formwork-cad-frontend:vq4-b36ecc1`（`sha256:a6cb1fdc…`）に入れ替える。API・処理担当のイメージは替えない（コードは bind mount）。
- 顧客の画面で変わる所: 図面との照合の窓と読取確認の図面で、寄った時に字と線が鮮明になる（岐阜 5.11 倍 → 1.35 倍の引き伸ばし）。全体の表示の線の濃さは前と同じ。初めて開く時に「図面を読み込んでいます…」。開き直した時に画像を送り直さない。
- 置き場: 頁ごとに作り置きが最大 3 枚（`view-v3-l1〜l3`）増える。実図面の 30 頁で測った一番細かい段は 1 枚 105〜3,813KB。前の版の作り置き 21 枚はそのまま（使わない）。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 23.6 秒）。画面は入れ替えの間の数秒〜十数秒。
- 戻し方: コードは `8ed6b37`、画面は `formwork-cad-frontend:vq3-bbe3a33`（道具の戻しの手順・予行で 1 回流した）。DB はそのまま。作り置きは名前が違うので、前の版は前の作り置きを使う。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/vq4-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/vq4-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

毎日 12:00 の退避の前後（11:56〜12:04）は道具が止める。

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`vq4full`・`b36ecc1`・clean） | **6,539 passed・2 skipped・1 xfailed・終了値 0**（2,943 秒・`docs/verification/test-history.tsv`） |
| 画面の 7 段（`b36ecc1`） | すべて終了値 0（全試験 1,443 passed・5 skipped） |
| 予行（公開の退避 `formwork_dev_20261124_013447.sql.gz`・15 案件・3,398 部材・`8ed6b37` → `b36ecc1`） | **合格**: 移行の版不変・移行 0・表の変化 0・帳票すべて 200・処理担当の応答・帳票の数量が変わらない・戻すと帳票が同じ・往復 合格（`rehearsal-result.json`。退避は 01:34 の物で、公開の部材は今 3,333） |
| 段 4 の試験 | 新しい API の 29 件・画面の 18 件。1 枚だけの版の時に、API の 20 件を前の版に当てて落ちることを確かめた（3 段にした後の試験は前の版に当てていない） |
| 実画面（反映するイメージそのもの・Windows の Chrome・隔離環境） | 2 案件とも終了値 0・ページの誤り 0・書込の要求 0・片付け済み・公開の入れ物は前後で同じ。数は `docs/verification/visual-quality/README.md` の段 4 |

## 反映した（2026-11-24 16:46・自走ループ第 117 回が実行・答 C-016）

`e5d9e21`・API の停止 27.8 秒・終了値 0・事後の確かめ 17/17 合格（`~/backups/formwork-cad/vq4-deploy/vq4-result.json`）。直前の退避 `pre-deploy-20261124-164241.sql.gz`。画面は `vq4-b36ecc1`（`docker inspect` で確かめた）。
