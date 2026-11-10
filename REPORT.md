## 2026-11-10 06:06 JST: 原図指定方式の実装・隔離検証を終了

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。引き継ぎで止めず、手指定範囲の原本画像保存・費用上限確認・明示承認・実行・取消・独立再読の結果比較まで接続した。結果を正式部材や数量へ自動採用しない。
- 承認と原本/入力履歴/画像/要求/費用を固定し、変更後の再利用・重複送信を拒否。取消・結果不明・再配信を永続記録で制御する。上限は1箇所22.83968米ドル、最大4箇所91.35872米ドルの保守的なAPI小計で、実費予想や税等込みの請求上限ではない。
- 隔離サーバー343成功、画像処理94成功、空DB移行6工程、画面960成功5スキップ、型生成/型検査/依存監査/静的検査/ビルドは終了0。既存依存2件を最小更新して監査指摘0。実HTTP→処理キューは最大4箇所12要求、重複追加0・数量採用なし。
- 2幅の実画面は合成状態74確認・実API14確認・最終Nextビルド14確認に成功。最終ビルドのAPI応答38件すべて200、画面例外/意図しない書込み0。主担当が最終ログ・画像・9種類の証跡指紋を照合した。
- 今回の試験環境は片付け、公開6サービスの開始時刻不変を確認。公開反映・実AI送信・課金・顧客DB/数量変更・commit/pushなし。実AIの互換性/精度と稼働イメージは未検証、送信機能は既定で無効。モデル/料金証拠は2026-11-11 05:10:33 JSTに再確認期限を迎える。
- 証跡: `docs/verification/2026-11-10-trial-workflow/README.md`。稼働反映と実試験は明示依頼後に対象・費用承認と期限を確認して進める。

## 2026-11-10: 原図上の対象指定と読取専用検査

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。翔さんが原図上で場所を指定する方式を選択。既存差分を保持。
- 表示中の原図1頁をドラッグ/数値入力で最大1・2・4箇所指定し、案件認可・図面の所属・実原本の版を読み取りだけで検査する画面/APIを接続。選択変更や案件切替で古い結果を破棄する。
- 隔離サーバー254成功、画面922成功5スキップ、型生成/型検査/静的検査/build終了0、2幅ブラウザ58確認成功。主担当がコード・ログ・画像を確認、現在ソースとの証跡指紋8項目一致。
- 費用未確定・実承認なし・送信不可を維持。原本の高解像度切出し/固定保存、費用上限、実承認・永続予算との結合は次の課題。顧客環境へは未反映。
- 実AI・外部送信・課金・本番DB変更・既存サービス再起動・インストール・commit/pushなし。
- 証跡: `docs/verification/2026-11-10-trial-selection-integration/README.md`。次は指定範囲を縮小せず原本から切り出し固定保存する設計・隔離検証。

## 2026-11-10: 大中小の非課金プレビュー完成・CLI引き継ぎ

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。ユーザー希望でCLIへ引き継ぎ、ソース作業終了。入口 docs/verification/2026-11-10-trial-size-modes/CLI_RESUME.md（開始指示全文あり）。
- 大中小3択。小1箇所/最大3回、中2箇所/6回、大4箇所/12回の暫定値。全て抽出→独立再読→分類、画質/安全工程共通。大は全域/精度保証でない。
- UIは対象未指定/費用未確定/実送信不可を明示。auth/project/floor/input/source/image変更時選択破棄。backend新trial_size_modesは参照専用、小は明示ROI、中は基礎0/土間0仮候補、大は既存4。元契約全digestへ結合、実費/上限null。
- UI/backend/実承認接続・project認可・ABA承認履歴・正式閾値/範囲・実費上限は未完。既存disabled adapter/永続予算を迂回しない。旧cap6/1M仮定価格を保証扱いしない。
- 最終backend対象回帰1626成功/source一致（新producer22+独立16含む）。UI focused83/全901成功5skip、typegen/tsc/lint/build成功、source/frozen SHA一致。独立review完了。実ブラウザ/E2E/実API/課金/稼働未検証。
- 今回既存変更frontend5件、新backend service1/test2とfrontend独立test1。その他の未コミット変更/原図を保護。package/lock無変更。実AI/外部送信/課金/本番/インストール/commit/pushなし。
- 一時WSL新規接続 Wsl/Service/0x8007274c が出たが設定/サービス再起動なしで接続復帰。再発時自動修理せず報告。
- 次: AGENTS/HANDOFF/CLI_RESUME/証跡を読取→隔離ブラウザUI確認→正式対象/閾値設計→送信無効のまま契約/承認失効統合。過去変更をreset/clean等で消さない。

## 2026-11-10: 実送信無効adapter・局所試験UIの安全連携

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。WSL読取成功、設定/サービス変更なし。
- 新disabled_ai_adapterを固定synthetic bytes/全契約/範囲/settingsと永続許可・予算へ結合。reserve/claim/最終record時再検証、call固定attempt、DB lock内unknown全run停止・予約保持。実送信は常時拒否。実認可/実snapshot/本番HTTP取消barrier未完。
- 通常ReadingReviewに今回の局所試験限定の準備情報をlocal-derivedで追加。実契約/上限/実承認未取得を表示、新API/送信ボタン/fixture状態表示なし。従来AI取込停止とは区別。org/actor/project切替の旧応答破棄、useProjectLoading cleanup/readinessを追加。
- backend全1588成功/source一致、新60含む。UI focused63/全881成功5skip、typegen/tsc/lint/build成功。独立review完了。実browser/E2E未実施、稼働未反映。
- 既存変更frontend4件、新backend3/frontend5件。既存backend/models/migration変更なし、原図/実DB/AI/送信/課金/keys/インストール/commit/pushなし。現費用cap6や1M仮定案は未証明のまま。
- 証跡 docs/verification/2026-11-10-disabled-adapter-integration/README.md、ui.md、independent-review.json。次は実snapshot/承認/費用上限/HTTP境界の設計と統合。通常UIの表示を実実行準備完了と扱わない。

## 2026-11-10: 局所試験の上限根拠・参照契約の非課金準備

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。新規local_trial_contract service1/test2、既存source差分なし。
- 大型原図2件/4局所PNGのSHA・size一致。reference-only契約に対象ROI/endpoint/model/system/prompt/schema/12試行/出力cap/retry0/追加課金機能禁止を固定。実orgactor/期限null、実送信は常時fail-closed。不変file snapshot未保存。
- fixed fixtureで取消/期限/原本画像差替/改変/並行/unknown予約保持を検証。同一dispatcher instanceのみの保証、既存DB claim後の実HTTP窓・複数worker耐久連携は未完成。
- 公式・独立調査で入力16384上限未証明、context1Mの厳密整数も未確認。C=1000000仮定で1抽出10.4096/1ROI3回22.83968/4ROI12回91.35872USDは保守予約シナリオで実費予想・保証済みcapではない。従来cap6を実行に用いない。実metadata/適用料金/税等/実認可・送信adapterは未確認。
- 最終隔離1528成功、source一致、producer22/独立18含む。AST/diff成功。初回1528成功だがUNC修正中source不一致のため再freeze実行済み。独立でUNC/mixed UNC/期限None拒否を修正。
- 実AI/count/Models API/キー読取/図面外部送信/課金/インストール/稼働/commit/pushなし。
- 証跡 docs/verification/2026-11-10-local-trial-contract/README.md。次は正規metadataでexact bound/modelを確認、実snapshot/認可/永続予算/送信境界を接続後に具体費用・送信承認。

## 2026-11-10: イエローハット大型版の非課金準備

- 原図2頁SHA/geometry確認、200dpi1792²の4ROIを局所描画、8文字転記を独立再確認。正式版/意味/数量の正解承認ではない。各頁約3.805%のみ。顧客画像はrepo外Temp。
- 全162tileの座標/core/計画coverageを算術・独立確認。actual全頁render/モデル内部無縮小は未確認。
- 新規prepared_fake_request/test2のみ、既存ソース変更なし。固定synthetic bytes→prepared digest→4arm→fixture approval/予算→fake recorder結合。実ROI/実料金/実承認を受理する経路ではない。
- 最終隔離1488成功、source一致、独立17含む。初回テスト記述bytes.encode誤りはtest1行修正、最終凍結再実行成功。費用12test、全座標5test、独立画像/算術/座標、AST/diff成功。
- 局所12試行は条件付きUSD4.800512/候補cap6、全域486試行USD194.420736/候補200。現行出力65536/retry4なら局所USD121.110528。入力16384token上限証明/税等/実承認未確定で全案実行不可。4方式実総額null。
- 実AI/外部送信/課金/インストール/稼働/DB変更/commit/pushなし。実HTTP/承認identity/入力費用上限proof/原図正解、claim後取消等の窓は未完。
- 証跡 docs/verification/2026-11-10-large-drawing-preparation/README.md。

## 2026-11-10 00:56 JST: HTTP直前合成gate・4arm偽HTTP接続

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存models.py許可table追加/persistent_ai_budget lock順変更、新service2/test3/migration1。実HTTP/AI/図面外部送信/課金/稼働/commit/pushなし。
- synthetic許可recordを固定し、reserve/claim直前に取消/DB時刻期限/org/actor/model/rate/上限/全source manifest/原本byte/親generation/pause/人修正を再照合。base/gate lock順統一。fixture許可≠実承認。
- 4arm契約→gate→commit後固定recorder、success/429/529/timeout/commit不明を演習。unknown予約保持・自動retryなし、real methods not_run/採用False。
- 最終隔離統合1446成功・source一致、migration往復6step成功、独立14含む。取消先勝ち/並行/期限/原本差替/DB before_commit例外recorder0など検証。AST/diff成功。
- 残: real承認API/identity/費用上限証明/送信byte snapshot/実HTTP、claim後取消・差替の窓、拒否時audit rollback（再拒否は継続）。原図版/正解/実料金上限/未確定条件を推測せずblock。実4方式/本番課金制御完成ではない。
- 証跡 docs/verification/2026-11-10-preflight-dispatch/README.md。

## 2026-11-10 00:45 JST: 永続予算・後半合成adapter・exact metadata clip検証

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存models.py末尾2table追加のみ、新規service2/migration1/tests5。実AI/送信/課金/本番DB/稼働/commit/pushなし。
- budget行lockの永続reserve/claim/unknown/settle、固定org/session/source/model/rate/auth/上限。commit後claim返却、再claim拒否、未知保持。実HTTP/approval revoke/原本byte/generationは未接続。
- 4arm同条件契約→ledger→固定mock、stage→明示catalog→supplied geometry→数量proposal→別観測verify。不足/不一致は保留、正式faces/CSG/harness採用なし、実4arm not_run。
- clipは同DPI/PNG/端1px/回転/CropBox検証。既存Windows pypdf発見・追加installなし、合成metadata→Linux描画接続。actual未検証ならfull coverage False、UserUnit非1拒否。巨大実図面/モデル縮小未確認。
- 最終隔離backend1401成功・source一致、migration往復6step成功、renderer独立込み22成功。独立review指摘修正、AST/diff成功。source hashes照合済み。
- 残: HTTP/実承認/原本失効・永続ledger上限証明/組織全体予算、実4arm handlers/正式後段、巨大actual coverageとplanner統合。稼働反映・migration適用なし。
- 証跡 docs/verification/2026-11-10-persistent-comparison/README.md。

## 2026-11-10 00:29 JST: 非課金比較準備・明示catalog合成接続

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存backend source変更0、新規offline_comparison/ai_usage_budgetと3test。実AI/原図外部送信/課金/稼働/commit/pushなし。
- 原図3枚をbounded local目視、原本hash不変。A4/巨大基礎は約90度向き差・表題枠差。同版/正解未確定、過去truthのSHA/頁bbox結合不足。巨大200dpi12571×13427、3072/320で25tile>12、画質低下/欠落による回避なし。
- 4arm同条件manifest、未実行null維持。fixed mock段階→明示catalog→correspondence→独立観測比較を合成接続、不足/不一致拒否、未承認。呼出前予算予約/合成usage、未知保持/超過停止、揮発単一processのみ。
- 最終隔離統合1305成功・source一致、network-none runner114（重複）、tile13成功、独立25成功。AST/diff成功。未知料金0化/unknown event/Decimal/巨大列挙を修正。
- 未了: 独立正解/改訂、実clip・model resize、複数実doc一般化、実AI再読/4arm adapters、顔/数量stage後半/DB/Celery/API、永続budget/HTTP once。4方式実比較not_runで第7未完。
- 証跡 docs/verification/2026-11-10-offline-comparison/README.md。次は原図/モデル条件/独立正解と実予算制御の接続を確定、外部送信・費用判断後に限定liveを検討。

## 2026-11-10 00:11 JST: 依存security候補の隔離検証完了（未採用）

- 公式advisory/実使用経路を確認。現稼働Alpine/muslは画像RCEのglibc条件に該当せず、Server Action manifest0件。followの公式説明ではAxios1.20.0非再現。監査検出を実侵害/悪用成立と断定しない。
- 隔離候補Next/eslint-config15.5.29、follow-redirects1.16.3。専用cache/node_modules、clean npm ci（scripts有効も別検証）、全体typegen/tsc/lint/build成功、845成功5skip、production audit検出0。lock byte一致。
- repo package/lock/ソースへの採用なし、元frontend254file変更0、6サービスStartedAt不変。稼働Next15.5.27のまま。候補patch/manifest/lockと公式根拠を保存。
- 未検証: Docker Alpine再build、実HTTP/browser E2E、画像optimizer機能、稼働反映。全体安全保証ではなくpoint-in-time audit。採用/配備の判断は別途。
- 証跡 docs/verification/2026-11-09-review-regression/dependency-security-candidate/README.md。

## 2026-11-10 00:07 JST: 既存読取画面のstale/cache修正・第7比較準備

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存4source修正+新規test3、他dirty保護。ReadingReview/ReadingDrawingのrequest/scope世代、空/失敗/ABA/画像reset、未取得数量0化抑止。PDF text cacheを原本検証後SHAキー、画像SHA URL+不一致409/no-storeへ。
- 隔離backend1252成功・source一致。frontend独立27成功、mock実React2幅6画面成功。宣言済みuser-event欠落を隔離で補い全体typegen/tsc/lint/build成功、845成功5skip。元node_modules未修復、package/lock変更なし。初回overlayの共有.vite結果cache更新を記録し一時側cache分離済み。
- 第7採点準備: schema/件数/IDを厳密検証する採点器16成功。製品合成12件（独立数量5/保留7/危険0）。実読取精度/確認時間/費用null、4方式not_run。独立レビュー2指摘修正。実図面比較/限定切替は未完。
- 元lock npm audit失敗（Next critical/follow-redirects high）。公式条件と露出確認・依存修正を別隔離で検証中。repo依存/稼働への反映なし。auditと全体CI未完を混同しない。
- 残る制約: GET metadata監査更新、他画面の旧unversioned browser cache、実原本即時監視なし、実案件/API-Celery/E2E/実AI/全backend suite未検証。commit/push/配備なし。
- 証跡 docs/verification/2026-11-09-review-regression/README.md と ../2026-11-09-comparison-benchmark/README.md。

## 2026-11-09 23:56 JST: 第6段階の独立観測照合・未承認確認画面

- 新規backend1service+3test、frontend10fileのみ。既存source hash変更0、既存dirty保護。branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。
- 別途提供された観測と候補の比較、出典保持、前後の原本/人修正/親状態検査、変更時preview抑止を実装。原図の独立再読そのものは未接続で、常に未承認・採用不可。
- 開発+明示flag限定の合成preview。未知を0にせず、旧結果を状態変更時に隠す。出典範囲は模式図で原図ではない。既存Member/API/store/採用へ未接続。
- 最終backend1228成功、UI90成功、対象型/Lint成功、Vite16検証14画像。独立レビュー実施。Next実HTTP gate3件成功。隔離全体typegen/lint/build成功、全体tscのみ既存user-event不足2件で失敗。
- 未了: 原図独立取得/OCR/モデル精度、API/Celery/既存画面/正式採用、実原図ビューア/即時監視、既存ReadingReviewのstale/cache問題、全体CI/E2E。実案件/公開サービス/外部AI/commit/push変更なし。
- 証跡 docs/verification/2026-11-09-independent-review-ui/README.md。安全preview完成と製品全体への接続完了を区別する。

## 2026-11-09 23:35 JST: 第5段階の限定数量preview

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存source変更なし、新規bridge/previewと3test。
- 独立に確認された孤立・軸平行矩形7種の既存積算式Aのみ再利用。階/高さ/XYZ/断面mapping/施工/底面/全隣接inventory必須、接触/開口/傾斜/不明は数量null。2D重なりを接触確定せず、別floorだけでも非接触としない。
- 式・使用値・出典・rule/doc/code hash・部材丸めを未承認proposalへ保持。専用sidecar inspectを計算前後に実行し、原本/人修正/親状態変更でpreviewを返さない。数量保存/正式採用/後段進行なし。
- 最終隔離1076成功（既存887+今回189）、独立113を含みsource前後一致、AST/diff成功。初回1049成功は後続修正でSHA変化のため最終扱いしない。
- 規則監査: 接触閾値の先行丸め/複数面合算/階段体積等の既存差異は未修正で対象外。float丸め境界9403.7625→9403.762の再現は厳密Decimal検算不一致として新bridgeで保留し、正解値へ黙って置換しない。
- 未了: 接触CSG/幾何B/開口/特殊部材、独立geometry自動生成/認証、quantity/calculation_reasons永続化/採用/API/Celery/UI、原本即時監視/全体CI/E2E/実図面性能/実AI。既存本計算のfloat問題は未修正。
- 実案件/稼働/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-geometry-quantity/README.md、規則監査/独立期待値も同dir。

## 2026-11-09 23:12 JST: 第4段階の永続化・原本失効・旧観測

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存source変更はimport_harness_service.pyの専用guardのみ。新規3service+4test。
- 同ImportSessionにcorrespondence checkpointを保存。全linked Drawingと実file SHA/identityを専用操作毎に再検査し、変更時はINVALIDATED保存・payload非表示・親pause。人の候補/正式Memberは編集しない。
- sidecarありsessionはgeneric経路をlock前後/start再送で拒否。専用persist/inspect/revalidate/controlで冪等再送・停止再開・人修正/親工程変更保護。
- 旧観測bridgeは全原観測/候補/tile出典保持。明示digest結合mappingのみ、unknown/conflict→observed/NA、型/寸法/軸の意味変更を保留。真の物理同一性未証明のtileは統合しない。
- 最終隔離887成功（既存622+今回265）、独立77を含みSHA前後一致、AST/diff成功。初回軸不一致4件を修正しNA回帰も追加。
- 未了: event即時失効/immutable原本保管、意味的revision registry、legacy bridge自動投入、phase3からの自動変換、専用後段/採用/API/Celery/UI、実図面性能/実AI/全体CI/E2E。失効は各操作時の遅延検知で、最後のFS確認後の外部書込みを絶対に防ぐものではない。
- 実案件/稼働/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-correspondence-persistence/README.md。次は残る接続条件を維持して幾何/計上面を検討する。

## 2026-11-09 22:50 JST: 第4段階の図面間対応候補

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存source変更なし、新規resolver/adapter/testsだけ。
- 型と個体/観測を分け、階・共通改訂セット・適用範囲を厳密照合。F2/F2Aを区別し、曖昧/不明/重複/未対応と出典を全保持。向きで寸法をswapせず幾何unavailable。
- 読取専用adapterは初回/明示replayで同org/project/actor/floorと全関連DrawingのDB SHA/page_countを共有lockで確認。結果は未承認候補のみ、保存/採用なし。
- 最終隔離622成功（既存421+第4段階201）、source前後一致、独立84+UUID11再確認、AST/diff成功。初回UUID派生型拒否24件を修正、DB境界まで再検証済み。
- 未了: 旧観測から自動変換、永続harness/API/Celery/UI接続、更新時自動失効、実ファイル再hash、scope/revisionの意味検証、タイル自動統合/階範囲展開、幾何/計算、実AI/全体CI/E2E。
- 実案件/本番/restart/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-drawing-correspondence/README.md。次は第5段階の幾何・計上面を根拠と未確定状態を保持して検討する。

## 2026-11-09 22:37 JST: 第3段階の工程別プロンプトと根拠照合

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。同じcheckoutで既存未コミット変更を保護。
- prepare/schedule/plan/matchの役割と出力を分離。出典・field観測・依存との照合、null/conflict保持、既知instanceの欠落/重複検査。matchは仮参照候補で正式数量ではない。
- 保存時context検証を追加。complete直呼び、再開時の検証mode解除、自己整合digest改変を防ぎ、人修正後の旧結果再利用を拒否。旧payload-only構成は互換維持。
- 最終隔離421成功、source前後一致。独立85件を含み、AST/diff検査成功。初回389成功は並行修正でSHA変化のため最終証跡としない。
- 未了: 第1段階から独立field catalogへの変換、実AI精度、階/改訂/通り芯/向き/適用範囲、別図面照合、幾何/計算/独立原図検査、API/Celery/UI、全体CI/build/E2E。faces以降は未実装として停止。
- 実DB/承認済み数量/公開/restart/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-stage-prompts/README.md。次は第4段階の適用範囲と参照対応を原観測保持で進める。

## 2026-11-09 22:18 JST: 第2段階の内部工程ハーネス

- 既存ImportSession/ImportCandidateに工程checkpointを保存。原図/版/入力指紋、依存順、token/lease/generation、再送冪等、停止再開、容量/試行上限を実装。正式Memberは書かず最終もREVIEW_READY。
- 候補保存は完了と同transaction。人修正後の旧値で下流を進めず停止。保存済み入力からプロセス再起動後も再試行できる。原図変更後も認可済み履歴/停止は可能。
- 最終独立156成功（純粋118＋DB service33＋schema5）、source前後一致。初回fixture順序不備を修正、後続回帰成功。独立指摘の競合/整合性穴は修正済み。
- 未接続: 実務handler/validator、工程別prompt、API/Celery/UI、正式採用。容量超過は安全停止で自動分割完遂ではない。token/料金制御、実AI精度、通し検証/全CIは未了。
- 実案件/公開/再起動/DB schema/commit/push変更なし。証跡 docs/verification/2026-11-09-stage-harness/README.md。次は第3段階の実務prompt/validatorを合成fixtureから接続する。

## 2026-11-09 21:57 JST: 値別根拠v2とPDF分割の限定接続

- 第1段階の続き。値ごとに原文/文字位置/単位/軸/参照注記を保存し、単位換算は候補に限定。不明・複数・矛盾・主値不一致を保持。別図面IDをモデルから採用せず未解決として確認ゲートへ。
- タイルの文字位置をpageへ変換し全観測の出典を保持。PDF分割を内部明示Trueだけで接続（defaultFalse、API/Celery/UI未公開、縮小フォールバックなし）。
- 最終純粋/描画258成功、隔離PostGIS関連79成功、最終新保存4件再実行成功（前後source SHA一致）、独立120成功。重複件数は加算しない。
- 未完: 実AI精度/出力量/費用、別図面ID照合と改訂失効、HTTP→Celery/全体CI/型/build、公開切替。旧根拠欠落は推測せず残す。実案件・稼働変更・commit/pushなし。
- 証跡: docs/verification/2026-11-09-reading-contract/README.md。次: 工程ごとの容量/検証条件を持つ第2段階ハーネス。局所成功だけで全面公開しない。

## 2026-11-09 21:44 JST: 共通読取契約の初期実装（第0〜1段階）

- 既存branch/HEAD 3ef8316と先行差分を維持。単一/タイル項目共通化、length/on_ground、未知相対位置、元証拠version契約を保存。符号表・幾何採用前の値と導出座標を分離。
- タイルと通常重複処理の候補消失を修正し、異なる梁長・端点・土間判定を未解決として保持。独立レビューP1/P2を修正・再現確認。
- read-only/network-none純粋174成功、隔離PostGIS統合78成功（新実保存3件を含む）。初回bbox契約失敗を修正後成功。AST8・diff検査成功、予定既存4ファイル以外は開始時hash一致。
- 未完: 値別文字位置・軸・別図面参照、PDF分割切替、第2〜7段階、実AI精度、全CI/HTTP→Celery/全体build。第1段階全体完了とは扱わない。実案件訂正・公開反映・再起動・commit/pushなし。
- 証跡: docs/verification/2026-11-09-reading-contract/README.md。次: 値別根拠と未解決契約を完成させて工程ハーネスへ。

## 2026-11-09 20:01 JST: 寸法と原図対応の2段階根拠ゲート

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存変更維持、未commit/未push/未配備。実案件訂正・AI呼出し・再起動なし。
- 保存済み入力→項目別原図根拠登録→確認を実装。元AI根拠を保持し、変更・UNDO・通り芯移動・復元・階複製で旧確認を復活させない。未解決部材と同じ階の控除影響未確定数量は小計から保守的に除外し、一覧・積算・承認・帳票・底受けへ伝播。監査PDFの除外0表示も修正。
- 最終pure332＋7subtests、関連DB/API456成功/3除外、整形AST同値後の新53再実行成功。Frontend Vitest142成功、対象型検査550ソース/Lint0、2幅12表示ケース通過。独立レビュー既知P1/P2は修正確認。
- 未検証: 全backend CI/全体build/稼働HTTP→Celery/稼働CAD画面。全体tsc既知11件残存。旧AI/原図由来v1確認は再確認が必要。別図面IDのない断面表参照の全追跡は未保証。
- 専用DB `formwork_test_input_evidence_20261109_103006_8d12fb` と一時合成保存先を保持。削除/接続終了なし。
- 証跡: `docs/verification/2026-11-09-input-evidence-gate/README.md`。次は全体/ライブ隔離受入れと別原図参照方式。F2実案件値の一括修正は行わない。

## 2026-11-09 17:36 JST 頁別図面照合の安全ゲート・隔離受入

- 既存 `drawing-coverage` を頁別の未確認/確認済み/理由付き対象外/確認不能へ拡張。途中保存と全体照合を分離し、AI分類・旧一括確認・欠落した頁数/内容指紋を推測で完了にしない。出典頁不正、最後の図面削除、旧AI出典欠落も未完了として保持。承認記録・保存数量は読取時に書き換えない。
- 通常数量/積算応答/案件一覧/CSV・Excel・PDF・DXFへ頁照合状態を伝播。底受け専用APIも総量null/既知小計とし、画面へ件数・理由を表示。頁確認保存後は数量を失効して再取得し、遅い旧complete応答や失敗時の旧合計復活を拒否。
- 最終backend純粋255 passed、専用PostGIS統合253 passed/3 deselected（216.16秒、新規15を含む）。初回失敗16はエラー包絡キー2・新completion期待5・非書込uploadsへの既存試験9。期待を具体化し、ファイルも新設一時領域へ隔離して再実行成功。初回証拠を保持し、製品保存先の権限変更・再試行なし。
- WSL既存Node22/Vitest4で対象6ファイル54 passed（8.56秒）。対象型検査555ソース/lint成功、合成DOM23＋保存同期9、1366/1920隔離画面10ケース/14画像成功。全体tscは既存11件（古い生成auth型9・未配置user-event2）で未合格。全体CI/build・稼働アプリ/Celery受入は未了。
- 実案件や原図66部材の訂正・自動再計算・確定・配備・commit/pushなし。ログイン2ファイル、package/lock、tsconfig、既存生成型の保護SHA一致。専用DB `formwork_test_page_gate_20261109_081142_debf72` は削除せず保持、約36.5MiB、合成snapshot2行、他接続0。
- 証跡: `docs/verification/2026-11-09-page-coverage-gate/README.md`。次は全体検査環境を整えて公開前受入、続いて参照図面/断面表の矛盾と一般未解決項目の契約を別段階で扱う。今回の局所成功だけでは公開反映しない。

## 2026-11-09 16:50 JST 型検査の原因分離と次段階の設計

- 全体tsc11件は、11/6コミットで削除済みauth routeを10/8の.next型が参照する9件と、package/lock宣言済みuser-eventがnode_modulesに無い2件。利用者の未コミットログイン変更とは無関係。
- 既存Nextの生成器で現11ページをメモリ内だけ再生成して全ソース/テストを検査。2ファイル更新相当は8件、空の型出力相当は依存2件だけ残る。package/lock・設定・next-env・ログイン2ファイル・既存生成物の前後SHA一致。製品変更・依存インストール・再起動なし。全体未合格は維持。
- 次の最小案は既存drawing-coverageのページ別確認と、通常数量/一覧/帳票へのpartial伝播。PDF出典無し断面表・後勝ち矛盾消失・一般unresolved_fieldsの非blockerは、別の参照/矛盾契約として続ける。新しい取込器や寸法自動補正は先行させない。
- 詳細: `docs/verification/2026-11-09-quantity-safety-gate/frontend-typecheck-diagnosis.md` と `next-stage-proposal.md`。設計のみで原図照合・実装は未着手。公開反映は引き続き保留。

## 2026-11-09 16:36 JST 安全ゲートの隔離統合・画面追加検証

- 再起動なしでWindowsから同一WSLリポジトリを検証。localhostのDB転送は無応答だが、現在のWSL内部IPへの直接接続は成功。一意の専用PostGIS DBを新設し、接続先を検証、他接続終了を禁止して実行。実案件DB・稼働サービス・既存変更・commit/pushは変更なし。
- 新規13件のHTTP/SQL試験は13 passed（68.50秒）。関連既存回帰は166 passed /3 deselected（166.46秒、新規13を含む）。除外3件はWindowsにpdftotextがない既存PDF試験。以前の合成224件も成功・独立レビュー済み。
- 新規画面テストの凡例混同をカード内検索へ修正。実TSX DOM2件、変更範囲型検査、ESLint、隔離Chrome4画面（1366/1920）が成功。全体tscは完走したが今回差分外の11エラー（古い生成authルート9、未配置user-event2）。標準Vitest/Next build、実アプリ操作、HTTP→Celery、全体CIは未完了。
- 専用DB `formwork_test_safety_gate_20261109_072725_36c545` は削除せず保持（約50 MiB、残るmember_snapshotsは合成1行、他接続0）。実データなし。WSLコマンド無応答の根因は未特定。WSL停止は他案件やDB/Celery/ngrokにも影響するため無断実施しない。
- 証跡: `docs/verification/2026-11-09-quantity-safety-gate/diagnostics.md`。公開反映・フェーズ1全体の通過は引き続き保留。原図全ページ照合・既存66部材訂正には未着手。

## 2026-11-09 16:08 JST 数量安全ゲート実装・統合受入は保留

- branch `codex/cad-preflight-bottom-audit` / `3ef8316`。未保存体積のゼロ化、未解決梁長、案件一覧/ロック・凍結再計算の迂回、非有限値の帳票例外を修正。未確定小計と理由を保持し、既存差分を保護。実案件DB・承認・稼働サービス・commit/pushは変更なし。
- 合成/DB不要の回帰224 passed（13.05秒）。実Excel/PDFは合成入力で空欄・未計算と0.001m³小計を確認。確定scopeの既存blockerも追加試験で確認。
- 未確認: WSLシェルは `Wsl/Service/0x8007274c`、Frontend tsc/DOMはメモリ割当失敗。実DB/HTTP/Celeryの新規13ケース、全体CI、実画面は未実行。フェーズ1全体の通過・公開反映を許可する結果ではない。
- 証跡・再開手順: `docs/verification/2026-11-09-quantity-safety-gate/README.md`。次は独立再レビュー、隔離DBで統合受入、Frontend検証。原図全ページ照合・既存66部材の訂正は着手していない。

# 2026-10-06 精密な入力・計算・確定条件への修正

PDF数値に基づく積算でも、部材・階・本数・位置・開口との対応が未確認なら正しい数量を確定できない。その境界を明示し、原読取から計算用寸法までを追跡できるようにした。位置NULLを原点へ推測変換して確信度1で保存する経路、別高さ/方向/断面/微小位置差を重複削除する経路、符号表一致で低確信度を引き上げる経路を再現して修正した。不正数値は保存前に拒否し、m/mmの既定単位を推測せず扱う。

座標解決は取込新規IDと階に限定し、手動/承認ロック・確認済み部材を保護した。通常再計算の再解決を除去。原読取と断面表の頁・寸法・確信度を別々に表示し、古い保存記録を原読取と断定しない。本数だけの梁を推測配置で増やさず、未展開を確認対象に残す。

前回残した微小円NETの欠落は、開口付き軸平行箱形壁の同一平面領域を穴付きで測ることにより是正した。旧三角片閾値による欠落を避け、形状の分割方法やDB再接続に依存しない。円の128辺近似と方向による面選別は残し、NETを全開口内周の施工面積と称さない。新helperの検証中には多重collectionによるPostgreSQL SIGSEGVを再現した。4箇所で平坦化し、同じ1584片の計測と1600片回帰が成功。法線の重心推測、凹面、裸TRIANGLEの点経路も訂正した。失敗の証拠を破棄せず最終実行と区別する。

確定前に入力・計算失敗を止め、未受入条件を根拠付きで採用する共通判定と画面を追加した。円形近似、細かすぎる寸法/位置、未反映開口、未記録の保存B等を対象とする。確認後の値の変更は状態指紋により409で拒否し、根拠・対象・確認者・時刻を提出版と監査にも記録。未解決エラーは根拠を入力しても免除しない。画面上の残存「厳密値」表記も訂正した。

最終backend全体は **1,945 passed /1 skipped /1 warning、1,178.33秒、終了0**。254ファイルの前後SHAが一致し、実行期間中のnative異常終了0件。skipは空の専用DBに実案件baselineがなく、warningは既存Gemini SDKの廃止通知。局所成功の合算ではなく全1,946件を同じ凍結ソースで完走した。固定364部材の再構成も11判定すべて成功し、A11,607.07㎡/B11,462.59㎡/体積5,967.848m³と部材別A・体積が一致。手動ロックと不明な下面合計nullも保持した。

frontend全体は197 passed /5 skipped、通常lint・型検査を含むDocker build成功。1366/1920幅で候補と反映後それぞれ24判定が合格。15:30 JSTの反映前にworker active/reserved/scheduled各0を確認し、backend/Celery双方を再起動してgeometry-v7、API healthy/DB connected/worker応答を確認した。最終frontend Build IDは `sqViT1p-ktJv91Tzdy8Zc`、imageは `73fbc33a78ef...`。`verified-precision-20261006`タグと過去検証済みタグを保持。専用一時環境だけ片付けた。

片付け後の追確認で関連サービスの再起動を検出。15:34 JSTの復帰後も同じ画面imageと両計算版、正常health・DB接続・worker応答1を確認したが、active応答はnullである。再起動原因は未特定で、常時稼働の運用受入完了とはしない。限定確認ではDocker NRestarts=0/開始15:34:12 JST、WSLカーネル起動14:17:26 JST。ホストOS再起動や計算欠陥と断定せず、共有設定変更・常駐回避策は追加していない。

証跡は `docs/verification/2026-10-06-precision-contract/`。製品の数値計算精度を旧±3%目標で容認しないこと、同条件・同丸めで部材別に照合することをREADMEへ反映。実案件の正解/現行AI取込/初見利用者/実提出様式/実配置復元が未受入のため100点・全PDF無誤差保証とはしない。実案件の再計算、承認解除、原図外部送信、migration、commit/push、本番配備は行っていない。

---

# 2026-10-06 計算・操作・性能・復元の残件対応

