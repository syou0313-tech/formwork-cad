# W2-b（AI の費用の上限）と W3-c・W3-d の反映の 1 枚（2026-11-25・第 124 回・完成の条件 4・2・6）

**状態: 反映済み（2026-11-25 04:35・`33e77c4`・API の停止 20.2 秒・事後の確かめ 19/19・直前の退避 `pre-deploy-20261125-043338.sql.gz`・結果 `~/backups/formwork-cad/w2b-deploy/w2b-result.json`）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `d6d75fe` と同じ（以後は記録だけ）。公開中は `e63660a`（2026-11-25 01:17）。早送りで統合できる。
- W2-b: 通常の取込の AI の費用の上限（1 要求 12・1 頁 25・1 回の取込 70・1 日 100 米ドル。会社ごとに管理画面で変えられる）・要求ごとの記録・止めた頁の続き（管理者）。説明は `docs/anthropic-ai-configuration.md`「費用の上限」。
- 統合待ち 2（守りの担当 `90feb88`・`96deeff`）: 退避の写しを WSL の外へ（`scripts/db_backup.sh`・`scripts/backup_mirror.py`。写し先は設定済み `~/.config/formwork-cad/backup.env`）／安全のための応答の設定（HSTS・X-Content-Type-Options・X-Frame-Options・Referrer-Policy・`x-powered-by` を外す）。
- scripts の 2 ファイルは `deploy-plan.json` の `ALLOWED_SCRIPTS` に名指しした（道具は名指しした物だけ通す）。
- DB の移行 0・依存 0・compose の定義 0・計算の版 v22 のまま・積算式と読み取りの指示の変更 0。画面のイメージは `formwork-cad-frontend:w2b-f024195`。
- この反映で処理担当と API は起こし直しになるが、入れ物は作り直さない（`stop`→`start`）ので、`.env.anthropic` の新しいキーは、このコンテナが作られた時の値のまま（キーの差し替えは次に作り直された時に効く）。

## 顧客に見える所

(1) 管理画面の AI の所に「AI の費用と上限」。(2) 費用の上限で止まった時だけ、案件に「止めた頁の続きを読み取る」。(3) ふだんの取込は変わらない（実測の 3 倍程度の上限）。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 26.4 秒）。戻し方: コードは `e63660a`、画面は `formwork-cad-frontend:w1e-1402a22`（道具の戻しの手順）。DB はそのまま（記録の行は前の版では読まれない）。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/w2b-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/w2b-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・2 組・`w2bfull`・`d6d75fe`） | 6,689 passed・2 skipped・1 xfailed・終了値 0・基準と名前と判定が一致（6,692 件）・1,674 秒 |
| 新しい試験 `test_ai_spend_limits.py` | 44 件合格。待ってから読む写しの守り（READ COMMITTED）を外すと 10 件通って落ちる（7 件が正しい）ことを確かめた |
| 画面の 7 段（`f024195`・install〜build。以後 frontend の変更 0） | すべて終了値 0 |
| 予行（`e63660a` → `d6d75fe` → 戻し・`rehearsal-result.json`） | 8 項目とも合格（帳票の数量の差 0・戻しで同じ・移行 0・公開の入れ物の変化 0） |
| 初回の通し（代役の AI・費用の上限で 1 回止める段つき・`first-run/result.json`） | 合格（`d6d75fe`・押した数 19・入れた数 4・画面の誤り 0・片付け済み・119 秒） |
| 退避の写し・反映の道具・応答の設定の個別の試験 | 14・14・2 件合格。画面のイメージの応答に 4 つの見出しがあり `x-powered-by` が無いことを隔離で確かめた |

## 確かめていない物

- 実際の AI での上限の動き（代役と試験だけ。AI 0 円）。API が費用の計算値どおりに請求するか（請求書では未確認）。
- 本物の退避を Windows 側へ写した後の復元（写しは次の 12:00 の退避から）。
