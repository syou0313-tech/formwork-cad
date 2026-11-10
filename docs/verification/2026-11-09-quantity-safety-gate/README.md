# 数量安全ゲートの実装・検証（2026-11-09）

## 判定

**ローカル実装済み。フェーズ1全体の通過判定・稼働反映は保留。**

既知の「未保存体積を計算済み0として返す」「方向未解決梁の断面を長さへ流す」を修正した。独立レビューで見つかった案件一覧、ロック/承認凍結中の再計算応答、非有限体積の帳票例外も修正した。合成・DB不要の回帰224件と、追加の隔離PostGIS/HTTP試験13件は成功。変更範囲の型検査・ESLint・隔離画面確認も成功した。HTTPからCelery、全体CI、実アプリ画面の受入条件は未達であり、運用へ反映してよいとの判定ではない。追加診断は `diagnostics.md` を参照。

## 対象と保護

- DESKTOP-4Q0A8PI、`/home/syou/Projects/formwork-cad`、branch `codex/cad-preflight-bottom-audit`、HEAD `3ef8316`。
- 作業開始時の変更: HANDOFF.md、ログイン画面page.tsx/page.test.tsx。未追跡: 顧客向け質問、11/5のキー投入スクリプト、11/9のAIキー・監視・ログイン検証資料。いずれも削除・巻き戻ししていない。
- 実データ更新、実案件再計算、実案件承認変更、コンテナ/WSL再起動、commit、push、公開反映なし。後続検証用に一意の隔離テストDBだけを新設し、合成データの試験を実行した。顧客図面を外部へ送っていない。
- WSL実行は昇格経路でも `Wsl/Service/0x8007274c` で2回タイムアウト。Ubuntuの状態一覧はRunning。同一リポジトリのWindows側WSL共有から読取・編集し、Windows Pythonで合成試験を実行した。オフラインとは判断していない。
- 原図・現在の実DBをこの作業で再照合していない。66件、25件不足、FG12B、F2誤読などは `../2026-11-09-live-monitor/findings.md` と最新HANDOFFの既存証跡。41件の算術一致を原図に対する数量の正解へ読み替えない。3PDFの全ページ確認は今回の完了範囲に含めない。

## 変更

1. `calculation_service.py` は保存体積NULLをSQLで0へ補完しない。`quantity_validation.stored_quantity_errors` で面積/体積の欠損・負数・非有限値を判定し、対象外・理由・partialを維持する。既存APIの対象外行の数値0は内部互換値であり、計算済みを意味しない。既存の出力表示は対象外状態を見て空欄/未計算にする。
2. `quantity_read_service.py` は面積だけでなく体積の未保存も提出帳票の409条件へ含める。手動ロック/承認凍結は解除や取消が必要と案内する。Inf/NaNはDecimal丸めへ渡さず、共通ゲートで対象外にする。帳票を開いたついでの再計算はしない。
3. `import_pipeline_service.py` は通り芯ラベルがあっても方向/端点を解決できない場合、`apply_span_from_length` を通す。明示長とX/Y方向が両方ある場合だけ採用し、それ以外の梁は長さ軸不足と未解決印を残す。断面Dや参考斜辺を梁長にしない。壁の既存depth契約は維持する。
4. `estimation_service.py` はロック/承認凍結の保存数量が欠ける場合を計算前に対象外とする。新計算値や0で固定値を埋めない。未ロックでも保存B面積の負数/非有限値を止める。対象外部材はサマリー/付帯項目の母数から外す。保全されたDB値は変更しない。
5. `projects.py` の一覧独自集計を廃止し、詳細と同じ読取ゲートを使う。全件対象外なら数量null/未計算、一部計算や未確認候補があればpartial/小計。入力変更後は従来どおりoutdated。
6. 案件一覧画面は未確定・小計・未計算/未確認件数を表示する。真の0と未保存を分け、体積は3桁で表示する。既存ログイン修正は触っていない。
7. `/approve` の別経路 `calculation_scope_review` は元から欠損数量・必須寸法・未確認AIをblockerにしていることをコードで確認。追加回帰で固定した。

## 検証済み

