# 第3段階: 工程別プロンプトと入力根拠照合

## 今回の到達点
prepare / schedule / plan / match を分けた内部プロンプトと厳密な出力検証を実装。実AIではなく、合成入力・応答で既存の永続化ハーネスに接続した。正式部材、承認済み数量、稼働API/Celery/UIへは接続していない。

- 部材表は型番・断面寸法、伏図は個々の符号・配置・明記された長さの担当。余分な担当外キーを拒否。
- 出典はSHA・ページ・位置/原文を持ち、元入力のregistryと完全照合。正しい出典IDが付いているだけでは数値を確定しない。
- field別の独立した観測catalogとの一致と保守的な原文/単位照合がない値は、未検証の提案として確認待ち保存する。catalog生成は未接続であり、AI自身が生成したcatalogを信頼済みとして投入してはならない。
- unknown / conflictはnullと候補・原文を保持する。確定観測をunknownへ安全側に戻す場合も破棄せず不一致理由と共に保存。未解決から無根拠の確定値への昇格は禁止。
- matchは寸法を再生成せず型・配置IDを参照する。既知の配置について欠落・重複、F2/F2A等の誤一致を検査。候補は常に人の確認対象で、数量ではない。
- 保存時にもcontext validatorを実行する。complete直呼び、再開時のvalidator指定漏れ、保存結果の自己整合digest改変で検証を抜けないようにした。既存のpayload-onlyハーネスは互換維持。
- 人の修正が入った候補へ旧AI結果で再開/上書きしない。
- faces / calculate / verifyは責務を文書化し未接続として停止。AIに幾何や数量を生成させて成功扱いにしない。

## 変更箇所
- backend/src/services/import_stage_prompts.py: 版付きprompt/schema、構造・参照・役割検証、review理由
- backend/src/services/import_stage_adapter.py: 原入力との照合、合成callback、ハーネス接続
- backend/src/services/import_harness_service.py: optional context validatorと保存/再開時再検証
- backend/tests/test_import_stage_{prompts,adapter,integration,adversarial}.py

## 検証
**最終統合: 421 passed、2既存依存警告、35.18秒、exit 0、前後source SHA一致。** 第2段階156件と第3段階265件（prompt119、adapter42、integration19、独立adversarial85）を含む。構文検査とgit diff --checkも成功。final-test-result.json / final-test-output.txtを参照。初回統合は389件成功だったが、並行修正でsource SHAが変わったため最終証跡としない。
run_isolated.pyは専用internal Docker networkと使い捨てPostGIS、read-only source、空AIキー、host port無しで実行する。既存DB・稼働containerを停止/変更しない。
独立レビューで検証抜けを再現し、回帰テストに追加。数字の部分一致・不正な複合単位・符号など、原文の意味が曖昧なものは安全に確認待ちへ送る。

## 明確に残る範囲
1. 実図面、実モデル、OCR、認識精度、token・料金の検証は未実施。原文自体のOCR誤りや抽出前の部材脱落をこの仕組みだけでは検知できない。
2. 第1段階の観測からfield別catalogを自動生成し独立検証する変換は未接続。今回のcatalogは合成試験で用意したもの。
3. 階・改訂・通り芯・向き・適用範囲は未構造化。同一source内の符号によるmatchは仮参照候補で、適用一致を保証しない。別図面間の対応は第4段階。
4. 確認済み引用と数値の照合は保守的な部分集合。数式、複合単位、曖昧な表記は解釈せず確認待ち。
5. 幾何接続、計上面、決定的数量計算、独立原図検査、正式採用画面、帳票、HTTP→Celery、全体CI・build/E2Eは未実施/未接続。
6. byte/item上限はtoken/費用の上限ではない。容量超過の自動分割完遂も未実装。同期callbackがevent loopを塞ぐ場合、async timeoutは実時間の強制中断を保証しない。実provider接続には別の実行制御が必要。

## 稼働保護と次の手順
既存未コミット変更をbaseline.jsonで確認。新規branch/commit/push、restart/deploy、実案件変更、DB migration、外部AI呼出しは行っていない。切り戻しはROLLBACK.md。
次は第4段階の階・改訂・適用範囲と部材IDの対応付けを、原観測を保持したまま合成入力で広げる。実図面評価へ進む時は送信先・費用・検証条件を別途確認する。
