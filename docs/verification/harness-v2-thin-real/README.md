# 柱 1 本の保存記録の再生

`QuestionFlow.ask` に問いの型、番号、対象、切り出し、見せる文字、照合に使う値を渡す。照合用の値は、送る文字の欄に指定した資料と刻印した候補位置から独立して保持する。応答は生の答え、形の検査と読み直しの記録、値・辞書の候補・人への問い、行き先として返る。人が答えたら `QuestionFlow.confirm` が元の値と時刻を残し、呼び出し元の再計算関数を変更した値に依存する記録だけに呼ぶ。審査の指摘が裏付けられた場合は、原因の段と止める範囲を返す。

柱の入口は `column_replay.ColumnReplay.run`。受付と頁・図の役目の保存ファイルを読み、図 1 つと選んだ符号から実寸と根拠をたどる。実寸から測る対象は直交する 2 本の通り芯に載る矩形柱で、上階の梁が 1 本特定でき、柱の四側面が小口の場合。欠けた根拠は人への問いにして、算出できる状態になるまで明細を保留する。出力は `trace.json`、Excel、PDF。部材明細は 1 行。根拠番号から `trace.json` の記録を引ける。

## 入力

保存済みの受付には `s0-truth-*.json.gz` と同じ場所の `records.jsonl`、頁の仕分けには `pages.json` と `records.jsonl` が必要。各ファイルは読み取り専用で使う。次の欄を持つローカルの JSON を `--scenario` に渡す。

| 欄 | 意味 |
| --- | --- |
| `figure`, `text_index` | 受付の図番号、図の文字配列の 0 始まりの位置 |
| `drawing` | 頁の図番が未確認の場合の確認記録 `{value, by}` |
| `intake_checks` | 保留中の頁の仕分け記録番号を鍵にした `{figure, by, reason}`。対象の図だけに効く |
| `role`, `floor` | その図の役目と床の階が未確定の場合の確認記録 `{value, by}` |
| `axes` | 保存された線の番号 `segment` 2 本。図の丸が確定していない場合は `by` と `name`、または読む丸 `mark_pt` と両隣の `neighbours` |
| `box_edges`, `origin` | 伏図の四角を作る線の番号と、建物原点 `{mm, directions, by}`。線の番号は図の線配列の 0 始まり |
| `column_cell` | 保存された頁・図に確定済みの升目がない場合の候補 `{page, box_pt, drawing, symbol, floor, heading, text}`。読める文字があれば `text` を付ける |
| `beam` | 上階の梁の `{symbol, floor, by, support_verified}`。両端に支えがあることを照合した結果を `support_verified` に入れる。共通断面を読む場合は `cell`（`floor` は `null`）と独立に測った `plan_mm`、端を選び直す場合は `end_question` も使う |
| `beam.end_question` | 端が曖昧な場合の `{page, box_pt, marks_pt, direction, lengths_mm, dimension_mm}`。候補の番号順の印と各候補で測った長さ、寸法の文字を渡す |
| `contacts` | `{edges_without_contacts, by}`。四側面を照合した小口の辺を、保存された線番号で指定する |
| `levels` | `{floor, upper_floor, datum, floor_mm, upper_mm, bottom_mm, upper_beam_top_mm, by}`。高さは 1 階の床を原点にした実寸 mm。断面を読む場合は `section` に `{page, box_pt, marks_pt, literal, levels_mm}` を足す |

切り出しと印は頁左上原点の pt、部材寸法と保存線は実寸 mm。補足の図面を `--supplement <通し番号> <PDF のパス> <PDF 内の 1 始まりの頁>` で追加する。確認者の入力は、実運用で原図を確認した答えを置く。試験用の入力を実送信に渡すと入口で拒否する。

## 実行

設置済みのバックエンド依存と設定を使う。以下の変数は受付の保存ファイル、頁の仕分けの保存先、ローカルの確認記録、受付時と同じ原図、まだ無い出力先をそれぞれ指す。

```bash
PYTHONPATH=backend python3 docs/verification/harness-v2-thin-real/run_column.py --real --intake "$THIN_INTAKE" --roles "$THIN_ROLES" --scenario "$THIN_CONFIRMED" --pdf "$THIN_PDF" --out "$THIN_OUT" --cap 5 --output-tokens 4096
```

補足図が別 PDF の場合は上記の補足引数を加える。送信先は既存の読取用 Anthropic 設定。メッセージごとに最大費用を予約してから送る。試験再生では `--simulate` とし、入力に `simulated: true` と `mock_answers` を入れる。模擬応答は答えの最初の欄名を鍵に、呼ぶ順の配列で指定する。審査の通常応答は空一覧。必要に応じて `mock_page_sizes` に補足頁のサイズ pt を入れる。結果の終了値は明細が出れば 0、根拠不足などで止まれば 2。