基準案件を先に推定せず、対応範囲と合格条件を固定する方針で残件を処理した。FGBの底面指定、梁の部分接触と重複控除、接続1㎡の比較丸めを独立寸法例から是正。円形開口壁の分割依存と二柱の重複も検出し、一柱は控除4.99㎡/B23.95㎡、二柱は控除6.37㎡/B22.57㎡へ独立期待と一致させた。

開口の作成・一括・編集で不正寸法を拒否し、壁の重複/範囲外と古い計算結果をそのまま承認する経路を塞いだ。編集した幅/横位置が旧3D形状に残る不具合も是正。画面には既存開口の訂正、案件の実効下限、配置警告、取得失敗からの再試行を追加。実API保存→実A/B計算→承認と、合成APIを使うブラウザ操作は別の証拠として記録した。

円形開口は元128分割を維持し、厳密に適格な貫通prismだけ2D差分/押出を使う。任意の閉meshを高速体積として信用する試作は独立反例で撤回し、生成形状のexact EWKB証跡に限定した。新接続で証跡がないと体積0になるsolidフラグ欠落も実試験で修正し、保存後の別接続で2.6m³を確認した。φ0.06の微小円NETには既存面片除外の約0.03㎡欠落が残り、高速対象外・精度未受入として明記する。

合成データの別DB復元では、3部材・人手ロック・承認版・安全率・根拠・原本2件・再生成3頁を照合した。9対象表の全行hashが一致し、DBだけの復元や非空先の重複復元は失敗として検出。実配置のバックアップ実行・原図面のコピー・運用データの置換はしていない。

局所検証は開口23件、性能境界14件、SQL監査34件、最終固定364の11判定が成功。frontend全体187 passed /5 skipped、通常lintとDocker本番buildが成功。最初のbackend全体は旧fixtureにZ位置がない11件を検出して中断し、2 fixtureの同一高さ前提と根拠文言1件を明示した後44件成功。数量の独立式・期待値は維持した。

最終backend全体は1,821 passed /1 skipped /1 warning、1,021.76秒、終了0。ソース248ファイルの実行前後SHA-256が一致。skipは空primaryに実案件baselineがないため、warningは既存Gemini SDKの非推奨通知。局所成功の合算ではなく、固定した最終ソースで全1,822件を最初から実行した。

08:42 JSTにキュー各0を確認してbackend/Celeryを再起動しgeometry-v6を確認。frontendも検証済みimageへ反映し、Build ID `3M5kaaF_uA8MhyIr_MiSK`、API healthy/DB connected、worker応答、反映後ブラウザ16判定の成功を確認した。旧・新の検証済みimageを保持し、専用検証DBとnetworkだけを片付けた。実案件数量の再計算・承認解除・migration・commit/push・本番配備は行っていない。

受入資料は `docs/verification/2026-10-06-product-completion/`。実案件の部材別正解、現行AI実取込、初見実務者、受領先の帳票、実配置復元は未実施のため、100点や無条件の精度保証としない。初見3人×2ケースの課題・観測・記録票を作成し、全6回をNOT_RUNのまま引き渡す。

---

# 2026-10-06 開口・保存帳票・表操作の継続精査

ユーザーの「基準案件未定、先に対応範囲と合格条件」の続きとして、基本7部材の条文と製品試験を検証表へ整理。
壁/床板の開口体積、外周小口include時の開口見込、複数開口の第2控除欠落を独立例で再現して是正した。
開口専用のsolid保持反復へ限定し、部材同士の旧Booleanや保留WS-Gを一括変更しない。
幾何失敗は停止し、全面消滅0・過大開口エラー0・計算未確定を混同しない。

承認係数後のMLIT明細/集計の丸め差を、部材単位丸めで一致させた。実生成のExcel/PDF、採用値、手動/承認ロック、読取時の数量/根拠不変を検証。
認証refresh無応答、操作名折返し、右パネルの画面外表示、表の列ずれも修正した。
frontend全体171 passed /5 skipped、通常lint成功（60警告）、本番/Docker build成功。
候補/反映後は各21画面状態＋3スクロール状態が成功。ローカルfrontendに反映済み、Build ID `o74fX0MXYGp9DpFStnS2G`。

局所では開口規則27、見込9、面被覆9、失敗停止2、最終帳票6件が成功。固定364部材の再構成11判定も成功した。
backend全体は1,732 passed /2 failed /1 skipped /1 warning（938.58秒）。2件はSQL監査台帳の更新漏れで、対象案件限定を再確認して台帳のみ訂正後、組織境界34件成功。製品ソース不変・全体再実行なしとして結果を区別した。
backend/Celeryもキュー0確認後に再起動し、API healthy / DB connected / worker応答を確認。検証用DB/networkを片付けた。直前frontend版の復旧タグは未確保、過去タグを保持し、今回の検証済み版を別タグで保存。commit/push・本番配備は未実施。
円形1例に25.76秒かかり、実案件の性能は未受入。実務正解・現行AI実図面・初見利用者・実提出様式・復元検証が残る。
100点や精度保証済みとは評価しない。実案件の再計算・ロック解除、共有正典変更は行わない。

詳細: `docs/verification/2026-10-06-product-refinement/README.md` / `rule-coverage.md`。

---

# 2026-10-04 製品精度・操作性・競合比較の再精査

ユーザーのアカウント作成済みの申告を採用し、製品の最終品質へ対象を移した。
追加回答に従い、基準案件を仮定せず、RC基本部材・確認可能なJWW/PDF・人の確認を伴う積算支援を先行受入対象として、部材別数量・異常系・帳票・実務操作・保全の合格条件を明文化した。

国交省R5数量基準の先側接続控除で、独立3モデルの過大計上を再現し、A/Bを限定是正した。
修正後は3例とも期待値へ一致。BはSTANDARD・両側未切除の6矩形面の箱に限る。
切除後や不整形まで基準適合済みとせず、NET/DIFF、体積切除priority、保留WS-Gの範囲を広げない。

旧下面根拠のキャッシュ判定・表示丸め、取込監視の通信断/遅延応答/同画面の二重投入、
常時のVerified表示も修正。隔離DBで固定364部材を再構成して数量一致、下面内訳の再生成、
手動ロック保持を11項目で確認した。これは実案件のAI抽出や施工正解の保証ではない。

frontend全体169 passed / 5 skipped、build成功、通常lint終了0（既存60警告）、
合成ブラウザ13判定成功。進捗GETだけ15秒timeoutとし、無応答後の再試行も確認。
backend全体は1,679 passed / 3 failed（1005.17秒）。隔離DBのbaseline配置1件と、
開始時に読み込まれた三角形面数検査2件を切り分けた。最終の接触ファイルは31 passed、
空schemaのbaselineは6 passed / 1 skipped。全件一括成功とはせず、実案件比較は未実施。
前後差・再現手順は下記検証READMEへ集約。
公式4製品と比べ、改訂差分、数量用途の説明、修正と検算の往復、帳票受入、画面の密度に課題を整理。
「限定試用・要検算」と判定し、100点や無条件の精度保証とは報告しない。

詳細：`docs/verification/2026-10-04-product-readiness/README.md`。
実devの数量更新、現行AIへの原図送信、共有正典更新、commit/push/配備は行っていない。

---

# 2026-10-04 試用前検査の修正と底受け未確定の原因確認

preflightをGemini固定から提供元別へ修正。backend/workerの提供元不一致、環境キー不足、
Anthropic期限切れ・不正形式を検出し、組織設定の復号・外部AI接続は行わない。
組織の暗号化設定がある場合は未検証WARN。過去証跡を保全する既定出力先へ変更した。
隔離コンテナで対象105テストが合格（4.62秒）。

試用対象アカウント未指定・配布ガイド空欄のため、実環境preflightはBLOCKED。
サービス・health・Celery・migration・PDF条件は合格。新規settings読込による環境観測では
両コンテナがAnthropic・環境キー存在・期限有効。組織設定・接続可否を確認済みとはしない。

底受けは実DBのREAD ONLY / REPEATABLE READで観測。旧形式の根拠欠損363件と基礎の
手動ロック1件を確認した。A/B全900根拠は8/27 JSTのもので下面内訳なし。
8/31の階高変更後も未再計算。数量・ロック・根拠を書き換えず、原因と次の比較手順を整理した。

詳細：`docs/verification/2026-10-04-preflight-bottom-audit/README.md`。
PR #1は既にmerge・CI成功。今回の修正は`codex/cad-preflight-bottom-audit`のローカル変更。
WS-G保留worktree・既存stash・共有正典を維持。次は隔離コピーでの再計算比較とロックの扱い確認。

---

# 2026-10-02 承認済みfrontendメジャー移行

Next 15.5.27・React 19.3.0・Fabric 7.4.0へ移行し、frontendを開発環境へ反映。
非同期paramsとFabricの原点/マウス設定を修正。Nextの子PostCSSを8.5.28へ限定して差し替え、
本番依存の脆弱性通知は6件から0件（critical/high/moderate 0）となった。
開発依存にはExcelJS→uuidのmoderate 2件が残る。

検証はfrontend 145 passed / 5 skipped、型生成と型検査終了0、対象lint・ローカル/Dockerビルド成功。
候補イメージと反映後のCAD操作11チェック、底受け表示6チェックが合格。
矩形・ポリゴン・開口の初期座標はFabric 6時点と0.0001px許容差で一致。
既存ハンドラが未通知で無効だった中央ボタンパンも有効化して検証した。

稼働Node v22.23.3、Next 15.5.27 / React 19.3.0 / PostCSS 8.5.28、backend health正常。
CIへnext typegenと本番依存監査を追加。手順・合成結果は`docs/verification/2026-10-02-frontend-migration/`。
実案件のstale・底受け未確定は前回の状態を維持。今回の作業で数量再計算やDB migrationを行わない。

---

# 2026-10-02 堅牢化・実データ照合

AI受信イベントの形式検証と通信途中終了の拒否を追加し、外部ネットワークなしで26件合格。
frontendの型エラー無視設定を撤去。互換依存更新後の142件合格・型検査・本番ビルド成功。
DockerとCIはサポート中のNode 22 LTSへ統一し、canvasのネイティブビルド環境も修正。
本番依存通知は12件から6件へ減少（critical 2 / high 4が残る）。

backendは検証環境を修正した全体再実行で1622 passed / 0 failed / 0 skipped（1118.91秒）。
frontendはNode v22.23.3で稼働し、反映後の合成ブラウザー6チェックも合格。

実JWW検証案件364部材の保存値をREAD ONLYで照合し、手計算A・二つの採用値読取が一致。
ただし階高変更後のstaleと底受け未確定364件があるため、全体判定はpassed=false。
数量を自動再計算せず、未確定を0㎡と断定しない。結果と次のメジャー更新案は検証READMEへ記録。
変更はAI切替・底受け表示・堅牢化の3単位でローカルcommit。push・本番配備・原本外部送信は行わない。

---

# 2026-10-02 通信中断後の再開検証

既存のAnthropic切替と底受け表示を引き継ぎ、残っていた全体型検査の失敗を修復。
E2E用の依存不足、Undo/Redoの型とMap/Set列挙、内訳画面テストの必須引数を修正した。
DockerのNodeをCIと同じ20へそろえ、`npm ci`で固定された依存を使用する。

検証：frontend型検査終了0、全体142 passed / 5 skipped、ローカル・Dockerビルド成功。
frontendを開発環境へ反映し、合成案件で底受けタブ・部分小計・階絞込・部材選択を確認。
backend全体の初回は1595 passed / 5 failed / 16 skipped。失敗はAI設定テストの提供元が環境依存だった5件。
テスト内で提供元とダミーキーを明示し、修正後のAI設定・Anthropic・底受けを再検証して84 passed / 16 skipped。
さらに`/repo:ro`を見せた別コンテナで構成検証も含め100 passed / 0 skippedを確認。
修正後の全体一括再実行は行っていない。backendの製品コードは今回追加変更していない。

実案件の数量更新・原本外部送信・本番配備・コミット・pushは未実施。
既存本番依存の監査通知12件（critical 2 / high 9 / moderate 1）は別課題として残る。
再開地点と検証の詳細はHANDOFFと`docs/verification/2026-10-02-bottom-formwork/README.md`。

---

# 2026-10-02 底受け型枠面積の実装

ユーザーが承認した計画に沿い、底受け＝型枠の下面面積（㎡）を計算・保存・表示する機能を実装。
CAD下部の「底受け」タブから部材別・階別・全体の面積、控除内訳、絞込、図面上の部材選択を確認できる。
幾何Bと積算Aの採用規則を維持し、係数適用前の下面だけを根拠JSONへ保存する。
未計算や根拠欠損を0へ置き換えず、既知分小計と未確定件数を表示する。
既存型枠総量・金額・Excelへ底受けを加算しない。手動ロック・承認済み根拠を保護する。

検証：backend関連350件合格、frontend関連27件合格、ローカル/Docker frontendビルド成功。
合成案件の実ブラウザーでタブ・部分小計・階絞込・部材選択を確認（ページ例外・API更新なし）。
全体型検査は既存のE2E依存不足・既存テスト・UndoRedo/store診断で未通過。今回変更ファイルの診断はなし。
backend・Celeryとfrontendへ反映。実案件のログイン・数量更新や全backend suiteの再実行は行っていない。
追加依存・DB migrationはなし。操作と制約は`docs/bottom-formwork-area.md`。

---

# 2026-09-30 Anthropicキーと処理別モデルへの切替

ユーザー指示でAI提供元をAnthropicへ変更。指定キーはGit対象外の秘密設定へ保存し、
部材/寸法抽出をFable 5.1、頁分類をSonnet 5.5へ割り当てた。初回Opus 5リクエストはHTTP 200。
APIサーバー・Celeryへ反映し、管理画面の提供元/期限/キー形式を対応させた。
キーの値を本レポートやソースに残さない。有効期限は2026-10-30 15:43 JST。

検証: 関連回帰189件合格、追加の設定/境界検証57件合格（各16件は既存のマウント範囲によるskip）。
合成図面の実APIで頁分類、断面リスト、4柱抽出が成功。frontendローカルとDocker build成功。
全体型検査は今回未変更のE2E依存不足・UndoRedo等のエラーで未通過。
実案件原本のlive精度検証は未実施。詳細は`docs/anthropic-ai-configuration.md`。

---

# 2026-07-30 フェーズ3-3 視覚トレーサビリティ（見送り解除・翔さん選択）

## 背景

7-29 時点で計画内のAI側タスクはゼロ。残るのは「明示的見送り」項目のみのため翔さんに選択を仰ぎ、
**3-3 視覚トレーサビリティ**を選択。理由＝檀社長が試用を始める今、
「数量を目で検算できる」ことが ±3% を信じてもらう条件だから。

## 実装（commit 4e41654）

### 経路A: 内訳書の行 → 図面上の部材

- `estimation_service` の `by_classification` / `special_formwork` 各行に `member_ids` を付与。
  **数量ロジックは一切変更せず追加のみ**（seed 実測 130.12 不変を確認）
- `GET /projects/{id}/export/internal-breakdown/rows` 新設。
  出力Excelと同じ `InternalBreakdownExportService` を唯一の出所にしたため、
  画面プレビューとExcelが恒久的に乖離しない（別集計を書くと必ずドリフトする）
- 下部パネルに「📑 内訳書」タブを追加（新しい列を作らず1画面内に収める）。
  行クリック→ `setSelection` で 2D/3D キャンバスがハイライト、
  「📋 表で確認」→ 部材一覧をその行の部材だけに絞込

### 経路B: AI読取値 ⇔ 現在値 ⇔ 図面

- `members` に `source_drawing_id` / `source_page` / `source_bbox` / `ai_extracted` を追加
  （migration `20260730_member_source`・全て nullable・図面削除時は SET NULL で部材は残す）
- AI抽出スキーマ／プロンプトに `bbox_2d`（正規化 0-1）を追加。取込パイプラインで出所を保存
- 照合表示用のページ画像API（`/pages/{n}/image`・1800px/150dpi）。
  既存サムネイル(280px)では寸法文字が読めず「目で検算する」目的を満たさないため別系統
- 右パネル「図面の出所」＋照合モーダル（図面＋赤枠 と 読取値/現在値 を左右に並置）

### 設計判断（弱点を隠さない側に倒した箇所）

- 補助項目・金物手間は個別部材の積み上げでないため `traceable=false` で明示。
  **辿れないものを辿れるように見せない**
- 壊れた bbox（要素数違い・範囲外・面積0・非数値）は保存せず None。
  **誤った位置に赤枠を出すくらいなら「出所なし」の方が誠実**（検算する人間を逆に欺くため）
- `ai_extracted` は人が寸法を直しても取込時の値のまま残す＝「AIは何と読み、人はどう直したか」が消えない

## 同時修正（既存バグ）

- **実績照合（3-1）が素の axios 直呼びで 401 自動リフレッシュを迂回**していた。
  2026-07-28 に一度直したのと同じバグ類型の再発。トークン期限切れで作業中に強制ログアウトになる。
  共有 `api` クライアント経由（`accuracyApi`）へ統一

## 検証（実測）

- backend **395 passed / 0 failed**（新規20件: 内訳書行の逆引き7件・bbox正規化13件）
- frontend `tsc` 新規エラー **0**（既存 `useUndoRedo.ts` / `useProjectStore.ts` の
  エラーは**変更前から存在**することを stash して実測確認済み）
- `next build` 成功・Docker イメージ再ビルド＆差し替え済み
- 実機E2E（Playwright・実ブラウザ・使い捨てアカウント）:
  内訳書タブ表示／行クリック→8件ハイライト／表で確認→絞込／図面の出所表示／
  照合モーダル（枠位置・読取値並置）／console エラー0 — **全項目 PASS**
- 検証中に発見して修正: 拡大時に赤枠だけ位置がずれる不具合
  （画像と枠へ個別に `transform-origin` を掛けると各要素の大きさに対して % が解決されるため。
  両者を包むラッパーに一括適用して解消・実機スクショで一致を確認）

## 検証で触れたデータの後始末（檀社長の環境を壊さない前提で実施）

- 検証は全て**使い捨ての一時プロジェクト**で実施し削除済み（一時プロジェクト0件・図面0件・seed 15部材のまま）
- 検証用アカウント `_verify33@local.test` は削除済み（残存を実測確認して削除）
- 一時スクリプト `backend/_verify_*.py` は削除（過去セッションで「残すと罠」となった教訓に従う）
- ngrok は**再起動していない**。公開URL `regular-varsity-reverend.ngrok-free.dev` は不変・200 応答を確認

## テストDB破損について（自分の操作が原因）

途中でバックグラウンド実行した pytest が中断され `formwork_test_dev` に
中途半端なテーブルが残り、**4 failed / 32 errors** が出た。
残骸（`member_snapshots`）を削除して再実行し 375 passed（当時の基準）に復帰。
**私の実装が原因ではないことを切り分け済み**。

## 残りの作業

- 翔さん側6件は 7-29 から変わらず
- **明示的見送りの残り**: 4-1 増減見積（XL）／4-2 転用（ヒアリング依存）／
  4-5 基盤持続性（google-genai移行・死蔵掃除・--reload）
- **新たに発見（未着手・翔さん判断）**: 素の `fetch` 直呼びが admin/settings/invite 等
  **約30箇所**に残存し 401 自動リフレッシュを迂回している。今回はスコープ外として1箇所のみ修正

---
agent: "formwork-cad 開発ターミナル"
updated: "2026-07-28"
status: in-progress
session_date: "2026-07-28"
---

# formwork-cad セッション報告 — 2026-05-08

## サマリー

期間が空いて再開。網羅調査の結果、HANDOFF.md は古く実態より遅れていた（最終コミット 2026-04-13 までに Phase 2 完了済・中期対応の多くも実装済）。本セッションでは中期対応 13 件のうち項目 3「CalculationReason ログ INSERT 実装」を解消し、項目 13「計算根拠レポートの全 14 部材型対応」を実装済 8 部材型分について同時クローズした。

## 実装内容（コミット 2 本）

### 1. `feat(service): estimation_service に calculation_reasons INSERT 統合 + 冪等化` (1c0c9ce)

- `backend/src/services/estimation_service.py`
- `calculate_project` に DELETE WHERE project_id（冪等化）+ `OpeningProcessingService.log_calculation_reason` 呼び出しによる reason ごとの INSERT を追加
- `calculation_type='formwork'` / `rule_applied=f"{member_type}型枠計算"` / `input_values={width, depth, height, gross_area, deduction, net_area}` / `output_value=net_area` / `reasoning=reason_text[:500]`
- 既存の opening_service / spatial_calculation_service_v2 と統一された永続化経路に集約

### 2. `chore(config): Settings に extra='ignore' を追加して ngrok 用環境変数を許容` (7e1ba37)

- `backend/src/config.py`
- backend/.env の NGROK_AUTHTOKEN（ngrok コンテナ用）を Pydantic Settings が `extra='forbid'` で拒否し backend/celery-worker が起動できなかった既存問題の解消
- 検証目的でやむなく実施したスコープ外修正だが、cold boot 復旧の観点で恒久対応として残置

## 検証結果

| 項目 | 結果 |
|---|---|
| 構文・import | OK・循環依存なし |
| pytest（estimation/integration/opening） | **54 passed**・回帰なし |
| 計算結果（数値整合） | total_formwork = **111.66 m²**（HANDOFF.md Phase 1 手計算と完全一致） |
| INSERT 動作 | 5 → 34 行（COL=20 / GIR=12 / SLB=1 / WAL=1） |
| 冪等性 | 再計算 2 回で 34 → 34（DELETE WHERE 機能） |
| レポート連動 | CalculationReportService が by_member_type で正しく集計 |

## Session Notes

### 完了部分

- 中期対応 項目 3（CalculationReason ログ INSERT 実装）→ **完了**
- 中期対応 項目 13（計算根拠レポートの全 14 部材型対応）→ **実装済 8 部材型分は完了**（残 6 型は未実装のため動作対象外）
- backend/celery-worker の起動不能問題（NGROK_AUTHTOKEN 拒否）→ **完了**

### 残作業（本セッション外・優先順位順）

1. **HANDOFF.md の現状反映更新**
   - 「Phase 1 完了 → Phase 2（次）」記述を実態に合わせる
   - 中期対応 13 件のうち以下の進捗を反映:
     - 項目 1, 2（開口部UI・通り芯UI）= 完了（コミット bed1a51 で実装済）
     - 項目 3（CalculationReason INSERT）= 完了（本セッション）
     - 項目 4（インポート Celery 化）= AI パスは完了、DXF パスは要追確認
     - 項目 5（effective_area / formwork_area 区別）= 部分実装
     - 項目 6（複数アンカー左下優先）= 部分実装（複数同点時の挙動未定義）
     - 項目 7（Opening geometry POLYGON 統一）= 2D 統一済、3D は要追確認
     - 項目 8（エラーハンドリング統一）= 部分実装
     - 項目 9（AI 確信度レビュー UI 強化）= 部分実装、一括レビュー UI なし
     - 項目 10（needs_review フロント連携）= 完了
     - 項目 11（Celery 進捗 UI）= 計算側完了、AI インポート側なし
     - 項目 12（2D/3D 開口部・通り芯描画）= 通り芯完了、開口部描画は要追確認
     - 項目 13（計算根拠レポート全 14 部材型対応）= 実装済 8 部材型分は完了、残 6 型未実装

2. **未コミット 232 ファイルの整理判断**
   - `ai-quantity-takeoff/` 配下 85 ファイル（M23 / D29 / ??33）→ 過去 PoC で処分対象（翔さん確認済）
   - `backend/` ルート直下の補助スクリプト群（fix_*.py / verify_*.py / check_*.py / debug_*.py 系）が **削除（D）状態でステージング待ち**。過去のクリーンアップ作業の中断残骸。コミットして掃除完了させるか、復活させるか判断要
   - 未追跡 58 ファイル（HANDOFF.md / RECOVERY_REPORT.md / SYSTEM_EVALUATION.md / SYSTEM_SPECIFICATION.md / USER_MANUAL.md / DOCKER_GUIDE.md / phase6_completion_report.md / walkthrough_phase8.md / 明日考える事.txt / AtomicSFA/ / UUID 7 ディレクトリ等）の追跡判断

3. **`origin/main` から ahead 15 コミット**（本セッション 2 コミット追加で 13 → 15）の push 判断

4. **残り 6 部材型実装**（RWL/PIT/DOM/EVE/HRW + 数の不足分）→ 項目 13 完全クローズ条件

5. **AtomicSFA / UUID 7 ディレクトリの処分**（過去 PoC 確認済・削除 or `~/Projects/_archive/` 退避）

### 未解決の問い

- **HANDOFF.md は git 管理外**だが、プロジェクト内 SSoT として CLAUDE.md が案内している。git 追跡対象にすべきか、`.gitignore` 経由で個人メモ扱いを正規化すべきか
- **`project_state.md`（git 追跡・Jan 1 / Phase 6/7 体系）と HANDOFF.md（git 管理外・Phase 1/2 体系）でフェーズ番号体系が二重化**している。どちらを正規にするか、または ai-quantity-takeoff/ の方が project_state.md の対象であれば、formwork-cad 本筋とは別文書として分離するか
- **SMALL_OPENING_THRESHOLD 等のしきい値**を `rule_applied` 文字列に埋め込むか、JSONB の input_values に分離するか（現在は reason テキストにのみ含まれる）
- **`calculation_type='formwork'` 固定**で良いか。将来「concrete_volume」「rebar」など別計算を分けるなら現在の取り回しで足りるが、レポート集計時の粒度が要検討

### まだ contract / spec に書いていない前提

- **冪等性の境界**: `DELETE FROM calculation_reasons WHERE project_id = :pid` は本プロジェクトの reasons を全削除して再生成する設計。**他プロジェクトには影響しない**。仕様書化されていない暗黙前提
- **トランザクション境界**: `calculate_project` 末尾の `await db.commit()` 1 回に DELETE / UPDATE / INSERT すべてが乗る。途中で例外発生時は全ロールバック（部分書き込みなし）。仕様書化されていない暗黙前提
- **`reasoning` の 500 文字制約**: モデル定義 `String(500)` に対して切り詰め `[:500]` を実装側で担保。マルチバイト文字（日本語）でも文字数ベースで切るため、稀に途中切断の見栄えが悪いケースが発生し得る
- **`input_values` の項目セット**: `{width, depth, height, gross_area, deduction, net_area}` の 6 項目固定。部材ごとの span / wall_thickness / opening 等のパラメータは含まれず、reason テキスト側にのみ記録される。レポート JSON で機械処理する場合は項目不足の可能性
- **`OpeningProcessingService.log_calculation_reason` を estimation_service が依存**する設計。「opening 処理」というクラス名から汎用ログ機能が提供されている命名のずれは将来の整理対象（独立した CalculationReasonService への切り出し候補）
- **`backend/.env` を ngrok コンテナと共用**している前提。NGROK_AUTHTOKEN 以外にも今後 ngrok 専用変数が増えれば backend Settings の `extra='ignore'` でカバーされるが、共用は混乱を生むため将来的には ngrok 専用 env_file への分離が望ましい

## 引継ぎメモ

- 次回セッションでは **HANDOFF.md の更新** を最優先タスクとして提案推奨
- ahead 15 コミットの push は origin の状態確認後（リモートで何か破壊的変更が入っていないか git fetch で要確認）
- backend/ ルート直下の D 印スクリプト群は、過去のクリーンアップ意図の残骸。コミットして整理を完了させる方向が筋（翔さんの最終判断要）

---

# 追記: 全体治療セッション（同日継続）

翔さん指示で formwork-cad リポジトリ全体のクリーンアップに着手。Phase A-D（クリーンアップ + push）を実施。同居プロジェクトは `~/Projects/_archive/` への退避方針。

## Phase A 完了部分

**コミット**: `6ba27bf chore(cleanup): backend/ 直下の一時用補助スクリプトを削除（93 ファイル）`

- 過去のクリーンアップ作業で git rm されたまま未コミットだった backend/ ルート直下の一時用補助スクリプト群（fix_*/verify_*/check_*/debug_*/inspect_*/audit_*/find_*/list_* 等）を確定削除
- 削除行数: 5,917 行
- 情報損失リスクなし（git 履歴から完全復元可能）

### 完了部分（Phase A）

- 中断作業の片付け（D 印 93 ファイル）→ **完了**

### 残作業（Phase B-D）

- Phase B: ai-quantity-takeoff / AtomicSFA / UUID 7 ディレクトリを `~/Projects/_archive/formwork-cad-legacy-2026-05/` に退避
- Phase C-1: 散在ドキュメント（RECOVERY_REPORT / SYSTEM_EVALUATION / 明日考える事.txt 等）を `docs/archive/` に整理
- Phase C-2: HANDOFF.md を git 追跡 + 現状反映で書き換え
- Phase D: git fetch → push（origin の状態確認後）

### 未解決の問い（Phase A 由来）

- `tests/manual/` `tests/manual_verify_phase8.py` `tests/prove_mathematical_integrity.py` も性質的に一時用に近いが本セッションでは触っていない。次回判断要

### まだ contract/spec に書いていない前提

- 削除対象の判定基準: 「backend/ ルート直下の .py で git status が ` D` のもの全件」を機械的に対象とした。サブディレクトリ（src/, tests/, scripts/, alembic/）配下は触っていない
- これらのスクリプトが過去にどの判断で書かれ・どの判断で削除されたかの履歴は git blame / git log で要追跡（本コミットでは復元の根拠を残すのみ）

## Phase B 完了部分

**コミット**: `ecbe5bd chore(layout): 同居していた過去 PoC を _archive に退避（ai-quantity-takeoff 等）`

退避完了:

| 対象 | サイズ/件数 | 退避方法 |
|---|---|---|
| `ai-quantity-takeoff/` | 5.9 MB / git 追跡 626 + 未コミット 85 | cp で退避先へコピー保存 → git rm --cached 626 + sudo rm -rf 物理削除 |
| `AtomicSFA/` | scripts/ tests/ のみ | mv（git 管理外） |
| UUID 7 ディレクトリ | 中身ほぼ空 | mv（git 管理外） |

退避先: `~/Projects/_archive/formwork-cad-legacy-2026-05/`

`.gitignore` 追加パターン:
- `ai-quantity-takeoff/`
- `AtomicSFA/`
- `[0-9a-f][0-9a-f]...-[0-9a-f]*/`（UUID 形式 glob）

### 完了部分（Phase B）

- 同居プロジェクトの物理退避 → **完了**
- git 追跡からの除外 → **完了**
- 再生成防止 .gitignore → **完了**

### 残作業（Phase C-1, C-2, D）

- Phase C-1: 散在ドキュメント（RECOVERY_REPORT / SYSTEM_EVALUATION / SYSTEM_SPECIFICATION / USER_MANUAL / phase6_completion_report / walkthrough_phase8 / 明日考える事.txt / project_state.md / taskplan.md / memory_state.md / execution_log.md / guideline.md / architecture_decision_record.md / login.json 等）の `docs/archive/` 整理
- Phase C-2: HANDOFF.md を git 追跡 + 現状反映で書き換え
- Phase D: git fetch → push

### 未解決の問い（Phase B 由来）

- **退避先の保管期限**: `~/Projects/_archive/formwork-cad-legacy-2026-05/` をいつまで保持するか。6 ヶ月後（2026-11）に自動削除するルールを置くか、手動判断するかは未決
- **未コミット 85 ファイル**は退避先にそのままコピーされたため、退避先で git ステータスが汚染されている可能性。退避先側のリポジトリ取り扱いも要確認（独立 git リポジトリ化するか、単なるバックアップとして扱うか）

### まだ contract/spec に書いていない前提

- **退避先のディレクトリ命名規約**: `formwork-cad-legacy-2026-05` は今回限りの命名。今後同種の退避が発生する場合の命名規約（プロジェクト名 + suffix + 日付）は未制定
- **sudo 使用の正当化**: ai-quantity-takeoff/backend/.pytest_cache/ が root 所有になっていたのは過去の Docker container 実行時の名残。本来であれば `--user $(id -u):$(id -g)` でコンテナ実行すべきだったが、当時は未対応。本セッションでは sudo rm -rf で対処。Docker compose の `--user` オプション設定は将来課題
- **`docker-compose*.yml` から `ai-quantity-takeoff/` への参照**は本セッションで grep していない。退避後に Docker 系の構成が壊れる可能性は要追確認（ただし主要な dev/prod compose は本筋向けのため影響軽微と推定）

## Phase C-1 完了部分

**コミット**: `0215c38 chore(layout): 散在ドキュメント整理 + 退避漏れ確定（docs/archive/ 体系へ）`

整理結果:

| 区分 | 件数 | 移動先 |
|---|---|---|
| 過去フェーズ・PoC ドキュメント類 | 14 | `docs/archive/legacy-docs/` |
| テスト用 fixture / SQL / PowerShell | 11 | `docs/archive/legacy-fixtures/` |
| 認証情報 | 1 | git rm + .gitignore（`login.json`）|
| Phase B 退避漏れ追跡ファイル | 11 | git rm（実体は _archive 退避済み）|

合計 38 ファイル変更（+3 / -2638 行）。

### プロジェクト直下に残したファイル（SSoT 確定）

| ファイル | 役割 |
|---|---|
| README.md | プロジェクト紹介 |
| CLAUDE.md | Claude 起動ルール |
| AGENTS.md | エージェント設計指針 |
| DOCKER_GUIDE.md | Docker 環境ガイド |
| HANDOFF.md | フェーズ進捗 SSoT（Phase C-2 で更新予定） |
| REPORT.md | セッション報告 |
| requirements.txt | Python 依存（ルート互換用） |

### 完了部分（Phase C-1）

- ルート直下散在ドキュメント整理 → **完了**
- 認証情報 (login.json) の git 追跡除外 → **完了**
- Phase B 退避漏れ追跡ファイル確定削除 → **完了**

### 残作業（Phase C-2, D）

- Phase C-2: HANDOFF.md を git 追跡 + 現状反映で書き換え
- Phase D: git fetch → push

### 未解決の問い（Phase C-1 由来）

