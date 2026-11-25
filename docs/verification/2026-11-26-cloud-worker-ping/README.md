# 残作業20 / 完成条件4 — worker ping の誤正常判定の局所修正候補
日時: 2026-11-26 04時台 JST。実行主体: ChatGPTのクラウド定期ジョブ（Codex/Claude実セッション未確認）。
基点: main dffb1873ccfc8538dd647d1382a83fe6d41fe909 / pilot 61837a8b767fbbf164e54f24bb75b5f8b0a2edce。コンテキスト識別子 cad-20261126-cloud-pilot-7f3c91。
開始時は専用枝1コミット先行、遅延0、PILOT.mdのみ。STOPは指定2箇所で404。ローカル未pushは未確認。壁03/04と実退避19は保留。
完成6条件は1数量・2質問から帳票・3既存案件更新・4継続性・5統合・6顧客自力利用すべて未のまま。過去の棚85.2%、不足6491.2㎡、自己指摘約2712〜9184㎡は今回再測定なし。
## 修正
scripts/ngrok_url_check.sh の check_worker は pipefail があっても代入の終了値を判定せず、grep が pong を部分一致で拾う。失敗時の文や、途中まで応答を出して非0で終わった場合に正常扱いし得る。候補は終了0と独立した pong 行の両方を要求する。既存2回連続失敗、通知、タイムアウト、公開URL判定は変更しない。
## 実測
一時環境 cgroup上限4GiB、開始時使用518561792 bytes、CPU4コア相当、空き約30GiB。Docker/Codex/Claude CLIなし。Python・Bashによる合成判定試験。元と候補の判定部分をそのまま切り出し、timeoutをスタブ化。実サービス・顧客データ・外部通信なし。各子2秒、全体20秒制限。
- 旧判定: 4/8合格、4不一致、終了1。
- 候補: 8/8合格、0不一致、終了0。
- 誤正常4例: pong出力後に終了1、終了124、エラー文にpong、終了0の警告文にpong。
- 正常2例、応答なし2例も照合。
再現: python3 docs/verification/2026-11-26-cloud-worker-ping/check_worker_ping.py scripts/ngrok_url_check.sh
検証スクリプトのローカル実測Git blob SHA: 3ebd0c46d94287270f79d834ac92806d1cea0a45。
実際に試験したのは判定部分のみ。全スクリプト・実CeleryのCLI出力/終了値・対象worker識別・通知到達・cron・WSL停止中監視は未検証。独立AIレビュー未実施。公開・main統合不可。積算の式・顧客DB・本番・課金変更なし。学びは再現試験に保存、数量の棚・台帳・描き方は変更なし。
## 次の一手
GitHubからこの候補と試験を読み戻す。次回、隔離したスクリプト全体で通知2回と復旧時の解除を検証できるか確認する。実Celery互換性は隔離環境が用意できるまで未確認とする。PILOT.mdの引継ぎも参照。


### 保存時の検証と訂正
初回保存 9e0ffb92de60b0cd3332b79a870662f481083176 は読戻しで候補の正規表現末尾欠落・後続行の重複・実行属性の変化を検出したため不合格。文字列置換時の置換記号解釈が原因。旧ソースから関数によるリテラル置換で作り直し、元の100755を維持する訂正コミットを作成。初回履歴は消さず、訂正版の読戻し一致を必須とする。合成8/8は訂正候補の判定部分に限る。

