# 第6段階: 独立観測の照合と未承認確認画面

## 到達点

既存の数量・確認画面には接続せず、別途渡された観測を候補と照合するサービスと、合成データ限定の開発用確認画面を追加した。元図面を自動で独立再読する機能が完成した、という意味ではない。どの結果も未確定・未承認のままで、自動確定・数量採用は行わない。

## 実装

- backend/src/services/independent_reading_review.py: 型・個体・不足/過剰・重複・寸法・向き・不明/矛盾・ページ網羅を比較。元の引用/ページ/SHA/範囲/観測所有者を保持。同じ根拠を複数観測が使っても所有者を落とさない。
- 入力・原本manifest・generation・version等のbindingと専用ハーネスinspectを処理前後に照合。変更/停止時は旧観測と数量previewを返さない。inspectは必要時に既存の失効/pause監査状態を保存するため、DBの完全な無書込みとは呼ばない。
- 独立由来は申告情報であり、認証済みとは扱わない。比較が一致しても independent_rereading_verified=false、adoption_permitted=false。比較上の問題や網羅不足では数量を保留。別途検証済みgeometryが渡され比較に問題がない場合のみ第5段階の限定数量proposalを返せるが、由来未認証の警告は残り、UIは総数量を表示しない。
- frontend/src/features/independent-review/ と frontend/src/app/dev/independent-review/page.tsx: 未確定値、理由、出典を日本語表示。不明は0にしない。範囲図は原図画像ではない模式図と明示。確認/採用ボタン、API/store接続、画像取得、外部リンクなし。
- 開発環境かつ FORMWORK_INDEPENDENT_REVIEW_PREVIEW=1 の場合だけ /dev/independent-review が表示される。既定・本番は404。変更/停止/読込中/エラー/不正payloadでは古い詳細を隠す。

## 最終検証

- Backend隔離PostGIS統合: **1228 passed**, 2 dependency warnings。final-test-result.json/output。ソース前後一致。以前の1202件は後続変更前なので最終扱いしない。
- UI: **90 passed**（うち独立62、実Python出力との契約2を含む）。Backend独立136件は統合と重複するため足し算しない。
- 対象型検査654ソース成功、対象Lintエラー/警告0。
- 1366×900/1920×900の7状態と操作、**16検証・14画像**。横溢れ/console error/page error/書込/外部通信0。Viteで実React部品を描画した隔離検証であり、Next共通layoutを含むブラウザE2Eではない。
- Next実HTTP gate3件: 本番+flag404、開発flag無404、開発flag有200。隔離copy/専用loopback/synthetic cookie、各自プロセス停止済み。本物の認証や共通layoutの全通信は未検証。
- 隔離全体Next typegen/lint/build成功。ただし全体tscは既存2testの @testing-library/user-event 不足で失敗（EditableCell.test.tsx:15、SpreadsheetCellEditing.test.tsx:14）。全体CI成功とはしない。依存追加なし。
- final-source-check.json: 開始時の既存ソース変更0、新規14ファイルを記録、Python AST/git diff --check成功。既存dirty変更を維持。
- 独立レビュー independent-review.md。比較由来・安全状態・共有根拠・SHA型の問題を修正して再検証。

## 未完と理由

1. 元図面の独立取得/OCR/実モデル再読は未接続。今回の観測は合成/呼出側提供で、独立性や読取精度を実証していない。
2. 本API/Celery・既存確認画面・正式採用は未接続。既存画面は実Memberを変更し、原図画像GETもメタデータ更新/キャッシュを伴うため、安全な契約を通す接続が先に必要。
3. 実原図ビューアと即時監視は未完。現状はSHA・引用・模式範囲まで。原本変更は専用操作時に検知し、最終検査後の変更を絶対に防げない。UIのviewRevisionも将来の実データ接続側で変更時に更新する必要がある。
4. 既存ReadingReviewの古い結果表示/画像cacheの監査指摘は修正していない。今回の独立画面だけで抑制した。
5. 全体フロント型検査/全体suite/実認証E2E/実案件精度・性能は未完。上記依存不足と未接続範囲が残る。

実案件、実AI、公開サービス、既存.next、Member/正式数量を変更せず、commit/pushも行っていない。前段の幾何/施工条件・接触CSG等の未完も継続する。
