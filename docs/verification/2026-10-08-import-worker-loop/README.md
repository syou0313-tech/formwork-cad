# 単頁AI取込workerのevent loop是正（2026-10-08）

## 原因と修正

実APIの基礎伏図・土間伏図の取込は、AI処理前のDB操作で `Future attached to a different loop` により失敗した。`import_ai_layout_task` は同じengineを、claimの `asyncio.run()` と本処理の別の `asyncio.run()` に渡していた。claimがプールへ返したasyncpg接続を別loopで利用したことが原因。

単頁taskが1個の `asyncio.Runner` を所有し、claim・本処理・失敗記録・全engineのdisposeを同じloopへ統一した。業務用と進捗用engineは別のまま。プール解放後にloopを閉じる。失敗記録engineのdisposeはfinallyへ置き、本体/進捗のcleanup失敗が成功結果や元の業務例外を置き換えないようにした。

SQLAlchemyも、既定poolのAsyncEngineを複数loopで共用しないことを明示している：[公式asyncioドキュメント](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html#using-multiple-asyncio-event-loops)。今回はpoolを無効化する方法ではなく、taskがloopを所有する方法を採った。Python 3.11の既存契約内であり、依存追加・DB schema変更はない。

製品変更は `backend/src/tasks/calculation_tasks.py` の単頁取込と専用claim helperだけ。既存claim CAS、完了CAS、進捗専用pool、一時原本の所有判定、`preserve_file` を維持。数値計算、API、入力内容、session.pyは変更していない。classify/batchのclaimは既に本体async内でawaitしており、今回の二つのloop間のclaim接続再利用とは異なる。そちらの後始末経路は今回変更しない。

## 検証

- `before.log`：専用6件すべて失敗。実Futureの束縛に加え、隔離PostgreSQLの実asyncpg poolでも同じ例外を再現した。
- `after.log`：初期修正の専用6件＋既存二重配送2件、8 passed / 0.61s。
- `cleanup-before.log`：cleanup例外を注入し、成功が失敗へ変わる1件を再現（1 failed / 1 passed）。disposeをfinallyへ集約した。
- `final.log`：専用9件＋既存claim2件＋既存payload3件、**14 passed / 1 deselected / 1 warning、0.69s**。deselectedは今回業務schemaを作らないため対象外にした既存cancel行テスト。warningは既存Gemini SDKの非推奨表示。
- 専用回帰 `test_import_task_event_loop.py` は、実asyncpg SELECTを使った2回の同期task実行、成功・エラー・原本読取失敗・重複配送・legacy配送・原本保持・cleanupエラーを確認する。AI/pipelineの業務内容は合成のSELECTへ置換し、図面や実案件は使わない。
- 実DB、外部AI、実原図にアクセスしない。internal network `cad-import-loop-20261008` の使い捨てDB `formwork_test_import_loop` だけを使用し、製品repoはread-only mount、AIキーは空。業務schemaは作成していない。

この局所結果は実図面のAI認識・数量計算の成功を示さない。worker再起動と保管済み原図のAPI再実行は親担当へ引き継いだ。