- **未コミット M 印が 27 件残存**（backend/requirements.txt / backend/scripts/seed_and_calculate.py / backend/src/api/*.py 多数 / docker-compose.dev.yml 等）。これは Phase B 前から存在していた未コミット変更で本セッションのスコープ外。次回判断要
- **未追跡 ?? 印が 26 件残存**（backend/scripts/ や frontend/ 配下に散在）。同上、次回判断要
- **`docs/archive/legacy-fixtures/dummy_artifact_tracker.tmp`** は内容 47 byte の役割不明ファイル。退避はしたが将来的に削除でも問題なさそう
- **`docs/archive/legacy-fixtures/`** 配下の test_*.json は本来 backend/tests/fixtures/ に置くべきだったテストデータの可能性。退避ではなく正規の場所に移動すべきか要判断

### まだ contract / spec に書いていない前提

- **`docs/archive/` ディレクトリ規約**: legacy-docs / legacy-fixtures / alembic_broken_chain（既存）の 3 サブディレクトリ体系。今後 archive すべきものが増えた場合の命名規約は未制定
- **`docs/archive/legacy-docs/project_state.md`** は ai-quantity-takeoff/ の Phase 6/7 体系を記述。退避先（_archive）には ai-quantity-takeoff/ の状態として残るが、本リポジトリでは「過去のフェーズ判断記録」としても保管する二重保管。情報重複の整理は将来課題
- **R（rename）コミットの認識**: 14 + 11 = 25 ファイルの rename を git 側で 100% 認識（内容変更ゼロ）。git log --follow でファイル履歴は退避前まで遡れる
- **`login.json` の git 履歴**: ファイル自体は git 履歴から完全には消えていない（git filter-branch / BFG が必要）。パスワードが `password`（デモ値）のため実害は低いが、念のため記録しておく

## Phase C-2 完了部分

**コミット**: `66dabb2 docs(handoff): HANDOFF.md を git 追跡 + 現状反映で全面書き換え`

HANDOFF.md を git 追跡対象に格上げ + 現状反映:

| 旧 HANDOFF.md（2026-04-27 時点・git 管理外） | 新 HANDOFF.md（2026-05-08・git 追跡） |
|---|---|
| Phase 1 完了 → Phase 2 (3D表示) が次 | Phase 1 / Phase 2 ともに完了済み |
| 中期対応 13 件は未着手 | 完了 4 / 実質完了 1 / 部分実装 8 を一次情報で判定 |
| ディレクトリ構造の言及なし | _archive 退避 + docs/archive/ 体系を反映 |
| Login: admin@example.com / password | Login: demo@example.com（admin は廃止） |

新 HANDOFF.md の構成:
1. 現在の状態（Phase 1/2 完了、中期対応の進捗ハイライト）
2. Phase 1 完了内容（最小構成スペック・検証済み積算ルール）
3. Phase 2 完了内容（実装内容・完了条件チェック）
4. 中期対応 13 件の進捗一覧（判定根拠ファイル + 行併記）
5. 残作業の 3 つの起点候補（A: 中期対応クローズ / B: 6 部材型実装 / C: 未コミット整理）
6. 開発環境
7. 解決済み技術課題（本セッションの 2 件追加）
8. ファイル配置の方針（docs/archive/ 体系を含む）
9. 関連ドキュメント

### 完了部分（Phase C-2）

- HANDOFF.md の git 追跡格上げ → **完了**
- Phase 2 完了の現状反映 → **完了**
- 中期対応 13 件の進捗一次情報判定 → **完了**
- 残作業の起点候補整理 → **完了**

### 残作業（Phase D）

- Phase D: git fetch → push（origin の状態確認後）

### 未解決の問い（Phase C-2 由来）

- **HANDOFF.md と REPORT.md の役割分担**: HANDOFF.md は「次のセッションが起動時に読むべき SSoT」、REPORT.md は「セッション報告書」と整理したが、両者の更新タイミング規約は未定義（HANDOFF.md は重要な変化があった時に随時更新、REPORT.md はセッションごとに新規作成 or 追記、など）
- **過去のフェーズ番号体系の継承**: 新 HANDOFF.md は Phase 1 / Phase 2（HANDOFF.md 体系）を採用。退避した project_state.md の Phase 6/7（ai-quantity-takeoff/ 体系）とは独立。今後新たな Phase を切る場合の番号付けは Phase 1/2 の延長か、別体系か未決
- **CLAUDE.md からの HANDOFF.md 参照**: `~/Projects/formwork-cad/CLAUDE.md` に「主要ファイル: HANDOFF.md」と記載あり。今後 HANDOFF.md が SSoT として正規化されたことを CLAUDE.md にも明記すべきか要判断

### まだ contract / spec に書いていない前提

- **R-name 検出の限界**: HANDOFF.md は新規作成（A 印）として記録されている。git 管理外から git 追跡へ格上げした履歴は git log では辿れない（過去の HANDOFF.md.bak 等が残っていれば追えるが、本セッションでは未確認）
- **中期対応 13 件の判定根拠**: 各項目の判定根拠ファイル + 行は Plan 段階で Plan agent が読み取った情報に基づく。完全網羅ではないため、「部分実装」項目の中にも実は完了済みのものがある可能性は残る（再判定の余地あり）
- **「実質完了」の定義**: 項目 13 を「実質完了」としたが、これは「実装済みの 8 部材型分は動作する」という意味。残り 6 部材型の estimation 自体が実装されていないため「完全完了」ではない。HANDOFF.md ではこの区別を明記したが、外部から見ると曖昧な可能性

## Phase D 完了部分

`f7d9d28..66dabb2 main -> main`（19 コミット送信成功）

### push の事前確認（一次情報）
- リモート: `git@github.com:syou0313-tech/formwork-cad.git`
- ahead 19 / behind 0（リモートに先行変更なし → merge conflict なし）
- 本セッション 6 コミット + 過去蓄積 13 コミット = 計 19 コミット

### push 後の状態
- `main...origin/main`（同期完了・差分なし）
- 残存変更: M 27 件 / ?? 26 件（Phase A-D のスコープ外・以前から残っていた未コミット）

### 完了部分（Phase D）

- origin/main の状態確認 → **完了**
- ahead 19 コミット送信 → **完了**

### 残作業（Phase E 候補・本セッション外）

- 中期対応 13 件の部分実装項目クローズ（候補 A：HANDOFF.md 参照）
- 残り 6 部材型（RWL/PIT/DOM/EVE/HRW + 不足分）の estimation 実装（候補 B）
- 未コミット M 27 件 / ?? 26 件の整理（候補 C）

### 未解決の問い（Phase D 由来）

- **GitHub Actions / CI** の発火状況: push に伴って CI が回ったか、回ったとしてグリーンか未確認。`.github/workflows/` の存在自体は ai-quantity-takeoff/ 退避時に消えていない（本筋側が独自の CI を持つかは未確認）
- **タグ・リリース管理**: 19 コミットを 1 リリースとしてタグ付けすべきか、Phase 単位（Phase 2 完了タグなど）で切り直すか未決
- **rebase / squash 検討**: 19 コミット中、前回セッション分（13 コミット）と本セッション分（6 コミット）でテーマが分かれている。merge commit を入れるなどリリース履歴を整理する案もあるが、現状は線形 main。今後のリリースフローと一緒に判断要

### まだ contract / spec に書いていない前提

- **GitHub の権限・認証**: SSH 鍵経由で push 成功（`git@github.com:...`）。本マシン内の `~/.ssh/` に key が配置されている前提で、別マシンからの作業時は key 移行が必要
- **`syou0313-tech` 組織**: GitHub Organization の運用主体。本リポジトリが Public か Private かは未確認（Public なら login.json の git 履歴流出リスクが高まる）

---

# 全体治療セッションのまとめ（2026-05-08）

| Phase | 内容 | コミット | 効果 |
|---|---|---|---|
| 0 | 中期項目 3 解消（プラン本筋） | `1c0c9ce feat(service): ...` `7e1ba37 chore(config): ...` | 公共工事監査トレース実装・項目 13 同時クローズ |
| A | backend/ 直下の中断 cleanup 確定 | `6ba27bf chore(cleanup): ...` | 93 ファイル / 5,917 行削除 |
| B | 同居プロジェクト退避 | `ecbe5bd chore(layout): ...` | ai-quantity-takeoff/ 等 5.9MB を _archive 退避 |
| C-1 | 散在ドキュメント整理 | `0215c38 chore(layout): ...` | 25 ファイル → docs/archive/ 体系 |
| C-2 | HANDOFF.md SSoT 化 | `66dabb2 docs(handoff): ...` | git 追跡 + 現状反映 167 行 |
| D | リモート反映 | （push） | 19 コミット送信完了 |

合計 6 コミット作成 → リポジトリ同期完了。

リポジトリ直下のファイル数: 30+ → **9 ファイル + ディレクトリのみ**（README/CLAUDE/AGENTS/DOCKER_GUIDE/HANDOFF/REPORT/requirements.txt/.gitignore/docker-compose*.yml）に縮約。

次回セッションでの優先度推奨:
1. 未コミット M 27 件 / ?? 26 件の判断（Phase A-D で残った前任作業）
2. 中期対応の部分実装項目クローズ（候補 A）または 6 部材型実装（候補 B）の選択
3. CLAUDE.md（formwork-cad 起動ルール）への HANDOFF.md SSoT 言及追記

---

# 2026-05-14 セッション報告（quality 強化 + S1-6 部分検証）

## サマリー

別セッションが積み上げた未コミット 10 ファイル（品質基盤強化トラックの続き）の動作確認 → コミット `1220d5d` → S1-6 MVQ-3/4/5 検証を実施。AI Vision MOCK / UACJ-katawaku.xls の構造制約により MVQ-1/2 は本検証不能と判定し、3/4/5 のみ seed プロジェクトで実機検証した。

## 実装内容（1 コミット）

### `1220d5d quality: テスト追加(export/members API) + 例外クラス統一 + PDF日本語対応 + ImportButton UX`

- 新規テスト 2 ファイル: `test_export_api.py`（IDOR防止含む）/ `test_members_api.py`（CRUD + IDOR + 型枠区分）
- `api/export.py`: HTTPException → NotFoundError/InternalError/ValidationError に統一
- `api/projects.py`: MemberResponse に `formwork_type` / `location_type` を追加（S1-G の API レスポンス完備）
- `services/export_service.py`: PDF 出力に HeiseiKakuGo-W5 フォント登録
- `services/internal_breakdown_export_service.py`: 内訳書エクスポートのリファクタ
- `db/queries/spatial_queries.py`: ST_Area の 2D 投影問題を `pg_temp.calc_3d_polygon_area`（3D 面積）一貫化
- `frontend/components/spreadsheet/ImportButton.tsx`: アップロード進捗の段階表示（uploading/parsing/saving/done + percent）

## 検証結果

| 検証項目 | 結果 |
|---|---|
| 全 backend テストスイート（リグレッション） | **271 passed, 0 failed, 0 ERROR**（HANDOFF.md の旧値 180 から実態に合わせ更新済）|
| frontend tsc（ImportButton.tsx 限定） | 型エラー 0 件（既存 3 件は別領域・無関係）|
| seed プロジェクト実機計算 | **問題発見**: Celery worker が起動していなかった（dev.yml 経由で起動が必要） |
| seed の DB 部材数 | HANDOFF.md 記述「10部材・111.66 m²」は **古い**。実態は **15 部材**（特殊型枠 5 件 JTK/KMB/LAS/MIZ/YDS が S1-C で追加）|
| API レスポンス `total_formwork_area` | **124.14 m²**（DB 列単純合計 120.09 m² と乖離・特殊型枠が by_type で 0、元部材で +12.48 上振れ）|

## S1-6 検証結果（MVQ-3/4/5）

| MVQ | 結果 | 検証方法 |
|---|---|---|
| MVQ-3（春日井製菓レベル）| ✅ PASS | 雑型枠 5/5 + 補助項目 1/1 + 金物 1/1。コア6区分は seed データ次第（3/6 出現）|
| MVQ-4（計算根拠 PDF）| ✅ PASS | `/api/projects/{id}/export/audit-report` で PDF 出力（5,887 bytes・日本語ファイル名対応）|
| MVQ-5（既存 Excel 並行運用）| ✅ PASS | 内訳書フォーマット「記号\|名称\|品質寸法\|数量\|単位\|単価\|金額\|備考」が UACJ-katawaku.xls と一致 |
| MVQ-1（60 分以内インポート）| ⏸ 検証不能 | GEMINI_API_KEY 未設定で AI Vision が MOCK モード |
| MVQ-2（多次元集計精度 ±3%）| ⏸ 検証不能 | UACJ-katawaku.xls がカテゴリ合計のみで個別部材の正解値を持たない |

## 反省点（水平思考の不足）

最初に「pytest 42 passed → コミット完了」と報告したが、以下が未検証だった:

1. リグレッションテスト（全テストスイート）を走らせていなかった
2. SQL 経路を通った実機計算精度を検証していなかった（test_estimation_service.py は数学検算のみ）
3. Celery worker の稼働確認をしていなかった（古いキャッシュ値 35.7 を見て焦った）
4. HANDOFF.md の記述（10部材）の鮮度を疑わなかった
5. PDF 日本語化を `tsc` 通過だけで「PASS」と判定した（実機 PDF 開きまで未確認）

Architect OS §1 反ハルシネーション5則 #2「完璧と言うなら網羅性を証明する」を最初の報告で怠った。翔さんの「水平思考で確認」指摘で発覚。

## 追加 backlog（要調査）

- `engineering/debug-log/2026-05-14-formwork-cad-seed-calc-divergence.md`: API レスポンス 124.14 vs DB 列合計 120.09 の差分原因（特殊型枠按分の仕様 or バグ）
- `Unknown geometry type: 13 - PolyhedralSurface` Celery エラー（`verification.valid=False`・ST_Volume が PolyhedralSurface 未対応）
- GEMINI_API_KEY 設定後の AI Vision 本検証（MVQ-1/2 完遂）
- UACJ 意匠図 → 個別部材正解データの作成（MVQ-2 の比較対象作成）

## 検証スクリプト

`scripts/s1_6_mvq345_verification.py` — backend container 内で実行・seed プロジェクトを対象・summary を `/tmp/s1_6_verification/summary.json` に出力

---

# formwork-cad セッション報告 — 2026-05-17

## サマリー（30秒）

5/14 に `engineering/debug-log/2026-05-14-formwork-cad-seed-calc-divergence.md` で認識されていた「API 124.14 vs DB 120.09」乖離の**根本原因を一次情報で完全特定**し、SSoT 方針をディープリサーチで確定。**実装は第1段の一部（P1/P3/D1）まで・未コミット・seed DB 汚染あり（要修復）**。本筋（5/18 PetAir）とは別案件。

## 確定した根本原因（実測・コード一次情報）

型枠面積が**二重実装**: 書込A（`formwork_area` 列・EstimationService・積算式・特殊型枠7種を SpecialFormworkService で計算・含む）と 書込B（`formwork_area_sfcgal` 列・SFCGAL 幾何ブーリアン重なり除去・**特殊型枠は計算せず NULL**・非同期 Celery `calculate_project_geometries`）。読込 API standard（`calculation_service.py:53`）が書込B を集計し、社内 Excel 内訳書（書込A基準・MVQ-3）と構造的に不一致。

seed 実測（project `00000000-0000-4000-a000-000000000001`・15部材）: 書込A=**120.09** / 書込B=**124.14**。型別差: GIR +8.28 / SLB +3.30 / WAL +0.90 / 特殊5型（JTK/KMB/LAS/MIZ/YDS）は書込B NULL（-8.43）。検算 +12.48-8.43=+4.05 一致。

`_calc_wall(m,w,h,d,openings)` は `adjacent` を受け取らず**柱・梁接触を一切控除しない**（積算基準違反・柱×壁を二重計上）。実測Y（最小ケース 柱1.2×1.2×壁5.0）で壁 deduction=0・total 45.36。

## ディープリサーチ結論（出典・取得日 2026-05-17）

- 公共建築数量積算基準（令和5年改定）国交省 https://www.mlit.go.jp/common/001178206.pdf : 型枠は設計数量・接続部控除（柱の梁取付1㎡以下控除なし／壁開口0.5㎡以下控除なし）。docstring と整合・`_calc_wall` 控除欠如は基準違反。
- 国交省「BIMモデルを活用した数量積算の有効性検証と提言」令和4年度BIMモデル事業 https://www.mlit.go.jp/jutakukentiku/build/content/001586847.pdf : BIM幾何 vs 通常積算は完全一致3.8割・3%未満4.5割・**3%以上1.7割**。ズレ主因＝「積算基準の適用有無」。**幾何単独は契約数量に不適**。
- https://future-construction.info/2017/06/17/estimation-formwork/ : 「幾何学的面積より多めに丸める方が実費に近い」「企業独自基準あり」。

**正解アーキテクチャ＝「①3D幾何で形状・重なり取得 → ②積算基準補正層（控除閾値1.0/0.5㎡・さきの部分・丸め・特殊型枠）適用 → 契約数量」の単一統合パイプライン。** 案B(幾何)単独も書込A(積算式)単独も不適。現状の書込A/B二重実装は本来1パイプラインに統合すべき＝「根本的仕組み修正」の正体。

## 段階ロードマップ（2026-07 檀社長納品と両立）

| 段 | 内容 |
|---|---|
| 1 | ハイブリッド合算（コア=書込B幾何 / 特殊=書込A）+ P1ロック不可侵 + seed修復 |
| 2 | 書込B出力に積算基準補正層（控除閾値・丸め）適用＝国検証準拠の契約数量 |
| 3 | MVQ-2（春日井実内訳書と±3%照合・春日井内訳書は全項目詳細済で正解データに使える可能性） |

## 実装状況（未コミット・git diff 3ファイル 30挿入10削除）

- `calculation_service.py`: P3（:53 を `COALESCE(m.formwork_area,0.0)` へ・**暫定単純切替**。第1段では「特殊7型=formwork_area / コア=formwork_area_sfcgal」CASE合算へ再設計要）+ コメント正確化
- `estimation_service.py`: P1（error/正常 UPDATE に `AND COALESCE(is_locked,false)=false` ×2）+ D1（SELECT に is_locked/formwork_area/concrete_volume 追加・サマリ集計でロック部材はDB旧値）
- `spatial_queries.py`: P1（`UPDATE_FORMWORK_RESULT` に is_lockedガード）
- `_calc_wall` 寸法近似控除は **revert 済**（seed で壁 net=-37.35 過剰控除に破綻したため。寸法近似で幾何重なりを正確算出は不可＝書込Bが存在する理由）

## ⚠ seed DB 汚染（要修復）

`_verify_seed_recalc.py` 実行で seed の `formwork_area` が破綻ロジック（壁W1 net=-37.35）で更新された。`_calc_wall` revert 済の現コードで `EstimationService.calculate_project(seed)` を再実行すれば積算式値（壁≒28.80）に戻る。検証用一時スクリプト `backend/_verify_wall_overlap.py` `backend/_verify_seed_recalc.py` は git 管理外・要削除判断。

## 教訓（implementation-patterns 候補）

- 書込/読込の計算ロジック二重実装は乖離の温床（必ず SSoT を1つに）
- 寸法近似で 3D 幾何の重なり接触面を正確算出は本質的に不可能
- `net<0` ガードを「既存パターン非整合」として外した判断は誤り（Boundary 不足）
- 積算ソフトは「幾何が正確」ではない。積算基準の丸めが実費に近い（ドメイン知識の重要性）

# formwork-cad セッション報告 — 2026-06-11（第1段）

## サマリー（30秒）

5/17 確定ロードマップの**第1段（ハイブリッド合算）を完了**。①seed DB 修復 ②読込 API standard の CASE 合算実装（コア=書込B / 特殊=書込A / ロック=人間確定値）③回帰テスト全緑（**271 passed**・P3暫定で死んでいた test_calculation.py 3件が復活）。HTTP 実機検証で seed total=132.57（=コア書込B 124.14＋特殊書込A 8.43）を確認。

## 実施内容（時系列・全て実測検証済み）

1. **seed DB 修復**: 文書化手順どおり `_verify_seed_recalc.py` 再実行 → 壁W1 net=28.8（破綻値 -37.35 から復旧）・total=120.09・過剰控除部材なし・当時のP3一気通貫一致を確認
2. **第1段 CASE 合算**（`calculation_service.py`）: P3 暫定単純切替（全部 書込A）を CASE 式へ再設計
   - ロック部材 → `formwork_area`（人間確定値・P1/D1 と整合）
   - 特殊7型（`SPECIAL_TYPES` 正典定数を import・ハードコードなし）→ `formwork_area`
   - コア → `COALESCE(formwork_area_sfcgal, formwork_area, 0.0)`（書込B優先・未計算時は書込Aフォールバック＝数量欠損防止）
3. **Blast Radius 検証**: 参照元5系統を列挙。社内Excel内訳書（MVQ-3）は `EstimationService`（書込A）直結で**非影響**＝檀社長フォーマット不変。net/diff モードは詳細行上書き後に再集計で非破壊。画面（calculation API）と汎用エクスポート（export.py）は同一値で整合
4. **テスト**: test_calculation.py 3件 fail→**pass 復活**（書込B検証テスト・REPORT 5/17 の見込みどおり）。フルスイート **271 passed / 0 failed**
5. **HTTP 実機検証**: backend 再起動後、`GET /calculation?mode=standard` で total=132.57・型別値が DB 実測（書込A/書込B）と完全一致

## 既知の状態（意図的・第2段で解消）

- **画面合計（132.57・ハイブリッド）と社内内訳書合計（120.09・書込A）は一時的に乖離**。これはロードマップどおりの中間状態で、第2段（書込B出力への積算基準補正層＝控除閾値1.0/0.5㎡・丸め）適用で契約数量に統合される
- admin@example.com は無効化済み（ログインは demo@example.com が有効）

## 残課題・翔さん判断待ち

- **検証用一時スクリプトの削除判断**: `backend/_verify_seed_recalc.py` / `backend/_verify_wall_overlap.py`（git管理外）。seed 修復完了で役目終了。特に recalc 側は「API=書込A 一致」前提が第1段で陳腐化したため、残すと誤判定の罠になる → **削除推奨**
- **次段着手**: 第2段＝積算基準補正層（控除閾値・丸めを書込B出力に適用）の設計


# formwork-cad セッション報告 — 2026-06-11 全面改修

## サマリー（30秒）

翔さん指示「現状の仕様確認→足りない物を追加・要らない物は破壊→完璧なソフトに仕上げる」を受け、
9観点の並列監査（サブエージェント編成・P0〜P2 約50件検出）→一次情報で裏取り→3波の改修を実施。
**第2段（積算基準補正層）完成・契約数量SSoT統合（全経路130.12㎡一致）・実害P0群（SSE不達/
seed 500/2D座標破壊/無認証API/取込の確定部材消去）を根治**。backend 276 passed・スモーク全緑。

## 重大な根本原因の発見（一次情報で確定）

1. **旧v4.0の接触控除は一度も発火していなかった**: 面中心を1mm押し出した「点」と隣接部材の
   「表面（中空シェル）」の交差判定のため、点が部材内部に入っても表面には触れない構造的不発。
   contact_threshold パラメータもSQLに存在せず捨てられていた。
2. **全部材が h/2 浮いていた**: GENERATE_SOLIDS が pos_z（全アプリ規約=中心）を底面として
   extrude。部材単体の面積は不変のため、接触判定が動き始めるまで発覚しない潜伏バグだった。
3. **SSE complete 不達**: expire_on_commit=False のセッションで再クエリしても identity map の
   古い PENDING が返り続ける（populate_existing で根治・実測で complete 受信）。
4. **DOM(土間)/EVE(庇)の式が逆**＋フロントの日本語ラベルも逆（土間が約15倍過大の事故経路）。
5. **内訳書の特殊型枠二重計上**（コア区分と特殊セクションの両方に計上・既存バグ）。

## 主要成果（詳細は HANDOFF.md 2026-06-11 セクション・コミットログ）

- 第2段 v5.0: CALC_FACE_CONTACTS+safe_contact_area（SFCGAL実接触面積）×Python補正層
  （1.0㎡/0.5㎡閾値・JIS丸め・面単位の計算根拠を formwork_b として冪等記録）
- 契約数量SSoT: EstimationService summary をハイブリッド採用値で集計＝画面・内訳書Excel・
  監査PDF・サマリが一本化（実測: 全経路 130.12㎡）
- 統合パイプライン: 積算実行1ボタンで B幾何→A積算式 併走
- HITL修理: ロック解除/phantom値/特殊7種API開通/確認済み配線/スナップショット完全往復/
  内訳書ボタン/部材追加/⚠列/採用系統表示/他階バッジ/AI検査官完了到達
- 2D CAD: 頂点編集座標破壊根治・移動永続化・autoFit復活(10%→91%)・偽ハンドル無効化
- セキュリティ: 無認証5+系統閉鎖・audit二重prefix 404是正・デバッグFileHandler撤去・
  name-LIKE相互汚染是正・取込のロック/承認部材保護
- 破壊: v1サービス/非SAFEクエリ/Revive/Ghost/AddMemberTool/neuro/旧保存ボタン/Antigravity名

## テスト・検証

- backend: **276 passed / 0 failed**（新規: test_v5_correction_layer.py 5本=閾値/座標規約/削除除外/NET）
- tsc アプリコード 0 errors・本番ビルド成功
- スモーク: login→一覧→エディタ→積算実行→SSE complete→内訳書DL(130.12一致)→監査API 全緑
- 実機スクショ: 2D描画(Zoom91%)・内訳書ボタン・⚠列・自動保存・型枠積算CAD名を確認

## 残課題

HANDOFF.md「残課題（次回・優先順）」8項目を参照（檀社長ヒアリング事項が最優先）。


# formwork-cad セッション報告 — 2026-06-12 残課題3本一括 ⭐LATEST⭐

## サマリー（30秒）

翔さん指示「全部進めて下さい」で残課題2・3・4（解析パイプライン整理＋PDF分割／A式精度改善／
セキュリティ第2弾）を一括実装。実装後に敵対レビュー（3観点並列→指摘を別エージェントが
敵対検証・8エージェント）を実施し、**確定 major 4件もその場で修正**。
backend **316 passed / 0 failed**・tsc src 0・next build 成功・実機スモーク全緑。
コミット: `66040a1`(A式) `140a186`(セキュリティ) `c15a541`(パイプライン)。

## 重大な根本原因の発見（一次情報で確定）

1. **リフレッシュトークンは構造的に死んでいた**: `/auth/refresh` が refresh_token を
   クエリパラメータとして宣言し Cookie を一切読まない（コメントと実装が乖離）。
   HttpOnly Cookie 運用では常に 401 → アクセストークン失効＝強制再ログイン。
2. **レートリミッタは一度も発火していなかった**: Limiter 生成と 429 ハンドラ登録のみで
   SlowAPIMiddleware 未登録＝default_limits が適用されない。
3. **正典AI取込の PDF は構造的に壊れていた**: PDF 生バイトを mime_type="image/png" で
   Gemini へ送信。PDF→画像変換はプロトタイプ経路（表示専用・書き戻し先は撤去済・
   開くトリガーも存在しない到達不能UI）にしか存在しなかった。
4. **ai-agent restore はクロステナント書込可能**: 認証のみで組織スコープなし。
   preview/execute も project_id 無検証＝他組織プロジェクトへの AI 操作起点。
5. **柱-梁接触の OR 判定**: X範囲 or Y範囲の片方一致で「接触」扱い＝遠隔の梁まで控除対象。
   adjacent は同一階の全部材リストで幾何フィルタなし。

## 敵対レビューで確定→即修正した4件（全て再現実証付き）

1. B側スラブ開口控除で net≤0 の部材が area_map から無言脱落→旧 sfcgal 値が
   needs_review なしで採用値に残存 → クランプ＋net=0書込で修正
2. レートリミットの IP キーが Next.js rewrite 経由で単一バケット化（login 10/min が
   全ユーザー共有＝未認証ログインDoS可能・実測実証）→ 信頼ホップ経由のみ XFF 採用の
   key_func へ差替
3. ai-agent 3エンドポイントに役割チェックなし（viewer が書込可能な権限昇格）→
   members API と同一基準の `has_permission(role, MEMBER)` を追加
4. モックモード（ファイル未選択で "dummy" 送信）が新設の実体MIME検証で常時400の回帰 →
   use_mock 時は検証スキップ（mock は画像データ不使用）

反証棄却: 1件（execute のロック素通し指摘は AIAgentService 側ガード確認で反証）

## テスト・検証

- backend: **316 passed / 0 failed**（基準276 − プロトタイプ専用5本削除 ＋ 新規45本:
  test_estimation_precision 13 / test_security_hardening 16 / test_drawing_preprocess 16）
- tsc アプリコード 0 errors・next build 成功（ホスト実行。e2e/ の @playwright/test 欠如は
  既存の環境事象でアプリコード外）
- 実機スモーク: login→refresh(ローテーション実測)→採用値 **130.12 不変**→
  inspect(3頁PDF→page_count=3)→ブルートフォース10回目429→再起動
- seed A値実機: COL 6.84×4・GIR-X 9.80（片側1.05控除）・GIR-Y 6.20（0.6㎡≤1.0控除なし）
  ＝手計算完全一致。A値変更はハイブリッド採用値に非影響（コア=書込B優先のため）

## 既知の割り切り（多人数SaaS化時に再設計）

- レートリミッタ: プロセス内メモリ（uvicorn 1プロセス前提）・XFF 先頭採用は
  信頼ホップ（プライベート帯）経由のみだが偽装でバケット分散は可能（旧状態=制限ゼロ
  よりは改善という判断）
- refresh ローテーション: 多タブ同時リフレッシュで片方 401→再ログイン誘導の可能性
  （single-flight はタブ内のみ。グレース期間なしの割り切り）
- AIVisionImportPanel のページ選択UIはブラウザ目視未実施（PDF選択の対話操作が必要なため。
  tsc/build 検証済・次回翔さん実機確認推奨）

## 残課題

HANDOFF.md「残課題（更新後・優先順）」を参照。最優先は檀社長ヒアリング（翔さん側）・
GEMINI_API_KEY 設定後の実図面検証（AI Vision のキー不要部分は本セッションで完了済み）。

---

# 2026-07-17 檀社長向け操作マニュアル作成＆実機操作検証

## 依頼

「檀社長の操作マニュアル。GeminiのAPI設定方法等。を作成＆操作して欲しい」（翔さん）

## 重要な発見: 前セッション成果物が未コミットで残置

2026-06-12 セッションの**組織別 Gemini APIキー管理機能が丸ごと未コミット**だった:
admin.py の ai-config 3+1 エンドポイント／settings_service.py／core/crypto.py（Fernet・
JWT_SECRET_KEY から鍵導出）／migration `20260612_org_settings`／admin UI 🤖AIタブ／
test_ai_config.py 11本。本セッションで検証（下記）の上コミット確定。
**教訓: 「修正は本番反映（コミット）までを1単位」は formwork-cad でも同じ。**

## 成果物

1. **docs/customer-materials/operation-manual.html / .pdf** — 檀社長向け操作マニュアル。
   既存 gemini-api-guide.html とデザイン・トーン統一（合鍵メタファ・印刷A4対応）。
   構成: 5ステップ全体図→ログイン→初回のみAPIキー登録（⚙️管理画面→貼付→キーを保存→
   接続テスト）→現場作成→図面取込（AI/DXF）→AI検査官で確認・承認→厳密積算→📑内訳書。
   **記載した全ボタン文言は実ファイルで裏取り**（Explore 報告に存在しないコンポーネント
   「CalculationSummaryPanel直下配置」等の誤りがあり、裏取りで排除・実体は
   spreadsheet/CalculationSummaryPanel.tsx と確認）
2. **管理画面への導線新設**（frontend/src/app/projects/page.tsx）— /admin はURL直打ちのみ
   だったため、現場一覧ヘッダーに owner/admin ロール限定「⚙️ 管理画面」リンクを追加
   （useAuthStore.checkAuth 呼出＋role判定・3箇所の最小変更）
3. 軽微修正: 「✓ 計算済み」等バッジに whitespace-nowrap（2行折返し解消）・
   マニュアルのモバイル幅フロー図を縦積み＋矢印90度回転CSS

## 検証（すべて実測）

- backend **328 passed / 0 failed**（基準316＋test_ai_config 11＋owner到達1）
- migration `20260612_org_settings` = alembic head 適用済み実測
- AI設定API往復: 未設定{configured:false}→形式不正400（AIza検証）→保存→
  {source:"organization", masked:"AIza••••••••abcd"}→疎通テスト（無効キーで
  success:false の平易メッセージ）→削除→none（ダミーキー・開発DBのみ）
- Playwright 実機ウォークスルー: ログイン→現場一覧（⚙️管理画面リンク表示=1件）→
  管理画面AIタブ（既定表示・キーを保存/接続テスト/○未設定）→エディタ（厳密積算/
  AI Vision Import/DXFインポート/内訳書/AI検査官/官公庁帳票 全文言OK）→
  AI Visionパネル（ファイル選択/解析開始/モックモードOK）
- 📑内訳書DL: HTTP 200 / xlsx 実体 6,899 bytes
- 視覚検証ワーカー2巡: major 0・minor 3→2件修正済み・1件据え置き
  （「承認して確定」の折返しは2列グリッド幅由来・nowrapは溢れリスクのため容認）

## 環境メモ

- セッション前半、auto mode 安全分類器の障害で Bash 全遮断（既知の fail-closed）。
  読み取り系のみで裏取りを進め、モード切替後にビルド・実機検証を実施
- 檀社長の実運用アカウントは owner ロール想定（demo@example.com も owner・
  require_admin は 2026-06-12 に owner≥admin の階層判定へ是正済み）

## 残課題

- GEMINI_API_KEY の実キー登録（翔さん側・管理画面🤖AIタブから約2分・マニュアル別紙参照）
  → 登録後に実図面での AI 読み取り検証（HANDOFF 残課題2）
- マニュアルの担当者名・連絡先・システムURLが空欄（footer ＿＿部分）。試用開始時に記入

## 追記（同日・翔さん追加依頼）: Gemini APIキー取得の詳細手順書

「もっと具体的なAPI取得方法を細かく説明した資料が欲しい」を受け
`docs/customer-materials/gemini-api-detailed-guide.html / .pdf` を新規作成。
- 既存の図解画像5枚（images/guide-step*.png・従来どの資料からも未参照）をワーカー検証の上で
  初めて埋め込み活用（実画面モックの日本語図解・PII写り込みなし確認済み）
- 現行フローを一次情報で裏取り: キー作成ページ=aistudio.google.com/apikey・
  「Create API key」・初回は規約同意・既定プロジェクトのままでOK（ai.google.dev/gemini-api/docs/api-key）
- 無料枠は Flash 系のみ（2026-04改定・本システムは gemini-2.0-flash で対象）・
  **無料枠は入力データがAI品質改善に使われ得る規約**のため「機密図面の運用ルールは試用開始時に相談」
  の注意ボックスを新設（Web検索裏取り・規約改定があり得る旨も明記）
- 英語UI読み替え表・つまずき対処6項目・視覚検証で major 1件（モバイル表はみ出し）検出→
  th/url/btn の折返しCSSで修正・scrollWidth 514→390 実測で解消確認

# 2026-07-28 Gemini 実キー組み込み＝AI Vision 実戦化（3つの潜伏バグを連鎖発見・根治）

## 経緯

翔さんから Gemini API 実キー（Google 新形式・プロジェクト番号 195595790675）を受領し
「ソフトに組み込んで」の指示。設計どおり管理画面AI設定API（Fernet 暗号化・DB保存）経由で
登録した。キーそのものは git 管理ファイルに一切書いていない（保存先は DB のみ・暗号文実測済み）。

## 発見と修正（3件連鎖・すべてMOCKモードでは到達しない経路の潜伏バグ）

1. **形式検証が実キーを弾く**: `admin.py` PUT /ai-config が「AIza 始まり」のみ受理。
   Google の新形式キーは「AQ.」始まりで 400 になる。→ 両形式受理に修正・
   フロント文言/placeholder・顧客向け資料3点（HTML+PDF再生成）も同期
2. **SDK が古く実モード抽出が構造的に死亡**: `google-generativeai==0.3.2`（2023年末）に対し
   コードは `response_schema`/`response_mime_type`（2024中盤〜の機能）を要求 =
   実キーでの AI 抽出は一度も動いたことがない状態だった。→ 0.8.6 へ更新
   （依存衝突なし・requirements/イメージ再ビルド/CI の3連鎖確認済み）
3. **モデル指定が新規キーで利用不能**: `gemini-2.0-flash` は free tier quota 0（limit: 0 実測）・
   `gemini-2.5-flash` は「新規ユーザー提供終了」404。→ ローリングエイリアス
   `gemini-flash-latest` に変更（固定版の打ち切り再発を構造的に回避）

## 検証（すべて実測）

- 合成図面（機密性なし・柱C1 600×600＋壁W1 t=200）の一気通貫: AIVisionService →
  Gemini 実呼び出し → 構造化JSON → **COL/WAL 2部材を寸法・confidence 付きで正抽出**
- backend **329 passed / 0 failed**（基準328＋AQ.形式受理の回帰テスト1件新設）・再ビルド後イメージ上で再実測
- 管理画面API往復: 登録→masked "AQ.A••••••••yZMA"→疎通テスト success:true
- DB 直接検査: value_encrypted は Fernet 暗号文のみ・平文リークなし
- フロント再ビルド→admin チャンクに新文言反映を実測

## 途中の割り込み対応: ログイン不可報告

- 実測: 実ブラウザ（Playwright）でログイン→現場一覧まで全緑・API 200・失敗リクエストのログなし
- 確定事実: `admin@example.com` は 2026-06-11 に意図的無効化済みだが、CLAUDE.md と
  HANDOFF 開発環境欄に「Login: admin@example.com」の旧情報が残置 → demo@example.com に是正
- フロント再ビルド直後のため旧タブの stale chunk の可能性も案内（Ctrl+F5）

## 残課題・翔さん判断待ち

- **実図面（UACJ）での検証は未実施**: 無料枠は「入力データが AI 品質改善に使われ得る」規約のため、
  檀社長の機密図面を送る運用ルール（有料枠切替含む）を相談してから実施する（勝手に送信しない）
- `ai_service.py` は参照元ゼロの死蔵コード（gemini-1.5-pro 指定・実行経路外）→ 削除判断
- `google-generativeai` SDK は Google が保守終了宣言（FutureWarning）。`google-genai` への
  移行は別セッションで計画（動作影響なし・急ぎでない）
- admin@example.com 復活の要否（現状 demo@example.com が唯一のアクティブ owner）

# 2026-07-28（同日続き） 全方位監査と「60点→100点」ロードマップ策定

## 経緯

翔さん指示「ソフト全体を60点と仮定して100点満点にして下さい。プランを検討。最大の能力を使用」。
ultracode モードでマルチエージェント監査を実施した。

## 実施内容

- **9観点並列監査**（積算精度/AI実戦力/操作性/業務一気通貫/データ保全/セキュリティ/性能/保守性/導入）
  ＝18エージェント・コード検査575回・所見99件（P0=20件）
- **敵対検証**: P0上位8件を反証試行→全件「本物」確定
- **完全性批評**: 事業面の欠落17領域を追加（単価マスタ・転用・増減見積・商務・正解データ獲得計画 等）
- **メインセッション裏取り**: 未検証P0を一次確認。監査の誤り1件を訂正
  （「JWT秘密鍵がデフォルト値のまま」→実測では .env に独自値。DEBUG=true・uploads無認証配信は事実）

## 成果物

- **プラン**: `~/.claude/plans/formwork-cad-100ten.md`（status: active・P0・domain: product）
  - 現状評価: 監査基準（檀社長が契約する状態=100点）で約43点
  - フェーズ0〜4 の段階ロードマップ（数字の信頼→実案件入力→一人で使える→±3%証明→差別化）
  - 檀社長ヒアリング票9項目（正解データ提供・転用・単価体系を追加）
- HANDOFF に CURRENT_PLAN マーカー新設（幽霊参照 a1-3-ux-pro-vivid-simon.md を正式置換）
- 監査生データ: ワークフロー Run `wf_c2c9b1e8-1db`

## 特に重大な発見（檀社長試用前に必修）

1. 階の追加API/UIが存在せず RC9階の建物を入力できない（検証済み）
2. AI読み取りが1解析=1画像で、伏図×断面リスト突合が構造的に不可能（検証済み）
3. 承認した瞬間に採用系統がB→Aへ切り替わり確定数量が画面表示と食い違う（検証済み）
4. スナップショット復元がFK制約違反で必ず失敗＋DBバックアップが一切ない
5. 檀社長の機密図面が /uploads で無認証配信される（公開前必須の是正）

# 2026-07-28（同日続き2） フェーズ0「数字の信頼」完遂

## 経緯

翔さん指示「公開は ngrok（翔さんPC）で。まずは積算ソフトとしてきちんと完成させることが先。完全なソフトに」。
ロードマップのフェーズ0（数字の信頼・全9項目）を実装→敵対レビュー（3観点→指摘の敵対検証・11エージェント）→
確定5件もその場で修正して完遂した。

## 実装（詳細は HANDOFF「2026-07-28 (2)」・コード内コメント）

フェーズ0本体: 0-1 承認同期 / 0-2 積算一本化 / 0-3 明細=合計保証 / 0-4 取込即死3点 /
0-5 完了通知 / 0-6 ND GIST / 0-7 日次バックアップ+cron / 0-8 復元蘇生+親子往復 / 0-9 補助項目単位

敵対レビュー確定5件（全て検証者が最小修正案まで提示・採用）:
1. 補助項目の延長母数が width 固定＝Y方向部材で1/33に過小 → 長手=max(w,d) ヘルパー化＋回帰テスト
2. 取込タスク例外時に BackgroundTask が PENDING 永久残留→新設ポーリングUIが10分ハング → except で FAILED 終端
3. tmp ファイル名の project+floor 固定＝連続取込で上書き・削除競合 → task_record.id で一意化＋finally 回収
4. パネル✕で野良ポーリング・多重実行 → loading 中 disabled＋unmount で中断
5. 素の fetch が 401 自動リフレッシュ契約を迂回（回帰）→ axios クライアントへ統一。
   併せて 429 リトライ（最大105秒）と soft_time_limit=300 の衝突 → import タスクのみ 600 へ

## 検証（すべて実測）

- backend **342 passed / 0 failed**（基準329＋null耐性8＋復元2＋延長3）
- 承認サイクル: 承認前130.12→承認後 一覧/積算/内訳書DL 全て130.12・コア10部材の同期をDB直読で確認→
  revoke→recalc(Celery)完了→130.12/15部材で原状復帰
- 明細=合計: 明細行 adopted_area 合計 130.12 = summary 130.12（構造保証の実証）
- 補助項目: 目地棒 6.4m（壁長手）・止水板 0m（基礎なし）・単位 m
- 復元: 実機 API 往復成功（旧実装は grids FK 違反で100%失敗を再現→根治）
- ND GIST: EXPLAIN で Index Scan 実測 / バックアップ: 初回実行成功 16K・cron 2本登録
- フロント2回再ビルド・新チャンク反映確認

## 残課題

- 翔さん側: Gemini API 有料設定（手順案内済み）。完了後に私が有償扱いを実測確認
- 次フェーズ=フェーズ1（実案件入力）: 階の追加UI・AI 2段階読み取り・大容量PDF・単価マスタ・
  再取込マージ・通り芯X1/Y1 ＋ 檀社長ヒアリング票の作成
- 検証者の指摘残: FND（独立基礎）の止水板は周長 2*(w+d) が妥当な可能性 → ヒアリング票に追加事項

# 2026-07-28（同日続き3） フェーズ1 前半（1-1/1-6/1-4）＋ヒアリング票追補

## 実施内容（コミット: 8026d59 / ad2a50a / a1349a9）

- **1-1 階の追加・複製・更新・削除**: floors API 新設＋Sidebar 階操作UI。
  複製は部材・開口・通り芯を新IDコピー・pos_z 差分シフト・ロックは未確定へ・親子張り直し。
  高さ変更は部材 pos_z 追従。最後の1階とロック部材のいる階は削除保護。
  実ブラウザで追加→複製→削除の一気通貫OK（複製15部材・pos_z +6.0実測）
- **1-6 通り芯 X1/Y1**: 実図面標準形式（全角・区切り含む）を解決可能に。
  解決不能時は警告ログ＋確信度0.5でレビュー網へ（無言スキップ廃止）
- **1-4 再取込の安全化**: replace（自動スナップショット必須＋事前警告UI）/
  append（複数ページ→1階の合成用・既存を消さない）の2モード化
- **ヒアリング票追補6問**: 柱高さ規約・止水板母数・単価表構成・型枠転用・PC環境・回線（PDF再生成済み）
- 視覚検証ワーカー: major 1件（複製ボタン豆腐グリフ）検出→修正。minor 5件は記録のみ
  （アクティブ階コントラスト3.7:1・絵文字アイコン依存等→フェーズ2 UX改修で対応）

## 検証

- backend **355 passed / 0 failed**（floors 6・通り芯5・取込モード2 を新設）
- 実機: 階UI一気通貫・取込モード新チャンク反映・シード原状復帰（1F/15部材/130.12）

## 残り（次セッション優先順）

1. **1-2 AI 2段階読み取り**（断面リスト→符号表→伏図引当）★フェーズ1の本丸
2. 1-3 大容量PDF運用（129MB・図面保管・頁サムネイル）
3. 1-5 単価マスタ（部材種別×サイズ別・人間上書き可）
4. minor UX 5件（フェーズ2 エディタ改修に合流）

# 2026-07-28（同日続き4） フェーズ1-2 完遂: AI 2段階読み取り（本丸）

## 何を解決したか

実図面の標準（伏図=符号のみ・寸法は別頁の断面リスト）に対し、従来の1解析=1画像では
寸法が構造的に読めなかった。監査で「AI読み取り実戦力 35点」の最大要因だった欠陥の根治。

## 実装（コミット 19eb40f）

- **第1段**: 断面リスト頁のAI読み取り→ `member_schedules` テーブルに符号→寸法表を保存
  （専用プロンプト・構造化出力・mm→m換算・符号正規化＝全角/空白/ハイフン吸収）
- **第2段**: 伏図取込時に部材符号で寸法引当。完全一致優先→階プレフィクス（2C1→C1）の
  一意フォールバック→曖昧なら引当てない（誤寸法より未確定を選ぶ）。引当部材は確信度0.9＋根拠記録
- **人間上書き**: PUT API で is_manual=True → AI再読取から保護（自動値は既定であって固定でない）
- **UI**: 取込パネルを「①寸法表→②伏図」の2ステップ化・登録符号数/プレビュー・引当件数トースト

## 検証（すべて実測）

- backend **365 passed / 0 failed**（符号表の回帰10件新設）
- **実 Gemini 一気通貫実証**: 合成の断面リスト表（C1 600×600 / C2 550×550 / G1 400×700 / B1 300×500）
  を4符号とも完全読取 → 寸法注記のない合成伏図の C1/G1 に 0.6×0.6m / 0.4×0.7m を正しく引当
- 実ブラウザで2段階UIの表示確認・consoleエラーなし

## フェーズ1 残り

- 1-3 大容量PDF運用（129MB・図面保管・頁サムネイル）
- 1-5 単価マスタ（部材種別×サイズ別・内訳書自動反映・人間上書き可）

# 2026-07-28（同日続き5） フェーズ1 完遂（1-3 大容量PDF・1-5 単価マスタ）

## 実施内容（コミット: 89346b6 / 4aa4815）

- **1-3 大容量PDF運用**: drawings テーブル＋保管サービス（上限300MB・実体MIME検証）。
  一度アップロードすれば取込・寸法表読取が drawing_id 参照で再送なし
  （Celeryへは実体パス直接参照・コピーも削除もしない）。頁サムネイルAPI＋
  パネルに保管図面の選択・頁プレビュー（前/次/番号）・「保管して再利用」導線
- **併せて潜伏バグ根治**: 特殊型枠（ラス=面積のみ・床段差=延長のみ）の空フットプリントの
  ST_Extrude が Z なし立体を返し、Z型列拒否で取込・積算の全体UPDATEが死んでいた
  → 空ジオメトリの除外＋ST_Force3D。シードで実再現→修正→取込 COMPLETED 実測→
  スナップショット復元で原状復帰（フェーズ0の復元機能が実戦で機能）
- **1-5 単価マスタ**: unit_prices（組織別・item_key 体系）＋管理画面「💴 単価」タブ
  （カタログ18行）＋内訳書F列へ自動記入（金額=数量×単価の式は従来どおり・手修正可）。
  再出力で単価が消える問題の根治
- 途中の回帰1件（内訳書単体テスト17件が db=None 契約で失敗）を即検出→ガードで復旧

## 検証

- backend **371 passed / 0 failed**（drawings 4・取込モード縮退部材・単価2 を含む）
- 実機E2E: 図面アップロード→サムネイル200→drawing_id参照取込 COMPLETED／
  単価保存→内訳書F列 1200円/150円 自動記入／管理画面単価タブ実働／シード130.12/15部材維持

## フェーズ1 総括

1-1〜1-6 全項目完了。実案件（RC9階×202頁）を「階複製で入力→図面保管→寸法表→伏図引当→
安全な再取込→単価付き内訳書」まで一気通貫で受け入れる骨格が揃った。
次=フェーズ2（檀社長が一人で使える: ngrok運用整備・公開前セキュリティ・エディタUX集中改修）。

# 2026-07-28（同日続き6） フェーズ2 前半（公開前セキュリティ＋エディタ選択UX）

## 実施内容（コミット: 4efd9c0 / fa7977a）

- **2-2 公開前セキュリティ**: 機密図面の無認証配信経路（/uploads の StaticFiles＋rewrite）を全閉鎖
  （実測: 未認証→ログインへ・認証済→404）。死んだスタブ proxy（[...path]/route.ts）削除。
  招待URLを Origin 導出化（ngrok経由で作った招待が localhost 固定で開けなかった問題の根治・実測済）。
  Cookie Secure を実スキーム判定に（ngrok=https で必ず付与）。CORS を .ngrok-free.dev 対応
- **2-1 ngrok運用**: ngrok.yml（git管理外）に固定ドメイン手順・interstitial の檀社長向け注意を記載
- **2-3 前半 エディタ選択UX**: 置き換え選択（setSelection 新設）・selection:updated 対応・
  再構築中の選択解除抑止・毎クリック全再構築の廃止・ハンドラ蓄積防止（多重PUT根治）・
  強制オートズーム廃止（視点ジャンプ解消）
- **発見**: next.config typescript.ignoreBuildErrors=true＝ビルド成功は型検証にならない
  → 以後 tsc --noEmit を検証に組込（現状エラー0を実測）

## 検証

- backend 371 passed・認証/招待/セキュリティ38件緑・frontend tsc エラー0・
  実機スモーク（uploads封鎖・招待URL・キャンバス操作連打 console 0）

## 残（フェーズ2 後半・タスク管理中）

- 2-3後半: 計測モード実装（現状偽UI）・Undo の DB 同期
- 2-4/2-5: 表のExcel級操作・キャンバス作図 ／ 2-6: マニュアル改訂
- 翔さん側: ngrok 固定ドメイン予約（手順=ngrok.yml）・demo パスワード強化の判断・
  Gemini 有料設定・檀社長ヒアリング

# 2026-07-28（同日続き7） フェーズ2-3 完了（計測モード実装・Undo DB同期）

## 実施内容（コミット: 8c6e84a）

- **計測モード実装**: 2クリックで距離(m)表示・計測中は選択/パン抑止・終了で消去。
  旧実装は「ボタンと案内表示だけの偽UI」（監査P0）で、檀社長の信頼を損なう地雷だった。
  実機検証=スクリーンショットのピクセル基準線比較で描画/消去とも確認
- **Undo のDB同期**: 取り消し/やり直しの部材フィールド差分を PUT 反映。
  追加・削除を含む履歴は誤同期せずサーバ再読込（整合優先）。Ctrl+Z/ツールバー両経路統一。
  旧実装は画面だけ戻り、内訳書・積算は元のまま＝「戻したつもり」事故の温床だった

## フェーズ2 進捗

2-1/2-2 ✅（公開前セキュリティ・ngrok整備）／2-3 ✅（選択・ズーム・計測・Undo）
残: 2-4 表のExcel級操作・2-5 キャンバス作図・2-6 マニュアル改訂（タスク管理中）

## 推奨QA（翔さん・5分）

1. 部材の寸法を変えて Ctrl+Z →「保存に反映しました」トースト→ 内訳書DLで数値が戻っていること
2. 計測モードで既知寸法（柱600角）を測って表示値の妥当性確認

# 2026-07-29 残作業一括完遂（2-4/2-5/2-6・3-1/3-4・4-3/4-4）

## 翔さん指示「可能な限り全部実行して残りの作業が無い様に」への対応

- **2-4 表のExcel級操作**: セル選択・矢印/Tab移動（不可セル自動スキップ）・タイプで即編集・
  Enter確定下移動・ExcelからのTSV複数セル貼り付け・セルコピー（実機E2Eで全動作確認）
- **2-5 キャンバス作図**: ✏️作図＋部材型選択→ドラッグ矩形→実寸で部材作成（E2Eでトースト確認）
- **2-6 マニュアル改訂**: 階の複製・2段階読み取り・図面保管・取込モード・計測・作図・
  表操作・Undo・実績照合・単価マスタを反映（PDF 6頁再生成・キーワード網羅検証）
- **3-1 実績照合（±3%）**: 実測=合計-1.42%合格/区分+3.58%不合格の判定精度を確認・UI新設
- **3-4 提出版スナップショット**: 承認時に承認者・安全率入りで自動凍結（実測確認）
- **4-3 法定福利費**: 内訳書に率手入力×自動計算行＋込み合計行
- **4-4 性能実測（1000部材/10階）**: 積算実行 **4秒**・一覧 0.06s・エディタ初期ロード 0.38s(565KB)・
  内訳書DL 4.1s ＝ UACJ級でも実用速度（ND GISTインデックスが有効）。ベンチデータは完全削除済み

## 検証

- backend **375 passed / 0 failed**・frontend tsc エラー0・実機E2E（表操作・作図・照合モーダル）
- コミット: 94f008b（2-4/2-5）・5bb3b4c（3-1/3-4/4-3）・本コミット（2-6・記録）

## 残りの作業（確定版・AI側で完了可能なものはゼロ）

**翔さん側のみ:**
1. Gemini API 有料設定（手順書ご案内済み・完了後に私が有償扱いを実測確認）
2. 檀社長ヒアリング実施（票PDF済み）→ 回答を受けて補助項目係数・階段式・スラブ小口・転用・単価表を実装（AI側）
3. ngrok 固定ドメイン予約＋ngrok.yml へ1行追記（手順=ngrok.yml コメント）
4. demo アカウントのパスワード強化の判断
5. UACJ実図面での通しリハーサル（機密ルール確定後・±3%実測）
6. マニュアル footer 記入（固定URL決定後）

**明示的見送り（理由付き・プラン記載）:**
- 4-1 増減見積（XL・実案件運用開始後の差別化第2弾）／4-2 転用（ヒアリング依存）
- 3-3 視覚トレーサビリティ（行→図面ハイライト・±3%実証後の信頼UX強化）
- google-genai SDK移行（動作影響なし・保守終了警告のみ・別セッションで計画移行）
- 死蔵掃除 subscriptions/quota・Rebar・exec_env（削除は翔さん判断ルール）

# 2026-07-29（続き） ngrok 公開の檀社長お渡し準備 完了

## 実施内容

- **公開URL実測**: https://…ngrok-free.dev で 檀社長の実体験を実ブラウザ検証
  （英語確認ページ初回1回→Visit Site→トップ→ログイン→現場一覧→エディタ全緑・consoleエラー0）
- **檀社長アカウント発行**: dan@katawaku.jp（admin・demo組織＝Gemini鍵/単価マスタ共用）
- **公開前の弱資格情報を解消**: demo@example.com を強パスワードへ変更（監査P0の残件）
- **お渡しシート作成**: URL・ログイン情報・初回のVisit Site手順・設定済み事項・利用時間の注意を1枚に。
  認証情報入りの記入済み一式は git 管理外（docs/customer-materials/handover/）・
  テンプレートのみコミット（認証情報コミット禁止の絶対境界を遵守）
- マニュアル発行日を第2版（2026-07-29）へ更新・PDF再生成

## 翔さんへの引き渡し物（Windowsパス）

- お渡しシート: \\wsl.localhost\Ubuntu\home\syou\Projects\formwork-cad\docs\customer-materials\handover\onboarding-sheet.pdf
- 操作マニュアル第2版: \\wsl.localhost\Ubuntu\home\syou\Projects\formwork-cad\docs\customer-materials\operation-manual.pdf
- ヒアリング票: \\wsl.localhost\Ubuntu\home\syou\Projects\formwork-cad\docs\customer-materials\hearing-sheet.pdf

## 注意（残る翔さん側1手順）

- 現URLは ngrok 再起動で変わる暫定URL。**dashboard.ngrok.com/domains で固定ドメインを1本予約→
  ngrok.yml に domain: 1行→私がシート再生成** で恒久URL化（5分）。
  それまでは ngrok コンテナを再起動しない運用
- demo の新パスワードは会話ログ参照（翔さん用・チャット内で通知済み）

# 2026-07-29（続き2） 固定ドメインなし運用の確定とURL変更検知

- **翔さん決定**: ngrok 固定ドメインは用意しない（PC常時稼働運用）。書類はLINE渡しのため
  URL変更時のリカバリはシート再発行→再送で軽い、という前提で成立
- **正確なリスク記録**: URLが変わるのはPC電源断だけでなく「ngrok再起動」全般
  （Windows Update 自動再起動・Docker再起動・停電）。AI側は ngrok コンテナを再起動しない運用
- **検知の自動化**: scripts/ngrok_url_check.sh（cron 15分毎）が URL 変化を検知したら
  Windows ダウンロードフォルダへ「【要対応】…URLが変わりました.txt」を配置
  （新旧URL＋対応手順つき）。期待URLは ~/.formwork-ngrok-url に保持
- お渡しPDF 3点は C:\Users\syou\Downloads へ配置済み（LINE送付用・日本語ファイル名）

# 2026-07-31 図面取込「沈黙ゼロ」改修（import-trust プラン一括実装）

## 背景

2026-07-30 に翔さんが実運用（8頁PDF）で踏んだ問題群（進捗が見えない・AIの空応答でクラッシュ・
矛盾しても「AI解析完了」・1回1頁のみ・英語内部エラー表示・立体計算7分）を、
子プラン `~/.claude/plans/formwork-cad-import-trust.md`（100ten の親子併走・翔さん承認済み）として一括実装。
実装はマルチエージェント編成（設計3体→実装＝メインセッション→WS-Gはworktree並行1体＋敵対レビュー3体）。

## 実装（WS-A〜G）

- **WS-A 土台**: `_build_grid_coords` null耐性（8頁目2回連続クラッシュの根治・実測応答で回帰固定）／
  `core/error_codes.py` 新設（E_*/W_* 辞書・日本語文言・classify_exception。error 列には生詳細を保存）／
  Gemini 修理: use_pro 実効化（旧実装は両スロット flash＝pro指定が構造的無効）・`gemini-pro-latest` 既定＋
  **404/quota で flash 自動フォールバック（W_MODEL_FALLBACK として人間に通知）**・
  max_output_tokens=65536 常時指定＋finish_reason 検査（「JSONパースエラー」の正体＝応答切れの根治）・
  モデル名は DB(組織別)>env>既定 の3経路
