# W4 の (2)・取込の時の値の契約の反映の 1 枚（2026-11-28・第 131 回・完成の条件 1・2）

**状態: 反映済み（2026-11-28 02:16・`e5ca090`・API の停止 24.0 秒・事後の確かめ 20/20・直前の退避 `pre-deploy-20261128-021156.sql.gz`・結果 `~/backups/formwork-cad/w4b-deploy/w4b-result.json`）。** 試験・予行・初回の通しは `175d72a`。

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `175d72a` と同じ（以後は記録だけ）。公開中は `88f73a3`（2026-11-28 01:07）。早送りで統合できる。
- 読取のハーネス 段 1 の (2): 図面の読取の 2 系統（符号の一覧の読み・従来の読み）とも、取込で作る部材の `properties.value_contract` に、縦・横・高さ・天端の高さの値の契約（状態・出どころ・採用しなかった読みの候補）を置く（`backend/src/services/import_value_contract.py`）。柱と壁を下の階へ移す段は、移した後の値で作り直す。AI の答えと画面からは作れない・変えられない・消せない。
- 数量の列・`ai_extracted`・計算は変えない（計算の入口で使うのは段 1 の (3)）。**今ある部材には契約は付かない**（次に取り込んだ部材から）。
- DB の移行 0・依存 0・compose の定義 0・scripts 0・計算の版 v22 のまま・積算式と読み取りの指示の変更 0。画面は変えない（イメージは今の `formwork-cad-frontend:guard-bundle-c00f6c3` のまま）。

## 顧客に見える所

無い（画面・帳票・数量は同じ）。取込の後の部材の応答に `properties.value_contract` が増える（1 部材 約 1.4KB）。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 28.7 秒）。戻し方: コードは `88f73a3`（道具の戻しの手順）。画面はそのまま。DB はそのまま（足した鍵は前の版では読まれない）。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/w4b-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/w4b-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・2 組・`w4bfull`・`175d72a`） | **6,860 passed・2 skipped・1 xfailed・終了値 0**（組 1 3,624 passed・1 skipped／組 2 3,236 passed・1 skipped・1 xfailed）・基準 `predeploy-backend-w4b/base.xml`（6,863 件・`guard-bundle/b3.xml` に足した 4 ファイルを差し替え）と名前と判定が一致・1,872 秒 |
| 対象の試験（契約・取込 2 系統・下の階へ移す段・部材の API） | 489 passed（`w4b5`）。レビュー 1 回の指摘 4 つは直した（`decided.md`） |
| 予行（`88f73a3` → `175d72a` → 戻し・`rehearsal-result.json`） | **8 項目すべて合格**（DB の版 `20261125_password_resets` のまま・表と帳票の数量の差 0・戻しで同じ・処理担当の往復）。片付け: 残った入れ物 0・公開側の変化 0。1 回目は毎日の退避（11-27 09:11）が 01:07 の DB の移行より前だったため「DB の版が変わらない」だけ不合格。道具の `--backup` で今の DB を退避（`w4b-deploy/pre-deploy-20261128-020506.sql.gz`）して流し直した |
| 初回の通し（代役の AI・`first-run/result.json`・画面 `guard-bundle-c00f6c3`） | 終了値 0・押した数 19・入れた数 4・画面の誤り 0・121.5 秒・片付け済み |

## 確かめていない物

- 実際の AI での取込で付いた契約（代役と試験だけ。AI 0 円）。次に実際の AI で読む作業（段 2）で、岐阜・イエローハットの取込の直後に契約の状態の数を出す。