## 2026-11-26 04:56 JST 開始の継続検証（第3回）
- 実行主体: ChatGPT定期ジョブ。Codex/Claude実セッション未確認。main dffb1873ccfc8538dd647d1382a83fe6d41fe909 / 基点 32c1c84a51efed7db17dc2c61c59633ff4853c2f、先行3・遅延0。STOP 2箇所404、共通文書とマーカーを取得。ローカル未pushや別セッションの生存は確認不能。
- 条件4/残作業20の既存候補を対象に、判定の切り出しではなく scripts/ngrok_url_check.sh 全体をBashで実行。旧/候補のGit blob SHAはそれぞれ 76a0baa10defd9bcaac049f86641ac24029d907f / 11b0122d51c2acf569333664a8c8a73b04f5cd7f と一致。候補の構文検査終了0、実行前後のソース一致。製品コードの追加修正はなし。
- 再現試験 check_monitor_lifecycle.py（実測blob 35b0f396854057994fc250d0cdde820880729d97）。一時HOME/通知先、許可コマンドのみのPATH、docker/curlをスタブ化。実通信・実DB・実Docker操作なし。各Bash実行4秒、全体25秒（timeout -k 2）。Python 3.13.5 / cgroup 4GiB、開始時517365760 bytes、CPU 4コア相当、空き約30GiB。
- 初回は既定Python起動負荷により第3ステップで4秒タイムアウト、終了1（先頭2ステップPASS）。標準 /usr/bin/python3 に切替え、想定外スタブ命令を検出する守りを追加して再実行。タイムアウトを成功と読み替えない。
- 最終試験: 旧 11/14、3不一致、終了1。候補 14/14、0不一致、終了0。14ステップは状態を引き継ぐ一連の試験で独立した14テストではない。旧版の不一致は非0のpong、124のpong、警告文中のpongが連続失敗へ入らない3ステップ。候補は1回目記録、2回目通知、3回目更新とinspect失敗時の代替文、復旧時の通知・状態削除を確認。API503/000の連続失敗、URL変更・保存URL再利用・未取得時worker確認も維持。
- タイムアウト124はスタブの終了値を注入。実際に45秒待つ試験ではない。通知は一時ファイル生成/解除まで、実通知到達・cron・実Celery出力/対象ノード特定・WSL停止中の外部監視・独立AIレビューは未確認。URL変更通知は既存仕様どおり残る。次の候補は対象workerの識別とCLI応答契約の読み取りレビュー（既存の監視へ実接続はしない）。
- 6完成条件は全て未、保存済み数量85.2%・不足6491.2㎡・自己指摘約2712〜9184㎡の再測定なし。数量の棚・台帳・描き方変更なし。今回の守りは合成回帰試験に保存。
再現: `timeout -k 2 25 /usr/bin/python3 docs/verification/2026-11-26-cloud-worker-ping/check_monitor_lifecycle.py scripts/ngrok_url_check.sh`

## 2026-11-26 05:57 JST 開始: 対象workerの識別レビュー（第4回）
- 実行主体: ChatGPT。残作業20/完成条件4。main dffb1873ccfc8538dd647d1382a83fe6d41fe909 / 基点 8dfea0d8f95780b0d2a03eed56072b172b6337e9、先行4・遅延0。STOP指定2箇所404。AGENTS/HANDOFF/COMPLETION_LINE/PILOT/LESSONS/DRAWING_CONVENTIONS/残作業を取得。完成6条件は全て未。既存棚85.2%・不足6,491.2㎡・自己指摘約2,712〜9,184㎡は再測定なし。
- 現行の専用枝 scripts/ngrok_url_check.sh (blob 11b0122d51c2acf569333664a8c8a73b04f5cd7f) は終了0と独立pong行を要求するが、送信先を指定しない。別ノードだけの応答でも正常扱いとなり得る。docker-compose.dev.yml (blob 864bbfa535a459135a2a11adf0111041a874f004) のworkerには明示的なhostname/-n指定がなく、WORKER_CONTAINERは障害時のinspectにのみ使う。固定依存celery==5.3.6。実運用で複数workerが同一brokerへ接続している事実は未確認。
- 固定版一次資料: https://docs.celeryq.dev/en/v5.3.6/reference/cli.html#inspect 、https://github.com/celery/celery/blob/v5.3.6/celery/bin/control.py 、https://docs.celeryq.dev/en/v5.3.6/_modules/celery/app/control.html 、https://docs.celeryq.dev/en/v5.3.6/_modules/celery/utils/nodenames.html 。対象指定なしは全workerへの問い合わせ、destinationで指定可能、inspect JSONはノード名をキーとする応答。応答なしは非0。既定名はcelery@実ホスト名。コンテナ名とノード名を同一と仮定しない。
- 今回の実測: Bashの現行判定3行をそのまま切り出し、timeoutを関数スタブ化し合成応答を注入。GitHubの現行ソースに同じ3行が含まれることを確認。構文検査0、全体timeout 10秒（kill猶予1秒）。対象のみ正常、別ノードのみ誤正常、両方正常、応答なし非正常、別ノード+終了124非正常。4/5合格・1不一致・終了1。前回14/14の試験は対象の識別を含まない。今回の5件は合成判定試験で、実Celeryや全スクリプトの再実行ではない。
- 実行環境: cgroup上限4294967296 bytes、開始時518324224 bytes、終了時519548928 bytes、CPU4コア相当、空き約30GiB、Docker/Codex/Claude/Celery CLIなし。実サービス・実DB・顧客図面・本番通信なし。製品コード変更なし。数量の棚・台帳・描き方変更なし。
- 次: 対象コンテナの実ホスト名に基づくノード名取得（読取専用docker inspect等、実コンテナでの一致は別途確認）または明示ノード名の契約を検討。取得不能・空・不正はbroadcastへフォールバックせず異常/未確認にする。destinationを指定し、終了0かつ構造化応答に対象ノードのok=pongがある場合だけ正常とする。stdout/stderr分離、出力上限、コンテナ再作成時の名前更新、同名衝突、timeout/通知2回/復旧を検証。worker pingはタスク完遂を保証しない。今回の候補修正・実サービス試験・独立AIレビュー・通知到達・WSL停止中の外部監視は未実施。壁/実退避は保留。main/本番は変更しない。

