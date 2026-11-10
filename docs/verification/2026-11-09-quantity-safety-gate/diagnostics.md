# 非破壊の追加検証（2026-11-09）

## 結果

- Windowsから同一WSLリポジトリを使い、WSL再起動なしで追加検証を実施。
- 新規13件は実PostgreSQL/PostGISとASGI HTTP経路で全件成功（68.50秒）。結果は `isolated-integration-result.json` とJUnit/XML、実行ログに保存。
- 関連既存回帰166件も全件成功（166.46秒）。新規13件を含むため重複加算しない。pdftotextを要求する既存3件は明示除外。`related-integration-result.json`、JUnit/XML、ログを参照。
- 実TSXのJSDOM検証2件、変更ページ/新規テスト/標準setupを含む型検査、対象2ファイルのESLintが成功。
- 実TSXから生成したDOMと実Tailwind/global CSSを使い、隔離Chromeで1366×900/1920×900の4画面を検証。横溢れなし。部分計算の小計・未計算/未確認件数・0.001m³と、真の0/未保存の区別を目視確認した。
- 画面はAPI/authを合成した静的な隔離描画。Next実行、実API接続、操作、フォント配信を含む画面受入の代替完了ではない。外部通信を止め、外部Interの代わりにシステムフォントを使った。

## 前回のメモリ失敗の切り分け

Node 24 x64の基本実行とTypeScript/React/JSDOM/testing-library単独読込は成功、読込後RSSは約135MB。
新規画面テストが案件カードだけでなく凡例の「計算済み」「未計算」も検索していた。assertのDOM差分出力がメモリを消費する失敗を避け、`within(project-card)`へ修正したところ実DOM2件は成功した。製品コードの追加修正は不要だった。
全体型検査はヒープ上限1536MB、出力/incremental無効で完走したが終了2。既存.nextの削除済みauthルート参照9件、既存テストの未配置user-event参照2件で計11エラー。生成物の削除・再生成や依存インストールはしていない。変更範囲限定型検査は標準setupを含めて成功。

## WSLとDBの診断

- `wsl --distribution Ubuntu --exec /bin/echo ...` は25秒で自分のプローブのみ終了。コマンド実行の無応答は残る。
- サービス状態はRunning、UNCからprocを読み取れる。load average約0.7、MemAvailable約5GB、memory pressure avg10/60/300は0。単純なメモリ枯渇と断定しない。
- 開発用localhost:5434はTCP受付するがPostgreSQL接続は5秒タイムアウト。
- 読み取った現在のeth0 IPへ同じ5434で直接接続すると読み取り専用SELECT成功。PostGIS/SFCGAL 3.5.2が使用可能。localhost転送/WSL制御経路側の問題と整合するが、根因は未特定。
- DBは一意の `formwork_test_safety_gate_20261109_072725_36c545` を新設。既存DBへテストを流していない。DBは削除せず保持。
- runnerは接続先名を検証。既存conftestの古いロック保持接続を終了する判定を、テストプロセス内だけ常にFalseへ変更し、他接続の終了を禁止。通常fixtureのcreate_all/drop_allは専用DBの合成テーブルだけを対象とする。
- PostgreSQL側の設定、権限、既存DB、実プロジェクトは変更していない。テスト用の固定認証設定はプロセス環境のみ、外部AIキーは空、Redis/Celeryは接続不能な試験URL。
- 追加したPDF試験だけは既存PyMuPDFで実レスポンスを抽出。Windowsにpdftotextがないため、それを要求する既存3ケースは関連回帰から除外し、未検証として残す。

## 停止・再起動が必要になる場合

この検証では他プロセス終了、WSL/Docker/サービス再起動、システム設定変更をしていない。
`wsl --shutdown` は他ディストリビューションも含むWSL全体、Ubuntuのterminate/restartは同Ubuntuの他案件・DB・Celery・ngrok等も中断しうる。複数のDocker/PostgreSQL稼働が確認できるため、無断で実行しない。必要なら対象・稼働中処理・再起動手順を確認し、停止時間の了承を得てから行う。
今回の代替検証のためには再起動不要だった。WSLコマンド復旧、標準Vitest/Next生成・全体型検査/build、HTTP→Celery、全体回帰は引き続き未完了。
