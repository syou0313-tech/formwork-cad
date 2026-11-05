# 帳票に未完了状態を残す検証（2026-10-08）

## 対象と結果

AI候補を人が訂正・確認する過程で、不足入力や計算失敗を確定数量ゼロに見せないための是正。
保存値読取、MLIT様式Excel、社内内訳Excel、汎用PDF/Excel/CSV/DXFを対象にした。
未承認のプレビューは継続する。実案件DB・原図・外部AIは使っていない。

- `QuantityReadService` は `CalculationService.calculate_project_formwork(save_history=False)` の入力検査・最新Aエラー・採用値判定を共用。履歴保存や再計算はしない。
- 必要寸法不足は手動ロックの有無によらず対象外。未ロック部材の最新計算エラーも対象外にし、過去のB値へ戻らない。
- 対象外部材は本文/別紙に名称と理由を残す。集計と補助項目の自動延長の母数へは入れない。手動補助数量の上書きは維持。
- `completion` に計算済み・未計算・未確認件数、`stale_warning` に再計算待ち、`report_status` に承認状態を渡す。
- 再計算待ちの保存数量は破棄せず、帳票本文へ「未確定／計算済み小計」「再計算待ち（表示数量は変更前の保存値です）」と明示する。
- 最新計算エラーで stale が無いケースにも「未計算 N件」と理由を表示する。警告ヘッダだけには依存しない。
- 入力が有効でも保存数量が無いだけの場合は、従来の保存値帳票の409契約を維持する。出力を契機に計算は行わない。

MLITの独自採用CASEは廃し、共通読取結果を種類/階別に集計する。正常部材の部材単位丸め、数量、体積は変更していない。
主表の列と開始行は保ち、既存の基準説明行に状態を加え、対象外理由を別紙に表示する。社内内訳の単価・式・補正項目は維持した。

## 独立期待と検証

合成柱 `VALID` は周長4×高さ3=12㎡、体積3m³。未確認候補 `CANDIDATE` は4㎡/1m³。
寸法不足 `MISSING` の保存B=999㎡/体積99m³は加えず、小計は16㎡/4m³、未計算1件、未確認1件。
同じ部材を有効寸法にして最新計算エラーを記録し、staleを解除したケースでも旧Bを採用しない。
HTTPから取得したExcelをopenpyxl、PDFをPopplerで読み戻し、数量・状態・理由を確認した。
出力の前後で数量と行版(xmin)が不変であることも検証した。既存の承認係数・手動ロック試験では根拠ID/内容も不変。

`report-input-regression.log`: **251 passed / 76.36s**。

この一括試験後、社内Excelの狭い合計備考欄で注意文が切れることを画像確認で検出した。
当該欄を「未確定（詳細は冒頭）」へ短縮し、折返し/行高と表示assertだけを調整した。
件数・再計算待ちの詳細は冒頭の注意行に残す。数量/DB経路は変更せず、最終描画関連129件と画像で再確認した。
したがって251件一括の時点と最終レイアウトの個別確認は別の証跡として扱う。
最終描画証跡は `../2026-10-08-human-input-review/report-rendering-final.log`、
`report-rendering-verification.json`、同フォルダ `report-previews/` 内のPNG。
PDFの長い理由、Excelの上段注意・対象外別紙・合計備考を画像で確認した。

対象は以下の7ファイル。

- `test_report_input_status_exports.py`（11件、新規保存/HTTP統合）
- `test_export_api.py`
- `test_product_acceptance_exports.py`
- `test_internal_breakdown_export.py`
- `test_bottom_formwork.py`
- `test_report_preview_rendering.py`
- `test_org_scope.py`

初回 `report-input-first.log` は50 passed / 5 failed。
2件は新規テストの必須 `rule_applied` 未設定、1件は社内別紙の部材名キー不一致、2件は新規承認表示assertの参照先違いだった。
独立期待数量を変更せず、それぞれを是正して上記の最終試験を実施した。
`report-input-final.log` はテストファイル名指定誤りで0件実行の記録であり、成功証跡ではない。

専用隔離DB `formwork_test_calc` と読み取り専用ソースのDockerを使用。製品の出力経路は読取のみ、試験fixtureの書込は隔離DBのみ。
これは帳票と保存数量・入力状態の整合確認であり、実図面の拾い漏れやAI精度を証明するものではない。
