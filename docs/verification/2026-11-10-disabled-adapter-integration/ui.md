# 通常読取画面への局所試験準備情報の接続

## 結果
通常の ReadingReview に、APIを増やさない画面内の準備情報を追加。今回の局所試験は実送信不可、実承認未取得、費用上限未検証と明示した。既存AI取込機能を停止する仕組みではなく、従来の取込経路へこのgateを接続していない。

- 送信・課金・承認・数量確定のボタン、処理、実行中表示を追加していない。送信契約/ROI/モデル/試行数/期限は未取得で、実際のbackend readinessを照会していない。静的な能力・未確認条件と現在の図面参照を分離した。
- 表示する図面ID/頁/SHAは現在の読取応答の同一project/drawing/page URLと単一の64桁hashを照合した参照情報のみ。原本の最新性・正式版・外部送信対象への採用を保証しない。
- 画像のloading/error、図面/入力/階/案件切替で旧参照を隠す。画像状態は再利用されるURLだけでなく、読取応答objectへ結合。承認・送信契約自体を取り込まないので古い契約を再利用する機能もない。
- 利用者/組織を読取画面のkeyへ追加。独立レビューで見つかった共通useProjectLoadingの破棄後書戻しをcleanupで遮断し、新scopeのprojectロード完了前は旧共有store表示・review/quantity取得を抑止した。project応答ID/階所属も確認する。

## 変更範囲・既存変更の保護
既存4ファイルへの追加差分: ReadingReview.tsx、同test、ReadingDrawing.tsx、useProjectLoading.ts。新規5ファイル: LocalTrialPreparation.tsx、localTrialPreparation.ts、LocalTrialPreparation.test.tsx、ReadingDrawing.preparation.test.tsx、useProjectLoading.test.tsx。

開始時の既存未コミット変更は維持。他の既存frontendファイルはすべて開始時SHAと一致。ui-source-preservation.jsonと *.ui.diffに記録。backend/API/storeの変更は行っていない。親担当によるbackend作業と分離した。

## 最終検証
Node 22.23.4、最終ソースを別/tmpへ凍結、既存依存と以前のlock検証済みuser-eventだけを再利用。今回のインストール、package/lock変更、元node_modules修復なし。cache/.nextも別workspace。

- focused: **63 passed**。不正/旧出典、実行機能なし、画像失敗、project/identity/floor/入力変更、ABA、破棄後success/error、ロード前旧store抑止を検査。
- 全体: **881 passed / 5 skipped**。
- next typegen / 全体tsc --noEmit / lint / build: **成功**。lintには既存warningが残る。今回対象のwarningなし。
- 検査中の元sourceと凍結snapshot双方のSHA不変。
- git diff --check -- frontend: 成功。
- 独立staticレビュー: stale project-loading指摘を修正、再確認で追加指摘なし。

初回は871成功/5skipだったが、独立指摘修正前なので最終結果として扱わない。最終はui-verification.jsonとui-*.log。run_ui.pyで再現可能（既存overlayの保持が前提）。

## 未検証・制約
- 実稼働画面/API、実認証・実顧客図面、HTTP/Celery通し、実AI/外部送信/課金、画面2幅のブラウザ視覚/E2Eは未実施。合成jsdom検証と全体buildをライブ動作保証へ昇格させない。
- production npm auditは今回未実行。従来記録のNext/follow-redirects検出・候補依存未採用は別課題で、全CI成功とは扱わない。
- 原本の外部差替を常時監視しない。未取得の契約/認可/費用proof/送信byte snapshot/永続予算/取消barrierをUIの表示で代替しない。
- 既存AI取込経路や公開アプリにこの制限を配備していない。再起動、migration、deploy、commit、pushなし。