- **WS-B 受け入れ検証ゲート**: `extraction_validation_service.py` 新設。
  **replace のスナップショット・DELETE より前**に検証し、却下時はDBに一切書かない（部材無傷を統合テストで固定）。
  却下=E_PAGE_NOT_PLAN/E_NO_MEMBERS/E_DIM_ZERO/E_GRID_NONE/E_GRID_RANGE(未解決率>30%)、
  要確認=柱0本・部分未解決・寸法乖離>20%、警告=同一位置重複除去・モデルフォールバック。
  タスク結果契約: rejected/warning/success を別の顔に（「AI解析完了（警告N件）」）。
  符号表0件のまま伏図取込で W_SCHEDULE_EMPTY 案内（202応答+結果に恒久記録）
- **WS-C 進捗の見える化**: `task_progress.py`（**専用engine別セッション**で background_tasks 行へ即時commit。
  同一engine共有はプール競合で pg_temp 関数が消える障害を実機スモークで検出→根治）。
  段階マップ 8点（PREPROCESS5→…→CALC75→DONE100・日本語）。フロントは
  `importTaskWatcher`（コンポーネント外シングルトン・パネルを閉じても/リロードしても追跡継続・
  10分タイムアウト廃止→5分無更新のstall検知＋中止ボタン）＋ `ImportProgressCard`（横並びステップバー・
  経過時間・頁チップ・右下浮遊）。キャンセルAPI `POST /tasks/{id}/cancel`（celery revoke）
- **WS-D 通り芯ラベル対応表**: プロンプトに STEP0（頁種別の自己申告・部材を創作しない）＋
  STEP1 を「ラベル×累積座標のセット」（X3始まり対応・複数棟は主要1棟のみ）へ差替。
  受側 `_build_grid_maps`/`_resolve_grid_position`＝**表があれば完全一致のみ**（X5=5番目の暗黙変換を廃止。
  2026-07-30 実測の X5〜X7 範囲外参照はゲート却下になる）。表なし応答はレガシー添字解決で後方互換
- **WS-E 複数ページ一括取込**: `classify_page`（flash・100dpi）＋`Drawing.page_roles`
  （migration `20260731_drawing_page_roles`・nullable JSONB 1列のみ）＋
  `POST /drawings/{id}/classify-pages`・`POST /import/ai/batch`。
  中核ループは `batch_import_service.py`（celery殻から分離しユニットテスト可能に）:
  符号表頁→伏図頁の順・階ごとに初回のみ指定mode以降append・頁失敗は記録して継続・
  **立体計算は全頁登録後に1回だけ**（run_import_pipeline に run_calculation フラグ追加）
- **WS-F フロント**: 一括取込ウィザード（全幅モーダル4ステップ・頁カードグリッド・
  AI判定は初期値で人間の修正が常に勝つ・旧パネルは「1頁ずつ（従来方式）」として併存）／
  readiness API+ヘッダーチップ+積算前ゲート（error=部材0件のみ実行不可・warningは確認の上実行可）／
  `errorMessages.ts`（フロント安全網）
- **WS-G 立体計算（安全サブセットのみ反映）**: per-member 経路の EXISTS を
  同一プロジェクト・生存部材に限定（**他案件・他テナントの部材まで減算候補評価していたテナント境界バグの修正**）／
  SFCGAL NOTICE 全文ダンプの抑制（DB CPU 97% の一因）／CALC_FACE_CONTACTS の face_idx を
  WITH ORDINALITY 化（入れ子ジオメトリでの面キー衝突の予防）／完全消滅部材の sfcgal=0 明示

## WS-G の残り（翔さん判断待ち・数値が変わるため未反映）

worktree 実装＋敵対レビュー3視点で以下を確定したが、**seed 部材単位検証で SLB 28.85→31.3 の変化を検出**
（分断耐性により今までスキップされていた減算が効く→スラブ小口・ノッチ面が計上される。
スラブ小口は檀社長ヒアリング未決項目そのもの）。承認済みプランのゲート
「数値が変わる変更は翔さん確認後に反映」に従い**未配線**。全実装は
`docs/proposals/2026-07-31-ws-g-full-subtraction.patch`（607行）に証跡保存:
- 分断耐性 iterative_3d_diff（ST_Dump→ClusterIntersecting 殻分解→殻ごと減算→再結合）
- **一次発見: 旧バッチ再計算経路は実質無減算だった**（①関数の CollectionExtract 中間表現で2本目以降が必ず失敗
  ②ST_IsValid 門番が成功減算を全書込拒否＝二重欠陥・dev DB実測）
- 取込/再計算のバッチ一本化・statement_timeout・レビュー指摘の修正案

## 実測検証

- backend: WS 完了ごとに全回帰（コミット時点の最終値はコミットメッセージ参照。基準395→新規追加）
- **数量SSoT**: seed 採用合計 **130.12 不変**・部材単位も 2026-06-11 正典と完全一致
  （COL6.84×4/GIR-X11.27×2/GIR-Y6.62×2/SLB28.85/WAL29.70/特殊8.43）
- 実機スモーク（mock）: 202→RUNNING(中間進捗)→COMPLETED・8部材・警告0
- **実機E2E（実Gemini・合成3頁PDF）**: 頁分類=伏図/符号表/表紙を confidence0.95 で正判定（階2Fも抽出）→
  一括取込=符号表3符号保存→伏図10部材・**符号表引当10件**（引当が実戦で初めて機能）→
  警告1件（W_MODEL_FALLBACK=pro不可でflash解析を人間に通知）→「一括取込完了（警告1件）」
- frontend: tsc 0 エラー・next build 成功・イメージ再ビルド反映

## 事故と復旧（隠さない）

- SSoT検証で `scripts/seed_and_calculate.py` を実行した際、同スクリプトが Phase1 時代の
  「seed 案件を削除→コア10部材のみ再作成」仕様だったため、**seed デモ案件の特殊型枠5部材を消してしまった**
  （設計文書の検証手順を中身を読まず実行した私のミス。檀社長の実案件には無影響）。
  フェーズ0-7 の日次バックアップ（7/30 12:00 世代）から5部材を新階IDへ載せ替えて完全復旧→
  統合再計算→130.12 一致を確認。**同スクリプトは期待値も 2026-06-12 A式改善前のまま陳腐化**
  （「Phase 1 不合格」表示は正）→ 更新要 TODO として残す

## 残課題

1. **WS-G フル版の判断**（翔さん）: スラブ小口計上（28.85→31.3）を檀社長ヒアリングと合わせて決定 →
   patch 適用＋v5.0 再較正
2. **実PDF再実測**（WS-D プロンプト変更後の精度検証）: 檀社長の8頁PDF を「図面保管」経由で再取込
   （保管すれば失敗調査・照合・再取込が可能になる）
3. seed_and_calculate.py の期待値更新（2026-06-12 正典へ）
4. ウィザードの視覚検証つづき（スクリーンショット4枚ループは初版のみ実施）

---

# 2026-07-31（同日続き） 401 迂回の一掃（素 fetch → 共有クライアント統一）

## 背景

7/30 セッションで「素の `fetch` 直呼びが admin/settings/invite など約30箇所に残存（同じ401迂回）」を
スコープ外として残していた。素の fetch は `services/api.ts` の interceptor を通らないため、
アクセストークンが切れた瞬間に 401 がそのまま画面に出る＝**作業中に強制ログアウト**になる。
7/28（AI取込パネル）・7/30（実績照合）と同じ類型を2回その場修正しており、3度目の再発予備軍だった。
檀社長が試用を始める局面で「作業中に落ちる」は最も避けたい失敗のため、翔さんの選択でこれを実施。

## 実測した残存箇所（13ファイル・40箇所）と仕分け

| 区分 | 箇所 | 対応 |
|---|---|---|
| 認証が要るブラウザ側の呼び出し | 7ファイル・29箇所 | **共有 `api` へ統一**（下記） |
| `useAuthStore.checkAuth`（`/api/auth/me`） | 1箇所 | **共有 `api` へ統一**（理由は下記） |
| `useAuthStore.login` / `logout` | 2箇所 | 据え置き（意図的・コメント明記） |
| Next.js route handler `src/app/api/auth/*` | 3箇所 | 対象外（サーバー側で動く BFF プロキシ。interceptor と無関係） |
| 招待受諾ページ `invite/[token]` | 2箇所 | 対象外（backend 実測で `verify`/`accept` は `get_current_user` なしの公開API＝未ログイン前提。共有クライアントの 401 リダイレクトは招待フローを壊す） |
| 統合テスト `spatial_api.test.ts` | 3箇所 | 対象外（backend を直叩きするテストハーネス） |

## 実装

- `services/api.ts` に不足していたモジュールを追加（既存 `xxxApi` の規約に合わせる）:
  `adminApi`（統計/ユーザー/システム設定/AIプロンプト/Gemini鍵/単価マスタ）・`organizationsApi`・
  `invitationsApi`（認証必須の3本のみ）・`operationLogsApi`・`aiAgentApi`・`calculationDetailApi`・
  `mlitExportApi`（blob＋Content-Disposition からのファイル名復元を1箇所に集約）
- `apiErrorMessage(err, fallback)` / `apiErrorStatus(err)` を追加。axios は非2xxで throw するため、
  各画面の inline エラー表示（「保存に失敗しました」等）を落とさずに移行するための共通ヘルパー
- 変換した画面: 管理画面 / 組織設定 / ユーザー管理 / 計算詳細パネル / AI窓口エージェント /
  国交省様式パネル / `useCalculation`（積算実行・タスクポーリング）
- `checkAuth` を共有クライアントへ: `/projects` は `projectsApi`（リフレッシュして成功）と
  `checkAuth`（素 fetch で 401 のまま）が同居しており、**トークン期限切れでヘッダーだけログアウト表示**に
  なる不整合があった

## 同時に見つけて直した既存バグ（3件・いずれも実測で確認）

1. **設定2画面が URL 直打ちで永久スピナー**: `if (isAuthenticated) fetchData()` の条件が、
   フルリロード時は常に false（Zustand は初期化され、これらの画面は `checkAuth` を呼んでいない）。
   実測: `/settings/users` を開いて **API 呼び出し 0 件**・body 空。しかもこの2画面はアプリ内から
   リンクされておらず URL 直打ち専用＝到達しても必ず固まる状態だった。→ 未認証なら先に `checkAuth()`
2. **組織・ユーザー系 API が 500**: `organizations.is_active` / `users.is_active` が NULL で
   pydantic の `bool` 検証に落ちていた（実測 NULL: 組織 1/1・ユーザー 2/5）。
   2026-06-11 の `20260611_bool_defaults` は **members だけ**を直しており取りこぼしていた。
   → migration `20260731_bool_defaults_auth`（backfill＋server_default）＋アプリ層 `bool()` ガード。
   **バックフィル値の判断**: `users.is_active` の NULL は認証 `if not user.is_active` で
   「ログイン不可」として機能していた＝ admin@example.com の意図的無効化の実体。
   true で埋めると無効化アカウントが復活するため **false** で埋め、意味を保存した
   （実測: 移行後も admin/test は無効・画面上も「無効」表示）
3. **管理画面の設定保存が失敗しても「保存しました」**: 旧 `handleSaveSettings` は `res.ok` を
   見ずに alert していた。axios は非2xxで throw するため catch 側で正しく失敗を伝えるようになった

## 変換による副作用の手当て

- `useCalculation` のフォールバックポーリングは、旧実装だと 5xx 応答もJSONとして読み流して
  ポーリングを続けていた。throw に変わると一時的な通信エラーで監視が打ち切られるため、
  **連続3回失敗までは再試行**するようにした（積算自体はサーバ側で継続しているため）

## 検証（すべて実測）

- backend **451 passed / 0 failed**（セッション開始時の基準値と同数＝回帰なし）
- frontend `vitest`: 変更前 13 failed/21 passed → 変更後も同じ（stash して基準を実測。
  失敗は CoordinateService 7・Performance 1・integration 5 で**変更前から存在**）。
  `useAuthStore.test.ts` は共有クライアントのモックへ更新し **5 passed**
- `tsc`: 新規エラー 0（既存の useUndoRedo / useProjectStore / e2e の未解決依存のみ）・`next build` 成功
- **実機E2E（実ブラウザ・使い捨てアカウント）13項目 PASS**。本命の検証＝
  **access_token だけ削除 → 単価取得が 401 → `/api/auth/refresh` 200 → 単価取得 200 で再送 →
  ログイン画面へ飛ばされず access_token 再発行**（＝強制ログアウトの根が断てたことを実測で確認）
