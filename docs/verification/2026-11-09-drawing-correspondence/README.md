# 第4段階: 図面間の対応候補

## 実装範囲
純粋な対応resolverと、所属/原本メタデータを検証する読み取り専用adapterを追加。正式な部材・数量・承認結果を書き換えない。

- 型の断面寸法と、個々の配置の向き・通り芯を別に保持。F2を90度回転しても型の800×1600を入れ替えない。幾何投影は未実装で常にgeometry unavailable。
- 観測IDと型/個体のentity IDを分離。全観測を原文/位置/SHA/頁と共に残し、同一entityの複数観測は重複として止める。
- F2/F2Aは厳密に区別。寸法が近いだけで統合しない。階・改訂・適用範囲は明示された値の一致だけを候補条件とする。
- unknownはワイルドカード扱いしない。複数候補・対応なし・不整合・重複・欠落参照を保持する。
- 結果はproposed/ambiguous/unresolved/unmatchedの参照候補。proposedでも未承認・要レビューであり、方向不明のまま世界座標や数量を確定しない。
- adapterは同じ組織/プロジェクトの利用者と階、関連Drawing全件のDB保存SHA/頁数を共有ロック下で確認。初回と明示replayのたびに確認し、出力も再計算比較する。

## ファイル
backend/src/services/drawing_correspondence.py
backend/src/services/drawing_correspondence_adapter.py
backend/tests/test_drawing_correspondence.py
backend/tests/test_drawing_correspondence_adapter.py
backend/tests/test_drawing_correspondence_adversarial.py

## 保証しないこと/未完了
- revision_idは独立に確かめた共通の設計適用セットID。別図面のローカル改訂番号が同じというだけでは同一セットにしない。最新版を文字列順や番号順で推測しない。
- floorのDB所属確認は、その図面に当該階が描かれている証明ではない。scope/階/改訂の内容の正しさは呼出側の根拠作成と原図照合が必要。
- DrawingのDBハッシュとの一致であり、実ファイルの再ハッシュは今回行わない。OCR/実AI精度や原文の真実性は未検証。
- 既存phase1/3観測からの自動変換、複数sourceの永続ハーネス/API/Celery/UI接続、正式採用は未実装。adapterは保存せず返すだけ。
- 返却後の自動失効はない。元資料変更後は明示replayで再確認する必要がある。改訂更新イベントによる失効管理は後続。
- タイル境界の重複を見つけ保持するが、自動で同一実体と証明して統合する機能は未実装。entity不明・重複は安全保留。
- 全階適用や階範囲を展開せず、適用IDの完全一致だけ。曖昧な略称や向きからの寸法軸変換はしない。
- 幾何接続、計上面、数量計算、実モデル、全体CI/build/E2Eは今回の範囲外。

## 検証と稼働保護
run_isolated.pyは第2/3段階と第4段階のテストを専用internal Docker network・使い捨てPostGIS・read-onlyソース・空AIキーで実行。host portなし、利用者DBと稼働containerを変更しない。**最終統合622件成功、2既存依存警告、50.97秒、exit0、source SHA前後一致。** 第2/3段階421件と第4段階201件（resolver60、adapter57、独立84）を含む。AST/git diff --check成功。最終結果はsecond-test-result.json / second-test-output.txt参照。初回統合は587成功/24失敗。DB driverが返すUUID派生型を入口検証が拒否したため、24件は実際のDB安全性検証へ進めなかった。UUID派生型を標準UUIDへ正規化し、追加11回帰と最終DB統合で成功を確認した。初回ログはfirst-test-output.txtに残す。
同じ既存branch/checkoutで作業。既存ソース変更はbaseline.jsonで確認し、commit/push/restart/deploy/実案件書込み/外部AI送信はしない。

## 切り戻し
新規module/testsだけを対象にし、ユーザーの既存dirty差分をgit reset/cleanで戻さない。本番未接続・DB無書込みなので今回データ復旧は不要。将来の採用/永続化追加時は別に復旧手順が必要。
