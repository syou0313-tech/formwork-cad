# 大・中・小で選ぶ局所試験の準備

## 操作と意味
通常の図面確認画面へnative radioの3択を追加。利用者が呼出回数を細かく指定せず、確認範囲の広さを選ぶ。
- 小: 1箇所、最大3回。
- 中: 2箇所、最大6回。
- 大: 4箇所、最大12回。
どれも抽出→先行回答を渡さない独立再読→分類の3工程。画質を下げる設計ではなく、安全工程も省かない。大は全図面完了でも精度保証でもない。1/2/4箇所は既存4ROIによる局所試験の暫定値で、図面面積や複雑さによる正式な自動判定閾値ではない。

画面は選択後に対象・工程・最大回数・費用未確定を表示。対象の実ROIは全mode未指定と表示し、準備中の選択を確定/承認済みにしない。実送信/承認ボタン、新API、storage保存、課金処理は追加していない。既存AI取込を停止する意味ではなく、今回の局所試験だけが送信不可。

## Backend設計と未接続
新trial_size_modes.pyは純粋な参照専用wrapper。小は明示した既知ROIが必要、中は大型基礎0/土間0各1の仮候補、大は既存4候補。元local_trial_contract全digestとmode/選択ROI/settingsを結合し、不一致は旧選択として拒否。実費/保証上限はnullで全mode実送信不可。

UIは容量のプレビュー、backendは固定大型ROIの候補計画であり、両者は未接続。実行adapter/永続予算の12回固定定義を上書きしていない。project_id認可・承認record・選択履歴は未実装。A→B→Aでは同じ内容digestへ戻るが、復活する実承認は存在しない。将来の実承認には別のgeneration/history/identity結合が必要。

## 変更時の保護
UIの組織・利用者・案件・階・input/source/image状態変更時は選択を破棄。戻っても過去選択を自動復活させない。古い図面参照や画像失敗時にready表示をしない。既存readiness/cleanupを維持。

## 費用と残る判断
費用と保証上限は未確定のため数値上限として表示しない。以前の16,384入力仮定や1M解釈の金額を保証へ昇格させていない。実行前には正式対象ROI・モデル/input上限・適用料金・最大試行回数/再試行0・税込範囲を確認し、送信/課金承認を得る必要がある。

未決定: 1/2/4箇所を正式採用するか、図面種類別の適切な範囲、中の代表候補、実ROI選択UI、UI/backend/実承認接続、費用上限の根拠、実ブラウザE2E。今は全て送信無効の準備版。

## 証跡
backend.md、backend-focused-result.json、independent-review.json、ui.md/ui検証記録、reviewed-test-result.jsonを参照。実AI・外部送信・課金・稼働反映・install・commit/pushなし。

## 最終検証・CLI引き継ぎ
backend対象回帰1626成功/source SHA一致/exit0、UI focused83/全901成功5skip、typegen/tsc/lint/build成功、検査中source/frozen SHA一致。実ブラウザ/E2E未実施。CLI_RESUME.mdに再開指示全文を保存。作業はここで区切り、稼働・実送信を変更せずCLIへ引き継ぐ。
