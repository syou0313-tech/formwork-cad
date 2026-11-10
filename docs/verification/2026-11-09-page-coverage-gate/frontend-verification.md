# 頁別図面照合UIの検証（2026-11-09）

## 実装

- `frontend/src/components/DrawingCoverageReview.tsx`: 各頁に未確認・原図確認済み・対象外・確認不能と根拠欄を設置。API返却値で初期化し、旧一括確認やAI分類から人の確認を推定しない。
- 未確認以外の頁は根拠必須。部材紐付き頁は対象外不可。途中保存は全頁を明示して `checked:false`、照合完了は全頁terminal・頁根拠・全体根拠・明示チェックを要求する。
- 分類失敗・紐付けなし・重複候補・legacy/stale・issuesを表示。承認済みの入力/保存は無効化し、承認解除を案内する。多頁一覧は最大28remでスクロールする。
- POST成功時は返却された状態と新指紋を採用する。409では成功通知せず編集を残し、明示的な再取得を案内する。二重送信、案件切替後の古いGET/POST反映を防ぐ。
- `frontend/src/services/api.ts`: version 2の頁別状態、サマリー、照合状態、POST型、一覧用completion型。
- `frontend/src/app/projects/page.tsx`: 部材不足と別に図面未確認/確認不能の頁数と再確認理由を表示。既存の安全小計や真のゼロ/未保存区別は維持した。
- `frontend/src/components/spreadsheet/BottomFormworkPanel.tsx`: 任意のdrawing_coverageを受け、図面未照合の件数/理由と総量未確定を表示。部材全件が計算済みでも案件全体・階別・絞込の既知値は小計とし、数値をゼロに置換しない。`frontend/src/__tests__/BottomFormworkPanel.test.tsx`へ2ケースを追加。
- `frontend/src/components/CalculationModal.tsx`: 通常積算の未完了理由を部材不足と頁照合不足に分け、頁数・issues・全体照合の案内を追加。頁照合のみが未完了なら再計算が必要と断定しない。共有`CalculationCompletion`型へoptional情報を追加し、`frontend/src/hooks/useCalculation.test.tsx`へ3ケース追加。
- `frontend/src/store/useProjectStore.ts`: `invalidateCalculation(projectId)`で同一案件だけの数量キャッシュを即時nullにし、入力の内容を変えず案件参照を更新する。数量読取の世代を進め、失効前の遅い応答による旧complete復活と新しい読取中表示の解除を拒否する。
- `frontend/src/components/ApprovalModal.tsx`: 図面保存成功時に数量失効→計算条件/同一案件の再取得（onlyIfCurrent）を行う。底受けパネルの独立読取も発火し、失敗しても旧completeを戻さない。store既存テストへ5ケース、Approval既存テストへ1ケース追加。
- 対象テスト6ファイルを更新。既存の数量安全ゲート、ログインなどの未コミット差分を戻していない。

## 実行結果

実行環境: DESKTOP-4Q0A8PI上のWindows Node 24.22.2 / Python 3.12、WSLリポジトリへUNC経由。CI指定のNode22とは異なる。依存追加なし、実API/実DB/既存の利用者ブラウザーに接続していない。追加の画面検査は独立したheadless Chrome一時環境でfile URLのみを表示した。

