# 読取のハーネス v2・S0「受付と実寸化」（板 T-V2-S0・2026-12-01 第 226 回・AI なし）

設計書 `~/reports/autorun/formwork-cad/handoff-20261130/harness_v2/`（steps.json v2.37 の S0・D1・D2・D3・D16・D22・D23）。
製品のコード `backend/src/services/harness_v2/s0_intake.py`、試験 `backend/tests/test_harness_v2_s0.py`（20 件）。
取込・計算の道にはまだつないでいない（S1 以降と一緒につなぐ）。

## 手と作り
| 手 | 関数 | 試験 |
|---|---|---|
| 0-1 受付 | `receive`・`ledger_entry`（sha256・頁数・紙 mm・同じ指紋と頁数は 1 つ・壊れたファイルは問い） | `test_receive_*`・`test_input_kind` |
| 0-2 種類 | `classify_page`（cad_pdf／image_only・線と画像の混ざり） | `test_classify_page_kinds` |
| 0-3 取り出し | `extract_pages`・`scan_page_svg`（pdftocairo の線の端・太さ・破線・色、塗りの形、画像の範囲）・`words_in_pt`（pdftotext の語の位置・向き・大きさ） | `test_scan_page_svg_*`・`test_words_in_pt_*` |
| 0-4・0-4b | 画像だけの頁の問い（手拾いの印）・JWW の問い | 全体の試験 |
| 0-5 縮尺 | `dimension_pairs`（寸法線の両側の交わる印・近い交わりは 1 つの印）・`scale_clusters`（違う数字の数で多数・比は最小二乗）・`notation_values`（紙の名前で縮めた倍を直す）・`decide_scale` | `test_dimension_pairs_*`・`test_tick_drawn_*`・`test_decide_scale_*`・`test_fitted_ratio_*`・`test_notation_values_*` |
| 0-6 | 縮尺の問い（その図だけ止める）・`answer_scale`（問いを閉じ、記録を差し替え、その図だけ実寸化し直す） | `test_answer_scale_*` |
| 0-7 実寸化 | `check_actual`（20mm・線の読みの精度 0.5pt。1〜2 か所は印、半分以上は 0-6 へ）・`to_actual` | `test_check_actual_*`・`test_to_actual_*` |
| 0-8 原点 | 頁の左上を仮置き（S2 で置き直す） | — |
| 0-9 唯一の正 | `save_truth`（gzip の JSON 1 つ・1 度だけ保存し直し・だめなら `S0Stop`）・`export_check_pdf`（確認用は正から書き出す） | `test_save_truth_*`・`test_export_check_pdf_*` |
| 0-10 記録 | `make_record`・`complete_record`（record_schema.json の欄・埋まらない欄は「不明」） | `test_records_have_all_fields`・全体の試験 |

## 流した結果（`run_s0.py`・使い捨ての容器・網なし・AI の呼び出し 0）
| 図面 | 頁 | 種類 | 図 | 縮尺が決まった | 縮尺の要らない（特記・凡例） | 問い | 秒 |
|---|---|---|---|---|---|---|---|
| 岐阜の構造図 | 71 | CAD の PDF 71・画像だけ 0 | 699 | **98** | 44 | 557 | 232 |
| イエローハット | 1 | CAD の PDF 1 | 7 | **4** | 0 | 3 | 5 |

- 岐阜の決まった縮尺（頁の上・A3）: 1/400 が 51 図・1/100 が 13・1/200 が 12・1/60 前後が 11 ほか。伏図 8／14・軸組図 34／35。
- イエローハット（A4）: 伏図と断面 2 つが 1/250（同じ頁のほかの図と照らした）。第 225 回の通り芯の寸法の読み（31.76mm/画素＝1/250）と同じ。
- 決まらない 557 のうち 484 は寸法線と数字の対の無い塊（文・表のかけら・表記だけ）。図の検出（`reading/figures.py`）が頁を細かく割るため。
- 途中で直した 2 つ（流して分かった）: ① 1 つの印が 2 本の線で描かれ、寸法線と 0.84pt 離れて 2 度交わる（岐阜の伏図・寸法の連なりの全部が短く読めた）→ 近い交わりを 1 つの印に。② 通り芯の記号 `YA2` を紙の名前 A2 と読み、表記 1/200 を 1/283 にしていた → 紙の名前だけの語に限った。直す前は 34 図。

## 測定（門の記録）
答えの棚 `structural-set-reimport-20261130-td2-foundation` の全部の再計算（`67433f2f`）: 基礎梁 本数 129・せい 129・端 129・面積 120、基礎柱 75・64・74・56、基礎小梁 12・12・12・12＝前回（`70f3ba74`）と同じ（S0 は取込・計算につないでいないので動かない）。
