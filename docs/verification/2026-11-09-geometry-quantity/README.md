# 第5段階: 孤立矩形の数量提案と原本再確認

## 到達点
既存EstimationServiceの積算式Aを再利用する内部bridgeと、計算前後に専用correspondence serviceのinspectを呼ぶpreview wrapperを追加。正式数量の保存、採用、harness後段の進行は行わない。

### 対応条件
対象はCOL/GIR/BEM/WAL/SLB/FND/FGBの、独立に確認された軸平行の矩形部材に限定。寸法・m単位・階・床基準高・中心XYZ・断面からworld寸法への明示mapping・施工/底面条件を必須にする。開口・接触・傾斜・ハンチ・特殊面がないことと、階をまたぐ全潜在隣接部材のinventoryが明示されている必要がある。

- XYが重なってもZが離れていれば接触とはしない。別floor IDだけで非接触としない。
- 3Dで接する/重なる場合はBの控除を推測せず保留。出典/軸/位置/階が不明な潜在隣接部材を仮boxにして、他部材を孤立確定しない。
- phase4の型対応候補からworld geometryや承認を作らない。数値・mapping・inventoryの独立確認IDは呼出側の主張であり、この層で本人確認を証明するものではない。
- 各数量は未承認proposal。入力・式・計上面・既存engine理由・出典・ルール参照版とhash・実装hash・丸めを返す。
- 面積0.01㎡、体積0.001㎥で部材ごとに四捨五入してから合算。未解決があれば全体合計はnullとし、計算できた部材だけ個別に残す。底受けは独立の未丸め参考内訳で、総型枠量に加算しない。

### 原本と結合するpreview
専用永続serviceで認可・実ファイル・親checkpointを検査し、保存済みrequestから計算する。計算後にもinspectし、version/generation/request/payloadが一致しなければpreview=null。原本や人修正等の変更時は既存serviceの失効保存を利用する。wrapper自体は候補・Member・数量を保存しない。汎用harnessのguardを迂回しない。

## 既存規則の監査と保留
rules-audit.mdとsynthetic-expectations.jsonに行参照と独立手計算を記録した。
- 接触閾値の判定前丸め、複数面の合算、階段体積、案件別設定、A/B採用差等は未解消。今回の対象から該当経路を外し、既存規則を推測変更しない。
- 独立検算で、37.995×99×2.5の正確な体積9403.7625→9403.763に対し既存float式が9403.762を返す境界を再現。新bridgeは厳密Decimalの独立面積/体積検算と保存丸めを照合し、不一致はnullで保留する。別計算値に黙って置換しない。

## ファイル
- backend/src/services/geometry_quantity_bridge.py
- backend/src/services/geometry_quantity_preview.py
- backend/tests/test_geometry_quantity_bridge.py
- backend/tests/test_geometry_quantity_integration.py
- backend/tests/test_geometry_quantity_adversarial.py

## 未完了・保証境界
1. PostGIS/CSGによる接触控除、開口、傾斜、不整形、階段/特殊部材、一般的な幾何B、実案件の積算全体は未接続。
2. 独立確認済みgeometry/inventoryの自動生成・認証、OCR/実AI精度は未実装。モデルが自称verifiedにしたものを投入してはならない。
3. quantity/calculation_reasonsの永続保存、正式採用/承認、API/Celery/UI、帳票、全体CI/build/E2Eは未実装/未検証。
4. 原本チェックは操作時の遅延検出。最後のinspect後の外部変更を遮断するものではなく、原子的な複数原本snapshotではない。
5. 参照文書hashは監査時点の識別で、文書改訂を自動監視しない。既存計算source hashが変われば保留するが、長寿命processのimport済codeとの自動一致までは保証しない。稼働反映は今回行っていない。
6. 実図面での性能・精度・費用、全基準への適合証明ではない。新bridgeが保留する丸め不一致について既存の本計算経路を修正したわけではない。

## 検証と稼働保護
合成の独立手計算、原本差替え、人修正、pause、版変更、型/軸/出典/inventory不一致を検証する。専用internal network/一時PostGIS/read-onlyソース/空AIキーで既存887件の回帰を含めて実施。結果ログと前後source SHAを保存する。
同じbranchで新規ファイルのみ。実案件・顧客原本・稼働サービス・本番・外部AI・commit/pushは変更しない。


## 最終検証結果
**1076 passed、2既存依存警告、104.52秒、exit0、前後source SHA一致。** 既存887件＋今回189件を含む。独立113ケースも全成功。AST/git diff --check成功。
実DB統合で計算途中の原本差替え、人修正、pause、親状態変更を検証し、全て古いpreviewを返さないことを確認。独立手計算、部材丸め後合算、旧改訂/軸/inventoryの不整合、未知隣接・接触、丸め境界の保留も検証した。
初回統合1049件は成功したが、最後の入力型検証と独立テスト追加によりsource SHAが変化したため最終証跡としない。最終証跡はfinal-test-result.json / final-test-output.txt。独立レビュー中の実失敗と修正はindependent-review.mdに保持する。

## 切り戻し
今回の新規module/testsだけを対象に個別確認する。既存dirty差分へgit reset/cleanを使わない。数量未保存・本番未接続なので今回データ移行/復旧は不要。