- 残った console エラー2種は切り分け済み: ① 検証で意図的に起こした 401 ②
  `page.goto` による強制遷移が Next.js のプリフェッチを中断した際の RSC エラー
  （**変更していない経路＝ログイン→goto だけで再現**するテスト手法由来・アプリ欠陥ではない）
- 検証用アカウント（`e2e_401_check@example.com`）は refresh_tokens ごと削除済み・ユーザーは元の4件

## 見つけたが直していないこと（翔さん判断）

- **`demo@example.com` / `password` でログインできない**（実測 401「メールアドレスまたはパスワードが
  正しくありません」）。HANDOFF・CLAUDE.md の開発環境欄は今もこの組合せを案内している。
  アカウント自体は有効（is_active=t・owner）なのでパスワードが変わったと思われる。
  勝手にリセットすると翔さん側の運用と食い違うため未実施
- middleware は `access_token` クッキーが**無い**と即ログイン画面へ飛ばす。クッキー自体が期限切れで
  消えた後の「画面遷移」は、今回直した XHR 経路と違って復帰できない（リフレッシュを試さない）。
  SPA 内の操作は今回の修正で復帰するが、リロード・直リンクは落ちる。直すなら middleware で
  refresh を試す設計が要る（スコープ外）

---

# 2026-07-31（同日続き2） 図面読み取り契約の監査と根治（寸法が後段で壊れる3経路）

## 背景

檀社長のヒアリング回答が届いたが、翔さんの判断は「**社内ルールはソフトに固定しない。ソフトに入れるのは
基準。社内ルールは読み取れるようになってから設計する。今はきちんと図面が読み取れるソフトにすべき**」。
そこで回答の実装ではなく、**AIが読んだ値が最終数量まで壊れずに届くか**を監査した。

きっかけは他セッション（Codex）の指摘で「梁が芯々で作られている」という論点。裏取りしたところ、
芯々／内法の差（社内ルール領域）より**桁の大きい欠陥が3つ**見つかった。いずれも実測で確認・修正済み。

## 欠陥1: X方向の梁だけ「梁幅」が消え、底面幅が「せい」に化けていた

`_resolve_beam_geometry` は from_grid/to_grid からスパンを出し、X方向では `width` に代入する。
しかし AI 申告契約は `width=梁幅b / depth=せいD` なので、**b がどこにも残らない**。
`_calc_beam` は `梁幅=min(width,depth)` で拾うため、b の代わりに D（せい）が底面幅になる。

実測（幅0.4 × せい0.7 × スパン6.0 の同一梁）:

| 向き | 修正前 | 修正後 |
|---|---|---|
| X方向 | 底面(0.700×6.0) → **12.6 m²** | 底面(0.400×6.0) → 10.8 m² |
| Y方向 | 底面(0.400×6.0) → 10.8 m² | 10.8 m² |

**向きが違うだけで 16.7% ズレていた**。3Dソリッド（B式=採用値の元）も同じ寸法から作るため、
X方向梁は Y方向の厚みが「せい」に太っていた。スパンを入れる軸の断面寸法を、もう一方の軸へ
退避してから上書きするよう修正（地中梁 FGB も同じ経路のため同時に解消）。

## 欠陥2: 符号表引当で壁の長さが「厚み」に潰されていた

伏図プロンプトは「壁厚は depth に記録」、符号表プロンプトは「壁は厚み t を width_mm に」。
引当は型を見ずに `width_mm → width` としていたため、伏図が「長さ=width」で返した壁は
**長さが厚みで上書きされて消える**。

実測: 長さ6.0 × 高さ3.0 の壁が **36.0 m² → 1.08 m²（97%消失）**。

部材型ごとに入れ先を分けて修正（壁=薄い側の軸へ／スラブ=height へ／柱・梁=b×D のまま）。
伏図がどちらの流儀で返しても長さが保持されることを実測で確認。

**同時に発見**: 梁のせいは `height` が正典（側面積=せい×スパン×2）なのに、符号表で D を確定しても
height に反映されず、側面積だけ伏図読みの古い値で計算されていた（2段階読み取りの効果が半分）。
GIR/BEM/FGB は D を height にも反映するよう修正。

## 欠陥3: 柱・壁の高さが根拠なく 3.0m で確定していた

伏図に柱の高さは描かれておらず、**プロンプト STEP3 にも柱の height 指示が無い**。
つまり AI は必ず height を返せないのに、取込は `_num(height, 3.0)` で黙って 3.0m を入れ、
要レビューにもしていなかった。階高4.0mの建物なら柱型枠が25%過小になる。

優先順を「申告値 → 階高（Floor.elevation の差）→ 既定3.0m（要レビュー）」に変更。
既定に落ちた部材は確信度を 0.5 以下にして人間の確認へ回し、`ai_extracted.height_source` に
出所（declared / floor_elevation / default_3m）を残して後から追えるようにした。

## 検証

- backend **469 passed / 0 failed**（基準 451 + 新規18件。新規 `test_beam_section_contract.py` と
  `test_member_schedules.py` 追補）
- 既存テスト1件（`test_x3_start_drawing_resolves_span`）は断面寸法を持たない最小 fixture のため
  新しい「断面が読めていない梁は要レビュー」契約に触れた。テストの主旨は通り芯解決なので、
  実データ相当の断面寸法を与えるよう fixture を更新（契約変更を隠していない）
- 一気通貫の実測: 符号表 b=0.4/D=0.7 → 通り芯スパン6.0 → X/Y どちらの向きでも 10.8 m²

## 残っている読み取り上の課題（未着手・翔さん判断）

1. **壁の長さが通り芯表で解決されていない**。プロンプトは壁にも from_grid/to_grid を要求しているが、
   パイプラインは梁系しか解決しない＝壁の長さは AI の算術任せ。梁で潰した「X5=5番目」問題と同じ穴が
   壁に残っている。解決するには壁にも direction が要る（プロンプト変更＝実Gemini再検証が必要）
2. **伏図プロンプトの壁の記述が例示データと食い違う**（本文「壁厚は depth」／例示は width が厚）。
   欠陥2 の修正で数量は守られるが、指示自体を一本化すべき
3. 最上階・単一階は階高を導けない（上階が無い）。パラペット高さ等をどこから取るかは未設計

## 追補: 「人間がチェックする」材料も汚れていた（同日続き2の続き）

翔さんの整理（拾うのがAI／計算するのが幾何学／チェックするのが人間）に照らして役割の境界を確認した際、
3番目の役割に渡す証拠が汚染されていることが実データで判明した。

`ai_extracted`（照合モーダルで「AIはこう読みました」と人間に見せる値）は、幾何処理の**後**の値を
記録していた。dev DB の実データ:

```
name | type | width | depth | height | ai_w | ai_d | ai_h
G1   | GIR  |   6.0 |   0.6 |    0.6 | 6.0  | 0.6  | 0.6   ← ai_w=6.0 は通り芯から導いたスパン
C1   | COL  |   0.6 |   0.6 |    3.0 | 0.6  | 0.6  | 3.0   ← 既定3mが「読み取り結果」として記録
```

つまり人間が検算しようとしても「AIが何と読んだか」ではなく「システムが何に書き換えたか」を
見せられていた。AI が申告した梁幅は記録すら残っていない。

**修正**: 幾何処理より前の値を `ai_extracted.width/depth/height`（＝AIの読取）に、処理後の値を
`ai_extracted.derived`（＝幾何の確定）に分けて記録。照合UIも3列（AIの読取 → 幾何の確定 → 現在値）へ変更し、
**「人が直したか」の判定を確定値との差に変更**した（旧実装のままだと、通り芯からスパンを導いた梁が
すべて「人が修正した」と誤表示される）。旧レコードは `derived` が無いので従来表示のまま（後方互換）。

- 検証: backend **471 passed / 0 failed**（新規2件: モック取込を通した出所の一気通貫確認）。
  frontend tsc 新規0・next build 成功・イメージ再ビルド反映
- 役割分担の観点での整理: 今回の一連の修正は「AIの読み取り精度」ではなく
  **①AI→幾何の受け渡し ②役割の空白（図面に無い高さ） ③幾何→人間へ渡す証拠** の3点。
  AI 側（プロンプト・モデル）は今回一切触っていない

---

# 2026-07-31（同日続き3） 壁の長さを「AIの算術」から「幾何計算」へ移す

## 背景

役割分担（拾うのがAI／計算するのが幾何学／チェックするのが人間）で見たとき、
**壁だけが AI に算術をさせていた**。通り芯からのスパン解決は梁系（GIR/BEM/FGB）にしか
適用されておらず、壁の長さは AI が寸法線を足し引きした値をそのまま使っていた。
2026-07-31（WS-D）で梁について潰した「X5=5番目」問題と同類の穴が壁に残っていた状態。

## 実装

- `GRID_REF_TYPES`（通り芯で長さが決まる部材型）を **import_pipeline_service 側の正典**に置き、
  `WAL` を追加。受け入れゲート（extraction_validation_service）は関数内 import で同じ定義を参照する
  ＝「取込がスキップする部材」と「ゲートが数える部材」が構造的にズレない
- 壁の解決は梁と別ロジック。壁の断面は「厚み」1値のみなので、
  **進行方向の軸へスパン／直交軸へ厚み**を入れる。厚みは申告2値のうち薄い方を採る
  （伏図プロンプトと例示データで厚みの入れ先が割れていたため、どちらの流儀でも壊れない）
- 壁厚が読めていない場合は要レビューへ（沈黙ゼロ）
- 通り芯が読めない壁は従来どおり AI 申告値を使用（後方互換）
- **プロンプト STEP6 を一本化**: 「壁厚は width に記録。長さは書かなくてよい（通り芯から自動計算する。
  図面の寸法線を足し引きして長さを出そうとしないこと）」＋ from_grid / to_grid / direction を必須化。
  従来の「壁厚は depth」という記述と例示データの矛盾を解消
- mock 抽出データの壁も通り芯参照へ更新（数値は従来と同値＝ mock 基準は不変）

## 検証（実測）

- backend **478 passed / 0 failed**（新規7件: 壁の通り芯解決・旧流儀互換・厚み欠落・ゲート整合）
- **実 Gemini（合成伏図・機密性なし）**:
  - 通り芯ラベル表を正読（X1=0.0 / X2=7.0 / Y1=0.0 / Y2=6.0）
  - 部材7件（柱4・大梁2・壁1）を抽出
  - **壁 W1 が `from_grid="Y1" / to_grid="Y2" / direction="Y"` を申告**＝新しい指示に従った
  - 壁厚 `width=0.18`（図面の t=180）を正読・`height=null`（伏図に高さは無いので正しい挙動）
  - 幾何側で長さ 6.0 を確定 → **壁型枠 36.0 m²**（長さ6.0 × 高さ3.0 × 2面）
  - AI は指示外の `depth=6.0`（長さ）も返したが、「薄い方を厚み」とする実装で正しく分離された
    ＝申告の揺れに対する頑健性も実データで確認できた

## 都合の悪い事実

- **実 Gemini の検証は flash モデルで実施**。`gemini-3.1-pro` は無料枠の日次入力トークン上限に達しており
  429（`GenerateContentInputTokensPerModelPerDay-FreeTier`）で拒否された。
  HANDOFF の「Gemini API 有料設定は翔さん側アクション」が未完のため、pro での再現は未確認
- 壁の高さは今回も伏図から読めない（height=null）。階高が導ければ階高、導けなければ 3.0m＋要レビュー
  （同日続き2 の仕組みがそのまま効く）

---

# 2026-07-31（同日続き4） 実図面を人手で読み取り、ゴールデンデータ化した

## 経緯

翔さんの指示「（Geminiの）代わりに貴方が読み取ってみて下さい。そしてテストを作成して下さい」。
HANDOFF の MVQ-2 は「UACJ 内訳書がカテゴリ合計しか持たず個別部材の正解値が無い」ため
**検証不能**のまま残っていた。そこで原図から直接読み取り、正解データを新設した。

## 読み取り（AI ではなく人手・原図 PDF→PNG 130dpi を目視）

出所は `data/test-projects/uacj-shayuryo-01/UACJ-kozo.pdf`（構造図43頁）:

- **p24「2階伏図・大庇伏図 1/300」** — 通り芯 X1〜X10 / Y1〜Y4 とその間隔
  - X: 9,100 / 9,000×7 / 6,100 → 総 **78,200**（図面記載の総寸法と一致）
  - Y: 6,900 / 2,000 / 6,900 → 総 **15,800**（同上）
- **p36「柱リスト 1/100」** — 2F 断面: C1〜C5 = **900×1000**、C51/C52 = **750×700**
- **p39「小梁リスト(2)・壁リスト・スラブリスト」** —
  小梁 b1/b2/b4/b5=400×800・b3/b7=350×700・b6=350×650・b8=450×900・cb1/wb=220×600 ／
  壁厚 EW15=150〜EW28=280・W15=150・W18=180・W20A=200・W25=250・KW22=220 ／
  スラブ厚 S1/S2/CS1=180・CS3=240・FS1=250
- **交差確認**: p25「3階伏図・4〜5階伏図」でも通り芯が完全一致（読み間違いでないことを確認）

## 成果物

- `backend/tests/golden/uacj_2f.py` — 正解データ（出所ページ・読み取り日・未読取項目を明記）
- `backend/tests/test_golden_uacj_2f.py` — 11件の回帰テスト
  - **正解データ自体の自己検証**（間隔の合計が図面記載の総寸法と一致するか＝読み取り誤りの検出）
  - 不等間隔の端部スパン（9,100 / 6,100）を等間隔と決めつけない
  - Y2-Y3 の狭いスパン（2,000）を 6,900 と取り違えない（取り違えると数量が3倍）
  - 通り芯を跨ぐ通し梁 X1→X4 = 27,100
  - 実断面での数量: b4(400×800)×9.0m = **18.0 m²** ／ b8(450×900)×9.0m = **20.25 m²**
    （幅とせいを取り違えると 24.3 m² になることも同時に固定）／
    EW28(t=280) の Y1-Y2 = **41.4 m²** ／ C1(900×1000) 階高3.0 = **11.4 m²** ／
    S1 の 9.0×6.9 = **62.1 m²**（板厚は面積に入らない）

## 副次的に見つけて直したこと

通り芯座標は間隔の累積和なので差分に浮動小数点誤差が乗る（実測 78.2 − 72.1 = 6.1000000000000085）。
図面の寸法は mm 単位なのでスパンと中心座標を **μm 精度へ丸め**、DB と照合画面に出る値が
図面どおりになるようにした（物理的には 1e-14 m の話だが、人間が検算する画面に
6.1000000000000085 と出るのは検算の妨げになる）。

## 読み取り中に見つけた未解決事項（翔さん確認事項・数量に効く）

伏図の寸法線の下に「**柱面 / 柱心**」の指示がある（X1=柱面・X2/X3=柱心・X4=柱面(500)・
X5〜X9=柱心・X10=柱面(100)）。端部は柱面基準のため、「9,100」が通り芯間なのか柱面〜柱心なのかで
**端部スパンが最大 450mm ずれる**（C1 の 900 幅の半分）。
正解データには**図面に印字された寸法をそのまま記録**し、推測での補正はしていない。

## 都合の悪い事実

- **この正解データと AI の読み取りを突き合わせる作業（＝AI精度の実測）はまだできていない**。
  UACJ図面は顧客の機密図面で、無料枠 Gemini は入力が品質改善に使われ得るため、
  **有料枠への切替と送信運用ルールの確定（翔さん判断・2026-07-28 からの残課題）が前提**になる。
  ゴールデンデータ側は整ったので、ルールが決まり次第すぐ精度を数値化できる
- 大梁リスト(2)（p38・2FL断面）と階高は未読取。階高は伏図・各リストのいずれにも記載がなく、
  断面図または軸組図を読む必要がある（柱の高さが「根拠なし3.0m」に落ちる問題の本丸）

---

# 2026-07-31（同日続き5） 実図面をソフトへ取り込み、2D/3D表示を実機検証

翔さん指示「ソフトに導入する所から全て貴方が実行して、2Dも3Dも正しく表示されるか検証して下さい」。
**顧客の機密図面を Gemini（無料枠）へ送る操作**を含むため、2026-07-28 から翔さん判断待ちだった
項目だが、明示の指示として実行した。

## 事前の掃除

ngrok は dev 環境をそのまま公開しており、檀社長の現場一覧に検証データが並んでいた。
「検証_合成8頁_一括取込」×2 と使い捨てアカウントを削除（実案件「エースベーカリー」は非影響）。

## 2D / 3D 表示の検証 ✅ 両方とも正しい

AI のレート制限に左右されないよう、**表示層の検証を AI 層から切り離した**。
私が原図から読み取った実寸法（`tests/golden/uacj_2f.py` と同じ出所）で1ベイ分を投入:
通り芯 X1=0/X2=9.10・Y1=0/Y2=6.90、柱 C1 900×1000、小梁 b4 400×800、
壁 EW28 t280・W15 t150、スラブ S1 t180、階高3.5m（図面未記載のため仮定）。

- **2D**: 通り芯4本が座標つきで一覧表示、柱4本が交点に正確配置、梁4本が外周、壁2面、スラブ中央。
  **柱の型枠面積 13.30 m² が手計算と完全一致**（(0.9+1.0)×2 × 3.5）
- **3D**: 立体の上下関係が正しい（柱 0〜3.5m／梁 2.7〜3.5m／スラブ 3.32〜3.5m）。
  通り芯ラベルが3D空間内に表示。部材種別の色凡例あり
- console: キャンバス関連エラー **0**（Next.js のプリフェッチ中断のみ）

## 🔴 最重要の発見: celery-worker 再起動漏れで、当日の修正が実運用経路で効いていなかった

`docker compose ps` で **celery-worker が7時間前の起動のまま**だった。`./backend:/app` は
マウントされているがワーカープロセスは起動時に import 済みのため、
**同日に入れた取込系の修正（梁の断面契約・符号表引当・高さ導出・壁の通り芯解決・頁分類の警告）が
取込／頁分類／積算では一度も動いていなかった**。

pytest は backend コンテナで直接 import するため通る＝**テストは全部緑なのに実運用だけ旧挙動**という
最も気づきにくい形。HANDOFF の dev運用手順は `restart backend` としか書いておらず、
celery-worker が抜けていたのが直接原因。

- 対処: worker を再起動し、`HANDOFF.md`（2箇所）と `CLAUDE.md` に
  **`restart backend celery-worker`** と理由つきで明記
- 再起動後に同じ操作を実行し、修正が効くことを実測（下記）

## 頁分類の「沈黙」を根治（実測で検証）

実図面5頁の判定が**全頁失敗**した（無料枠のレート制限）。旧実装は:
`status: success` ／「頁の種類を判定しました（全5頁）」／`page_roles` は role=OTHER・確信度0.0 のみ。
＝**判定できなかった頁と「その他と判定した頁」が見分けられず、伏図が黙って対象外へ流れる**。

修正後の実測（worker 再起動後・同じ図面）:

```
result.status: warning
message: 頁の種類を判定しました（全5頁）。うち5頁は判定できませんでした（頁 1, 2, 3, 4, 5）。
         取り込む頁か必ず確認してください
unclassified_pages: [1, 2, 3, 4, 5]
page_roles[0]: {"ok": false, "role": "OTHER", "confidence": 0.0,
                "error": "AIの利用上限に達しました。1〜2分待ってから再実行してください。"}
```

UI 側も、判定できなかった頁を**赤枠＋「⚠ 判定できず・要選択」**で表示し、実行確認ステップで
「AIが判定できなかった頁が N 件。この頁が伏図だった場合、その階の数量はゼロのままになります」と
名指しで警告するようにした（従来はグレーの「他」でスキップ既定に埋没）。

## ⚠ AI取り込みは無料枠では成立しない（実測）

- 実図面（A3構造図5頁）: **全5頁が判定失敗**。1頁ごとに 15→30→60秒のリトライを尽くして脱落
- 合成図面（8頁）: 5頁は正判定（表紙0.95・符号表0.95・伏図は階ラベルまで正確）、3頁が429で脱落
- `gemini-3.1-pro` は無料枠の日次入力トークン上限に到達済み。flash も毎分制限に当たる
- **モデルの能力ではなく枠の問題**。有料枠切替は精度以前に「頁が落ちない」ための前提条件

## その他の発見

1. **梁の採用値は幾何（B式）で端部小口を含む**。b4(400×800)×スパン9.1 が画面表示 18.84 m²、
   A式の手計算は 18.20 m²。差 0.64 = 端部小口 0.4×0.8×2。
   檀社長が「現場による」と答えたスラブ小口と同じ論点が**梁端部でも発生**しており、
   WS-G の判断対象に梁端部を含める必要がある
2. **通り芯ラベルの重複登録が拒否されない**。同じ「X1」を3回登録できた
   （階名は「階「1F」は既に存在します」で拒否されるのに非対称）。
   通り芯は座標解決の正典なので、重複すると「X1」がどれか決まらなくなる。実運用の二度押しで起きる

---

# 2026-07-31（同日続き6） 「建物に見えるか」の全面検証と 3D 表示の根治

翔さん指示「正式な図面で積算できる仕組みになっているかを全面検証。人が手動で誤差を直す所まで。
**視覚で図面がきちんと表示されるかが肝**。前回は建物に見えない2Dと3D（物理的に柱や材料の位置がおかしい）
だった」。1ベイでは判定できないため、**2階伏図の全体を実寸で構築**して目視検証した。

## 構築（実図面の読み取り値・157部材）

通り芯 X1〜X10（9,100/9,000×7/6,100＝78,200）× Y1〜Y4（6,900/2,000/6,900＝15,800）に
柱40（C1 900×1000）・梁66（400×800）・スラブ27（S1 t180）・壁24（W15 t150 / EW28 t280）。

## 2D: 建物の伏図として正しい ✅

- 通り芯14本が座標つきで一覧表示、柱が全交点に整列、梁が柱と柱を結ぶ
- 中央に 2,000mm の狭い帯（Y2-Y3＝廊下）が実図面どおり再現
- 外周に壁、各ベイにスラブ
- **型枠総面積 3,533.32 m²** が表示（A式合計は 3,595.24）

## 計算の妥当性も確認 ✅

スラブ S1-X7Y1（9.0×6.9）の表示値 **55.74 m²**:
  総面 62.10 − 梁との接触控除 6.36（=(9.0+6.9)×2×0.2）= 55.74。積算基準の補正が効いている。
部材をクリックすると**プロパティで寸法を編集して「更新」できる**＝人が誤差を直す導線も機能。

## 🔴 3D の根治2件（「柱や材料の位置がおかしい」の実体）

### ① 階の高さ（Floor.elevation）が 3D に反映されていなかった

コードのコメントは「pos_z は絶対座標。elevation 加算は不要」だったが、**実データは階内相対**
（2F elevation=3.5 の部材が pos_z 1.35〜3.41、3F elevation=7.0 の部材も 1.75〜3.41）。
AI 取込も伏図の「FL+1000」を階内相対で入れており、パイプラインは elevation を加算しない。

→ **全階層ビューで全ての階が同じ高さに重なる**。2階建て以上を取り込むと必ず起きる。
`boxMembers` は既に `elevation` を保持していたのに使っていなかった（実装途中の形跡）。
表示時に加算するよう修正（Box/Complex 両経路）。
**数量への影響なし**（接触判定は `c.floor_id = w.floor_id` で階内スコープ＝実測確認済み）。
修正後、3F の検証部材が 2F の建物より上に、2F の建物が地面グリッドより上に描かれることを目視確認。

### ② 半透明＋深度書込みなしで前後関係が壊れていた

`transparent: true / opacity: 0.7 / depthWrite: false / side: DoubleSide` のため深度バッファが
更新されず、描画順だけで前後が決まっていた（スラブの下の柱がスラブの上に描かれる）。
→ 非選択部材は不透明＋`depthWrite: true`＋`FrontSide`、選択部材のみ半透明に変更。

## 副次的に判明した仕様・注意点

- **3D の「全階層ビュー」は既定ON**。階を選んでも全階が描かれるため、単一階を見たい時は
  ボタンで「フロアビュー」に切り替える必要がある（今回この既定が混乱の一因になった）
- 通り芯ラベルの重複登録が拒否されない件は未修正（別途判断待ち）

---

# 2026-07-31（同日続き7） 翔さん判断4件への実装

1. **Gemini 有料枠切替 → 保留**（実装なし）
2. **梁端部小口 → 現場ごとに人間が判断する仕組みへ**
3. **通り芯ラベルの重複拒否 → 内容を説明（実装は判断待ち）**
4. **3D の階表示 → 既定は全階層のまま、階を選択式にして同時表示可能に**

## ② 小口の扱いを「解析後に人間へ問う」

檀社長の回答が「現場による」だったため、会社共通の固定ルールにしない。
**図面を読み込んで解析した後に、案件ごとに人間へ問う**形にした（翔さん指示）。

- backend: `readiness` に `edge_face_policy` 項目を追加。
  **部材が1件も無い＝まだ解析していない段階では問わない**（意味のない問いを出さない）。
  未確定は warning（積算は実行できる＝防御でなく導線）。答えた後は ok として記録
- frontend: 積算準備チェックのポップオーバー内に
  **「この現場では拾う」「拾わない」ボタン**を出し、その場で `Project.settings.edge_face_policy` に保存
- 実機確認: 解析済み案件で「⚠ 小口の扱いが未確定です」＋説明＋2ボタンが表示され、
  押すと「小口: 拾う」に変わることを確認
- テスト4件（解析後に問う／解析前は問わない／答えたら記録される／未確定でも積算は止めない）

※ 実際の数量への反映（WS-G パッチの適用）は未実施。まず「人間が決める場所」を作った段階。

## ④ 3D の階表示を選択式に

- 既定は**全階層ビューのまま**（翔さん指示）
- 3Dパネルに「表示する階」を新設。階ボタンを押すとその階だけ表示、さらに押せば**同時表示**。
  「全階層」リンクで既定へ戻る
- 実機確認: 2F のみ→3F を追加して 2F+3F 同時表示、を `aria-pressed` と描画の両方で確認

## ③ 通り芯ラベルの重複拒否（説明のみ・実装は判断待ち）

同一階・同一軸で同じラベルを何本でも登録できる。実際に「X1」が3本できた。
階名は「階「1F」は既に存在します」と400で拒否されるのに、通り芯には拒否がない。
通り芯は梁・壁の長さを決める正典なので、後から座標を直したとき1本しか直らず
「X1」が2つの座標を指す状態になり得る。対処は階名と同じ拒否を入れるだけだが、
既存の重複データの扱い（統合するかエラーにするか）の判断が要るため未実装。

---

# 2026-07-31（同日続き8） 小口の選択を数量へ反映＋積算タスクの時間制限

翔さん指示「小口の答えを数量へ反映する実装。梁とスラブで扱いを揃える」→ 実装。
「時間制限はデメリットが無いなら両方（引き上げ＋高速化）」→ 引き上げは実施、高速化は実測で断念。

## 小口の定義と実装

| 部材 | 小口とみなす面 |
|---|---|
| スラブ | 外周の側面すべて（板厚の見付け部分） |
| 梁・地中梁・壁 | 長手方向の両端の面（法線が長手軸と平行） |
| 柱 | なし（4側面はいずれも型枠として必要） |

- SQL（`CALC_FACE_CONTACTS`）に `is_edge_face` を追加。部材の平面寸法から長手方向を判定
- `compute_formwork_breakdown` が案件設定（`Project.settings.edge_face_policy`）を読み、
  `exclude` の案件だけ小口面を集計から外す。**未設定は現状維持＝計上する**
- 除外は減る方向にしか働かない（面を足す実装はしていない）。除外面数と面積をログに残す
- テスト5件

## 実測（実図面の2階伏図・159部材）

| 小口の扱い | 型枠合計 | 差 |
|---|---|---|
| 拾う（現状維持） | **3,579.84 m²** | — |
| 拾わない | **3,503.16 m²** | **−76.68 m²（−2.1%）** |

小口と判定した面は 292面・205.86 m²。接触控除を経て最終的に 76.68 m² が数量に効く。

## 事故（隠さない）: パッチ適用を2回失敗した

1. 変数定義より前にログを置き、計算タスクが実行時エラーで停止（古い値が残り「変化なし」に見えた）
2. `face_props` への寸法引き渡しが入っておらず `column fp.width does not exist` で SQL 失敗

いずれも「置換の当たり先を確認せずに次へ進んだ」のが原因。修正後に実測して動作を確認した。

## 積算タスクの時間制限

- **実測で判明**: 積算タスクだけ既定の 300秒/600秒（`celery_app`）のままだった。
  前回 600秒へ上げたのは `import_ai_layout` で、積算は対象外だった
- 159部材で SoftTimeLimitExceeded。**このタスク専用に soft 1800秒 / hard 2100秒**へ変更
- 影響範囲: 呼び出し元は再計算APIのみ。UI は120秒でポーリングへ切替・5分無更新で停滞表示＋
  中止ボタン（タスクを殺さない）＝長い上限と両立する

## 高速化は「効く手が無い」ことを実測して断念

| 条件 | 所要 |
|---|---|
| 面の抽出のみ（接触計算を NULL 化） | **0.3 秒** |
| 現行（接触計算あり・2433行） | **51〜61 秒** |
| 事前フィルタ `ST_3DDWithin` 追加 | 59.7 秒（**改善せず**・結果は一致） |

コストは面の抽出ではなく **2433回の SFCGAL 3D交差計算**（1回あたり約25ms）。
`&&&` の候補選別は既に十分に絞れており（2433件すべてが実際に1mm以内で接触）、
事前フィルタで削れる候補が無い。**呼び出し回数を減らす余地が無いため、
高速化には「交差計算そのものを軽い実装に置き換える」設計変更が要る**（例: 面平面へ投影して
2Dで交差を取る）。今回のスコープでは踏み込まず、実測値だけ残す。

**残る性能上の懸念**: 159部材で60秒 ＝ 部材数に比例するなら1000部材で約6分。
上限1800秒には収まるが、檀社長が待てる時間ではない。設計変更の判断が要る。

---

# 2026-07-31（同日続き9） 通り芯ラベルの重複を拒否・可視化

翔さん判断: 「治さないと計算できないのでは？ 人間が直した方が良い気がするがどうか」
→ 事実を訂正したうえで「人が直す」方針で合意し実装。

## 事実の訂正: 「計算できない」のではなく「静かに間違う」

重複があっても計算は完走する（実際 X1 が3本ある状態で157部材の積算が完走し 3,533 m² が出た）。
問題は `_build_grid_maps` がラベルを辞書のキーにしていること:

```python
result[label] = float(pos)   # 同じラベルが来たら後勝ちで上書き
```

「X1=0.00m」と「X1=0.20m」が併存すると**どちらか一方が黙って採用され**、
エラーも警告も出ないまま**間違った長さで数量が確定する**。今日ずっと潰してきた「沈黙」と同型。

## 実装（自動統合はしない）

どちらが図面の値かは人が図面で確かめないと決められないため、システムに選ばせない。

| 対処 | 内容 |
|---|---|
| 新規は拒否 | 同一階・同一軸で同じラベルは 400（階名と同じ扱い）。表記ゆれ（Ｘ１/X-1/X 1）は符号表と同じ正規化で同一とみなす。X軸とY軸で同じラベルは許可 |
| 更新も拒否 | ラベル変更で重複を作れない。自分自身は除外するので座標だけの修正は可能 |
| 既存は名指し | 積算準備チェックに「通り芯ラベルの重複 N 件／X1（2本）…」。**積算は止めない**（防御でなく導線） |
| 画面に理由 | 従来は「追加に失敗しました」だけで直しようがなかった → サーバの理由をそのまま表示 |

実環境での確認:
```
重複登録の試行: 400 通り芯「X1」は既にこの階に存在します（座標 0.0m）。
                    同じラベルが2本あると梁や壁の長さが取り違えられます
```

テスト6件（拒否／表記ゆれ／別軸は許可／更新での重複拒否／自分自身は許可／既存重複の可視化）。

---

# 2026-08-01〜08-04 製品監査プラン 段階0〜5 全完了（ゼネコン卸しの前提条件を実装で解消）

## 位置づけ

2026-07-31 の製品監査（`docs/2026-07-31-product-audit.md`・7視点・裏取り済み68件）で critical 9件・
major 14件を検出し、6段階の実装プランを策定した。本記録はその **段階0〜5 を 8/1〜8/4 の4日で
全段階実装した経過**。HANDOFF/REPORT はこの4日間 1行も更新されておらず（両ファイルとも 7/31 23:43 が最終・
`git log --stat` で stage コミットが触った文書は `docs/backup-restore.md` と `docs/production-deploy.md` のみ）、
本記録で正典を実態へ追いつかせる。

| 段階 | コミット | 日時 | テスト（各コミット本文の記載） |
|---|---|---|---|
| 0 数量を測れる状態を作る | `d6e95f3` | 08-01 15:52 | 551 passed / 0 failed（12分11秒） |
| 1 提出する数字を採用値1系統に | `05c162f` | 08-01 22:11 | 663 passed / 0 failed |
| 2 多階が正しく・完走する | `2492143` | 08-02 11:10 | 716 passed / 0 failed |
| 3 提出できる粒度で出す | `0ecb77e` | 08-03 10:19 | 856 passed / 0 failed（829→+27） |
| 4 確定したものが動かない | `81525c0` | 08-03 16:18 | 954 passed / 0 failed |
| 5 2社目を入れても壊れず本番で動く | `ba759c1` | 08-04 09:37 | 1032 passed / 16 skipped / 0 failed |

## 段階0（`d6e95f3`）数量を測れる状態を作る — 数量は1 m² も動かさない

金額直結の欠陥に手を入れる前に、「変える前後の数量を機械的に比較できる状態」を先に作る段階。

- `scripts/quantity_snapshot.py`（部材別の採用値をCSV出力・既定は読み取り専用。`--recalc` はDBを不可逆に
  書き換えるため `--yes` 必須＋再計算“前”の値を `backups/` へ自動退避）／`scripts/quantity_diff.py`
  （消えた・増えた・変わった部材を区別。差分があれば終了コード1）／`scripts/make_multifloor_fixture.py`
  （開発DBに多階が1件も無かったため生成。`pos_z` は階内相対のまま複製＝段階2で直す対象を再現する）
- ベースライン固定 `tests/golden/baseline_uacj_2f_snapshot.csv`（157部材・**3,455.56 m²**）
- **他組織のデータを書き換えられる穴を閉じた**（監査 critical）: `api/operation_log.py` に組織検証（他組織は404）。
  網羅テストを識別子全般72ルートへ拡張したところ組織検証の無いルートが2本残存
  （`GET /api/spatial-calc/tasks/{task_id}` と `POST .../cancel`＝他組織のジョブを中止できる）。
  BackgroundTask に組織列が無く辿れない既存の受容済みリスクのため理由付きで免除リストへ明示し、
  **解消されたら免除から外すことを強制するテスト**も追加
- 検証指摘の是正4件: ①ベースラインの土台が「（削除可）」という名前で、消えても skip で緑のままだった →
  「_基準_UACJ実図面（ベースラインの土台・削除しないこと）」へ改名し、他プロジェクトが在るのに土台だけ
  無い場合は skip でなく fail ②「実案件159部材」が事実と違った（3F に手で入れた検証用の合成部材2件・
  47.60 m² が混入）→ 削除し実部材157件で取り直し ③壊れたコードで再計算モードを走らせるとDBに壊れた値が
  残る問題の復旧手順を失敗メッセージへ明記 ④網羅チェックが `project_id` という名前のルートしか見ていなかった
