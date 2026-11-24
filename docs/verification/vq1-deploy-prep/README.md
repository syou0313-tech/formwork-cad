# 見た目の段 1（3D）の反映の 1 枚（2026-11-24・第 109 回・完成の条件 2・6。反省の台帳 47 の反映〈問 C-012〉を含む）

許可: priorities.md の翔さんの決定（2026-11-24 00:3x・04:3x「区切りの直しが試験で緑になったら溜めずに反映する」・05:1x「試験が緑なら溜めずに反映する」）。ループの実行の権限では公開環境の入れ物を止められない（第 104 回）ので、実行は問 C-013 で秘書室に渡す。

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit。製品のコードは `9eb912d` と同じ（以後は記録だけ）。公開中は `2d70e6b`。早送りで統合できる。
- **問 C-012（`8f2afc2`）を流していなければ、この 1 回で両方が載る**（C-012 は流さなくてよい）。C-012 を先に流した時は、`deploy-plan.json` の `BASE_COMMIT` を `3349f09` に変える。
- `2d70e6b..9eb912d` の製品のコード: API 側 3 ファイル（`8f2afc2`・中身は `docs/verification/c5yh3-deploy-prep/README.md`）／画面 2 ファイル（`ThreeCanvas.tsx`・`memberBoxes3D.ts`）と試験 2 ファイル。`tsconfig.tsbuildinfo` は型検査の生成物。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式の変更 0。**数量・帳票は変わらない**（画面の描き方だけ）。
- 画面のイメージを `formwork-cad-frontend:vq1-9eb912d`（`sha256:ce278c65…`）に入れ替える。
- 顧客の画面で変わる所（3D）: 部材が不透明になり辺の線が付く／鉄筋の赤い棒が消える（DB の既定値 D10 で出ていただけ）／床と梁のちらつきが消える／方眼が部材に重ならない／選んだ部材だけが半透明＋白い輪郭（隠れた所でも輪郭が見える）／画面の大きさを変えても 3D が空にならない。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 32.0 秒）。画面は入れ替えの間の数秒〜十数秒。
- 戻し方: コードは `2d70e6b`、画面は `formwork-cad-frontend:c5yh2-cac307f`（道具の戻しの手順）。DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/vq1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/vq1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

毎日 12:00 の退避の前後（11:56〜12:04）は道具が止める。

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験・反映の予行 | `c5yh3` の物を使う（6,510 passed・終了値 0／予行 合格）。`git diff 8f2afc2..9eb912d -- backend scripts` は 0 行で、依存・移行・compose も同じ |
| 画面: 依存の入れ・型の生成・型検査・依存の監査・静的検査・全試験・ビルド | 7 段すべて終了値 0（全試験 1,390 passed・5 skipped） |
| 段 1 の試験（先に書いて落ちることを確かめた） | `memberBoxes3D.test.ts`・`ThreeCanvas.test.tsx` 計 23 件（材質・辺の頂点数＝部材数×24・選び・方眼・大きさの変化） |
| 実画面（反映するイメージそのもの・Windows の Chrome・隔離環境） | 2 案件とも終了値 0・ページの誤り 0・書込の要求 0・片付け済み・公開の 6 つの入れ物は前後で同じ。数は `docs/verification/visual-quality/README.md` の段 1 |
| 事前の確かめ（`--check`・`9eb912d`・11:20） | 問題は「1 時間以内の退避が無い」だけ（`--backup` で消える） |
