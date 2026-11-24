# W1-e（実際の AI での通しで見つけた行き止まりの直し）の反映の 1 枚（2026-11-25・第 123 回・完成の条件 2・6）

**状態: 反映した（2026-11-25 01:17・`e63660a`・下の「反映した」）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `1402a22` と同じ（以後は記録だけ）。公開中は `d65fe9a`（2026-11-24 23:08）。早送りで統合できる。
- 中身: `docs/verification/first-run/README.md` の「実際の AI での通し」（案内が本当に止めている部材だけを指す・読取確認の「今の値で確かめた」・取込の知らせと小計の行の言葉・目安の時間）。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式と読み取りの指示の変更 0。画面のイメージは `formwork-cad-frontend:w1e-1402a22`。
- **顧客に見える所**: (1) 読み取りの直後、積算しても入らない時は先に「図面と見比べて直す」が出る。(2) 寸法の読みが食い違う部材は、読取確認の行に食い違いの中身と「今の値で確かめた」が出る。(3) 取込の知らせが「復元してください」と言わなくなる。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 27.9 秒）。戻し方: コードは `d65fe9a`、画面は `formwork-cad-frontend:w1-8b79c0d`（道具の戻しの手順）。DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/w1e-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/w1e-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`w1efull`・`1402a22`） | **6,636 passed・2 skipped・1 xfailed・終了値 0**（3,037 秒） |
| 画面の 7 段（`1402a22`・install〜build） | すべて終了値 0 |
| 予行（退避 `formwork_dev_20261124_013447`・`d65fe9a` → `1402a22` → 戻し・`rehearsal-result.json`） | **8 項目とも合格**（帳票の数量が変わらない） |
| 初回の通し（代役の AI・食い違いの部材入り・`first-run/result.json`・`0133baa`） | 終了値 0・画面の誤り 0・小計 54.80㎡・押した数 18・入れた数 4 |
| 実際の AI での通し（`first-run/live-result.json`） | 直す前は 49 手で 0㎡ の行き止まり → 直した後は 53 手で Excel まで（303.24㎡・同じ読みの続き） |

## 確かめていない物

- 直した版で、読み取りから Excel まで 1 回で続けて流すこと（続きから確かめた）。レビューの指摘を直した後の版での、実際の AI の案件の続き（代役の通しと試験では確かめた）。
- 複数の階・断面リスト付きの案件の通し。切れた頁の読み直しの本番での動き。

## 反映した（2026-11-25 01:16〜01:17・自走ループ第 123 回が実行）

`e63660a`・API の停止 26.4 秒・終了値 0・事後の確かめ 18/18 合格（`~/backups/formwork-cad/w1e-deploy/w1e-result.json`）。直前の退避 `pre-deploy-20261125-010929.sql.gz`。画面は `w1e-1402a22`。反映の後に 15 案件の次の一手を読むだけで見て、判定の誤り 0（図面を保管する 6・積算を実行する 7・続きから読み取る 2。「読取確認へ」に変わった案件は 0）。