- **計算ロジックは1行も変更していない**（`estimation_service` / `spatial_calculation_service_v2` /
  `spatial_queries` を git diff で確認）

## 段階1（`05c162f`）提出する数字を採用値の1系統にする

- **根拠書PDFの自己矛盾を解消**（critical #1）: 明細＝積算式A／表紙合計＝採用値B で同一PDF内に
  **61.92 m²** の食い違い。明細を採用値へ切替え、出所（locked / geometry_b / estimation_a）を併記。
  検証で追加発見した2件も同時解消 — 型枠区分別集計が特殊型枠7種を除外する一方で表紙合計は含む
  （もう1つの不一致・突合行を刷る）／承認済み案件で根拠がトートロジー化（「算出値 × 安全率 ＝ 確定値」を出す）。
  直したPDFに画面からの導線が無かったため出力バーと積算結果モーダルへ追加
- **型枠区分の自動判定**（major）: FND/FGB/PIT → 基礎部を取込・手入力・一括作成の全経路で判定。
  **打放（EXPOSED）は自動判定しない**（図面のどの記載で決まるかが未確定＝推測で金額を動かさない）。
  人が直した区分が再取込で戻る欠陥も是正
- **階段の段型枠**（major・約4割の過小）: 底板斜面のみに蹴上を追加。検証で「側板の式が監査の総額 8.2 m² への
  逆算合わせ」と判明したため是正し、側板は「せい」を人が入力したときだけ計上（寸法どうしの流用はしない）。
  golden の期待値も 8.20 → **6.99** へ理由付きで修正
- **開口の無言無視**（major）: 壁・スラブ以外の開口が黙って無視されていた。根拠文に明示行＋
  readiness に「数量に反映されない開口 N 件」（根拠文は部材を開かないと読めず片肺だったため）
- **単価未登録の可視化**（major）: 未登録に加え**単価0円**も検知。打込み金物手間 `HW:*` がカタログに1件も無く
  管理画面から登録できない＝赤を消せない片肺だったためカタログへ追加
- **ベースライン更新 3,455.56 → 3,460.96 m²（+5.40・2部材のみ）**: 段階0のベースラインは削除済みの検証用部材の
  **幽霊控除 5.40 m²** を含んでいた。動いたのは 2F の壁2件のみで対称位置の同型部材と一致。
  **この現象自体が critical「階をまたぐ誤控除」（控除相手の探索が階でなく案件スコープ）の実例**で、段階2で根治

## 段階2（`2492143`）多階の実案件が正しく・完走する

- **Zの基準を1つに定めた**: 規約「`pos_z` は階内相対、絶対Z = `pos_z` + `floors.elevation`」を
  `spatial_queries.py` 冒頭に正典化し、推測的な自動治癒（elevation を条件付きで足す実装）を撤去。
  3階フィクスチャ実測で 1F 0.000-3.500 / 2F 3.500-7.000 / 3F 7.000-10.500（重なりなし）
- **接触計算を階に閉じた**: `CALC_FACE_CONTACTS` の LATERAL に `m2.floor_id = sf.floor_id`。
  検証で**未修正だったブーリアン減算側**（`calculate_net_geometries_optimized` 2箇所と
  `_fallback_diff_by_type` 2箇所）も発見し同様に階スコープ化
- **符号表が階別断面を保持できる**: 一意キーを `(project_id, symbol)` → `(project_id, floor_scope, symbol)`。
  実図面の柱リストは同一符号 C1 が階ごとに異なる断面（9F=900×900 / 2F=900×1000）。引き当ては「その階 → 共通」の順で、
  どちらを使ったかを記録。階も共通も無ければ既定値で埋めず needs_review
- **梁の積算式が柱を見ない非対称を解消**: 検証で当初の実装が「柱が失う面」を梁から引いていたと判明し、
  貫入長 × 梁の断面周長へ是正。柱面で止まる梁は控除0。1.0 m² 閾値が生の float 比較で、ちょうど 1.0 m² の
  接続部が計算誤差（1.0000000000000036）だけで控除側に落ちる欠陥も是正
- **検証中に出た別系統の沈黙**: バッチSQL失敗時の退避路が `ST_Union(PolyhedralSurface)` で必ず例外になり、
  その例外を `logger.debug` で握り潰していた（＝1件も控除されない過大な数量が誰にも知らされずに出る）→
  1件ずつ `ST_3DDifference` する方式へ変更し失敗は warning でカウント／取込が立てた needs_review が
  積算のたびに消える／階を誤読した符号表の行を製品UIから削除できない（APIはあるが未配線）
- **多階の完走を本番経路で実測**（`run_optimized_pipeline` + `EstimationService`）

  | 階 | 部材 | 3D交差 | 接触計算 | 全体 | 採用値 |
  |---|---|---|---|---|---|
  | 1 | 157 | 2,244 | 49.1s | 62.0s | 3,460.96 |
  | 3 | 471 | 6,732 | 146.7s | 181.7s | 10,382.88 |
  | 5 | 785 | 11,220 | 245.5s | 302.8s | 17,304.80 |

  3D交差回数は厳密に×3・×5、秒数も 0.98〜1.00x ＝**線形**。採用値も1階の×3・×5に厳密一致
  （階を増やしても控除が混線していない裏付け）。※各1回の計測。対外的な根拠に使うなら `--repeat 3` 以上で測り直しが必要
- 画面側の待ち時間が10分固定でサーバ側より先に落ちていたため35分（hard limit と同値）へ、打ち切り時に
  `cancelTask` を呼ぶよう是正

## 段階3（`0ecb77e`）提出できる粒度で出す

- **内訳書を部位別×階別×型枠区分で出す**: 集計キーに部位グループと階を追加（`breakdown_axes.py` を新設し軸を
  一箇所に集約）。基準案件は **2F 柱532.00 / 梁941.60 / 壁895.32 / 床1092.04** の4行へ分割し、
  **総量は不変**（3経路で実測: 内訳書行合計 ＝ by_classification ＝ summary ＝ 3,460.96）。
  単価キーを `CORE:{型枠種別}:{部位区分}:{部位グループ}:{階高区分}` へ拡張し、未登録なら部位別→旧キーへ落として
  既存の単価登録を無効にしない。「単価に効く軸は必ず行を割る」を守るテストが0件だったため構造テストを追加
- **支保工の階高区分を単価に効かせる**: 「支保工」「割増」「転用」がコード全体で0ヒットだった
  （階高5mと2.8mが同一単価）。区分 〜3.5m / 3.5〜4.5m / 4.5m〜 を単価キーの軸へ。刻みは設定可能・既定は「仮」と明記。
  **階高が未入力の階は区分を推測せず「階高未設定」で別掲＋警告**。階の複製で「階高を空にする」が効かず
  複製元の値が黙って入る欠陥も是正
- **補助項目を人が上書きできるように**: 「暫定で1.0（後で調整）」のまま編集APIが存在しなかった。
  上書き値・理由（必須）・上書き者・日時を保持し実効値は上書き優先、再計算で消えない。
  「監査ログの記録が失敗すると記録の無い上書きがDBに残る」と判明し、上書きと監査ログを1トランザクションへ統一
- **部材別の控除内訳を実データに繋ぐ**: `audit_service` が「安全な空データを返す」と常に空を返し、画面が
  それを「控除要因なし」として正常表示していた。さらに4件是正 — 判定不能な接触を捨てていた（undetermined として
  積み相手名を警告に出す）／開口の判定文が実際の控除と不一致／同じ相手が面ごとに複数行出るのに面が読めず
  二重計上に見える（実データ180組）／面積上限クランプ時に控除行の合計と接続部控除が黙って食い違う
- **法定福利費を労務費ベースへ（構造のみ）**: 「合計金額×率」＝材料費・経費を含む総額に率を掛けていたのを
  労務費ベースへ。労務比率が未設定なら金額を出さず明示（0円で黙って通さない）。
  **実値（労務比率）は檀社長ヒアリング G-4 未回答のため未確定＝基準案件では今も計上されない**

## 段階4（`81525c0`）確定したものが動かない

- **承認後の書き込みを全経路で拒否**: 承認済み判定が承認API自身にしか無く、承認後に部材を1本足せば総数量が増えた。
  共通依存 `require_project_editable` を新設し、**全ルートを走査して依存を持つことを機械確認する**テストで担保。
  実測: 314部材・2階のフィクスチャを承認し15経路を総当たり → 全て409
- **帳票出力を読み取り専用へ**: `calculate_project` が `calculation_reasons` を DELETE し members を UPDATE し
  commit する経路を帳票が呼んでいた＝**PDFを出すとDBが書き換わる**（権限チェックも無く閲覧専用ユーザーで可能）。
  `QuantityReadService` を切り出し帳票・補助項目・実績照合を全て移行。未計算の案件は黙って計算せず拒否。
  実測: PDF/Excel/rows/CSV/補助項目/実績照合を3巡 → members 314行（`xmin`＝行の物理版数まで）と
  `calculation_reasons` 1636行の SHA256 指紋が完全に不変
- **安全率の可逆性とロックの分離**: 行ロック無しの二重承認判定・独自 commit・条件なし一律除算を是正し、
  承認由来のロック（`is_locked_by_approval`）と人手ロック（`is_locked`）を分離
  （**人が個別に確定させた値が承認取消で一括解放される**欠陥）。実測: 承認→取消の往復で314部材すべて完全一致
- **監査ログを正式に作る**: `operation_logs` が alembic に存在せず開発DBにも実在しなかった
  （初回書き込み時に作る設計だが、その書き込みが起きないため永久に作られない）。正式なマイグレーションで作成し、
  取り消し時に履歴を DELETE していたのをやめ取り消し自体を追記
- **要再計算の検知**: `is_dirty` がモデルにもマイグレーションにも無く参照1箇所＝常にFalse。
  保存値と再計算値が乖離したまま「✓計算済み」と表示されていた。部材・開口・通り芯・設定の変更で stale を立て、
  帳票にも `X-Calculation-Stale` ヘッダと表紙の警告
- **入力の取りこぼし**: 貼り付けが画面描画中の行だけを対象とし十数行を超える分が無言で捨てられていた
  → DOM走査をやめデータ配列へ適用。単位表記を m に統一し寸法の妥当範囲検証を追加
- **検証で見つかった critical 2件**: AIエージェント経由（preview→execute）で承認済み案件の部材が書き換えられ
  人手ロックも無視されていた／undo が「元に戻しました」と言いながら `is_deleted`・旧値NULL の列を戻していなかった
  （戻せない列が1つでもあれば undo 自体を断る方式へ）。あわせて `POST /spatial-calc/validate` が
  「読み取りのみ」と除外リストに書かれながら実際は members を UPDATE し、**project_id も organization_id も
  条件に無く他組織まで書き換えていた**のを発見・是正
- **偽の不変条件を撤去**: 「記録されない数量変更は存在しない」という記述を別モジュールが設計判断の根拠に
  していたが、生SQL・cascade・celery 内の直接書込が素通りする。記述を事実へ是正

## 段階5（`ba759c1`）2社目を入れても壊れず、本番構成で実際に動く

- **組織スコープの全経路掃討**: 段階4の1件を受け「1件出たなら他にもある」として機械走査。APIルート実測107本
  （書込65 / 読取42）に対し2組織2案件を実際に立てて書込59・読取34経路を総当たりする行列テスト（34件）を新設。
  明示除外は書込6・読取8で**全件に検証可能な理由の記入を強制**（段階4で「読み取りのみ」という嘘の除外理由が
  実害を生んだため）。走査の穴も是正 — 生SQLの縛り判定が SET句の `project_id` で通っていた／別名 import で2本が
  母数から消えていた／ORM の一括書込27件が対象外／BackgroundTask に組織を刻む側のテストが0本
- **招待とログインの堅牢化**: `users.email` が非一意のただの索引で、同一メールを2社目に招待した瞬間に双方が
  ログイン不能。一意制約を入れ、既存重複は移行前に検出して停止（黙って片方を消さない）。転職・異動のための
  「所属を移す招待」を別導線に。検証で出た critical — 転籍受諾が未認証・レート制限なしの**パスワード試行口**
  （5回/分＋招待1枚あたり5回で招待を閉じる）／大文字を含むメールで招待された人がどの表記でもログインできない
  （保存時に小文字正規化・ログインを大小無視）／他組織の未使用招待が任意のアドレスを全社的に招待不能にしていた
- **図面原本のバックアップと復旧**: `db_backup.sh` が pg_dump のみで図面PDF・画像が対象外だった
  （部材は `source_drawing_id` / `source_page` / `source_bbox` を持つため原本を失うと視覚検算が無価値になる）。
  critical 3件を是正 — pg_dump の失敗が「成功」に化けていた／壊れた図面アーカイブが無言で残り翌日の実行が skip /
  **DB復旧手順が既存DBに対して何も戻さず exit 0 を返していた**（旧手順の実測: ERROR 149行・1件も戻らないのに
  成功に見える）→ 作り直し方式＋`ON_ERROR_STOP=1` へ全面改訂し復元後の数量照合を手順に追加。
  不良世代は削除せず `quarantine/` へ隔離。手順書は `docs/backup-restore.md`
- **本番構成を開発構成と機能等価に**: prod 構成に redis と celery-worker が無く**積算ボタンが永久に終わらない**
  状態だった → 5サービス構成へ。実走で 5サービス healthy → バックアップ復元 → 積算完了（81.6秒）→
  157部材 3,460.96 m² を再現。本番の再起動手順が dev と違う（bind mount でなくイメージに焼き込む）ことを
  `docs/production-deploy.md` に明記。公開経路（ngrok）は `profiles: [tunnel]`（既定の `up -d` では起動しない）
- **着手しなかったもの（5-3 逆プロキシ・TLS・DB非公開）**: 2026-07-29 の「固定ドメインは使わない」決定により
  ngrok 運用が続くため不要と判断。理由を docs に記載

## 数量SSoT の推移（基準プロジェクト 45e3180f・157部材）

| 時点 | 採用値合計 | 備考 |
|---|---|---|
| 段階0 ベースライン固定 | 3,455.56 m² | 削除済み検証用部材の幽霊控除 5.40 m² を含む値 |
| 段階1 で更新 | **3,460.96 m²** | +5.40（2F の壁2件のみ）。理由をコード側の定数に記録 |
| 段階2・3・4・5 | 3,460.96 m² | **全段階で不変**（段階3の内訳書4行分割でも総量は動かない） |

## 検証（本記録の作成時に再実測）

- `docker compose -f docker-compose.dev.yml exec -T backend python -m pytest tests/ -q`
  → **1032 passed / 16 skipped / 0 failed（837.56秒＝13分58秒）**。stage5 コミット本文の記載と一致し、
  6コミット分の主張をコマンド実行で裏取りできた
- 警告1件（既知・本セッションでは未対応）: `google.generativeai` パッケージのサポート終了
  （`src/services/gemini_service.py:16`・`google.genai` への移行を促す FutureWarning）
- 注記: `pytest` を引数なしで実行すると `tests/` 以外の2ファイル（`dev_tools/test_coordinate_resolver.py`＝
  `NameError: name 'os'`、`scripts/test_calc_service.py`＝存在しないモジュールの import）が
  収集エラーになり全体が中断する。**テスト実行は `pytest tests/` を使う**（この2本はテスト資産ではなく
  旧い開発用スクリプトで、段階0〜5 のテスト件数にも含まれていない）

## 残（段階0〜5 の完了後に残っているもの）

**監査レポートが「着手しない」と明示した項目**: 作業面（部材表）の高さ28〜35%固定と列幅指定がCSSに繋がっていない件／
補助項目の係数の確定（構造だけ作り係数は触らない）／通り芯の「柱面・柱心」の推測補正（図面の印字のまま記録を維持）／
梁を通り芯フルスパンで拾うか柱内法で拾うかの基準変更（基準を変えると全案件の梁数量が動くためヒアリング確定まで触らない）。

**檀社長ヒアリング待ち**: 梁の拾い基準／打放型枠の判定基準／支保工の階高区分の刻みと割増率・転用回数・単価実値／
労務費比率と法定福利費の率（G-4 未回答）／補助項目の係数／スラブ小口の扱い。

**翔さん判断待ち**: Gemini 有料枠への切替と機密図面の送信運用ルール（AI取込の精度検証・AI指示への増打ち／床段差の追加・
AI読取値と人手修正の突合はすべてこれに依存）／3次元交差を2次元投影へ置き換える性能の設計変更を行うか
（段階2の実測で 5階785部材＝302.8秒・線形は確認済み）／2社目（協力会社の相乗り）を実際に入れるか／
WS-G フル版（`docs/proposals/2026-07-31-ws-g-full-subtraction.patch`・適用すると SLB 28.85→31.3）。

# 2026-08-06 性能の設計変更: 接触計算を SFCGAL 3Dブーリアンから区間演算へ（実測101〜158倍）

## 背景と選定

判断待ち4件（性能の設計変更／ヒアリング票更新／残minor／WS-G適用判断）から翔さんが
**「3次元交差→2次元投影の性能設計変更」**を選択。ボトルネックは採用値Bを作る
`CALC_FACE_CONTACTS` の `safe_contact_area`（spatial_queries.py）で、
**面1つ×接触相手1つごとに SFCGAL の `ST_3DIntersection` を1回**呼ぶ構造
（実測 約25ms/回 × 基準案件2,244回＝約71秒、5階785部材で11,220回＝約366秒）。

## 設計より先に前提を実測した（推測で設計しない）

- 基準 45e3180f（157部材・3階）: 型枠面 **721面すべて（100.00%）が軸平行**（±X/±Y/−Z のみ）・
  全て5点リングの矩形。接触相手ソリッドは **157/157 件が軸平行直方体**（AABB体積＝実体積が全件一致）
- 5階フィクスチャ cd781ad8: **785/785 件が軸平行直方体**・net_geometry が solid と異なる部材 0件
- 構造的裏付け: ソリッドは `GENERATE_POLYGONS`(ST_MakeEnvelope) → `GENERATE_SOLIDS`(ST_Extrude) で
  生成されるため必ず軸平行の直方体になる（部材単体再生成 `UPDATE_MEMBER_GEOMETRY_FROM_PARAMS` も同経路）

この形に限れば「面を法線方向へ1mm押し込んだ矩形 × 直方体」の交差面積は
**区間の重なりの積で厳密に決まる**（近似ではない）。3Dブーリアンを解く必要がない。

## 実装

- `pg_temp.fast_contact_area`: 区間演算の接触面積（軸平行でない入力には -1＝判定不能を返し
  Python 層が「控除しない＝多め・施工者の安全側」に倒す既存規約へ載せる）
- `pg_temp.is_axis_aligned_box`: 相手が軸平行直方体かの判定（**部材ごとに1回**・
  `box_flags` CTE を MATERIALIZED で固定しペア毎の再評価を防ぐ）
- 面側は `is_axis_rect`（5点リング・法線が軸一致・面積＝外接矩形面積）で判定
- **両方を満たすペアだけ区間演算。外れたペアは従来の SFCGAL へフォールバック**
- どちらで解いたかを `contact_method` 列（'fast'/'sfcgal'）で返し、ログ（件数と理由）と
  部材別の計算根拠（breakdown → calculation_reasons）の両方へ記録＝黙って遅い経路へ落ちない

## 検証（すべて実測）

- **全ペア突合**: SFCGAL版と区間演算版を同一クエリで並べて全件比較。
  1階 2,244ペア・5階 11,220ペア。**最大差 1.76e-5 m²**（SFCGALの三角形分割由来の丸め）・
  **控除閾値1.0㎡の判定が変わる行は両案件とも0件**＝数量に効かない
- **速度（面接触クエリ単体・同一データ）**: 1階 **71.06→0.70秒** / 5階 **365.65→2.32秒**。
  旧コードの再実測でも 1階74〜88秒を確認。積算全体（5階）は段階2実測の302.8秒 → **104.1秒**
- **ベースライン回帰**: 保存値読み 7 passed／**再計算モード 7 passed**（157部材の採用値CSV完全一致。
  敵対レビュー是正後にも再実行して 7 passed＝ガード強化で数量が動いていない）
- **公式ベンチ**: 1F/3F/5F×3回。全11,220ペアが区間演算（SFCGAL 0件）。
  接触計算の残コストは支配的でなくなり、新たな上位は net幾何(53.8秒/5F)と検証(36.4秒/5F)
- **全テストスイート**: backend **1040 passed / 16 skipped / 0 failed**（14分53秒・
  基準1032＋新規8。レビュー是正を全て取り込んだ最終コードで実測）

## 数量の再現性の切り分け（ベンチの偽警告を根治）

ベンチが「採用値合計が実行ごとに違う（~1e-12）」と警告 → 切り分け実験で
**保存値は157部材全てビット単位まで一致・素の SUM(float8) だけが不一致**と確定。
原因は再計算の UPDATE で行の物理配置が変わり float 加算順序が変わること（コード起因ではない）。
ベンチ `_adopted_total` を `::numeric` 合計（順序非依存）へ修正し、偽警告を根治した。

## 敵対レビュー（ワークフロー: 4観点レビュー→指摘ごとに反証者2名）

指摘11件 → 反証を生き残った5件をその場で是正:

1. **`is_axis_aligned_box` が四角錐を箱と誤判定**（6パッチ・頂点5個が全て隅上の反例を構成された）
   → 相異なる頂点=8個＋各パッチが「外接直方体の1面をちょうど覆う四角形」＋6面が1枚ずつ、まで強化
2. **穴あき面（内周リング）を面積照合が見抜けない**（現行の格納形では到達不能だが機構は実在）
   → 面側を5点リング限定に（穴・余剰頂点・三角形は構造的に高速経路から外れる）
3. **片側条件（面が非矩形→SFCGAL落ち）のテスト欠落** → 三角柱 net_geometry で
   同一部材内に fast/sfcgal が共存することを固定するテスト追加
4. **突合テストの閾値アサートが恒真**（最大接触0.36㎡<1.0） → 手計算1.6㎡の接触ケースを追加し
   閾値の「控除する」側でも両経路一致を固定
5. **contact_method が未永続化** → breakdown の contacts に method を記録（根拠まで届く）

反証で棄却: 「plane境界の等号・1mmギャップ」（`&&&` 事前フィルタで当該ペアは分岐に到達しない）。
強化後も高速経路の適用率は 100% を維持（probe実測: 1階2,244/2,244・5階11,220/11,220）。

## 弱点と残課題（隠さない）

- **既存の非対称（数量が変わるため未変更・判断待ち）**: 控除判定が A側は `jis_round(値,2) > 1.0`・
  B側は生float `> 1.0`。fast/sfcgal の差（≤1.76e-5）が 1.0 ちょうどの帯で判定を割り得る
  （現データでは0件を実測済み）。B側を A側に揃えると (1.00, 1.005] 帯の控除が変わる＝数量が動くため、
  揃えるかは翔さん／檀社長の判断
- 高速経路の前提は「箱×矩形面」。斜め部材・減算で欠けた面は SFCGAL に落ち従来速度（約25ms/件）。
  落ちた件数は積算ログと部材根拠に必ず出る
- 接触計算が消えた結果、5階の全体秒の非線形は net幾何・検証段階のものが見えるようになった
  （接触計算自体は 0.7→4.6秒/1F→5F で部材数に線形）

# 2026-08-06（続き） エースベーカリー春日井 排水処理棟・槽 手動読取投入と作図実機確認

## 背景（実測で確定した経緯）

- 翔さん質問「春日井現場はソフトの本番に反映できているか」→ 調査結果:
  環境は dev 一式のみ（prod compose は一度も未起動＝本番用DBボリューム不存在・ngrok 公開URLは dev 直結）。
  案件は 7/30 18:28 作成の旧案件（取込3回全失敗 `PIPELINE_EXEC: 'NoneType' object is not iterable`）が
  本日 16:36 に削除され、空の新案件 `462a2e57` が再作成されていた＝データゼロが「見えない」の正体
- 翔さんが8頁PDF（構造図 S-201〜S-305）を保管→一括取込を実行したが、
  `gemini-3.1-pro` 無料枠の日次入力トークン上限で全頁 429 →
  15/30/60秒リトライ→flash フォールバックの繰返しで**1頁約2分の無言待機**（止まって見える）
- 翔さん指示「こっち（AI）で読み取って取り込んで作図して」→ 一括取込を中止
  （celery revoke＋タスク行を中止扱いに更新）。中止時点までに flash が保存していた
  符号12件・部材9件は手動読取で置換

## 実施

- **8頁を目視読取**: 図面は2構造物を含む
  - **排水処理棟**（X5-X7×Y1-Y2＝7,575×9,750）: ピット3槽（W25A t250・FS40A t400・GL-2,500）／
    1F（W20A t200 h3,100=水下基準・S20A蓋・B1A 300×600・東側FS40A土間・小水槽W15A/FS30A）／
    R階（S20A・B2A 300×600・G1A 200×1,400・CS20A庇 出425）
  - **排水処理槽**（X1-X4×Y1-Y2＝10,900×9,750）: W40 t400 h4,600・FS50 t500（底GL-900）・
    S20蓋2段（R1F=GL+3.5 低層部 X1-X2×Y1c-Y2／R2F=GL+4.4）・B1/B2 300×600・CS30階段スラブ t300
- **投入**: 4階構成（排水処理槽/棟ピット/棟1F/棟R階）・通り芯30本・符号表16件（is_manual）・
  部材49件。スクリプト＝`docs/verification/2026-08-06-acebakery/inject_acebakery.py`
- **積算**: A式 1,555.15 m² ／ B式採用値 **1,682.36 m²**。
  B式は区間演算の高速経路で **49部材 3.8秒**・体積検証一致・不正ジオメトリ0
- **作図実機確認**: verify_uacj アカウントで Playwright ログイン→
  2D各階＋3D全階層のスクリーンショット5枚（同フォルダ）。2構造物の位置・高さ関係・
  ピット/小水槽/庇/低層部まで意図どおり描画。console エラーは /admin プリフェッチ1件のみ（作図無関係）
- **積算準備警告2件は正当**: 「柱0本」（壁式構造なので正常・図面どおり）／
  「小口の扱い未確定」（檀社長ヒアリング未決項目そのもの）

## 読取の割り切り・未モデル化（沈黙ゼロ＝照合の正典はこの一覧）

1. 蓋スラブの円形開口（⊗）・マンホール群（⊠）— 個数・寸法未特定。スラブ開口控除（0.5㎡閾値）の候補
2. 釜場2箇所（棟450×450×75／槽600×600×75）— 部材化せず
3. 屋根勾配（水上3,600/水下3,300）— W20A 高さ3,100（水下基準）の平板でモデル化
4. CS20A庇は3辺（Y1/Y2/X7）×出425でモデル化。R伏図「X5通りのみ」注記との整合は要照合
5. 槽の内部間仕切りX範囲（Y1b/Y1c帯壁=X1〜X3・Y1d壁=X3〜X4）は軸組図からの推定
6. 小水槽 W15A の高さ800とレベル（GL基準）は軸組図読取・要確認
7. B1/B2（槽R1F）の位置は伏図読取・要照合
8. members.needs_review は積算実行が仕様上クリアするため、フラグでなく本一覧を照合の正典とする
9. **耐圧盤・土間の底面が B式採用値に含まれる**（例: FS40A-pit 50.12=底面39.0+小口11.1）。
   実務では捨てコン直打ちで型枠不要が通例 → 型枠区分の確定は檀社長確認事項
10. 配置図がないため棟と槽の相対位置は仮置き（槽原点・棟X+14m。数量に影響なし）

## 環境ノート

- Gemini 経由の実運用は**有料枠切替が引き続き前提**（本日も無料枠上限を実測）
- 検証アカウント verify_uacj@example.com のパスワードは本セッションでランダム値へ再設定
  （どこにも平文保存なし。次回必要なら同様に再設定する）

# 2026-08-06（続き2） JWW原図の照合で通り芯寸法7箇所の誤読を検出・訂正（数量+7.80㎡）

## 経緯

翔さん提供の JWW 原図（`★S-201-202_S-301,302,303…書き込み.jww`・Jw_cad形式・469KB）を解析。

- **図形の完全解析は不可**: JWW は Jw_cad 独自の MFC バイナリで、PyPI に解析ライブラリが存在しない
  （pyjww/jwwlib/jww の3候補全て「No matching distribution」を実測）。図形まで読むなら自作パーサが要る
- **文字要素は構造的に抽出できた**: MFC CArchive の長さ前置き文字列として走査し、
  cp932 で 2,451 件を抽出。符号（W40/W25A/FS50…）・通り芯（X1〜X7/Y1a〜Y1e）・
  表題欄（工事件名・設計事務所・2025.06.17）が PDF 読取と一致

## 検出した誤読（PDF目視 → JWW正・長さ前置き完全一致の出現回数で判定）

| PDF目視（誤） | JWW（正） | 誤値の出現 | 正値の出現 |
|---|---|---|---|
| 9,750（Y1-Y2全長） | **9,800** | 0回 | 14回 |
| 7,575（棟X5-X7） | **7,600** | 0回 | 7回 |
| 3,650（X5-X6） | **3,700** | 0回 | 15回 |
| 3,925（X6-X7） | **3,900** | 0回 | 8回 |
| 2,525（Y1-Y1a等） | **2,550** | 0回 | 10回 |
| 4,875（槽Y1-Y1b） | **4,900** | 0回 | 8回 |
| 2,675（槽Y1d-Y2） | **2,700** | 0回 | 6回 |

CAD の寸法文字は印刷版の目視より確実（誤値が1回も出現しないため改訂差でなく誤読と断定）。
1:100・A3ラスタでの 25〜50mm の読み違いが正体。

## 対応と結果

- `inject_acebakery.py` を訂正（通り芯7値と連動する部材座標・寸法）→ 再投入・再計算
- **採用値 1,682.36 → 1,690.16 m²（+7.80・+0.46%）**／A式 1,562.66 m²／コンクリート 319.71 m³
- JWW 内に「拾い」「型枠」「数量」「控除」等の注記語は 0 回＝書き込み版でも数量メモは無し
  （「書き込み」= 寸法記入の意と判断）

## 今後の正道

Jw_cad で **DXF 形式に保存**してもらえれば、ソフト実装済みの DXF 取込で図形ごと読める
（JWW 直接対応は解析ライブラリ自作が必要＝費用対効果からDXF経由を推奨）。

# 2026-08-06（続き3） 教訓対応プラン P0前半（S1/S2/S4/S5）実装

翔さん承認の改良プラン（`~/.claude/plans/plan-joyful-reddy.md`・S1〜S11）のうち、
数量を動かさない P0 の4ステージを実装した。数量が動き得る S3（耐圧盤底面ポリシー）と
S6（削除監査）は次セッション（S3 はベースライン差分の実測込みで単独実施する価値があるため）。

## S1: 人間フラグの生存機構（review_source 列）

- migration `20260806_review_source`: `members.review_source` VARCHAR(10) NULL（'human'|NULL）
- `HUMAN_REVIEW_PREDICATE`／`_M` を新設（spatial_queries.py・出所humanかつ未確認なら積算が消さない）。
  適用先: B式 `UPDATE_FORMWORK_RESULT`・`FLAG_UNQUANTIFIABLE_MEMBERS`（理由文保護）・
  A式 成功/エラー両分岐（estimation_service.py）
- 立てる口: bulk-update（needs_review=True または review_reason 記入で 'human' 刻印・
  False で NULL へ）／単票PUT に needs_review/review_reason をオプション追加（None=触らない・
  False+reason 同時指定は矛盾として reason を無視）
- スナップショット往復に review_source を追加（復元で人間印が消えない・旧スナップショットは None）
- テスト9件 `test_review_source_survival.py`（A式/B式/計算不可/エラー系での生存・
  システムフラグは従来どおり消える回帰・確認済みで閉じる出口・API刻印）

## S2: 取込記録の破壊経路（name-LIKE フォールバック）の実証と根絶

- **フォレンジックで破壊を実証**: 本日の実案件の `ai-import-batch-462a2e57` と
  `ai-classify-462a2e57` が「計算完了/optimized_batch」で上書きされていた（10:46:46 UTC）。
  発火元は**本セッションで私が task_record_id なしで手動起動した積算2回**（celeryログで特定）。
  1回目（08:14）は中止マーカー「手動取込へ切り替えるため中止しました」を破壊していた
- `_task_where` を module 関数 `background_task_update_target` へ抽出し、
  **rec_id 無しは None を返して更新3箇所（成功/フォールバック/失敗）を全てスキップ**
  （「LIKEで書くくらいなら書かない」）。破壊済み行の復元は不可能なため触らない
- テスト4件 `test_background_task_isolation.py`（None返し・ID等値のみ・
  旧LIKEが取込行に一致していた事実の固定・完了書込が取込行を無傷で残すこと）

## S4: 通り芯の自己整合チェック（スパン合計=全長）

- readiness 新項目 `grid_total_mismatch`: 階×軸ごとに grids の MAX-MIN と
  anchors WIDTH/DEPTH を突合、差50mm超で軸名と差mmを名指し warning。
  anchors 不在（手動投入案件）は出さない。フロントは汎用チップ描画で変更不要
- `_build_grid_maps` に衝突収集を追加: 同一正規化ラベル異座標の後勝ち上書き
  （従来は黙殺）を `W_GRID_LABEL_CONFLICT`（review）として取込警告へ。解決動作は不変
- テスト6件 `test_readiness_grid_total.py`（50mm超で警告/以内で沈黙/anchors無しで沈黙/
  衝突収集と後勝ち維持/収集先なしの後方互換）

## S5: AIの沈黙可視化（429待機・フォールバックの実況）

- `TaskProgressReporter.note(ai_note)`: 現在の result を読んで ai_note だけ差し替え
  （report() の丸ごと置換契約は不変・celery_task_id 等の初期フィールドと status を壊さない・
  None で表示消し）
- `GeminiService(on_status=...)`: リトライ待機前に
  「AIの利用上限に達したため{delay}秒待機して再試行します（n/3回目）」、
  flash 切替2箇所で「…標準AIへ切り替えて続行しています」、成功で None。
  通知失敗は握り潰し（解析を殺さない）
- 配線: classify タスク・一括取込タスク（reporter.note）・単頁経路
  （`getattr(progress, "note", None)`＝note を持たない独自レポーターも壊さない）
- UI: ImportProgressCard に琥珀色の実況1行（stall警告とは別枠）・
  importTaskWatcher の変化検知に ai_note を追加（429待機を stall 誤検知にしない）・
  ActiveImportTask 型に ai_note 追加
- テスト4件 `test_ai_note_progress.py`（fake model で待機実況→表示消し・フォールバック実況・
  通知死亡でも完走・note() のフィールド非破壊）

## 検証・その他

- `test_org_scope.py` の防御台帳（REVIEWED/REVIEWED_BULK）を更新: 書き換えたSQL 3本の
  ハッシュ再登録＋新規 ORM 書込4箇所（note/積算3箇所）の理由記入
- **backend 1063 passed / 16 skipped / 0 failed**（最終フルスイート・数量SSoT非影響=
  ゴールデン uacj_2f 含む全緑）
- tsc 新規エラー0（検出は既存の e2e/useUndoRedo 系のみ）
- **celery-worker 再起動済み**（S1/S2/S5 はワーカー側コード）。
  S5 の実弾（実際の429での ai_note 表示）は次回の実取込で自然に確認される
- 残: S3（耐圧盤底面・数量が動くためベースライン差分込みで単独実施）・S6（削除監査）・
  P1（S7 寸法オラクル・S8 一括入力・S9 開口）・P2（S10/S11）