- `node docs/verification/2026-11-09-page-coverage-gate/check-page-coverage-ui.cjs`: **23/23成功、終了0**。実TSXをJSDOMで描画し、合成API/storeを用いた。頁別根拠、部分保存、全体確認、分類失敗、旧/失効確認、除外保護、409、二重送信、承認ロック、案件切替中の遅延GET/POST、30頁、一覧の小計/ゼロ/図面なしと、底受けの未照合小計/完了ゼロ/図面なし互換、通常計算ダイアログの頁不足のみ/部材不足併存/図面なし互換を検証。
- `node docs/verification/2026-11-09-page-coverage-gate/check-page-coverage-quality.cjs`: **型エラー0（555ソース）、ESLintエラー0・警告0、終了0**。対象14ファイルと推移的import、インストール済みjest-dom型を検査。全体tscではない。
- 対象ファイルの `git diff --check`: **終了0**。全14ファイルはUTF-8、CRLF数0。Windows gitが将来のCRLF変換を警告するが、設定は変更していない。
- `node docs/verification/2026-11-09-page-coverage-gate/check-page-coverage-viewports.cjs`: **10/10画面成功・14スクリーンショット、終了0**。1366×900/1920×900で頁確認・30頁・案件一覧・底受け・通常計算ダイアログを表示。文書/パネル/頁一覧/カードの横溢れ0、page error0、外部要求0。30頁目までの内部スクロールと下端保存ボタンの到達を確認した。実TSXの静的DOMと実Tailwind/global CSSを利用し、外部フォントimportは除去した。
- `node docs/verification/2026-11-09-page-coverage-gate/check-page-coverage-sync.cjs`: **9/9成功、終了0**。実Zustandストアと実Approval/頁確認/Bottomを使い、同一案件の失効、遅い旧応答（新応答の前/後）、別案件、project/quantity/Bottom再取得失敗、complete→pendingの画面連携を合成APIで検証。
- 標準Vitest（Windowsでの試行記録）: **起動前に終了1、テスト未実行**。Windowsで必要なrolldown native binding（`@rolldown/binding-wasm32-wasi` / `rolldown-binding.wasi.cjs`）が既存Linux用依存にない。インストールやlockfile変更で回避していない。その後、主担当からWSL復旧の連絡がありLinux既存依存による対象Vitest再試行は主担当が行う。Windows試行時の失敗を現行の未合格と固定せず、主担当の最終README・Linux実行結果を優先する。

## 証跡と制約

- `frontend-page-coverage-dom-result.json`: 合成DOM23ケースの結果。
- `frontend-page-coverage-sync-result.json`: 実ストア/保存後の表示同期9ケース。
- `frontend-page-coverage-types.json`、`frontend-page-coverage-eslint.json/.txt`: 対象検査結果。
- `frontend-page-coverage-vitest-blocker.json`: 標準ランナーの起動阻害。
- `frontend-page-coverage-source-hashes.json`: 検証対象のSHA-256、改行確認。
- `page-coverage-pending-dom.html`、`page-coverage-many-dom.html`、`project-coverage-partial-dom.html`、`bottom-coverage-partial-dom.html`、`calculation-coverage-partial-dom.html`: 実TSXから生成した合成DOM。
- `frontend-page-coverage-viewports.json`、`isolated-*.png`（14枚）: 隔離レイアウト結果と画面。頁確認はApprovalModalと同じmax-w-lgの512px幅で確認したが、親モーダルの他の内容やReact hydrationは含めない。通常頁/多頁末尾/保存欄/一覧/底受け/通常計算ダイアログの代表画像を目視確認した。

1366/1920の隔離静的画面は検査したが、稼働Nextアプリの操作、全体tsc/CI/Next build、HTTP→Celery、実DB統合、公開反映はこの担当では実行していない。JSDOMの23成功と隔離画面の10成功をVitest/稼働アプリの受入完了へ読み替えない。サービス再起動・依存インストール・実案件変更・commit/push/デプロイなし。保存後失効の対象はストア集計とBottomの独立読取であり、`useCalculation`フックが持つ別のローカル結果キャッシュの設計変更は行っていない。

## 主担当によるLinux正式ランナーの最終確認

WSL復旧後、既存Node22.23.4/Vitest4.1.11で上記変更対象6テストファイルを実行し、54 passed・8.56秒・終了0。`frontend-vitest-result.json` と `frontend-vitest-output.txt`。Windows側native binding不足はこのLinux対象実行の妨げにはならず、依存追加なし。全体tscは同じ11件（古い.next参照9、未配置user-event2）で非0、`frontend-full-tsc-output.txt`。全体CI/buildの合格とはしない。
