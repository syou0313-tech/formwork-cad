# HTTP直前ゲートと4方式の偽HTTP接続（非通信限定）

## 到達範囲

実HTTP/AI呼出・図面外部送信・課金・稼働反映は一切なし。通信機能のない固定data-only recorderだけを使い、予算・合成許可・原本失効をdispatch前に照合する経路を実装した。実送信許可や本番課金制御の完成ではない。

## 実装

- 新規preflight_dispatch.py。PostgreSQLのSyntheticDispatchApprovalにorg/actor/budget/authorization ID/binding/model/rate/限度/期限/取消/工程generation/対応付けdigest/4arm契約digestを固定。recordは明示fixture専用で実ユーザー同意ではない。実API作成経路なし。
- reserveとclaimの各直前に同transactionで合成許可lock→既存correspondenceの権限・原本byte/linked manifest/親状態/人修正/generation再検証→budget検査。DB clock_timestampを遅いIO後に読み期限切れを拒否。上限文字列のDecimal精度依存を除去。
- 既存PersistentBudgetServiceのactive lock順をproject→session→budgetへ統一。gateと既存accountingを混在させた並行予約のlock逆転を回避。既存accounting単体は実許可境界ではない。
- 新規fake_http_comparison.py。exact型の合成gateだけを受け、4arm条件・全source manifest・provider/model/rate/caps一致を検査。reserve commit→claim commit後だけ固定recorderを呼ぶ。任意URL/SDK/キー/外部callableは受けない。
- success/429/529/timeout/commit-ack-unknownの固定シナリオ。成功usageも固定合成数で実測ではない。429/529/timeoutはusage不明として予約を保持、再試行は新attemptと新予約が必要で自動retryなし。
- commit_unknownシナリオはcommit済みclaimを消費した後に送らずunknownとする演習。本当のDB before_commit例外注入は独立テストで別途検証し、rollback・予約保持・recorder0を確認。

## 最終検証

- 前段互換性を含む使捨てPostGIS/internal網統合 **1446 passed**, 2既知依存警告、source前後SHA一致。final-test-result.json/output。実AIキー空、実案件なし。
- 独立14ケースを含み、取消lock先勝ち→待機claim拒否、期限切れ、pause/resume後の旧許可復活拒否、org/actor/model/rate/limit/manifest/contract変更、reserve→claim間原本差替、同attempt並行、429上限、await後入力改変、DBcommit例外を検証。
- 新migration20261110_preflight_dispatchのheads/upgrade/current/downgrade/reupgrade/finalcurrent **6工程exit0**。実DB未適用。
- 初回targeted30成功後に混在並行・独立異常系を追加して最終統合再実行。初回を最終件数へ加算しない。
- AST/git diff --check成功。既存変更はmodels.py合成許可table追加とpersistent_ai_budget.py lock順のみ、新規service2/test3/migration1。既存dirtyを保持。

## 制約と設計ブロッカー

1. **実承認未接続**: fixture recordを実許可に昇格しない。実identity/actor権限、承認文面・撤回・監査、組織キー解決を正式APIへつなぐ必要がある。現コードを実HTTP認可に流用禁止。
2. **claim後の窓**: 承認lockで先に確定した取消は拒否するが、commit済みclaim後の取消/期限到来/原本書換えはrecallできない。byte hash検査は送信byte snapshotそのものではない。HTTP exactly-once/不変送信snapshotを保証しない。
3. **原本失効監査**: このgateの拒否時はtransaction rollbackするためcorrespondence invalidation auditは永続化されない。ただし毎回再検査して拒否を継続する。永続監査は専用inspect経路。失効後の新承認/再開は別手順が必要。
4. **費用上限未証明**: upper_boundは明示入力。実モデル/画像tokens/cache/tool/失敗再試行/invoiceに対する妥当性は未確定。budget単位の上限で組織全体ではなく、実費はnull。実料金・回数上限はユーザー判断が必要。
5. **4方式は偽応答だけ**: 実legacy抽出/新prompt/段階/独立原図再読を実行していない。real_method_status=not_run、精度null、正式stage進行/採用False。実AI接続は別途。
6. **人が確定する入力**: 原図の採用版・改訂・対象頁/領域・向き対応、独立正解注釈、実送信先/モデル/反復回数/費用上限を推測しない。積算は既存R5仕様を維持し、未確定な施工条件・適用範囲も補完しない。
7. **運用未適用**: migration/コードの本番反映・commit/pushは未実施。実原図/巨大coverage/model resize/実HTTP E2E/全CIの完了を主張しない。

## 証跡

preflight-gate.md、fake-http-comparison.md、independent-review.md、migration-result.json、final-source-check.json。今回実図面ファイルの読取/送信はなく、source差替は隔離fixtureのみ。