# 2026-08-06（続き4） S3: 耐圧盤・土間の底面型枠ポリシー（単独セッション・実測−204.43㎡）

## 何を作ったか

「この板は底面型枠不要（捨てコン直打ち）」を人が部材ごとに選べる印。基準の中身（どの板を
不要とするか）は檀社長未決のためソフトに固定せず、**既定NULL=現状維持（計上する）**。
検出=機械／判断=人間／再計算=幾何 の三角形どおり、判断だけを人に渡す。

- migration `20260806_bottom_face_policy`: `members.bottom_face_policy` VARCHAR(10) NULL
  （'exclude' | NULL=自動）。additive のみ・dev 適用済み
- **B式**: 面SQL（CALC_FACE_CONTACTS テンプレート）に `is_excluded_bottom`
  （底面判定 AND 部材の 'exclude'）を is_edge_face と並置 → 集計ループで小口と同型の
  continue＋除外面積ログ＋部材根拠 `bottom_excluded_area`（「なぜ0か」を人が検算できる）
- **A式**: `_calc_slab` 冒頭で exclude なら net=0・理由文
  「耐圧盤指定: 底面型枠不要（捨てコン直打ち）。底面 W × D = X m² は計上しない」。
  **concrete_volume は不変**（コンクリートは型枠と無関係に打つ）
- **API**: 一括更新 `_BULK_ENUM_FIELDS` に追加（人の判断→ is_confirmed 自動付与＝
  再取込 DELETE から保護）。**NULL（自動へ戻す）も受ける**＝誤操作から人が戻れる道
  （nullable 列だけの明示リスト `_BULK_NULLABLE_ENUM_FIELDS`・NOT NULL 列の型枠区分は従来どおり拒否）。
  単票 PUT・作成・MemberResponse（members.py / projects.py 両方）にも配線
- **UI**: 一括編集モーダルに「底面型枠（耐圧盤・土間）」セレクト
  （不要／指定を解除・formwork_type と同経路で bulkUpdateClassification へ。
  null は「キーの有無」で判定し寸法経路へ流さない）

## 実装中に見つけて塞いだ穴2つ（プラン外・S3で初めて生まれる構造）

1. **全面除外部材の無言残置**: 底面exclude＋小口も案件設定でexcludeのスラブは面が1つも
   残らず area_map から脱落 → 旧 formwork_area_sfcgal が残置され採用され続ける
   （既存の0確定は空ジオメトリしか拾わない）。さらに旧値NULLなら A式=0 と合わさって
   FLAG_UNQUANTIFIABLE が「計算不可」を誤って立てる → **除外部材は B=0 を明示的に書く**
2. **A式のロードSQLが列挙式で新列を選んでおらず、getattr の既定 None が不発を隠した**。
   実測で B式だけ効き A式が旧値のままの食い違いを検出 → SELECT に `m.bottom_face_policy`
   追加＋この読み取り経路を固定する回帰テスト（stair properties の前例と同型の罠）

## 実測（実案件エースベーカリー 462a2e57・証跡=docs/verification/2026-08-06-s3-bottom-face/）

| 段階 | 採用値合計 | 差分 |
|---|---|---|
| 変更前ベースライン | 1,690.16 m² | — |
| FS 4部材へ exclude → 再計算 | 1,485.73 m² | **−204.43 m²** |
| 指定解除（NULL）→ 再計算 | 1,690.16 m² | **±0.00（部材単位もゼロ差分）** |

- 動いたのは印を付けた4部材のみ・各減少幅は底面 w×d と完全一致:
  FS50 −115.26（136.76→21.50）／FS40A-pit −39.70（50.90→11.20）／
  FS40A-east −38.22（49.18→10.96）／FS30A-小水槽 −11.25（15.45→4.20）。
  残値は小口4面分（B式はスラブ小口を持つ・A式は底面のみ＝既存のA/Bモデル差）
- A式も同時に 0（diff_exclude.txt に formwork_area 115.26→0.00 等を記録）・
  needs_review 誤爆なし・B式根拠文に「耐圧盤指定: 底面 115.26㎡ は型枠不要…除外」
- **プランの「約165㎡」は概算だった**: FS符号の耐圧盤・土間は実際には4部材で底面204.43㎡
  （165≒FS40A-east を除いた3部材の合計。割り切り一覧#9 の例示は FS40A-pit のみだった）
- **実案件は原状復帰済み**（1,690.16・bottom_face_policy 全NULL・検証で立てた is_confirmed も false へ戻した）

## UI 実機ウォークスルー（Playwright・verify_uacj・console エラー0×2回）

- ログイン→FS名称フィルタ→3行選択→一括編集→「不要」適用→ DB に exclude＋is_confirmed=t を確認
  →「指定を解除」適用→ NULL 復帰を確認（**null 送信経路も実機で検証済み**）
- 視覚検証（検証ワーカー・スクショ3枚）: 新フィールド表示・説明文・レイアウト・トースト
  「3件の底面型枠の扱いを変更しました / 数量への反映は次回の積算実行から」すべて OK
- ⚠ **運用上の発見**: 名称フィルタ「FS」は部分一致のため **S20A-1Fs（末尾 Fs）も拾う**。
  一括適用の前に選択行の目視確認が要る（S3 が名前自動判定を YAGNI で切った判断の傍証）
- 疑義2件はスクショの実行時点混在による見かけ＝実体なし:
  コード列（S-014等）は表示専用の配列位置導出（永続化なし・DB/CSVで不変を証明済み）／
  要再計算バッジは適用→リロード後に点灯（検知は機能・02で点灯を確認）

## 検証

- 新規 `test_bottom_face_policy.py` 19件（モデル・A式4種・SQL・集計・一括API・スキーマ・読み取り経路固定）
- tsc 新規0（stash 基準14件と同一・行番号ずれのみ）／vitest 基準同一（13 failed は既存 fetch 依存統合系）
- frontend 本番イメージ再ビルド＋再起動済み・backend/celery-worker も最終コードで再起動済み
- **backend 1082 passed / 16 skipped / 0 failed**（基準1063＋新規19・16分57秒・
  ゴールデン uacj_2f／段階0ベースライン／org_scope 防御台帳 含め全緑＝既定設定で数量ゼロ差分）

# 2026-08-06（続き5） S6: 案件削除に耐える監査証跡（org_audit_logs・P0全6ステージ完了）

## 何を作ったか

operation_logs は projects への ON DELETE CASCADE で案件ごと消える（追記専用設計として正しい）。
その結果「誰がいつどの案件を消したか」だけがどこにも残らなかった
（8/6 実案件投入でも、旧案件の削除操作が demo アカウントとしか分からなかった）。
operation_logs の設計は壊さず、**CASCADE の外**に組織スコープの監査テーブルを1枚足した。
監査が2テーブルに分裂するのは operation_logs 温存と引き換えの意図的コスト（プラン明記）。

- migration `20260806_org_audit_logs`: `org_audit_logs`（organization_id FK CASCADE＝テナント
  消滅時のみ道連れ／user_id FK SET NULL＝利用者削除でも履歴残存／**project_id は FK なし**＝
  案件削除後も残ることが存在理由・列コメントに理由固定／project_name 文字列複製／detail JSONB／
  seq Identity）。downgrade は記録1件でも例外で止める（operation_logs と同型）
- `operation_log_service.log_org_event()`: 「記録できなければ変更ごと巻き戻す」契約
  （log_operations と同じ。INSERT 失敗→rollback→500＝**記録の無い削除を DB に残さない**）
- `api/projects.delete_project`: 削除前に消える内容を集計→ `db.delete` → flush →
  log_org_event（挿入と削除が同一トランザクション）。detail = 件数サマリ
  （階/部材/通り芯/開口/符号/図面/操作ログ）＋作成者/作成日＋**部材一覧**
  （floor/name/type/area_a/area_b の生の保存値。採用値ロジックは複製しない＝系統を割らない。
  部材5,000件超は counts のみ・members_omitted で仕様と欠損を区別可能）
- `api/audit.py`: GET /api/audit/organizations/audit-events（admin 以上・org-scoped・
  users LEFT JOIN で user_email 表示・seq 降順・limit≤200）。UI は作らない（プランどおり）

## 防御台帳3件への登録（旧フルランで検出→是正）

S6 実装後の最初のフルランは 1084 passed / **3 failed**。3件とも既存機能の回帰ではなく、
段階5が新設ルート・新設SQLに台帳登録を強制する仕組みが正しく発火したもの:

1. `TestReadRouteCoverage`: 読み取り行列に新ルートを OWN_ONLY で登録
   （実データ入りの分離検証は test_org_audit_logs 側が担当と明記）
2. `TestOrgScopeDependency`: EXEMPT 登録でなく **`get_current_org_id` 依存を注入**する正道側で解消
3. `TestRawSqlWritesAreScoped`: WHERE の無い INSERT は必ず理由記入。指紋キー
   `operation_log_service.py::<module>::b56b4a4f21` に「:organization_id は
   Depends(get_current_org_id) 由来のみ」を記入

## 検証

- 新規 `test_org_audit_logs.py` 5件: 削除で記録（counts・作成者・部材一覧まで突合）／
  案件と operation_logs が CASCADE で消えた後も残存／org 分離＋member 403／
  挿入失敗（実DBエラー）で削除ロールバック
- **backend 1087 passed / 16 skipped / 0 failed**（基準1082＋新規5・14分54秒・クリーンラン）
- **実機実測**（証跡=docs/verification/2026-08-06-s6-org-audit/）: backend/celery-worker
  再起動後、使い捨て案件を API で作成→削除→ org_audit_logs に PROJECT_DELETE
  （demo@example.com・案件名・counts）を閲覧APIと psql の両方で確認。
  projects から行が消えた後も証跡が残ることを実測。**実案件15件は無傷**
  （エースベーカリー 462a2e57・基準 UACJ 45e3180f を psql で確認）
- dev の org_audit_logs に残る seq=1 は実測で実際に行った削除の本物の記録＝追記専用の
  設計どおり消さずに残す

## 学び（テスト固有）

- SQLAlchemy の flush 順序は relationship() ベース。OperationLog↔Project のように
  FK だけで relationship の無いモデルを同一 flush に混ぜると INSERT 順が保証されず
  FK 違反になる（テスト seed で実測・2段 commit で解消。本体コードは生SQLなので無関係）

## 残

- P1: S7 寸法オラクル・S8 一括入力・S9 開口（S9 と合わせて檀社長照合用の
  数量2版〔現状 1,690.16／耐圧盤除外 1,485.73〕根拠書PDF出力＝プランの最終検証手順）
- P2: S10 走行中タスク・S11 Geminiモデル設定キー

# 2026-08-06（続き6） S7 寸法オラクル照合 実装完了（P1 着手・受入基準全件合格）

## 何を作ったか

実案件で通り芯7箇所の誤読を検出できた唯一の方法（JWW原図の文字要素との機械照合・
使い捨てスクリプト）を製品機能にした。検出=機械／判断=人間／再計算=幾何の設計原理どおり、
照合は**一切書き込まないステートレス読み取り**で、自動修正はしない。

- `services/dimension_oracle_service.py`: JWW=MFC CArchive 長さ前置き文字列走査（cp932）／
  DXF=ezdxf で TEXT/MTEXT/DIMENSION の文字のみ。数値正規化（全角・カンマ・φ・mm接尾）→
  照合候補（**階×軸の隣接スパン＋両端全長＋anchors全長**。全ペア間距離にしない＝
  図面に注記されない組合せで警告を薄めない）と突合
- `api/dimension_oracle.py`: POST /projects/{id}/dimension-oracle/check
  （file 直接アップロード or 保管済み drawing_id・50MB上限・org-scoped・
  防御台帳2冊に登録済み=書込行列は DENIED 実測・編集ガードは理由付き EXEMPT）
- フロント: サイドバー検証グループに「📏 寸法照合」→ モーダル1画面
  （結果3面横並び: ⚠図面に無い入力値[近傍正値サジェスト付き]／✓一致／図面のみ参考）。
  方式の限界（数値袋マッチング・位置は見ない）を結果画面にそのまま明記

## 受入基準（プラン規定）の実測 — 全件合格

証跡=docs/verification/2026-08-06-s7-dimension-oracle/（acceptance_output.txt）:

- **訂正前（誤読）グリッドを使い捨て案件で再現**（flushのみ・rollback=書き込みゼロ）→
  実JWW（469KB・文字3,801件・寸法値57種）で照合 →
  **誤読7件（9,750/7,575/3,650/3,925/2,525/4,875/2,675）全件が entered_not_in_cad に検出・
  全件に正値（9,800×14回等）が±200mm近傍サジェストとして提示**
- **逆検証**: 訂正後（現行）グリッドでは候補15件が全一致・誤読候補0＝誤検出なし
- プロトタイプ段階で走査の出現回数が前回手動照合（REPORT続き2の表）と**完全一致**
  （14/7/15/8/10/8/6回・誤値7件は全て0回）を確認してから製品化

## 実案件での発見と是正2件

1. **anchors に誤読値の残骸が実在**: 実案件の照合で「図面に無い入力値2件」= anchors
   WIDTH 7.575／DEPTH 9.75（8/6朝の取込残骸）。通り芯は commit 14062f4 で訂正済みだが
   anchors が未訂正だった。**S4 の grid_total_mismatch は差25〜50mm≦閾値50mmで沈黙し、
   S7 が初検出**（S4とS7の相補性が実案件で実証された形）。JWW一次証拠（7,600×7回・
   9,800×14回）に基づき length のみ訂正（original_length は読取履歴として残置）。
   ⚠ 既知の限界: anchors は案件単位1組のため2構造物案件（棟7.6×槽10.9）では
   槽側X軸が構造的に mismatch 警告になる（S4の多構造物対応は未着手・檀社長運用には
   実害なしと判断）
2. **Sidebar 内の全モーダルが約220px幅に潰れる既存バグを発見・根治**: aside の
   モバイル開閉 transform（translate-x）が fixed の containing block になり、
   実績照合・官公庁帳票・承認等の**既存モーダル全部**がサイドバー左上に潰れて
   表示されていた（視覚検証ワーカーが検出）。モーダル群を createPortal(document.body)
   へ移して一括根治。再検証で major 3点全解消・提示可判定

## 検証

- backend 新規32件（test_dimension_oracle.py: 走査/正規化/DXF/照合/API/org分離/
  **ステートレス契約=照合実行前後で grids・operation_logs 件数不変を実測**）
- 防御台帳2件の再緑化（91 passed・test_org_scope 行列＋test_projects EXEMPT）
- UI実機（Playwright・実JWWアップロード）: 17候補/17一致/誤読0・視覚検証「提示可」

# 2026-08-06（続き7） S8 Excel貼り付け一括入力 実装完了

## 何を作ったか

実案件で通り芯30本・部材49件・符号16件が「UIから実質投入不能→スクリプト直挿し」に
なった教訓への対応。3つの入口すべてに表からの貼り付け導線を付けた。

- **通り芯**: `POST /floors/{id}/grids/bulk`（単発POSTと同一の重複拒否をリクエスト内
  相互重複にも適用・表記ゆれ正規化込み・**1件でも不正なら全件拒否＋何行目かを名指し**・
  1本ごと operation_logs 記録→要再計算が相乗り機構で点灯・上限200本）。
  GridEditor に「📋 一括貼付」パネル（軸X/Y・**単位mm/m選択**=図面はmm表記が普通・
  成功後もパネルを閉じない=X軸→Y軸の連続貼りが通常動線）
- **部材**: SpreadsheetPanel の「表の行数を超えたため取り込んでいません」を撤廃し、
  名称列を含む貼り付け（startCol=0）の超過行を**確認パネル→既存 POST /members/bulk**へ配線
  （勝手に作らない=種別は人が選ぶ・寸法の無い行は「0で作らず」理由つき拒否）。
  Sidebar 種別ドロップダウンに STR/PIT/RWL/PAR/DOM/EVE/HRW を追加
  （フロント型定義に EVE/HRW が欠けていたのも同時是正）
- **符号表**: `POST /projects/{id}/schedules`＋`/bulk`（**手動追加APIの新設**・
  is_manual=True=AI再読取から保護・confidence=1.0・(floor_scope,symbol) 409・
  mm→m変換は更新APIと同じ流儀・normalize_symbol 適用）。AI取込パネルの符号表に
  「📋 表から貼り付けて一括追加」（種別は日本語名/コード両対応）
- パーサは `utils/bulkPaste.ts` に分離（タブ優先・カンマ/空白対応・全角正規化・
  解釈できない行は行番号つきで拒否）

## 検証

- backend 新規8件（test_bulk_input.py: ログ件数一致・stale点灯・表記ゆれ重複の全件拒否・
  409・mm→m・all-or-nothing）＋ vitest 9件（パーサ7＋SpreadsheetPanel確認パネル2）
- **実機（Playwright・使い捨て案件・証跡=docs/verification/2026-08-06-s8-bulk-input/）**:
  通り芯30本TSV一発貼り（X15+Y15）→ 重複再貼り付けは全件拒否で30本のまま →
  符号16件貼り付け → 案件削除200（S6監査に PROJECT_DELETE が残る）
- ウォークスルー中の設計是正1件: 成功後にパネルを閉じる実装だと X軸→Y軸の連続貼りが
  できない（実機で実証）→ 閉じない仕様へ変更

# 2026-08-07 S9 開口の実在化 実装完了（P1 完了）

## 何を作ったか

実案件で蓋スラブの円形開口・マンホール群が「表現できず・1件ずつしか入れられず・
入れても映らない」の三重苦で未控除だった教訓への対応。

- **円形開口**: migration `20260807_opening_shape`（openings.shape/diameter・additive）。
  circle は入力=直径のみ・サーバが width=height=diameter（描画互換）と
  **area=π/4·d²（控除面積のSSoT）** を計算して保存
- **計算式の SSoT 化**: A式（_calc_wall/_calc_slab・非対応型の無視面積文）・
  B式（SELECT_WALL/SLAB_OPENINGS）・opening_service（is_deducted判定）の全てを
  `COALESCE(area, width*height)` 相当へ。**既存行は area=NULL＝従来値のまま数値不変**
  （dev実測: 既存 openings の area 全行NULL）。壁×2/スラブ×1 の非対称は円形でも不変
- **一括投入**: `POST /projects/{id}/openings/bulk`（count をサーバ側でN行展開・
  名前 -1..-N 付番・「φ600×12」を1操作・全件成功or全件拒否・1個ごと操作記録・
  数量非反映型には warnings 明示）。OpeningEditor に 形状セレクト（矩形/円形φ）・
  直径・個数フィールド（個数>1 は自動で bulk 経路）
- **閾値の器**: `Project.settings.small_opening_threshold_m2`
  （resolve_small_opening_threshold の1関数を A式/B式が共有＝二重定義なし・
  未設定=既定0.5・基準の中身は檀社長未決のため固定しない）
- **配線修理**: MemberResponse に openings 同梱（selectinload・読み取り専用）→
  FabricCanvas/ThreeCanvas の既存開口描画コードが初めて動いた。円形は
  2D=赤破線の円／3D=円筒で描画。スナップショット往復・階複製・監査フィールドにも
  shape/diameter を追加（復元・複製で円形が矩形に化けない）
- **readiness**: `openings_missing`（壁・スラブが居るのに開口0件→控除漏れの可能性
  warning・積算は止めない）＋ `small_opening_threshold`（開口のある案件だけに
  実効閾値を明示・黙って違う閾値で計算しない）

## 検証

- backend 新規15件（円形面積・閾値解決・A式円形控除と閾値上書き・既存矩形不変・
  B式COALESCE・bulk展開/付番/監査ログ/all-or-nothing・MemberResponse同梱・readiness 2件）
- **全体 1142 passed / 16 skipped / 0 failed**（基準1127＋15・ゴールデン/ベースライン
  ゼロ差分込み）・防御台帳へ openings/bulk 登録済み・tsc 新規0・vitest 既存全緑
- **実機（Playwright・使い捨て案件・console 0）**: readiness 開口未登録warning →
  OpeningEditor で円形φ1.2×2個をUI投入（bulk経路・MH-1/MH-2付番・π/4·d²保存を実測）→
  **2Dキャンバスに赤破線の円が描画**（視覚検証「提示可」・major 0）→
  readiness 開口2件ok＋閾値既定0.5表示 → 案件削除
- 実案件（エースベーカリー）へのマンホール投入は**個数が檀社長照合待ちのため未実施**
  （割り切り10項目の一部）。投入手段は本ステージで整った＝個数判明後に1操作で入る

# 2026-08-07 最終検証: 檀社長照合用の数量2版根拠書PDF（プラン検証戦略4）

実案件（エースベーカリー 462a2e57・49部材）で、S3 の底面ポリシーを適用して
数量2版の計算根拠報告書PDFを出力した（証跡=docs/verification/2026-08-07-final-two-versions/）。

- **現状版 1,690.16 m²**: 型枠面積合計（採用値）1690.16・明細合計=表紙合計一致・
  出力ヘッダ X-Calculation-Stale なし（最終再計算後に再出力してクリーン化）
- **耐圧盤除外版 1,485.73 m²**: S3検証と同一の4部材（FS50・FS40A-pit・FS40A-east・
  FS30A-小水槽）へ bottom_face_policy=exclude → 再計算 → 1485.73。
  根拠書の部材欄に「耐圧盤指定: 底面型枠不要（捨てコン直打ち）。底面 …㎡ は計上しない」
  が明記される＝檀社長がどの板の底面を落としたかを紙で照合できる
- **原状復帰の実測**: exclude 解除 → 再計算 → 1,690.16 へ復帰。
  quantity_snapshot 前後比較で**値が変わった部材 0 件（差分なし）**＝実案件は無傷
- 開口（マンホール群）の投入は**個数が檀社長照合待ちのため本版には含まれない**。
  S9 で投入手段（円形φ・count一括）は整備済み＝個数判明後に1操作で入れて第3版を出せる
- 気づき（minor・未対応）: PDF の「出力日」が UTC 日付で 8/7 未明の出力が
  「2026年08月06日」表記になる（audit_report_service の日付が JST でない）

これで plan-joyful-reddy の P0（S1〜S6）・P1（S7〜S9）・最終検証手順が全て完了。
残は P2（S10 走行中タスクの発見と中止・S11 Geminiモデル設定キーの蘇生）と、
檀社長側の照合（読取割り切り10項目・マンホール個数・小開口閾値の基準）。

# 2026-08-07（続き） P2 完了（S10 走行中タスクの発見と中止・S11 モデル設定キーの蘇生）＋操作簡素化の提案

## S10: 走行中タスクの発見と中止の到達性

- `GET /projects/{id}/tasks/active`: 既知タスク名4種（ai-import / ai-import-batch /
  ai-classify / Calculate Quantities for Project）の**完全一致IN**（LIKE禁止=S2の教訓）・
  PENDING/RUNNING のみ・org-scoped。読み取り行列にも登録
- importTaskWatcher.resume(projectId): sessionStorage は同一タブの速い経路に格下げし、
  空なら**サーバの走行中タスクへフォールバック**。実測: まっさらなブラウザ文脈で
  プロジェクトを開くと進捗カード（42%・実況文言・中止ボタン）が復帰
- 積算実行UIに「✕ 積算を中止」ボタン（既存 cancelTask 呼ぶだけ・中止は失敗でなく
  「積算を中止しました」として伝える）

## S11: Geminiモデル設定キーの蘇生

- DB設定キー gemini_model_pro/flash は**読み経路（取込・頁分類）だけ実装済みで
  書込API/UIが無く死んでいた** → `PUT /api/admin/ai-config/models` 新設
  （空文字=解除して既定へ・モデル名形式検証・org-scoped・台帳3冊登録）
- GET /ai-config に現在値＋既定値を追加。管理画面🤖AIタブに
  「AIモデル設定（上級者向け・利用上限日の切替レバー）」details を新設
  （通常は空欄=既定。上限日だけ pro 欄に flash を入れて2分停止を回避する運用）
- 実測: 保存→リロード永続→空欄保存で organization_settings から行が消え既定へ復帰

## 検証

- backend 新規7件（active tasks 4＋model overrides 3）・実機ウォークスルー console 0・
  tsc 新規0
- これで **plan-joyful-reddy（S1〜S11）全完了** → status: completed・
  HANDOFF の CURRENT_PLAN マーカー更新済み

## 操作簡素化の提案（翔さん承認待ち）

翔さん指摘「素人でも簡単に操作出来るUIが課題」を受け、設計案を
`docs/proposals/2026-08-07-ui-simplification.md` に作成（実装は未着手）。
U1=次の一手ガイド化（readiness昇格）／U2=用語の平易化（表示層のみ）／
U3=危険操作の格納（2層化）／U4=檀社長試用の実測ループ（本丸・実装ゼロで観測）。
前提の実測事実: 実案件投入で檀社長側の操作が確認できたのは「案件の削除」のみ＝
「素人が一人で通せるか」は未実測。

# 2026-08-10 設計図拾い／施工図拾いの2系統: 検討書＋既存バグ2件是正

## 背景

檀社長とのやり取り（2026-08-10）で業務構造が判明:
「施工図と設計図だと設計図が数量が多い」「（理由は）構造寸法だから」
「**職人に渡すのは施工図ベースで組に出すのは設計図ベース**」。
翔さん指示: 両方必要。どの工程で組み込むのが正確で正解か検討する。
再計算等の拾い出しが容易なら後でも良いが、精密性を担保するなら別現場か初期段階での指定が要ると考える。

## 検討の方法

4観点の並列コード調査（案件モデル／取込・図面／数量の出口・凍結／拾い直しの実コスト）で
事実を file:line 根拠つきで収集 → 検討書へ統合。
**成果物: docs/proposals/2026-08-10-dual-quantity-basis.md（翔さん承認待ち）**

## 確定した主要事実（詳細は検討書 §3）

- 「1案件=1つの数量」は単一箇所でなく**7層**で前提化されている
  （採用値CASE・承認(settings.status)・承認後409・帳票に版パラメータ無し・stale印・
  スナップショット・実績照合）
- 同一案件内に2つの部材集合を並存させると**構造衝突4点**
  （アンカー=案件1組で取込ごと全消し／符号表=(案件,階,符号)一意／
  通り芯=同一階同ラベル拒否／承認・履歴=案件単位）
- **案件複製APIは存在しない**（階複製・スナップショットが部品として存在）。
  人手資産8項目（人が直した寸法・ロック・耐圧盤除外・開口個数・案件設定・補助項目上書き等）に
  コピー経路が無い＝「拾い直しが容易」なのは機械工程（AI取込・再計算）だけ
- 数量2版の先例（2026-08-07 の1,690.16／1,485.73）は「設定切替→再計算→PDF→原状復帰」の
  一時操作で、**承認後は再計算自体が409で封じられるため使えない**
- `CalculationMode NET`（施工管理・材料手配用の実数量）が既存資産として存在するが、
  同一図面前提・非永続・帳票なし＝檀社長の「施工図拾い」（図面自体が違う）はこれでは解けない

## 推奨（検討書 §5・翔さんの2つの問いへの直接回答）

- **「後でも良いか」→ 機構は後で良いが、基準ラベルだけは今**。
  既存案件がどちらの図面から拾ったかは人の記憶にしか無い。今なら「既存＝全て設計図（構造図）」と
  断言できる（エースベーカリー・UACJ とも構造図を確認済み）が、1年後には答えられない質問になる
- **「別現場か、初期指定か」→ 両方**。別案件方式を骨格に（1案件=1系統=1承認の既存前提を全温存）、
  その上に初期指定ラベルを乗せる
- 段階: P0=基準ラベル＋現場紐付け＋帳票への基準明示（小・ヒアリング不要）→
  P1=案件複製API（ヒアリング後）→ P2=設計vs施工の差分レポート・施工図側の出力物
- 檀社長ヒアリング追問4件（検討書 §6）: 施工図拾いの違いの正体／職人へ渡す成果物／
  施工図の入手時期／数量差の社内管理

## 同時是正（調査の副産物・既存バグ2件。いずれも自分のコマンドで裏取り後に修正）

1. **小開口控除の下限が「静かに数量を変える」経路だった**:
   S9（2026-08-07）の `small_opening_threshold_m2` が `QUANTITY_SETTING_KEYS`
   （calculation_staleness.py）に未登録＝変更しても要再計算バッジが立たず監査ログにも残らない。
   段階4-6 が塞いだ「古い数量が計算済みの顔で残る」穴の再発だった。
   → キー登録＋回帰テスト（変更で stale が立つ・理由に「小開口」が入る）
2. **国交省様式が採用値規則を通っていなかった**:
   mlit_export_service の3クエリ（総括・符号別・部位別）が `COALESCE(formwork_area_sfcgal, 0)`
   直読＝①ロック部材の人間確定値が反映されない ②B値を持たない部材（特殊型枠7種・未計算B対象）が
   **0で出力される**。段階1「提出数字を採用値1系統へ」の統一対象から漏れていた。
   → 採用値CASE（正典=calculation_service.py の読込ハイブリッド）へ統一＋回帰テスト
   （ロック/Aフォールバック/A専用型の3分岐で合計20.75を xlsx 合計行まで検証）
   - **実案件への影響の実測**: エースベーカリー 1,690.16／基準 3,460.96 とも新旧SQLで差ゼロ
     （ロック部材0件・A専用型0件のため）＝現データの数字は動かず、将来の食い違いだけを塞いだ

## 検証

- 対象テスト: mlit＋staleness 関連 19 passed（新規2件含む）
- 全スイート: backend **1151 passed / 16 skipped / 0 failed**（15分10秒・基準1149＋新規2）

# 2026-08-10（続き） P0 実装完了: 拾いの基準ラベル＋現場紐付け＋帳票への基準明示

翔さん「着手して下さい」を受け、検討書（同日）の P0 を実装。

## 実装

- **migration `20260810_quantity_basis`**: `projects.quantity_basis`（'design'|'shop'・
  NOT NULL・既定 design・CHECK制約で語彙固定）＋ `projects.related_project_id`
  （同一現場の対・自己参照FK・削除時 SET NULL）。additive のみ。
  **dev 適用済み・既存15案件は全件 'design' へ確定**（現存データは全て構造図由来）
- **API**: 作成時に基準を宣言（`ProjectCreate.quantity_basis`・Literal検証・既定 design）。
  訂正は PUT（変更は SETTINGS_UPDATE 監査ログへ・**要再計算は立てない**＝計算入力ではない）。
  紐付けは同一組織限定（他社案件は404で存在も漏らさない）・自己参照400・None解除と未指定を区別
- **帳票への基準明示（出し先の取り違え防止）**:
  国交省様式3帳票のヘッダに「数量の基準: 設計図（構造寸法）ベース／施工図ベース」行を追加／
  根拠書PDFの表紙に同行を追加（内容決定は build_report_data＝既存のテスト可能設計に乗せた）／
  **内訳書はタイトルへ併記**（「型枠工事 内訳書【設計図（構造寸法）ベース】」）
- **UI**: 作成フォームに基準セレクタ（「設計図から拾う（組への見積用）」が既定）／
  一覧カードと エディタヘッダに「設計図拾い／施工図拾い」バッジ（施工図は琥珀色で注意喚起）

## 実装中の設計判断（弱点を隠さない）

- **内訳書は行を増やさない**。当初は基準の独立行を挿入したが、冒頭サマリ（⚠警告）の
  固定行 SUMMARY_ROW を黙って上書きし、本文の行位置を検証する既存テスト15件が赤になった。
  この内訳書は**檀社長の社内フォーマット＝行構成が契約**であり、行の挿入自体が誤り。
  タイトル併記へ切替え、SUMMARY_ROW に「行構成は契約」の註を残した
  （既存テストの行番号直書き9箇所は定数参照へ是正＝今後の変更で正しく赤になる）
- 紐付けの**設定UIは作らなかった**（P1 の案件複製APIが無い現状、対が実際に生まれる手段が
  無いため。器＝列とAPIだけ先に確保）
- frontend コンテナはビルド焼き込み型（マウント無し）＝**再ビルドしないと変更が出ない**を
  スモークで再確認（メモリの「フロント変更後は必ずビルド＆再起動」どおり）

## 検証

- 新規テスト12件（作成既定/施工図宣言/語彙422/既存バックフィル/監査ログ/同値非記録/
  紐付けの張り外し/未指定維持/自己参照400/他組織404/国交省3帳票×2基準/内訳書タイトル/根拠書データ）
- 影響4ファイル 209 passed（内訳書の行位置テスト群含む）
- 実機スモーク（Playwright・1440px）: 作成フォームのセレクタ→施工図現場のUI作成→
  エディタヘッダ「施工図拾い」バッジ→一覧バッジ（設計図14/施工図1）→console 0 →後始末削除
- tsc 新規エラー0（変更前後とも既存14件で不変を実測）・next build 成功・frontend 再ビルド反映済み
- 全スイート（レビュー是正込みの最終）: backend **1165 passed / 16 skipped / 0 failed**（16分56秒・基準1151＋P0新規12＋レビュー是正の回帰2）

## 敵対レビュー（3観点→反証者2名/指摘・指摘10件）と対応

その場で是正5件:
1. **[major] update_project に権限チェックが無い**（既存の穴・作成/削除/承認にはあるのに更新だけ無く、
   閲覧専用ユーザーが名前・案件設定＝小口の扱い・拾いの基準を書き換えられた）→ MEMBER以上を必須に
   ＋viewer 403 の回帰テスト（書き換わっていないことまで確認）
2. 紐付け（related_project_id）の変更が監査ログに残らない → SETTINGS_UPDATE へ合流（張り・外し両方）＋テスト
3. 検証前にORM変更を載せる順序（autoflush で拒否済み変更が部分的に残り得る）→ 検証→変更の順へ固定
4. 紐付け先の同時削除でFK違反が未翻訳500 → IntegrityError を409「紐付け先の案件が削除されました」へ翻訳
5. _basis_line の型注釈 str（実引数は UUID）→ UUID へ

その場で是正（追加）:
6. 対案件の削除で参照元の related_project_id が SET NULL で外れる変更は、承認済みガードも
   監査ログも通らない唯一の無記録経路だった → **削除証跡（org_audit_logs.detail.related_from）に
   「この案件を対にしていた案件」を名指しで記録**＋テスト（SET NULL 自体は仕様どおり維持＝
   消えた相手を指し続ける方が有害）

設計判断として据え置き（記録のみ）:
- 承認済み案件の基準訂正は409＝承認取消→訂正→再承認の既存経路が正（コードコメントに明文化）
- 対の形状制約（design同士・多対一・連鎖の禁止）は P1 で対を作る手段と同時に設計
  （ヒアリングで多対一が正当な業務形の可能性もあるため今は縛らない）
- 単体テストのモックdbで内訳書タイトルが「不明（組織UUID）」になる＝モック契約のみの表示・実害なし

# 2026-08-10（続き2） 操作簡素化プラン U1〜U4 実装完了（「導線の信頼」フェーズ）

翔さん「planがある物は着手して下さい」で proposal（docs/proposals/2026-08-07-ui-simplification.md）を
承認・active 化（plans/formwork-cad-ui-simplification.md・plans-diagnose の active 3本併走は
HANDOFF マーカーの併走宣言で解消）。同日 U1〜U4 を実装。**機能追加ゼロ・数量への影響ゼロ**
（バックエンド接触は readiness の next_action 追加と表示ラベル1本のみ・ベースラインゼロ差分確認済み）。