再現: `timeout -k 1 10 bash docs/verification/2026-11-26-cloud-worker-ping/check_worker_identity_review.sh`（今回の未修正判定で終了1が再現されることが目的。実測スクリプトSHA256 92e3f23039628ff1e36e895e52f966a6eae88a32954284a71fd27c21547c54c9）。

## 2026-11-26 06:58 JST 開始: 対象workerの応答照合候補（第5回）
- ChatGPTの定期ジョブ。条件4/残作業20。main dffb1873ccfc8538dd647d1382a83fe6d41fe909、基点 ba88c4625b53be3bbbe7682e1287e2083bf75c4d、先行5・遅延0。STOP指定2箇所404。共通文書・残作業・前回結果取得。完成6条件は全て未。既存棚85.2%・不足6,491.2㎡・自己指摘約2,712〜9,184㎡は再測定なし。
- scripts/ngrok_url_check.sh に worker_identity/probe_worker を追加。docker inspectで対象の稼働・ホスト名・ID・起動時刻を取得。Celery既定ノード名に対し control.ping(destination=[node], timeout=5, limit=2) を呼び、未flattenの応答が対象のok=pong一件のみ、終了0、前後のコンテナ情報一致の場合だけ正常。CLIのJSON flattenによる同名応答の消失を避けるため構造化Python APIを使用。取得不能時にbroadcastしない。通知の連続回数・解除・URL判定は維持。ping失敗詳細は固定文で、応答生ログは通知に載せない。
- 根拠: dev composeはworker名指定なし。Celery 5.3.6の Control.ping の戻り値listと flatten_reply/default_nodename: https://docs.celeryq.dev/en/v5.3.6/_modules/celery/app/control.html と https://docs.celeryq.dev/en/v5.3.6/_modules/celery/utils/nodenames.html 。
- 実測: 候補helperをBashで実行、timeout/dockerを模擬、内側Pythonを実行してCelery APIだけスタブ化。17/17・終了0、構文検査0（helperのみ）。対象のみ正常、別/混在/重複応答・応答なし/不正・broker例外・終了124・識別不能・再作成/再起動を非正常とする。各試験3秒・全体25秒上限。helper Git blob 897ebde23d58560e0906abf6ac9921e36f6957ca、SHA256 0cf2b02aa574732812ae9736cfb8d76ccfdfda2b7ba2899bd532d8a626342961。試験blob 4ce8a6b6f5e51a7780bce06989b1957e948ff3f4。実行時の入力はhelperのみで全監視スクリプトは今回未実行。固定版Celery/Redis/Docker実接続なし。limit=2での実broker応答収集や同名ノード片方のみ応答を完全排除できるかは未確認。pingはタスク完遂を保証しない。
- cgroup 4GiB、開始517332992 bytes、終了518283264 bytes、CPU4コア、ディスク空き約30GiB、標準Python 3.13.5。Docker/Codex/Claude CLIなし。顧客データ・実サービス通信・本番・main・課金は未変更。壁/実退避保留。学びは合成回帰試験に保存、数量棚・台帳・描き方は未変更。
- 次: 旧14ステップの監視ライフサイクル試験を新しい呼出契約へ適応し全体を検証する。旧check_worker_ping.pyとcheck_worker_identity_review.shは当時の判定の履歴であり新候補の合格根拠にしない。実Celery/通知到達/cron/WSL停止中の外部監視/独立レビュー/ローカル同期/Codex・Claude実セッションは未確認。
- 再現: timeout -k 2 25 /usr/bin/python3 docs/verification/2026-11-26-cloud-worker-ping/check_targeted_worker.py scripts/ngrok_url_check.sh （今回の実測は同一helperの切り出しに対して行った）。


