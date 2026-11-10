# 隔離 PostgreSQL / API / 帳票統合検証

2026-11-09。製品反映前、合成データだけで実施。実案件・顧客図面・稼働サービスは変更していない。

## 最終結果

- 整形前の関連回帰: **456 passed / 3 deselected / 1 warning**。新規 `test_input_evidence_integration.py` 53件と既存関連403件。
- 関連回帰はpytest計測583.34秒（9分43秒）、runner全体609.27秒。
- 最終整形後の新規回帰: **53 passed**、pytest計測129.49秒（2分9秒）。runner全体147.44秒。新規53件は関連456件に含まれる同じ試験の再実行であり、別件として合算しない。
- 整形前後は `python-format-equivalence.json` に記録された正規化ASTが同値。既存403件は整形前の関連run、最終新規53件は整形後のsource hashに対応する。
- `related-integration-result.json` の `source_changed_during_run` は空。実行前の対象source SHA-256を同ファイルに保存。
- 既存 `test_operation_log.py` のソース検査に `invalid escape sequence '\l'` SyntaxWarning 1件。試験失敗ではない。
- Windowsに無い `pdftotext` を要求する既存PDF試験3件だけ前段同様に除外。今回の通常PDF・監査PDFは実出力をPyMuPDFで抽出し本文を検査した。
- 新規testとrunnerのcritical Ruff（E9,F63,F7,F82）は成功。新規Python5ファイルは整形後の通常Ruffも0件（`new-python-lint.json`）。runnerのenv/import順は維持。

## 検証範囲

- 正の寸法・一般的な根拠・2チェックが揃っていても、未解決の軸/部材対応をgeneric PATCH、旧PUT、bulk、batchで確定できない。失敗時は独立したリクエストsession終了後の物理DB行・数量・履歴が不変。
- 保存→項目別の原図/頁/説明→確認の二段階。部分解決の永続化、残項目の確定拒否とatomic rollback、全解決後の確認と再取得。
- 同じ要求で入力変更と解決を送ること、根拠のない説明、未知/重複項目、bool頁、別頁、別案件原図、不明SHA、不正頁、他組織からの操作を拒否。
- 旧fingerprintは寸法・名称・配置・頁・原図内容・参照情報の変更後に409。原図削除も旧証跡を無効化し、原AI読取は保持する。
- クライアントによる確認propertiesの新規作成・消去・移植を拒否。旧PUTの同一値echoは保持。原AI読取は変更しない。
- typed-only標高項目の確認状態が単体/階/案件/数量/承認scopeの読取で一致。
- 数量読取、案件一覧、内訳preview、底受け、再計算、CSV、Excel、通常PDF、国交省3様式、社内内訳、監査PDFから未解決を除外。全除外の案件一覧は `not_calculated` とNULL合計、completionはpartial。底受けはNULLと理由 `INPUT_EVIDENCE_UNRESOLVED`。
- 同一階の接触/重複控除へ影響する他部材も、依存の完全性を証明できないため既知小計から除外。1部材だけ解決しても同階小計は復帰しない。
- 手動lock/承認freezeの保存値と計算根拠を再計算でも保持。読取・帳票の物理行変更なし。
- 寸法編集→UNDO、通り芯移動→元へ戻す、snapshot復元で旧根拠が復活しない。
- 階複製でAI原読取と出典を保持し、新しい実体で旧確認を引き継がない。未解決/確認済み/通常手入力の3経路。
- 合成の逆向きF2（.8×1.6と1.6×.8、高さ.45）を全解決して再計算すると、各側面2.16m²・体積.576m³。寸法の軸は逆向きのまま保持。これは顧客数量ではなく独立式によるfixture期待値。

## 隔離と再現

専用DBは **`formwork_test_input_evidence_20261109_103006_8d12fb`**。削除せず保持。

`run_integration.py --prepare` は未作成marker時だけ新しいunique DBを作成する。既存markerがある今回の再実行は `python docs/verification/2026-11-09-input-evidence-gate/run_integration.py --related` を使用する。既存DBを作り直さない。

- 実行前にdatabase名をmarkerと完全一致照合。`formwork_dev` / 既存通常test DBへ切り替わらない。
- conftestの古い接続を終了するhelperを無効化。database削除、接続terminationは実施していない。
- 既存conftestのtable create/dropは専用DB内だけ。図面storageはWindowsの別temp directory。
- 接続credentialはローカルdev composeからメモリ内だけで読み、ログや文書へ出さない。AIキーを空、Redis/Celery接続先を不通のlocalhost port1に固定。
- 最後のREAD ONLY保持確認時、接続は確認自身1本のみ。`isolated-database-retained.json` 参照。

## 証跡

- `related-integration-output.txt` / `related-integration-junit.xml` / `related-integration-result.json`: 整形前456件。
- `input-evidence-integration-output.txt` / `input-evidence-integration-junit.xml` / `input-evidence-integration-result.json`: 最終整形後53件、source変更なし。
- `integration-artifact-hashes.json` / `isolated-database-created.json` / `isolated-database-retained.json`
- `third-input-evidence-integration-*`: floor duplicate追加前の50件成功、source変更なし。
- `first-*` / `second-*`: 開発中runの生記録。初回18失敗/27成功、2回目10失敗/35成功（audit1件除外）。多くはfixtureのoffset不整合、共有ORM session、立体のJSON変換、期待する安全なHTTP状態の修正。監査PDFの確定数量表記は製品欠陥として別担当が修正し、最終runで実PDF検証成功。

## 未実施

HTTP ASGI→実PostgreSQL/PostGISの統合であり、稼働中HTTPサーバ→Celery workerのend-to-endではない。backend CI全件、UI実画面、実案件の再計算、外部AI、再起動、配備、commit/pushはこの試験で実施していない。