- 変更前の既存読取採用テスト: 12 passed。
- 最終の合成/DB不要回帰: **224 passed、13.05秒、終了0**。`pure-tests-output.txt`、`pure-tests-result.json`。実関数を用い、DB境界のみ合成行とモック。SQL文字列は確認するが、実SQL/PostGIS実行とは扱わない。
- 独立レビューも最終224件を再実行し成功（12.83秒）、diff --check成功。指摘済みの一覧/再計算/非有限値経路は解消。今回の変更範囲に残るP1/P2や新たな重大回帰は確認されなかった。ただし下記の未検証範囲があり、公開可能判定ではない。
- 再実行: `python docs/verification/2026-11-09-quantity-safety-gate/run_pure_tests.py`。DBは接続不能な127.0.0.1:1のテスト専用URLへ固定し、外部AIキーを空にする。
- 新規テストのRuff整形・静的検査成功。製品7ファイルのRuff F系検査も実施（最終結果は `verification-status.json`）。
- 製品の実Excel/CSVシリアライザーを回帰テストで実行。合成UNSAVEDは数量セルが空欄、SAVEDの0.001m³は保持。
- 製品の実PDF/Excel生成: `export-smoke.json`、`generic-preview.pdf`、`generic-preview.xlsx`。PDF1頁を画像化し目視確認、未計算・理由と0.001m³小計が見える。原図/実データは含まない。HTTP/DB経路の確認ではない。
- 新規13件の統合受入ケース: 帳票7、確定API2、一覧API2、ロック/凍結再計算2。**専用PostGIS/ASGI HTTPで13件成功（68.50秒）。** `isolated-integration-output.txt` とJUnit/XMLを参照。
- 変更範囲の型検査とESLint成功、実TSXのDOM2件成功、隔離Chrome4画面の横溢れなし・目視確認済み。`frontend-*.json`、`isolated-*.png`。標準Vitest/Next実アプリの通し受入とは区別する。

## 追加の原因調査と次段階案

- 全体型検査11件の原因と非破壊の分離試験: `frontend-typecheck-diagnosis.md`。古い生成物9件と未配置依存2件。生成物を新規出力する相当では2件だけ残る。実作業ツリーは変更せず、全体未合格は維持。
- 全ページ照合と未解決伝播の現状・次の最小単位: `next-stage-proposal.md`。提案のみで未実装・原図未照合。

## 残る受入条件・制約

- WSLシェルはなお無応答。現在のWSL内部IPに直接接続し、専用PostGISで新規13件は成功。共有test DBや実運用DBは使用していない。関連既存回帰166件も成功（166.46秒、既存pdftotext3件除外）。新規13件を含み、重複加算しない。`related-integration-result.json` を参照。
- Frontend標準VitestはWSL用ネイティブ依存のためWindowsから未実行。JSDOM失敗は凡例を含めた新規テストの検索範囲を修正して解消。全体tscは1536MB上限で完走したが、既存生成物/依存の11エラーで終了2。全体成功とは扱わない。
- 新規 `frontend/src/app/projects/page.test.tsx` の標準Vitest実行、next typegen/全体tsc・lint・build、実アプリ1366×900/1920×900の確認が必要。変更範囲の型/lintと隔離描画は成功したが、アプリ全体の代替完了条件ではない。
- HTTP取込→Celery→保存→読取→帳票と通常再計算の通し試験、既存全体Backend/Frontend CIが必要。
- 一覧は案件ごとに共通ゲートの追加SELECTを行う。多数案件での応答時間は未評価。
- この変更は認識精度の改善や全ページ照合の実装ではない。既存の誤読寸法を自動訂正・移行していない。元のAI候補は入力確認が必要。
- 取込が採用体積を書く積算Aを呼ばない根本経路は変更していない。未保存を黙って0にしないが、正しい入力を確認した通常再計算が必要。
- 種別集計の体積2桁丸めや非同期接続終了エラーは別の既知課題。今回、一覧の体積表示だけは3桁へ統一した。

## 次の一手

1. 独立レビューは完了。今回の迂回経路修正について残るP1/P2は確認されなかった。
2. 新設隔離DBで新規13件と関連166件は成功済み。WSL接続が正常な環境で未実施の既存pdftotext3件と全体回帰を確認する。関連試験の通常コマンドは次のとおり。
   `pytest tests/test_quantity_safety_gate.py tests/test_report_input_status_exports.py tests/test_calculation_input_completion.py tests/test_calculation_scope_contract.py tests/test_import_reading_adoption.py tests/test_import_dimension_lineage.py tests/test_projects.py`
3. Frontend対象試験、型検査、lint、build、実画面とHTTP/Celery経路を検証する。
4. 上記を通過するまで公開反映せず、フェーズ1全体完了と扱わない。その後、全ページ台帳・必須参照/矛盾の伝播を含む残りの通過条件を確認する。

## 戻し方

変更は未コミット。今回の差分だけを逆適用する。既存のログイン画面変更、以前からのHANDOFF/資料に対して `git reset`、`git checkout .`、`git clean` を使わない。実データのmigrationや修正はないため実データの巻き戻しは不要。新設した専用テストDBは削除せず保持している。