## 2026-11-26 07:57 JST 開始: クラウド実証第6回（専用枝限定）
- 完成6条件: 1〜6全て未。保存済み棚85.2%・不足6,491.2㎡・自己指摘約2,712〜9,184㎡は再測定なし。
- 条件4/残作業20: 前回の対象worker監視候補を全スクリプトで合成検証。main dffb1873ccfc8538dd647d1382a83fe6d41fe909、基点 4b48abda10bcb5bb47802545ca9c8d04aefd487c（先行6・遅延0）。STOP指定2箇所404、共通指示を取得。実行主体はChatGPT定期ジョブ。製品コード追加変更なし。
- GitHub取得の監視スクリプトblob 0ed2b6e9a9a62f230eb60fbcd4489a87998a6108 と一時環境の実行ソースのblobが一致。構文検査0、状態を引き継ぐ20ステップ全て合格・終了0。別workerのみ、timeout124、重複応答、識別不能、再起動、broker例外、不正応答で正常とせず、連続2回で通知生成、復旧で解除。API503/000・URL変更/保存URL再利用・URL不明時のworker監視も確認。実Docker/Celery/Redis/HTTPの代わりに合成コマンドとAPIを使用し、監視内のPython本体は実行。実サービス通信なし。試験blob 554692028bbd2265a36fdd3c7418f5ed5775f013。各実行4秒、全体25秒・kill猶予2秒。
- リソース実測: cgroup上限4294967296 bytes、開始518148096 bytes、終了518213632 bytes、CPU4コア相当、空き約30GiB、Python 3.13.5。Docker/Codex/Claude CLIなし。重い処理・顧客データ・本番・main・課金への変更なし。学びは既存検証ディレクトリの回帰試験に保存、数量棚・台帳・描き方変更なし。
- 次: 実Celery/Redisなしで確認可能な範囲で監視契約のレビュー（同名ノードの片方だけが応答する場合・実コンテナのノード名契約を整理）。実通知到達、cron、WSL停止中の外部監視、実サービス接続、独立AIレビュー、Codex/Claude実セッション、ローカル同期は未確認。壁/実退避は保留。証拠 docs/verification/2026-11-26-cloud-worker-ping/README.md。

再現: `timeout -k 2 25 /usr/bin/python3 docs/verification/2026-11-26-cloud-worker-ping/check_targeted_lifecycle.py scripts/ngrok_url_check.sh`。結果は同ディレクトリ targeted-lifecycle-result.txt。前回の14ステップ試験は旧契約の履歴として残す。今回は新規の20ステップ試験であり、独立20件の単体試験や実運用の成功を意味しない。タイムアウトは終了値124の注入で、実45秒待機の検証ではない。


## 2026-11-26 08:58 JST 開始: クラウド実証第7回・同名worker単独応答の識別限界
- 正解との差: 保存済み棚85.2%・不足6,491.2㎡・自己指摘約2,712〜9,184㎡。再測定なし。完成6条件: 1〜6全て未。
- 実行主体ChatGPT定期ジョブ。条件4/残作業20の読み取りレビューと局所再現のみ。main dffb1873ccfc8538dd647d1382a83fe6d41fe909、基点 682264aea0d50cd08d4561a03c0f8181b9a940c1、先行7・遅延0。STOP指定2箇所404。共通文書取得、壁/実退避保留。別担当のローカル未push状態は確認不能。
- 現行監視はDocker inspectの稼働/hostname/ID/起動時刻の前後一致と、指定ノード名の未flattenのpong一件を確認する。composeは明示ノード名なし。対象コンテナがrunningのままCeleryの応答不能になり、別workerだけが同じノード名で応答すると観測情報が同一になる。2件応答の検出は単独応答の実体認証ではない。
- 実測: GitHubの監視blob 0ed2b6e9a9a62f230eb60fbcd4489a87998a6108 から表示されたhelperを切り出し、前回保存済みSHA256 0cf2b02aa574732812ae9736cfb8d76ccfdfda2b7ba2899bd532d8a626342961 およびblob 897ebde23d58560e0906abf6ac9921e36f6957ca と一致。helper構文0。Bashと内側Python本体を実行しDocker/timeout/Celeryをスタブ。外部の正解ラベルだけ異なる2ケースで同じ入力と出力を比較。対象のみは期待0・実0、同名の別workerのみは期待1・実0。1/2、終了1（意図した識別限界の再現）。実brokerでこの状況が発生したという証拠ではない。
- 試験 check_same_name_limit.py の実測blob b39aad27f309eea933392f1fef43646c2e404fab。結果 same-name-limit-result.txt。実測コマンドは timeout -k 1 10 /usr/bin/python3 check_same_name_limit.py helper.sh（helperのみ）。全体版での再現は同ディレクトリのスクリプトへ scripts/ngrok_url_check.sh を引数指定。現時点の終了1は期待するレビュー結果であり合格テストとして数えない。
- 実行前メモリ555331584 bytes、後555610112 bytes、上限4294967296 bytes、CPU4コア相当、空き約30GiB、Python 3.13.5。各子3秒、全体10秒/kill猶予1秒。Docker/Celery/Codex/Claude CLIなし。製品コード、main、本番、課金、顧客データ変更なし。数量棚・台帳・描き方変更なし。学びは再現試験に保存。
- 次: 同名衝突の実運用リスクと固定版の隔離検証の要件を評価。コンテナ単位の一意なノード名を起動時に保証する案、broker分離の確認、必要ならインスタンス固有の応答識別情報をローカルの期待値と照合する案を比較する。単なるping追加・再試行・応答数上限増加では観測同一性を解けない。既存compose・起動規則変更は未着手。実Celery/Redis、実通知到達、cron、WSL停止中監視、独立AIレビュー、Codex/Claude実セッション、ローカル同期は未確認。