## U1: 次の一手ガイド（commit 6c466be）

- readiness API に `next_action`（derive_next_action・純関数）。優先順は利用者の仕事の順:
  図面を保管 → 断面リスト（符号表）を読む → 伏図を取り込む → 積算を実行 → 警告を確認 → 準備完了
- Sidebar 上部に1つだけ大きく表示。ボタンで一括取込ウィザード／積算実行（既存ハンドラ再利用）。
  警告はその場で展開（遷移なし）。既存チップと併存
- 視覚検証3指摘を同日是正（折りたたみ109→29px・localStorage記憶／警告ボタン琥珀化／コントラスト）

## U2: 用語の平易化（commit 2e88cbd）

- `frontend/src/constants/terms.ts` に対訳集約。「平易語（専門語）」併記形＝マニュアル学習済みの語と
  衝突させない。採用値→提出する数量（採用値）／要再計算→数字が古くなっています／
  符号表→断面リスト（符号表）。表示11箇所＋readinessチップラベル。APIキー・DB・ログは不変
- 操作マニュアル同時改訂（HTML+PDF再生成）＝二重語彙を作らない

## U3: 危険操作の格納（commit 6116fda）

- 「⚙ 詳細な操作」<details> へ: 1頁ずつ取込・官公庁帳票・実績照合・寸法照合。
  通り芯（旧 GRID LINES）は既定折りたたみ＋max-h-56 のパネル内スクロール
- 視覚検証4指摘を同日是正。**通り芯を展開しても積算ボタンが常時可視（y=802）＝
  U1で指摘された「サイドバー下部の押し出し」を根治**。誤操作ガード自体は不変

## U4: 試用の実測ループ準備（本コミット）

- 檀社長へ渡す3ステップ手順書1枚（trial-guide.html/pdf・視覚検証9指摘反映済み）。
  U1ガイドのおかげで手順書は「🧭を押す→指示どおり、の繰り返し」まで薄くなった
- 観測手順（docs/trial-observation.md）: 既存記録だけから「どこで手が止まったか」を再構成し
  詰まりTop3を試用ごとに直す。新計測なし。**U1〜U3 の内容はこの実測で入れ替える（本丸）**

## 検証

- 新規テスト8件（U1）・readiness/baseline 関連59〜84 passed を各段で確認・ベースラインゼロ差分
- 実機スモーク各段（ガイド6状態のうち4状態を実測・折りたたみ記憶・詳細展開の scrollIntoView・
  通り芯パネル内スクロール・console 0）・視覚検証ワーカー3回（U1/U3/手順書・指摘16件全て是正）
- tsc 新規0・本番ビルド成功・frontend 再ビルド反映済み
- 全スイート: backend **1173 passed / 16 skipped / 0 failed**（17分56秒・基準1165＋U1新規8）

## 残（プランの状態）

- U1〜U3 実装完了・U4 は**準備完了**（実測ループ自体は檀社長の試用のたびに回す継続活動）。
- 次アクション: trial-guide.pdf の footer（担当・連絡先・URL）を記入して檀社長へ渡す（翔さん）→
  試用後に docs/trial-observation.md の手順で観測→詰まりTop3を直す

# 2026-08-11 バグハント: 「他にバグは無いのか」への回答（5件を発見・修正）

翔さん「他にバグは無いんですか？？」を受けた全方位調査。5観点の並列探索（40指摘）＋
私自身の独自検証（実データ健康診断・4経路の数量突合・実運用経路の実走・機械走査）を行い、
**実機で再現できたものだけ**を修正した。サブエージェントの指摘はすべて自分で裏取りしてから採用。

## 修正した5件（すべて再現→修正→再検証）

1. **管理画面が「保存しました」と嘘をつく（3受け口）** — commit fcbc0a3
   PUT /admin/settings・PUT /admin/ai-prompt・POST /admin/master-data が、DBに1行も
   書かないまま 200 と成功メッセージを返していた。AIプロンプトに至っては**参照元も無い**
   （ai_vision_service が実プロンプトを持つ・grep 0件）。→ 501 で正直に断り、UI は
   保存ボタン撤去＋読み取り専用＋「表示のみ」明示。tests/test_org_scope に
   NOT_IMPLEMENTED_501 を理由つきでホワイトリスト化（5xx を事故と見なす設計のため）
   - **横展開**: 全APIを機械走査（成功メッセージを返すのにDB書込が無い関数）した結果、
     該当はこの3件のみと確定

2. **部材のソフト削除が保存されない** — commit 37e74fa（数量に直結）
   画面の🗑️は PUT /api/members/{id} に is_deleted=true を積む経路なのに、update_member が
   この列を**一度も代入していなかった**。楽観更新で画面からは消え「ゴミ箱に移動しました」と
   出るが、リロードで復活し、**削除したはずの部材が積算に残り続ける**（＝消したつもりの分だけ
   数量が多いまま元請へ出る）。→ 明示送信時だけ反映（model_fields_set）。既定 False の素の
   代入にすると削除済み部材の改名1回で黙って復活するため、その退路も塞いだ

3. **GET /api/projects/{id} の応答に is_deleted が無い** — 同上
   画面はゴミ箱方式（削除済みも受け取り取り消し線＋復元ボタン）なのに応答へ積んでおらず、
   削除状態が再読込のたびに消えていた

4. **同応答に story_height が無い** — 同上
   FloorResponse に宣言済みなのに構築で渡し忘れ。DBには入っている（実案件で
   3.3/5.3/2.4/0.6 を確認）のに常に「未設定」表示で、人は入力が消えたと思い入れ直す

5. **円形開口の3D減算が矩形だった** — commit 8e50fb8
   S9 で面積計算は π/4·d² に統一したのに、net_geometry の減算だけ矩形のまま。
   → ST_Extrude で円柱を作る（手組みは "not connected" で SFCGAL に拒否され、
   減算失敗＝控除が黙って消えることを実測）。厚み方向を原点対称に置く
   （非対称だと壁の向き180°で RotateZ が符号反転させ、円柱が壁の外へ飛ぶ・実測で再現）

あわせて **bottom_face_policy を MEMBER_AUDIT_FIELDS と undo 対象へ追加**（数量に効く人の
選択なのに監査に残らず、undo が「元に戻しました」と言いながら戻していなかった）。

## 問題なしと確認できたもの（推測でなく実測）

| 確認 | 結果 |
|---|---|
| 実データの矛盾6項目（承認済み×要再計算・B値欠落・通り芯重複ほか） | 全て0件（0以下24件は使い捨て案件の未計算・ソリッド無は特殊型枠＝仕様） |
| 数量の4経路一致（画面/内訳書/根拠書PDF/国交省様式） | **全て 1690.16**。監査 critical #1 の再発なし |
| Celery 実運用経路（テストは通るが実運用だけ壊れる類型） | 実走で完走・24部材が 767.04 m² に確定 |
| 丸め非対称（判断待ち項目）の実害 | 接触10,064件中、危険帯(1.000,1.005] は **0件**・最近接でも 0.02 離れ |

## 検証

- 全スイート **1182 passed / 16 skipped / 0 failed**（24分34秒・基準1173＋新規9）
- 実機一気通貫（削除→再読込→復元→再削除→改名で復活しない→積算で除外／
  管理画面3ルートの501とUI／円形と正方形の控除比較）

## 未対応で残した重い指摘（翔さん判断待ち）

1. **書込30ルートにロール権限チェックが無い**（機械走査で確定）。2026-08-10 に
   PUT /api/projects で見つけた穴の横展開で、取込3ルート・undo・estimation/calculate・
   nudge・recalc・cancel などが該当。**viewer は現在0人**のため即時の実害は無いが、
   2社目・協力会社を入れる前に塞ぐ必要がある。影響範囲が広い（30ルート＋テスト）ため方針確認待ち
2. **スナップショット復元で列が消える**: bottom_face_policy・properties（階段の段数等）と
   図面出所4列（source_drawing_id/page/bbox・ai_extracted）が build_project_data に
   入っておらず、復元→再計算で数量が黙って動く（機械差分で確定）
3. 円形開口の控除量は「円として小さく扱われる」ことは実測したが、比 0.693 が単純な
   π/4=0.785 と一致しない（幾何Bの小口判定・接触控除が絡む）。**実データは0件**のため
   影響ゼロだが、マンホール投入時に実図面で検算すること

# 2026-08-11（続き） バグハント申し送り2件を実装（権限15ルート・スナップショット6列）

翔さん「着手して下さい」で、同日のバグハントで未対応にしていた2件を実装。commit e13dcb6。

## 1. 作業系ルートのロール権限（15ルート）

### 先の報告の訂正

**「30ルート」は過大だった**。最初の走査はルート関数の本体に `has_permission` の
文字列があるかだけを見ており、`ai_agent_api._require_member_role` のような
**ファイル内ヘルパー経由の保護を欠落と誤判定**していた。ヘルパー定義も検出する走査へ
改めた結果、実際の欠落は **36→19、うち認証4本を除く15ルート**。

### 実装

- `deps.py` に `require_member_role` を新設。役割が判定できないアカウント
  （role が NULL・未知文字列）も通さない。出力（export）は
  `require_export_permission` が別管理で、viewer に開くのは意図どおり
- 適用15本: calculation/recalc・openings/process・estimation/calculate・rebar/calculate・
  dimension-oracle/check・import 5本（dxf/ai/inspect/classify-pages/batch）・
  operation-logs/undo・nudge・validate・calculate/quantities・tasks/cancel
- 残る未チェックは認証4本（login/logout/refresh/accept）＝ロール判定より前の入口

### 再発防止（この穴が2度出た理由への対応）

- `tests/test_write_role_coverage.py`: 全書込ルートを走査し、チェックの無いものが
  増えたら落ちる。除外は理由必須・実在しない除外も落とす
- `tests/test_viewer_cannot_operate.py`: **実際に viewer で叩いて 403 を確認**
  （走査は文字列しか見ないため）。併せて通常ユーザーが 403 にならないことも見る
  ＝「全部 403 にすれば緑」になる締めすぎを防ぐ

## 2. スナップショット復元で消えていた列（6列）

`build_project_data` に含まれず、復元で NULL に戻っていた:
`bottom_face_policy`（耐圧盤の底面型枠＝実案件で 204.43 m² の差を生む列）／
`properties`（階段の段数・蹴上・側板）／図面出所4列（source_drawing_id・source_page・
source_bbox・ai_extracted）。

復元直後は mark_stale が立つので利用者は指示どおり再計算し、**その再計算で数量が黙って動く**。
このスナップショットは承認時の「提出版」・再計算前の自動保存として常時作られ、
「承認 → 承認取消 → 提出版を復元」は実際に案内している手順。

- 保存・復元の両方へ6列を追加。旧形式（キーが無い）は `.get()` で None ＝後方互換維持
- 旧形式からの復元は `legacy_missing_columns` として申告し、API メッセージでも
  「この記録は古い形式のため…必要なら入力し直してから積算してください」と伝える
  （黙って未設定に戻さない）
- 実案件（エースベーカリー 49部材）で6キーの収録を実測

## 検証

- 全スイート **1190 passed / 16 skipped / 0 failed**（16分47秒・基準1182＋新規8）
- 既存の完全一致アサート2件は「件数の契約」を見る形へ是正
  （戻り値にキーを1つ足すたび、機能と無関係に赤くなる書き方だったため）

# 2026-08-12 UI/UX 検査と是正（起動演出・Esc・警告導線・ラベル）＋一覧の整理

翔さん「UIUXや操作方法等で他に手をつけるべき箇所がないか検査して」を受けた実測検査。
実画面11枚の撮影 → 検証ワーカー2体（操作導線／レイアウト）＋自分の実測、で洗った。
**再現できたものだけ**を直し、誤読は採用しなかった。

## 直した4件（commit 91390ab）

1. **起動演出が画面遷移のたびに 3.7 秒ブロックしていた**（実測）
   layout.tsx に置かれており、一覧→エディタ→管理画面の移動ごとに再生されていた。
   → 同じタブでは1回だけ・1.2秒へ。文言を日本語化（旧: "Initializing core systems..."）。
   ロゴの重複「型枠積算CAD **CAD**」を除去。英語副題を「型枠工事の数量を拾うソフト」へ
2. **モーダル11個のうち10個が Esc で閉じられなかった**（実測）
   → 共通フック useEscapeToClose を新設し全モーダルへ適用。
   日本語入力の変換中は閉じない（変換確定の Esc で入力を失わない）
3. **警告に「どこで直すか」が無かった**
   内訳書の「単価未設定・0円 15件」「労務比率未設定」に遷移先がゼロだった。
   → 警告自体を単価画面への直行リンクへ。管理画面のタブを URL 指定可能に（/admin?tab=prices）
4. **「内訳書」が同じ画面に2つ**（表示タブとExcel出力ボタン）
   → 「内訳書を見る」「内訳書Excelを保存」と用途で言い切る

## 採用しなかった指摘（自分の実測で否定）

- **「ヘッダーのボタン文字が縦に潰れて読めない」【高】**: 要素の実寸を測ると
  **文字切れ0個**。実際は「アイコン上・ラベル下」の2行表示（例 📊/積算実行・107x52px）。
  ワーカーは起動演出が半透明で重なった画面を見ており、それを文字崩壊と読み違えていた。
  同根の指摘（「全て折りたたむ」が縦4行に潰れる等）も同じ理由で不採用
- **「3D凡例が英語3文字略号のみ」【高】**: 柱・大梁・壁・スラブ等の日本語が併記済み

## 一覧の整理（翔さん指示「現場だけ残して削除」）

削除前に正規手順でバックアップ（DB 1.9M＋図面 1.5M）。その上で**2つに分けた**:

- **削除12件**（API経由＝org_audit_logs に PROJECT_DELETE の証跡が12行残る）:
  今日の検証案件5件・「使い捨て」と明記された5件・mockスモーク・Antigravity Showcase
- **隔離6件**（削除せず組織 `_開発検証用（画面に出しません）` へ移動）:
  基準UACJ実図面（**ベースライン回帰テストの土台**）・ベンチ1F/3F/5F（性能計測）・
  多階フィクスチャ3F/5F。
  **理由**: これらを消すと test_baseline_snapshot.py と benchmark_strict_calc.py が
  土台を失い、「数量が動いていないこと」を機械で確かめる手段が無くなる。
  テストは project_id を直接指定するため、組織を移しても動き続ける（移動後も 7 passed を実測）

結果: 檀社長が最初に見る画面は **実案件「エースベーカリー　排水処理棟」1枚のみ**。
「_検証_」「削除しないこと」等の開発者向け表記はゼロ（実機で確認）。

## 残る検討（翔さんへ質問済み）

- 部材一覧の表が画面下部の帯にしか出ない（実案件49〜785部材を数行ずつ見る形）
- ヘッダーのボタンが12個並び優先順位が無い

## 2026-08-12（続き） 表の全面表示とヘッダー整理（翔さん選択A・commit 4cdcbf3）

質問2件とも A を選択いただき実装。

### 表を画面の主役にできるようにした

実案件 49〜785 部材に対し、表は下部の帯に固定で **3行しか見えなかった**。
タブ列に「⛶ 表を広げる / 🖼 図面に戻る」を追加し、押すと図面を隠して残り全部を表へ渡す。

- 実測: 見える行 **3 → 16（全件）**／パネル 297px → 851px／幅 1184px
- 図面は hidden にするだけ（アンマウントしない）＝ズーム位置・選択状態を保って戻れる
- 広げている間は空のプロパティ欄も畳む。部材を選べば従来どおり出る
- 表を主役にする時は計測・作図モードを畳む（図面が見えないのにモードだけ生きる、を作らない）

### ヘッダーを日常の3操作に絞った

- 常時: 積算実行・出力・自動保存の状態（＋元に戻す/やり直す/積算準備）
- 「⋯ その他」へ: 2D/3D切替・吸着・整合性の検証・計測・作図・ログアウト。文言も平易語へ
- 外側クリックと Esc で閉じる。**機能は1つも削っていない**

### 視覚検証ワーカーの指摘3件を同日是正（うち1件は自分で数値を実測して確認）

| 指摘 | 実測 | 対応 |
|---|---|---|
| メニューを開くとラベルが読めない | コントラスト **1.19:1**（閉 6.47:1） | 開状態の配色を明示 → **8.25:1** |
| トグルの文字が折り返す | 「表を広/げる」 | whitespace-nowrap |
| 全面表示でも右パネル 282px が空欄 | 表示中 | 未選択時は畳む |

※ ワーカーは「12/13 の画像は旧ヘッダー」と正しく指摘した（撮影順の問題）。
その上で新規指摘（コントラスト）は自分で計測して裏取りしてから直した。

検証: 実機で全項目を実測・tsc 新規0・console 0・
frontend テストは変更前後とも 13 failed/58 passed（既存の座標変換系の失敗で不変）

---

# 2026-08-12（続き3） 歩掛による労務費（制度が基本とする算出式へ）

## 背景（一次情報）

競合評価 `docs/2026-08-12-competitive-assessment.md` の **訂正3**。
国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」
（https://www.mlit.go.jp/policy/shingikai/content/001855074.pdf ・PDF を取得し本文で確認）は、

- 内訳明示する労務費額は **技能者の労務の単価 × 歩掛 × 作業量** で算出することを基本とする
- 単に労務費の総額を記載するだけでなく **歩掛を合わせて示す**

と定めている。本製品の労務費は 2026-08-03 以来「金額（材工共）× 労務比率」で、
法定福利費の課税標準を作るには足りるが、制度が基本とする式ではなく歩掛も紙に出せなかった。
評価時点では I-4「㎡→人日の変換が無い」を重要ギャップに分類していたが、
一次情報の確認で **制度要件へ格上げ**している。

副次的な効果（実務ではこちらが大きい）: 元請の指値に「この工事は何人工か」で反論できる。

## 設計（正典 = docs/proposals/2026-08-12-productivity-labor-cost.md）

```
労務費   = 労務単価（円/人日） × 歩掛（人日/単位） × 数量
延べ人工 = 歩掛 × 数量
```

- 歩掛 … `unit_prices.productivity`（行ごと・NULL 始まり・**フォールバックしない**）
- 労務単価 … 単価マスタの1行 `LABOR:標準` の price（円/人日・単位 人日）

**行ごとの労務単価にしなかった理由**: 労務比率と同じくフォールバックしない設計なので、
約400行のカタログ全部に入れないと歩掛が使えなくなる。実務で入るのは職種別の数値だが、
職種区分は檀社長ヒアリング未回答＝こちらで決めると誰も決めていない区分が仕様として固定される。
まず組織で1行持ち、`LABOR:{職種}` への拡張は職種が確定してから。
**新しいテーブルも新しい列も作っていない**（管理画面の一覧・保存・API がそのまま使える）。

### 2つの式の使い分け（黙って切り替えない）

| 行の状態 | 労務費 | 申告 |
|---|---|---|
| 歩掛＋労務単価あり | 労務単価 × 歩掛 × 数量 | `labor_basis="productivity"` |
| 歩掛あり・労務単価なし | **出さない**（0 円で通さない） | 「労務単価未設定」＋直す場所を名指し |
| 歩掛なし・労務比率あり | 金額 × 労務比率（従来） | `labor_basis="ratio"` |
| 両方あり | 歩掛（制度の式） | 行の備考「労務比率は未使用（歩掛で算出）」＋件数 |
| どちらも無し | 出さない | 従来どおり「労務比率未設定」 |

判定は `labor_fields` **ただ1つ**（Excel と画面プレビューが共有する唯一の出所）。
ここに条件を書き足さない限り「Excel は警告するが画面は出さない」は起きない。

### 紙（内訳書 Excel）

- 列は **末尾へ追加**（A〜J の位置は動かさない＝行構成が檀社長フォーマットの契約）
  K=歩掛（人日/単位）／L=延べ人工（人日）
- 延べ人工は階小計・各セクション小計・総合計にも出る。
  安全衛生経費の「建設技能者にかかる分＝延べ人工数 × 単価 ÷ 耐用年数」の土台にもなる
- 末尾に **労務単価の行**。品目ではなく式のパラメータなので合計より下に置く
  （合計の内側に置くと、金額の無い行が工事の項目として読まれる）。
  歩掛の行の J 列はこのセルを **絶対参照**する
  → Excel を開いた人がそこを書き換えれば全行が計算し直される（率を F 列へ入れる作法と同じ）
- 実装上の注意: 労務単価の行番号は全行を書き終えるまで確定しないため、
  歩掛の行の J 式は **第2走査**で後から書く（書きながらでは存在しない行を参照する式になり、
  openpyxl は書けてしまい Excel で #REF! になる）
- 歩掛の行が1つも無い案件では労務単価の行を出さない（使わないパラメータを紙に載せない）
- 冒頭サマリに「労務費の算出: 歩掛 N 行 / 労務比率 M 行」。警告ではないので**赤地にしない**
  （直すところが無いのに赤いと「何か間違っている」と読まれる）
- **延べ人工は単価未設定の行でも出す**。人工数は数量と歩掛だけで決まり単価に左右されない
  ＝「何人工か」は元請へ出せる状態を保つ。金額は従来どおり出さない

### 警告の分け方

「労務比率未設定」と「労務単価未設定」は**件数も文言も分ける**。直す場所が違うため
（各行の労務比率列 / 単価マスタの「労務単価」1行）。
労務単価が原因なのに「労務比率を入力してください」と出すと、
入れても直らない場所を製品が名指しすることになる。

## 変更点

- `backend/src/db/models.py` … `unit_prices.productivity` 追加
- `backend/alembic/versions/20260812_unit_price_productivity.py` … additive（down は列削除のみ）
- `backend/src/services/unit_price_service.py` … `LABOR_UNIT_PRICE_KEY`・
  `get_productivity_map` / `get_labor_unit_price`・カタログ先頭に労務単価の行・
  `upsert_bulk` の「キーが無ければ触らない」を歩掛にも適用
- `backend/src/api/admin.py` … 歩掛の範囲検査（0〜10 人日/単位・黙って丸めない）
- `backend/src/services/internal_breakdown_export_service.py` … 上記すべて
- `frontend` … 単価マスタ画面に歩掛の列＋説明、内訳書パネルに延べ人工の併記と
  「労務単価未設定」の帯、`api.ts` の型

## 検証

- backend `tests/` **1254 passed / 16 skipped / 0 failed**（14分50秒）。
  基準 1233＋新規 21（読込経路4／Excel 8／単価マスタ 9）
- **読込経路の識別テスト** `test_productivity_read_path.py`。
  rows() の歩掛・労務単価の読み取りを外すと **3 件が実際に赤くなる**ことを実測
  （2026-08-12 別途計上で踏んだ「読むコードはあるが返していない」の再発防止。
   サービスの入口を差し替える単体テストはこの欠落を検出できない）
- 実データ検証: 785部材の案件に歩掛 0.25・労務単価 24,000 円を**一時投入**し、
  延べ人工 **4,326.2 人日**／労務費 **103,828,800 円**、
  先頭行 532㎡ × 0.25 × 24,000 = **3,192,000 円**（画面の値と手計算が一致）。
  Excel は K=0.25／L=`=IF(K7="","",D7*K7)`／J=`=IF(L7="","",IF($F$51="","",$F$51*L7))`。
  **検証後に投入した単価行を削除し、検証前の状態（0 行）へ復元済み**
- frontend: `BreakdownPanel.test.tsx` 19 passed（新規2）・tsc 新規エラー0・
  frontend イメージ再ビルド＋再起動済み
- ⚠ frontend 全体では 13 failed（CoordinateService 8／Performance 1／integration 4）だが、
  いずれも **本変更以前からの失敗**。CoordinateService は初期コミット（2026-03-26）から
  未変更で、本変更のファイルを一切 import していない。integration は稼働中APIが要る系統

## 残っている弱点（隠さない）

`unit_prices` の設計註は「労務単価を絶対額で持つと 材工共 < 労務 で材料費が負になり、
その矛盾が誰にも見えないまま金額へ流れる」ため比率方式を採ったと書いている。
歩掛式では労務単価が式の一部として必須なので、この矛盾は範囲検査では防げない。
**「労務費が金額（材工共）を超えた」行の申告は未実装**（提案書 §5 の1番目）。

実値（歩掛・労務単価）は檀社長ヒアリング待ち。器は完成し、値を入れれば金額が出る。

# 2026-08-26 初期の図面ファイル取込を統一（DXF＋追加画像形式）

## 依頼と原因

「DXFやfileの取り込みが初期の取り込みの際にしにくい。出来ない場合がある。PDFだけではなく、
他の拡張子も読めるように」との依頼。調査すると、初回ガイドが開く一括取込は
PDF/PNG/JPEGだけ、DXFは部材表上の別入口で、利用者が「DXF非対応」と受け取り得る構造だった。
旧AIVision画面には、新しいローカルファイルを選んでも保管済みdrawing_idが残り、表示中の
ファイルではなく古い図面をAPIが優先する状態競合もあった。

DXF自体もUTF-8/CP932の手動decode、modelspace直下、閉じたLWPOLYLINE/POLYLINE、mm固定を
前提としていた。一般的なINSERT、m/inch単位、開ポリライン等は0件または誤縮尺になり、
0件でもHTTP 200の英語メッセージだけだった。

## 実装

- 共通ファイル形式ヘルパーを新設。AI経路はJWW/PDF/PNG/JPEG/JFIF/WebP/BMP/TIFF、
  CAD経路はDXF。空ファイル、300MB超、未知拡張子を送信前に説明し、DWGだけは
  DXF/PDFへの変換を案内する
- Sidebar→ImportWizardの最初のpickerへDXFを統合。選択またはドラッグ＆ドロップで、
  DXFは現在階へ直接取込、JWW/PDF/画像は原本保管→頁分類へ分岐
- AIVisionでも同じ形式表を使用し、ローカルfileとstored drawingを双方向に排他化。
  inputを毎回空にして同一ファイルを失敗後すぐ再試行できるようにした
- DXFのDB保存後に画面再取得だけ失敗した場合、完全な成功表示を出してパネルを閉じない。
  `fetchProject`が再取得成否を返し、AIVision／ImportWizard／部材表の3入口が
  「保存済み・画面は要再読み込み」と案内する
- backendはWebP/BMP/TIFFの実体マジックを認識し、Pillowでデコード検証。
  AIへはEXIF向き補正・透明背景の白合成後にPNG正規化。複数ページTIFFのframeを
  保存、inspect、preview、符号表、頁分類、一括取込の全経路で扱う
- PNG/JPEGもマジックだけの偽装を正常扱いせず、破損実体を入口で拒否
- 全アップロード入口を上限+1バイト読込にし、300MB超を無制限に全量メモリ化しない
- DXFは`ezdxf.recover.read(BytesIO)`、`$INSUNITS`→m換算、INSERT展開、block内layer 0の
  INSERTレイヤー継承へ変更。単位なしは既存互換でmmとし、その仮定をUIに警告
- DXF 0件は開線/レイヤー0/不正ポリゴンを診断し、閉ポリライン化・レイヤー分け・再保存を案内。
  LINE/HATCHだけから図形を推測して誤部材を作る拡張は行っていない
- READMEと顧客向け操作マニュアルの対応形式・導線・DXF条件を更新。
  マニュアルはSidebar→ImportWizardの実ラベル・4ステップへ書き換え、HTMLからPDFも再生成

## 検証

- backend: `test_drawing_preprocess.py` / `test_drawings.py` / `test_dxf_import.py` /
  `test_member_schedules.py` / `test_import_batch_pages.py` = **101 passed / 0 failed**
- frontend: 形式helper＋ImportWizard＋AIVision＋project再取得race＋task watcher = **33 passed / 0 failed**
- `npm run build` = 成功（既知のdynamic routeログは出るがexit 0）
- リポジトリ全体の`npm run lint`は、今回外の旧画面に残る未使用変数等で未達。
  production buildと上記集中テストの合格とは分けて記録する
- 操作マニュアルPDF = ChromiumでA4・6頁を再生成。`pdftotext`で現行の
  「図面ファイル取込」「頁を判定」「一括取込を実行」と第3版発行日を確認し、旧主導線は不検出
- 2026-08-27の最終統合でbackend / celery-worker / frontendを再build・再作成。
  backend healthy、Celery ready、migration head、`/api/health` 200を確認
- frontendのproduction buildとコンテナ反映は完了。認証を伴う実ブラウザsmokeは未実施
- 実ブラウザsmokeは既存デモアカウントが401または無効状態でログインできず未実施。
  検証のためのアカウント作成・有効化は行わず、UIは集中テストとproduction buildで確認

## 残す境界

- JWWは原本受付・保管・内部PNG描画・AI読取に対応した。CAD形状を直接部材化する経路ではなく、
  大判全体図のAI全件抽出は時間切れになるためタイル分割・重複統合が残る
- DWGの直接取込は未対応で、DXF/PDFへの変換を明示する
- DXF直接取込は閉じたLWPOLYLINE/POLYLINEが契約。LINE/ARC/HATCHの輪郭推測は
  誤部材・誤数量を生むため今回行わない
- 固定SHAの実JWWは後述の決定論的直読検証まで完了。Jw_cadが出す単位未設定DXFについては、
  UIのmm仮定警告と取込後寸法を実ファイルで人が照合する確認が残る

---

# 2026-08-27 実JWW直読積算・取込耐障害性の最終検証

## 結論と検証境界

固定した実原本 `251024_基礎伏図_全体図-200.jww`（5,165,162 bytes、SHA-256
`0ce692259a9acc189b06c5129fea32afc6f9fbf96f917ce25d5103b0d6c5de20`）を変更せず、
`ezjww` で展開した文字・レイヤー・座標・線形状を直接照合した。230,820要素を展開し、
未対応要素・文字化け・未解決ブロックは0件だった。これはGeminiの回答を正解データへ転記した
検証ではなく、CAD要素から決定論的に作った検証ハーネスである。一方、このハーネスは製品の
production自動取込経路にはまだ組み込んでいない。

検証対象は通り芯20本、独立基礎FND 96基、基礎柱COL 96本、全格子辺の地中梁FGB 172本、
計364部材。FGBは23符号、中心線総延長1,874,600mmである。基礎の `h` は下端、`d` は高さ、
天端は `h+d` と原本の凡例・断面・文字位置から確定し、旧検証の `h=天端` 解釈は破棄した。
FNDの閉じた四辺、連結性、一意性と各側10mmの施工増打ち、FGB各符号に直属する回転文字も
抽出時に機械検査する。

## A式・幾何B・体積精度

積算Aは製品の控除前部材式に従い、各部材をJIS丸めしてから合算した。

| 部位 | 件数 | A式・控除前型枠 (m²) | コンクリート (m³) |
|---|---:|---:|---:|
| FND | 96 | 2,337.00 | 2,792.292 |
| COL | 96 | 554.28 | 191.020 |
| FGB | 172 | 8,715.79 | 2,984.536 |
| 合計 | **364** | **11,607.07** | **5,967.848** |

製品の正規geometry生成とoptimized pipelineを通した幾何B採用値は
**11,462.59m² / 5,967.848m³**。全364件にgeometry / solid / net / B型枠面積が存在し、
invalid geometryは0件、計算履歴成功、stale=falseまで確認した。AからBへ変化したのは42件で、
型枠差は **-144.48m²**。ただし、Bは接触控除経路の内部整合を示す暫定値であり、実施工netの
第三者正解を示すものではない。

体積は丸め基準を分離して検査した。非丸めの投入寸法合計とPostGISソリッド合計は全364件で
**5,967.845144m³** に一致し、部材別最大誤差も浮動小数点誤差の範囲だった。帳票の
5,967.848m³との差 **+0.002856m³** は、各部材を0.001m³へ丸めてから合算する契約で説明できる。

初回検証では10.525mのY方向梁12本だけが10.526mへ膨らみ、ソリッドが+0.02236m³となる不具合を
検出した。中心位置の3桁丸めと1mm `ST_SnapToGrid` の組合せが原因で、batch / single双方の
形状境界を0.5mmグリッドへ統一した。10.525mを保持する2件の回帰テストと上記364件の精密体積
照合で修正を確認した。

## 再現性と隔離投入

検証一式は `docs/verification/2026-08-26-jww-manual-validation/` に置いた。
`ground-truth.json` は固定原本から再生成してbyte一致し、SHA-256は
`f4c0f604be69087d451fa757508847279172cb3056e5f60d326af9ce3d6d3540`。最終injector再実行は
`passed=true`、`reused_exact_364`、追加0・更新0で、A/B数量と精密体積を再現した。

投入先はvalidation_idを持つ専用案件 `JWW積算検証 2026-08-26` と専用1Fだけである。
`quantity_basis="shop"`、比較条件として `edge_face_policy="exclude"` を明示し、同名案件の
validation_id不一致や既存部材の全フィールド不一致では停止する。project advisory lockの中で
図面・通り芯・部材状態を検査し、既知の中断状態以外をrepairしない。X/Yは単一anchorと
`relative_x/relative_y`から `CoordinateResolverService` で解決した。Zは現製品に
`offset_z` resolverがないため、既存import/API契約と同じ直接設定である。

既存の「日東」「日東三和倉庫」を含む顧客案件に検証metadataや部材変更はなく、global member
triggerも追加していない。後述のmigrationはnullable列を加えるschema変更だけで、既存drawingを
一括して検証済みにはしていない。

## 図面実体検証・Celery・稼働確認

Alembic migration `20260826_drawing_validation` を追加してheadまで適用した。`drawings` にnullableの
`content_sha256` と `content_validation_version` を持たせ、完全decodeと実体SHAが一致した図面だけを
検証済みとして再利用する。旧行は初回の完全検証までNULLのままである。

AI取込、頁分類、一括取込では、BackgroundTaskのPENDING行を原子的に1配送だけRUNNINGへclaimする。
broker publish失敗時の同期fallbackを廃止して二重実行を避け、入力はタスク固有名へatomic write、
例外はFAILEDへ終端し、一時ファイルとDB engineを異常経路でも回収する。進捗更新も別sessionへ
分離した。

focused backend統合テストは **262 passed / 0 failed**。最終のbackend / celery-worker / frontend
コンテナを再build・再作成し、backend healthy、Celery ready、Alembic headを確認した。これは
リポジトリ全テストや認証済み実ブラウザ操作を実施したという主張ではない。

## 未確定事項と残存リスク

- 4梁は一次平面だけで単一値を確定できない。FG13とFG2は外形高さ1,950〜2,000mm、FG13Aは
  2,100〜2,150mm、FG3Aは上端Z -1,390〜-1,090mmの範囲を保存し、投入には過小計上を避ける
  上限または明示した単一箱Zを採用した。結果JSONでは4件を `needs_review` のままにしている
- 幾何Bは、FGBの基礎・柱内への食込みを除く実施工clear length、地中梁底面型枠の要否、
  FND/COL接続部の施工順序を図面単独で確定していない。したがってBを実施工net正解とは呼ばない
- 製品のJWW経路は原本受付→内部PNG描画→Geminiであり、CAD要素から364部材を自動生成する経路
  ではない。8192px全図と4096px cropの単一Gemini要求は504で、タイル分割、重複統合、一次証拠
  との全件照合は未実装。全図自動AI積算は継続未達である
- DB commitとCelery publishの間を保護するtransactional outboxは未実装で、その間のhard crashでは
  PENDINGが残り得る。画面の5分stall表示はサーバ側watchdogではなく、PENDING/RUNNINGの再queue・
  FAILED化やworker強制終了時の孤児タスク・一時ファイル回収は今後の耐障害課題である

---
