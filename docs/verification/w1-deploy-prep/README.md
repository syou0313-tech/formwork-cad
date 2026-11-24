# W1（顧客が先へ進めない不具合）と W2 の 1（SQL の記録）の反映の 1 枚（2026-11-24・第 122 回・完成の条件 2・4・6）

**状態: 反映した（2026-11-24 23:08・`d65fe9a`・下の「反映した」）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `8b79c0d` と同じ（以後は記録だけ）。公開中は `eee05d0`（2026-11-24 20:54）。早送りで統合できる。
- 中身: 作業指示書 W1 の a〜d（`docs/verification/first-run/README.md` の表）と、守りの枝 `codex/guard@9ef3390`（SQL の記録を `SQL_ECHO` に分ける・既定は切）。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式と読み取りの指示の変更 0。画面のイメージは `formwork-cad-frontend:w1-8b79c0d`。
- 顧客に見える所: 「次にすること」（数量に入っていない部材を直す・このまま内訳書を見る・失敗の理由）／取込の窓（階も一緒に作る・費用の目安）／読取確認が直す階から開く／部材の欄の言葉。
- 切れた頁（応答が上限で切れた時）の読み直しが本番でも動くようになる（前から作ってあった道。切れた時だけ AI の要求が増える）。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 28.8 秒）。戻し方: コードは `eee05d0`、画面は `formwork-cad-frontend:is1-1d5fb81`（道具の戻しの手順）。DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/w1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/w1-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`w1full`・`8b79c0d`・clean） | **6,632 passed・2 skipped・1 xfailed・終了値 0**（3,085 秒） |
| 画面の 7 段（`8b79c0d`・install〜build） | すべて終了値 0 |
| 予行（退避 1 日分の控え・`eee05d0` → `8b79c0d` → 戻し・`rehearsal-result.json`） | **8 項目とも合格**（帳票の数量が変わらない・増える別紙なし） |
| 初回の通し（代役の AI・Windows の Chrome・`first-run/result.json`） | 終了値 0・画面の誤り 0・小計 54.80㎡・押した数 18・入れた数 4（失敗 1 回と開き直し 1 回を含む） |
| 反映の道具の試験（`test_c7_deploy.py`） | 6 件 OK（事後の確かめは 18 項目） |

## 確かめていない物

- 実際の AI での通し（W1-e・次の回）。複数の階・断面リスト付きの案件の通し。切れた頁の読み直しの本番での動き。

## 反映した（2026-11-24 23:08・自走ループ第 122 回が実行）

`d65fe9a`・API の停止 27.9 秒・終了値 0・事後の確かめ 18/18 合格（`~/backups/formwork-cad/w1-deploy/w1-result.json`・18 項目目 `api_sql_logging_disabled` も合格。起動の後の API の記録の `sqlalchemy.engine` は 0 行）。直前の退避 `pre-deploy-20261124-230720.sql.gz`。画面は `w1-8b79c0d`。反映の後に 15 案件の次の一手を読むだけで見て、誤りで落ちた案件 0。API と処理担当は作り直していない（stop → start）ので、差し替えた AI の鍵はまだ読み込まれていない（優先表の決定 13）。
