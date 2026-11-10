# 既存読取画面と原図キャッシュの回帰修正

## 修正したこと

- ReadingReview: 案件/階/部材入力/根拠変更のscopeとrequest世代で応答を識別。空・失敗・遅延・A→B→Aでも古い結果を復活させない。数量未取得/部分不足は0合計とせず未確定表示。
- ReadingDrawing: URL変更時に画像寸法・zoom・dragをリセットし、読込完了前/失敗時の旧overlayを抑止。
- PDF文字: キャッシュ検索の前に原本を再検証し、実byte SHA＋page＋drawing IDで保持。欠損/破損/範囲外では旧原図を返さない。
- 原図画像: 検証snapshotのSHA付きURLを読取画面へ返す。指定SHAと現原本が異なれば409。従来SHAなしURLは互換維持。画像/thumbnail成功応答はprivate,no-store。

既存変更はbackend/src/api/{reading_review,drawings}.py と frontend/src/features/reading-review/{ReadingReview,ReadingDrawing}.tsxの4ファイルのみ。新規test3ファイル。開始時dirtyを保護し、final-source-check.jsonに記録。

## 最終検証

- 使い捨てPostGIS内部網・AIキー空で前段ゲート＋今回回帰 **1252 passed**, 2既知依存警告、ソース前後一致。first-test-result.json/outputが今回の最終backend結果。
- 独立frontend回帰 **27 passed**。1366/1920各3ケースの実React隔離ブラウザ **6成功・6画像**、page error/API/書込/外部要求0。Next共通layout/実認証E2Eではなく、store/API/hooksをmockした検証。
- 依存不足を補った隔離コピー: Node22 typegen・全体tsc・lint・build成功、全体 **845 passed /5 skipped**。fixture転送不足の初回2失敗は検証器側を修正して再実行。
- user-eventはpackage/lockに既に正しく宣言済み、元node_modulesのみ欠落。公式archiveのlock integrityを検証し隔離overlayで補完。package/lockの変更不要。元開発環境は未修復。
- 隔離overlayが最初に元node_modules/.vite結果cacheへsymlinkしたためresults.jsonのみ更新された。発見後は一時側cacheを独立化し、元cacheは削除/復元していない。依存package/ソース/.next/稼働サービスの変更とは区別する。
- AST/git diff --check成功。独立レビュー結果は independent-review-results.md。

## 残る制約

- GETの既存metadata更新/commitは維持。厳密read-only原図検査ではない。
- 他画面の旧SHAなしURLに既に保存済みの24時間browser cacheは遡及失効しない。新読取画面はSHA URLで回避。
- 表示後の外部原本変更を常時監視しない。store更新/再取得時に失効し、読取直後の変更も絶対保証しない。
- 元依存のnpm auditはNext critical/follow-redirects highの2packageで失敗。テスト成功と全CI成功を混同しない。公式使用条件確認と依存更新候補の別隔離検証は完了。Next/eslint-config15.5.29・follow-redirects1.16.3でclean install/typegen/tsc/lint/845成功5skip/build/production audit0。元repo/稼働へ未採用。詳細 dependency-security-candidate/README.md。
- 実案件・原図・実モデル・HTTP/Celery通し・全backend suite・配備/commit/pushは未実施。

第7段階の合成比較準備は ../2026-11-09-comparison-benchmark/README.md。実図面4方式比較は未実施で、第7完了ではない。
