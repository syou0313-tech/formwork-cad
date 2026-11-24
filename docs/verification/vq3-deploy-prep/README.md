# 見た目の段 3（2D の方眼・名前・線）の反映の 1 枚（2026-11-24・第 111 回・完成の条件 2・6。段 1・段 2〈問 C-013・C-014〉と反省の台帳 47〈問 C-012〉を含む）

許可: priorities.md の翔さんの決定（2026-11-24 00:3x・04:3x・05:1x「試験が緑なら溜めずに反映する」）。ループの実行の権限では公開環境の入れ物を止められない（第 104 回）ので、実行は問 C-015 で秘書室に渡す。

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit。製品のコードは `bbe3a33` と同じ（以後は記録だけ）。公開中は `2d70e6b`。早送りで統合できる。
- **C-012・C-013・C-014 を流していなければ、この 1 回で 4 つとも載る**（どれも流さなくてよい）。先に流した時の `deploy-plan.json` の直し方: C-012 だけ → `BASE_COMMIT` を `3349f09`／C-013 → `BASE_COMMIT` を `cd04a3c`、`OLD_FRONT_ID`・`OLD_FRONT_TAG` を `vq1-9eb912d`（`sha256:ce278c65d2a495afe990cf8facbcb781a7f87c4c403a2ad35bec975fd8b12d65`）／C-014 → `BASE_COMMIT` を `58ef46e`、同じく `vq2-f4dd0f6`（`sha256:6896e32d9f500c26cd868a17c07e36e87d6fe012e7d12af833cfa6fb9897f30b`）。
- 段 2 からの製品のコードの差（`f4dd0f6..bbe3a33`）: 画面 5 ファイル（`flatDrawing2D.ts`・`PlanCanvas.ts`〈新〉・`FabricCanvas.tsx`・`useFabricCanvas.ts`・`constants.ts`）と試験 2 ファイル。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式の変更 0。**反映しただけで数量・帳票は変わらない**（画面の描き方だけ）。
- 画面のイメージを `formwork-cad-frontend:vq3-bbe3a33`（`sha256:98611620…`）に入れ替える。
- 顧客の画面で変わる所（2D）: 方眼が見える／部材の名前（符号）が出る／通り芯の名前が画面の端に出る／床と梁の色が混ざらない／線と計測の字の大きさが一定／動かす時に滑らか／警告・基準・対象外の印が消えない／2D で部材を動かして保存する座標が、線の太さの分ずれない。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 32.0 秒）。画面は入れ替えの間の数秒〜十数秒。
- 戻し方: コードは `2d70e6b`、画面は `formwork-cad-frontend:c5yh2-cac307f`（道具の戻しの手順）。DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/vq3-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/vq3-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

毎日 12:00 の退避の前後（11:56〜12:04）は道具が止める。

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験・反映の予行 | `c5yh3` の物を使う（6,510 passed・終了値 0／予行 合格）。`git diff 8f2afc2..bbe3a33 -- backend scripts docker-compose.dev.yml` と画面の依存・Dockerfile は 0 行 |
| 画面の 7 段（`bbe3a33`） | すべて終了値 0（全試験 1,425 passed・5 skipped） |
| 段 3 の試験 | 新しい 23 件（`flatDrawing2D.test.ts` 15・`FabricCanvas.test.tsx` 8。8 件は前の版に当てて全部落ちることを確かめた） |
| 実画面（反映するイメージそのもの・Windows の Chrome・隔離環境） | 2 案件とも終了値 0・ページの誤り 0・書込の要求 0・片付け済み・公開の入れ物は前後で同じ。数は `docs/verification/visual-quality/README.md` の段 3 |
| 事前の確かめ（`--check`・`bbe3a33`・12:12） | 問題は「1 時間以内の退避が無い」だけ（`--backup` で消える） |

## 反映した（2026-11-24 12:38・翔さんが秘書室の会話で実行・答 C-015）

`8ed6b37`・API の停止 23.6 秒・終了値 0（`~/backups/formwork-cad/vq3-deploy/vq3-result.json`）。画面は `vq3-bbe3a33`（`docker inspect` で 13:4x に確かめた）。C-012〜C-014 の中身を含む。
