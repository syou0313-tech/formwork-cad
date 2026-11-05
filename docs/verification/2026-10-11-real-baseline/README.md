# 実案件ベースライン保存値の追加照合（2026-10-11）

スキップされていた保存値比較を実データで補完し、**追加1件 passed / 0 skipped / 1 warning**。対象157部材の追加・削除・比較対象の値の変更はいずれも0件。採用面積は基準・現保存値とも **3,460.96㎡、差0.00㎡**。

## 対象と判定

- branch: `codex/cad-preflight-bottom-audit`、HEAD: `85f26eea84256d2856d7278e123629933d6cdb57`。既存の未コミット変更を保持。
- 元テスト: `backend/tests/test_baseline_snapshot.py::TestCurrentQuantitiesMatchBaseline::test_no_unintended_quantity_drift`。
- 対象: UACJ構造図・2階の基準案件 `45e3180f-0de0-46a4-9c49-8ee8b5026b5d`。則武の2図面とは別。
- 前回全体試験の空の隔離DBには対象案件がなかったため、元テストはスキップされていた。
- 今回は実案件の保存数量を製品の `fetch_quantities` で取得し、元テスト本体をその固定データに対して実行した。取得部分だけを固定データ読取へ差し替え、比較処理・期待値・許容差は変更していない。
- 部材ID集合、A式/B式/採用面積、名称・種類・階・採用元・型枠区分・部位区分を比較。元ツールの桁数はA/B小数4桁、採用面積小数2桁、比較許容差0。
- 警告1件は既存Pydanticのclass-based Config非推奨警告。

## 実データとソースの保護

実DBはPostgreSQL側で `READ ONLY` / `REPEATABLE READ` を確認したトランザクションからSELECTのみ実行し、rollbackした。対象案件の部材全行のハッシュを前後の別トランザクションで比較し一致。

取得後の比較は `--network none` / `--read-only` の一時コンテナで実施した。製品ソース・元試験・基準CSVは読取専用マウント。`--noconftest` で通常のDB試験fixtureを読み込まず、`FORMWORK_BASELINE_RECALC=0` と `FORMWORK_BASELINE_UPDATE=0` を明示した。元試験・取得/比較ツール・基準CSVの4ファイルはSHA-256で前後一致。コンテナは `--rm` で終了時に削除。

実案件の再計算、入力変更、承認、基準CSV更新、製品コード変更、サービス再起動、外部AI実行は行っていない。

## 結果の限界

- この検査は**保存値が過去の記録と同じか**を検査する。現在の計算式で再計算した結果や原図の正解数量を保証するものではない。寸法・位置・体積もこの比較の対象外。
- 旧snapshotの採用規則は、現行APIの寸法不足・計算エラーによる除外規則を全て反映していない。そのため3,460.96㎡を現行APIの確定数量とは扱わない。今回取得時点の人確認済み部材は0件。
- 2026-10-09の全体結果 **2,202 passed / 1 skipped / 1 warning** は履歴として変更しない。今回の結果は、そのスキップ対象に対する独立した追加照合であり、全体試験を2,203件再実行したという意味ではない。
- 則武2図面の全量確定と実務者受入は引き続き未了。

## 証跡と再現

- `read-only-export.json`: 読取専用設定、件数、部材データ前後一致、ソースSHA、実行イメージ。
- `comparison-result.json`: 差分全体（追加0・削除0・変更0・合計差0）。
- `offline-baseline.junit.xml` / `pytest.stdout.log`: 追加検査の実行結果。
- `read_baseline_quantities.py` / `run_readonly_export.py`: 実案件からの読取専用取得。出力の上書きを防ぐため、再実行時は新しい保存先を指定すること。
- `test_offline_saved_baseline.py` / `run_offline_comparison.py`: 元テスト本体への固定データ供給と通信なしでの実行。保存先を新規指定し、取得時のソースSHAが現状と一致するときだけ実行する。
- 完全な取得データと比較CSVはリポジトリ外のWindows作業フォルダ `output/baseline-20261011/` に保存。

初期取得は監査用の全行JSON化を使うハッシュ処理でSQLSTATE `XX000` となり失敗。全行のテキスト表現によるハッシュへ変更して取得できた。失敗時にもDB書込みはなく、製品計算エラーとしては扱わない。接続情報を含む可能性がある未加工例外は出力せず、エラー種別・発生箇所のみ保持した。
