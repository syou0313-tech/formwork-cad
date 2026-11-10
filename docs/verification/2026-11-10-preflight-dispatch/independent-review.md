# 独立レビュー: preflight gate / fixed fake HTTP

## 結論

限定synthetic rehearsalの範囲で未修正blockerなし。実HTTP・実承認・実課金防止が完成したという判定ではない。

最終統合は1446 passed、既知依存警告2件。独立テスト14件を含み、final-test-result.jsonのsource_unchangedはtrue。独立再計算でも全backend source/test SHAおよび新規migration SHAが一致した。照合詳細はindependent-final-source-check.json。migrationのheads/upgrade/current/downgrade/reupgrade/finalcurrentは全6工程exit0。

## 指摘と確認済み修正

- gate reserve/claimへのcontract_digest渡しとmodule参照を修正。
- source SHA集合だけでなく、document/page/revision/scopeを含む全manifestを対応関係checkpointと照合。constructor入力とproperty返値はcopy。
- Decimal.normalizeによる低precision時のscope丸めを排除。微小limit改変も拒否。
- legacy budgetとgateのlock順逆転を修正。active budget経路はproject→session→budget、非active精算はbudgetのみ。
- rollbackするsource失効検査は監査記録を永続化しないが、以後も再検査して拒否することを明記。

## 独立テスト

backend/tests/test_preflight_dispatch_independent.pyを実装者とは別に追加。

- actor/org/budget/evidence改竄、DB synthetic-only制約。
- 取消側がapproval lockを取得した場合、待機claimを拒否し予約を保持。
- pause→resumeで古い承認を復活させない。
- manifest返値改変でservice scopeを変更できない。
- precision=2でも最小桁のbudget変更を検出。
- SQLAlchemy before_commitでclaimに実例外を注入。transaction rollback後、recorder 0件・reserved保持。
- reserveとclaimの間でlinked sourceを差替え、recorderを呼ばず拒否。
- 429を4回積み上げ、5回目をcap拒否。unknownは全額保持し実請求はnull。
- 最初のawait後にcallerのcontract/configを変更しても凍結済み入力を使用。

既存テストと併せて4arm、二重claim、期限切れ、契約改変、timeout/529/commit_unknown、新attempt予約を検証した。

## 制約と実利用前の条件

- SyntheticDispatchApprovalはfixture recordであり、実利用者の承認証跡ではない。API/認証/外部承認取得は未接続。
- claimはDB上の一度限りの取得。commit後の取消・期限到来・原本変更はrecallできない。HTTP exactly-onceではない。
- linked source bytesをhash再確認するが、送信するimmutable byte snapshotは保持しない。実byte transportは未接続でTOCTOU解消ではない。
- fixed_http_recordはローカルdata関数で、HTTP transport/SDK/URL/credentialを受け取らない。実4方式の抽出・精度比較はnot_run。
- commit_unknownは成功commit後のack不明を表す明示合成。独立before_commit例外は実rollback検査だが、実DB接続断のcommit成否不明は再現していない。
- upper_boundは入力された仮定。provider画像token/cache/tool/retryの実費上限やinvoice整合を証明しない。

実AI通信、顧客原図、live DB/サービス変更、commit/pushは行っていない。runnerは使捨てinternal Docker network、AI keys空、backend bind mount read-only。
