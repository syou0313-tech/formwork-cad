# 見た目の段 2（3D の光と色）の反映の 1 枚（2026-11-24・第 110 回・完成の条件 2・6。段 1〈問 C-013〉と反省の台帳 47〈問 C-012〉を含む）

許可: priorities.md の翔さんの決定（2026-11-24 00:3x・04:3x・05:1x「試験が緑なら溜めずに反映する」）。ループの実行の権限では公開環境の入れ物を止められない（第 104 回）ので、実行は問 C-014 で秘書室に渡す。

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit。製品のコードは `f4dd0f6` と同じ（以後は記録だけ）。公開中は `2d70e6b`。早送りで統合できる。
- **C-012・C-013 を流していなければ、この 1 回で 3 つとも載る**（どちらも流さなくてよい）。先に流した時の `deploy-plan.json` の直し方: C-012 だけ → `BASE_COMMIT` を `3349f09`／C-013 → `BASE_COMMIT` を `cd04a3c`、`OLD_FRONT_ID`・`OLD_FRONT_TAG` を `formwork-cad-frontend:vq1-9eb912d`（`sha256:ce278c65d2a495afe990cf8facbcb781a7f87c4c403a2ad35bec975fd8b12d65`）。
- 段 1 からの製品のコードの差（`9eb912d..f4dd0f6`）: 画面 3 ファイル（`sceneLighting3D.ts`〈新〉・`ThreeCanvas.tsx`・`memberBoxes3D.ts`）と試験 2 ファイル。段 1 と C-012 の中身は `docs/verification/vq1-deploy-prep/README.md`・`docs/verification/c5yh3-deploy-prep/README.md`。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式の変更 0。**数量・帳票は変わらない**（画面の描き方だけ）。
- 画面のイメージを `formwork-cad-frontend:vq2-f4dd0f6`（`sha256:6896e32d…`）に入れ替える。
- 顧客の画面で変わる所（3D・段 2 の分）: 全体が明るくなり、床の上の面が凡例の色とほぼ同じに見える／上の面・横の 2 面の明るさが違い、角が読める／高精細の画面では 2 倍までで描く。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 32.0 秒）。画面は入れ替えの間の数秒〜十数秒。
- 戻し方: コードは `2d70e6b`、画面は `formwork-cad-frontend:c5yh2-cac307f`（道具の戻しの手順）。DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/vq2-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/vq2-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

毎日 12:00 の退避の前後（11:56〜12:04）は道具が止める。

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験・反映の予行 | `c5yh3` の物を使う（6,510 passed・終了値 0／予行 合格）。`git diff 8f2afc2..f4dd0f6 -- backend scripts docker-compose.dev.yml` と画面の依存・Dockerfile は 0 行 |
| 画面: 依存の入れ・型の生成・型検査・依存の監査・静的検査・全試験・ビルド（`f4dd0f6`） | 7 段すべて終了値 0（全試験 1,402 passed・5 skipped） |
| 段 2 の試験（先に書いて落ちることを確かめた） | 新しい 12 件（`sceneLighting3D.test.ts` 10・`ThreeCanvas.test.tsx` に 2） |
| 実画面（反映するイメージそのもの・Windows の Chrome・隔離環境） | 2 案件とも終了値 0・ページの誤り 0・書込の要求 0・片付け済み・公開の入れ物は前後で同じ。数は `docs/verification/visual-quality/README.md` の段 2 |
| 事前の確かめ（`--check`・`f4dd0f6`・11:37） | 問題は「1 時間以内の退避が無い」だけ（`--backup` で消える） |
