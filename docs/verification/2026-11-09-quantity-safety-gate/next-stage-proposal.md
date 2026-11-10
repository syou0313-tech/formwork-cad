# 次の最小段階: ページ確認と数量状態を接続する

読み取り分析のみ。原図・実3PDFの頁構成は未確認で、以下はコードと既存試験からの提案。新しい認識モデルや取込器を先に作り直さない。

## 現行で再利用できる部分

- 全登録Drawing×全頁を列挙し、部材0件の頁も表示する台帳: `drawing_coverage_review.py:10–34`。
- 全頁分類、SECTION/DETAIL、失敗ok=false: `ai_vision_service.py:601–656`、`calculation_tasks.py:974–1026`。
- 入力証拠、原伏図値と断面表値の別保存: `extraction_validation_service.py:57–145`、`import_pipeline_service.py:1313–1352`。
- 指紋付き確認と確定前の全体照合blocker: `calculation_scope_review.py:139–146,272–277`。
- 未計算/未確認/partialと帳票通知の既存経路。今回のNULL・不足寸法・保存不正値の保護も再利用する。

## 最初の実装単位

**既存drawing-coverageをページ別確認へ拡張し、案件全体の未完了を通常数量・一覧・帳票に伝播する。** 自動で頁を読了扱いにしたり、図面寸法を補正したりしない。

1. 既存サーバー管理Project.settings内の確認契約をv2化。Drawing ID/hash/pageをキーとし、分類とは別に未確認・確認済み・対象外・処理失敗を保存する。対象/参照などの役割、対象外理由、確認根拠を保持する。一括checkedだけで全頁を確認済みにしない。
2. 専用APIで案件所属、ファイルhash、頁範囲、重複、理由の必須性を検証。利用者ID/時刻/指紋はサーバー側で決め、一般settings更新による偽装を許さない。
3. ページ状態を確認指紋へ含める。既存v1を根拠無しでv2完了へ昇格させない。旧確認の再確認要否を明示し、過去の承認snapshotや保存数量を勝手に書き換えない。図面を持たない手入力案件は既存の対象外契約を保つ。
4. 共通の案件検査結果を通常読取・再計算応答・一覧・帳票へ渡す。未読/失敗頁が残る案件はpartialと理由を表示する。安全な部材の参考小計は残し、未確認頁の数を部材の未確認件数へ混ぜない。確定APIは既存どおり不成立を拒否する。
5. CSV/Excel/PDFの参考プレビューは既存契約に従い小計/未確定/理由を表示し、確定済みの全体数量に見せない。提出可否と参考プレビューを混同して全ダウンロードを一律禁止しない。

新規テーブルはこの単位の必須条件ではない。Project.settingsを使う場合もデータ量・同時編集・監査・保護キーの扱いを確認する。

## この単位の通過条件

- 合成3PDFの全頁が一度ずつ現れ、部材0件・未確認・処理失敗・対象外を区別する。
- 一括checkboxだけ、理由無し対象外、他案件Drawing、古いhash、範囲外頁、重複頁の確認を拒否する。
- 一覧→詳細→再計算→ロック/承認→CSV/Excel/PDFで、部分数量と案件不足理由が一致する。全部未確認でも「全体計算済み」としない。
- 頁追加/削除・PDF hash・頁役割/確認状態変更で確認が失効する。新しい値へ確認済み状態を引き継がない。
- 不足寸法・NULL体積・既存手動/承認ロック・真の0の回帰を維持する。途中失敗で数量や証拠を失わない。
- 手入力のみの案件と旧承認snapshotの扱いを明示して回帰を用意する。

拡張先: `test_human_input_review.py:156–171`、`test_import_batch_pages.py:244–556`、`test_calculation_scope_contract.py`、`test_report_input_status_exports.py`、`DrawingCoverageReview.test.tsx`。

## 別の次単位として残すもの

**必須参照・矛盾・原単位の構造化と部材別除外。** ページ確認だけで断面照合成立を意味しない。

- 全体確認APIは現在checked＋自由記述1件: `api/projects.py:62–105`、`DrawingCoverageReview.tsx:37–47`。指紋にpage_roles/断面表/参照解決が無い。
- 一括取込はFLOOR_PLAN/SCHEDULEのみ: `api/import_routes.py:440–450`、`batch_import_service.py:48–50`。SECTION/DETAILを必要参照か不要頁か区別していない。
- reading-reviewは階内の最多出典1頁: `api/reading_review.py:68–92`。全頁照合ではない。
- MemberScheduleは階＋符号一意、source_pageだけでPDF IDなし: `models.py:1108–1133`。同じ階・符号のAI行は後勝ち: `member_schedule_service.py:137–178`。PDF出典・原値/単位・複数候補を保持し、異値を失わない設計が必要。DB追加はAlembicのみ。
- 一般のunresolved_fieldsは強制blockerでない: `member_input_review.py:83–119`。自由文字列を一律blockerへ変えると既存互換性が崩れるため、必須参照欠落/競合寸法/単位未解決のコードと対象フィールドを定義する。
- 断面表はmm契約で換算するが、正の数値の原単位不明を表せない: `member_schedule_service.py:47–60`。
- 部材に紐付く必須参照の未読/不存在/別案件/曖昧、単位不明、競合を確定不可・小計対象外へ伝播する。参照資料・解決証拠・採用値の変更も確認指紋へ含める。

ImportSession/ImportCandidateは存在するが現行はMember直接生成（`models.py:654–858`、`import_pipeline_service.py:1262–1356`）。取込全体の段階式への移行は今回の最小単位へ混ぜない。

## 限界

登録済みDrawing一覧は未登録PDFの不存在まで保証しない。実際の3PDFの受領台帳と照合が必要。現224合成/166関連試験の成功は、この新契約・参照の正解・原図全頁確認を保証しない。現安全ゲートの全体Frontend/HTTP→Celery/全体CIの未完了と、次段階の設計採否は分けて扱う。
