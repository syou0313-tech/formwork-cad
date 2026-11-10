# 永続予算台帳（非課金の隔離演習）

## 到達範囲

`persistent_ai_budget.py` は既存 `ImportSession` に紐づくPostgreSQL永続台帳。provider SDK・HTTP・実キー・API・Celeryの本番実行経路には未接続。authorization_idは信頼する呼出側の固定識別子であり、実送信許可・承認・権限・失効の検証器ではない。この台帳だけを本番課金防止に使用してはいけない。

`create`はsessionのorganization/version/source SHA、provider、modelを含む全rate manifest、authorization IDを固定。総額/試行額/同request最大試行数も固定し、同IDの異なる内容での再作成を拒否。USD Decimalのみ。料金はfixture定数で実市場価格ではない。

`reserve`、`claim`、`mark_unknown`、`settle`はbudget行のSELECT FOR UPDATEと独立transactionで直列化し、結果return前にcommitする。DB接続例外・commit不明は成功に変換しない。予約額・retry数・attempt追加が同一transactionであり、thread/processが別でも同じDB行を使用する。全試行の予約は推定精算後も解放しない。

`claim`はreserved→claimedの1回のみTrue。再claimはFalse。claimのcommit後にクラッシュした場合、送信前か送信後か区別できないため再送は許可しない。実HTTP未接続であり、HTTP送信once/exactly-onceを保証しない。claim前にクラッシュした予約は残存し、同一attemptを初回claim可能。claim後の未知結果・timeout・cancelを理由にreserveを返金するAPIは無い。

`settle`は固定rateに合成usageを掛けた推定額を記録し、同一usageの再記録はno-op、異なるusageは拒否。予約額超過なら差分をcommittedへ加算して新予約/claimを停止する。unknown/claimedはsnapshotで総額null・保留額として保持し、実請求額は常にnull。sessionが終了/変更されても既存試行の会計追記は可能。

## 境界と未接続

- source freshnessはDBのsession.version/source_sha256だけ。原本ファイルbyte、harness generation/paused flag、linked-source revalidationは未接続。
- authorization IDの実在・承認内容・撤回、actor権限、org別実キーの解決は未接続。モデル/料金manifestは固定比較できるが、実providerがその条件で送信することは未検証。
- retry capは呼出側が渡す同じrequest_id内。request_idを変えた新要求は総額上限に含まれるが個別retry capは別。budgetもsession+authorization単位であり、別budgetを含む組織全体課金上限ではない。
- upper boundは呼出側が独立検証する必要がある。トークン上限、画像token化、cache、tool、モデル版の正しい価格に基づく上限証明は未接続。
- 外部usage/invoice照合・未確定HTTP結果の手動照会・返金/予約解放・定期回復workerは未実装。永続claim/unknownから費用保留を再読取する安全側回復だけ。
- 同一DBを使わないworker、台帳を迂回する呼出、DB直接改変を防ぐ認可層は未接続。
- 本番DB・公開service・顧客図面・実AI・課金・restart・配備・commit/pushは実行しない。

## Schema

Alembic `20261110_persistent_ai_budget` → 親`20260831_staged_import_sessions`。新2表ai_budgets/ai_budget_attempts。budget/session/orgとattempt/budgetはRESTRICT FKで、未確定費用をcascade削除しない。model metadataは既存models.py末尾に追加。migrationだけをschema変更の入口にする。

## 検証

`test_persistent_ai_budget.py` は合成sessionを使用。restart/idempotency、claim競合、reserve競合、4独立Python process競合、未知結果/クラッシュ保留、retry cap、Decimal低精度環境、超過停止、organization/provider/model-rate/authorization/source binding変更、session変更でのclaim停止を検査する。最終親統合は1401 passed・source前後一致（final-test-result.json/output）。budget owner/独立26件とDB adapter10件を含む。migration heads/upgrade/current/downgrade/reupgrade/finalcurrentの6工程も隔離DBで全exit0（migration-result.json）。source ASTと静的migration graphは確認済み。単一新headである。
