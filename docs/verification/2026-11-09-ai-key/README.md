# Anthropic API キーの稼働反映（2026-11-09）

利用者から提示されたキーを CAD の稼働設定へ組み込む依頼を受け、`~/Projects/formwork-cad` の公開用 dev スタックへ反映した。ログイン画面修正の公開反映とは別の操作。

## 反映したこと

- キーを端末の非表示入力で受け取り、保存前に Anthropic のモデル一覧 API を確認。応答 200、`claude-fable-5-1` と `claude-sonnet-5-5` の両方が利用可能。
- Git と Docker ビルド対象外の `backend/.env.anthropic` を原子的に更新。権限 600。他の設定は保持し、値をソース・証跡・コマンド引数へ含めていない。
- 新しいキーの有効期限は指定されていないため `ANTHROPIC_API_KEY_EXPIRES_AT` を空にした。別キーに設定されていた期限を新キーへ持ち越したり、有効期限を推測したりしていない。
- 実行前に worker の active / reserved / scheduled が各 0、DB 上の処理待ち・処理中タスクが 0、Redis の celery 待機数が 0、alembic head と DB の版が一致することを確認。
- 既存 `docs/verification/2026-11-05-editing-fix/ops/apply-ai-key.sh` を実行。キー認証・モデル利用可否・依存の一致を再確認してから backend と worker を再作成した。終了値 0。

## 実行結果

秘密値を含まない結果は `result.json`。

| 確認 | 結果 |
|---|---|
| backend と worker が提示されたキーを使うこと | 両方一致 |
| 認証用署名鍵 | 両方とも反映前後で一致 |
| Python 依存 | 両方とも反映前後で一致 |
| DB の版 | 前後とも `20260831_staged_import_sessions` |
| 公開画面の image と起動日時 | 前後で一致 |
| ローカル / 公開経路の `/api/health` | 両方 200、`healthy` / `connected` |
| 合成図面の実呼び出し `verify_anthropic_connection.py` | 成功（`passed: true`、終了 0） |

合成図面で、頁分類は伏図、寸法表は C1・600×600 mm の 1 件、部材抽出は 4 件となることを既存の実呼び出し検証スクリプトで確認した。顧客図面を送信せず、利用者 DB を検証入力として変更していない。API 利用はキー認証と合成図面の確認のみ。

設定反映だけなので、製品コードの変更・コミット・push、pytest / フロントエンドの再ビルドは今回行っていない。

## 残る事項

新キーの実際の有効期限は不明。管理画面へ表示する期限も未設定で、プロバイダー側の認証判定とは別に扱う。実案件の読取精度は今回の合成図面での疎通確認から保証しない。

キー更新時点では、ログイン後画面遷移の修正候補 `formwork-cad-frontend:login-fix-20261109` は未公開だった。その後、利用者の承認を受けて 9:17 JST に画面だけを反映した。記録は `../2026-11-09-login-navigation/README.md`。
