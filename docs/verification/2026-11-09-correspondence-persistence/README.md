# 第4段階の残作業: 永続checkpoint・原本検査・旧観測

## 永続ハーネスへの限定接続
既存ImportSessionへ図面間対応のrequest/manifest/出力/版/source snapshotを保存する専用serviceを追加。既存ハーネスの認可・checkpoint・人修正保護を再利用し、別のリース実行系を作らない。完成済みmatchが必要で、後段の幾何/計算が既に始まったsessionは受け付けない。

- 同じ入力の再送は冪等。別入力・版・親工程・人修正を古い結果として再利用しない。
- 関連図面全件の所属・DB SHA/頁・実ファイルを検査。毎回の専用inspect/revalidate/controlでも再検査する。
- 不一致を検知するとINVALIDATEDを保存し、古い出力は履歴だけに残す。通常返却payloadはnull、再開には新sessionが必要。親の実行もpauseし、古い実行tokenを失効させる。
- sidecarがあるsessionは、状態にかかわらず汎用harnessのclaim/complete/start再送/inspect/resume経路を拒否。ロック前後で確認し、専用検査を迂回させない。
- pause/cancel中は有効payloadを返さない。正式Memberや人の修正値を変更しない。APPLIED/COMMITTING等へ移った状態を勝手に巻戻さない。

## 実ファイル検査
新しいLinkedSourceSnapshotVerifierは既存DrawingServiceのupload root意味を使い、許可root配下の通常ファイルだけをdescriptorベースで読み取る。
- symlink、hardlink、FIFO等、root外・親ディレクトリ/ファイル差し替えを拒否。
- SHAをstreaming算出し、DB SHA/サイズと照合。DB path文字列、inode/device、mtime/ctime等もsnapshotに結合。
- 初回captureと作業後recheckを行う。async処理は別threadで実行し、取消時の後片付けも試験する。
- 既定上限: 16ファイル、1ファイル300MiB、合計1GiB、chunk64KiB、協調的時間上限60秒。

## 旧観測とタイル
原観測を全保持する独立bridgeを追加。元JSONのdigestと明示mappingを結合し、全観測の変換条件が満たされた場合だけresolver requestを返す。
- 欠けた出典・階・改訂・scope・entityをAI候補から捏造しない。
- 不明/矛盾をobservedへ昇格させず、幅/奥行swap、height→thickness、direction→angle等の意味変更をしない。
- 原観測・候補軸・根拠が矛盾するものは保留する。
- 同じ符号/寸法/近い位置だけで統合しない。明示同一観測ID+raw/target完全一致のみ再送扱いにするが、元occurrenceは全て保持。
- タイルの重なりは候補として保持。旧処理で既に失われた観測は復元できず、統合済み履歴が未検証なら変換不可。

## 完了と区別する制約
1. 失効は各専用操作/閲覧/再開時の遅延検出。filesystem watcher・改訂イベントによる即時失効は未実装。
2. DB lockは外部のファイル書込みを遮断しない。hash/statの最後の確認後〜返却/commit間、返却後の変更を絶対に排除できない。atomicな複数ファイルsnapshot、immutable版保管、協調filesystem lockは未実装。現在は未承認候補だけ。
3. revision/scopeは独立に与えられた共通適用セット。DBに権威ある改訂registryがないため、内容の意味や現行改訂を自動確定しない。明示current requestの変更は再検証で失効させる。
4. 旧観測bridgeは独立提供で、専用永続serviceへの自動投入は未接続。caller mappingの出所・正確さは認証できず、実AIが自分で作ったmappingを信頼済みとして扱ってはならない。
5. 新requestは独立に準備されたもの。既存phase3結果から無損失で自動生成したとは扱わない。初回binding時の親checkpoint保護と、requestの意味が正しい保証は別。
6. 後段faces/calculate/verify、正式採用、API/Celery/UI、全体CI/build/E2E、実AI精度/費用は今回未接続・未検証。専用経路を作らない限りgeneric後段は安全停止。
7. 大容量実図面での性能・lock保持時間は未計測。容量/時間を超えたときは成功を装わず停止する。

## 検証と稼働保護
全て合成ファイルと専用internal network上の使い捨てPostGIS。ソースread-only、host port無し、AIキー空。既存DB・顧客原本・稼働container・承認済み数量は変更しない。
既存source変更はimport_harness_service.pyの専用guardのみ。新規branch/commit/push/restart/deploy/外部AI送信なし。baseline.jsonと最終SHAを残す。


## 最終検証結果
**887 passed、2既存依存警告、92.19秒、exit0、source SHA前後一致。** 既存622件＋今回265件（原本検査63、旧観測bridge103、永続service22、独立77）を含む。独立77件の内訳はpure44＋DB33。ASTとgit diff --checkも成功。
同時再送、ロック待ち中のbinding、汎用経路迂回、原本の同サイズ改変/差し替え、候補別column変更、pause/resume、明示revision/scope変更、旧不明/矛盾の保全を合成データで検証した。
初回は857成功/4失敗。失敗は旧観測と候補の軸不一致が変換可能になっていた4ケース。修正後にNAによる不明隠蔽も保留し、独立正/負baselineを追加して最終回帰を通過。初回中のsource変更もあったため、最終証跡はfinal-test-result.json / final-test-output.txtのみ。

## 切り戻し
新規3serviceとtests、genericハーネスの追加guardだけを個別確認する。既存未コミット差分をgit reset/cleanで巻戻さない。sidecar保存済みsessionはguardを外して旧genericで再開しない。旧sessionは履歴として保持し、新sessionへ分離する。実案件へ未適用のため本番データ復旧は今回不要。
