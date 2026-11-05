# PDF読取から数量入力までの契約監査（2026-10-06）

対象はPDF等の読取応答から保存部材へ渡す処理。外部AIへ図面を送らず、合成応答・使い捨てPostGIS DBで検証した。PDF文字の認識率や、未提示の実案件との完全一致を測った結果ではない。

## 入力・根拠の経路

| 段階 | 単位・意味 | 保存する根拠／確認方法 |
|---|---|---|
| 伏図の読取 | width/depth/height・座標はm。梁のwidth/depthは幅b・せいD | source_drawing_id・source_page・source_bbox。引当前の寸法・型・符号・確信度・相対XY/Z・anchor指定をai_extracted.plan_readへ保存 |
| 断面表の読取 | width_mm/depth_mmはmm。保存時に1回だけ÷1000 | 適用した表のID・符号・階・頁・m寸法・確信度・手動修正有無をschedule_evidenceへ保存 |
| 断面の引当 | 同じ階→共通の順。型が違えば引当しない | 既存schedule_scope/source/statusを維持。型不一致は警告とinput_review_reason |
| 通り芯からの導出 | 梁長はfrom/to座標差。断面b/Dを残して平面寸法へ変換 | ai_extractedの既存width/depth/heightとderivedを維持。plan_readと並べて追跡可能 |
| 本数 | Member 1行＝1部材。properties.countは自動展開されない | count>1は本数未反映・自動数量未対応としてinput_review_reasonを保存。位置を創作せず個別配置・展開を要求 |
| 座標 | 取込時は新規IDと対象階だけを相対座標から解決 | 既存確定・手動ロック・承認ロック・削除済を対象外。通常再計算は保存位置を使用 |

断面表のsource_pageにはページ番号がある一方、既存MemberScheduleモデルには元図面IDの列がない。今回、未知の元ファイルを推測して付与していない。表ID・頁と、伏図の図面ID・頁を区別する。数値がmかmmかを値の大きさから推測する変換も追加していない。

## 確認した欠陥と是正

1. **別部材の削除**：旧重複キーは型・符号・小数3位の相対XYのみで、別Z・別方向・別寸法・別個数を削除し、位置NULLを原点へ統合した。位置・Z・通り芯・方向と数量入力を照合し、完全に一致する候補だけを除去。同位置で寸法が違う候補は両方を残して要確認にする。
2. **確信度の格上げ**：旧処理は符号が一致するだけで0.4→0.9にし、表の0も既定値に置き換えた。伏図と断面表の低い確信度を維持し、一致を実務者確認の代用にしない。これは既存の0.9昇格契約を意図的に修正したもの。数量の独立式・期待値は変更していない。
3. **不正数値の黙認**：文字寸法、NaN、Inf、負寸法、bool座標、小数本数等を保存前に拒否。通り芯の変換より先に検証し、replaceでも既存部材を保持する。断面表も全行を先に検証し、途中までの保存を防ぐ。nullable欠落と既存の0寸法契約は一律拒否せず維持する。
4. **型違いの引当**：同じ符号でもCOL表をGIRへ適用していた。元の伏図寸法を残し、種別不一致を確認対象へ送る。
5. **既存位置の再配置**：座標解決が案件全体を更新し、ロックされたアンカーや別階まで移動できた。取込対象ID・階を渡し、ロック／確認済を保護。単頁取込・一括取込は座標解決済みなので、通常再計算も使うrun_full_pipelineから二重再解決を除去した。
6. **位置不明を原点として確定**：非anchorの相対XYがNULLでも0へ変換され、符号表の確信度1と一致すれば1のまま登録された。位置不明はNULLを保持し、表示座標の仮置き0と原図の0を区別する。input_review_reasonと確信度0.5以下を保持し、元のNULLと読取確信度1をplan_readに残す。明示anchor・既知の(0,0)は除外。通り芯から長さと片軸中心だけを導出できても相対XYが欠けていれば未確認とし、推測位置で補完しない。タイル通り芯配置等で両相対座標が解決済みの部材はこの欠損条件に該当しない。

input_review_reasonを再計算後も保持する処理、および確定・提出のガードは別担当の共通受入に接続する。本文だけで未対応入力の確定防止が完了したとは扱わない。

## 証跡と範囲

- `test_import_dimension_lineage.py`：38件。別高さ／方向／0.4mm位置差／断面／個数、完全重複、位置不明、未展開本数、数値不正、mm→m、確信度0、伏図と表の別頁根拠、型不一致、部分保存防止。位置NULLの3型と符号表一致、明示anchor・既知の原点・通常通り芯梁の維持も含む。
- `test_import_coordinate_scope.py`：3件。保護対象の不変、新規ID＋階の二重限定、通常再計算で保存位置とロック数量17㎡を保持。独立柱0.6×0.6×3mの型枠側面は手計算7.2㎡と一致。
- 最終専用検証：`import-position-final.log`、**41 passed / 11.17s**、既存google.generativeai非推奨警告1件。隔離DBは`formwork_test_precision_import_scope`。先行31件の`import-final.log`は位置欠損追加前の証跡として保持。
- 位置欠損の修正前：DB不使用の`import-position-before.log`で **4 failed / 4 passed**。confidenceが1のまま残ることを確認した。修正後は上記41件に加え、既存ゲートの`import-position-gate.log`も成功。
- 修正前：`import-lineage-before.log`は重複7 failed / 1 passed、DB4件は初回DB停止に伴う接続エラーであり製品欠陥の証拠には数えない。数値不正は`import-numeric-before.log`の7 failed、断面表は`import-schedule-before.log`の6 failed、本数は`import-count-before.log`の1 failed、座標は`import-coordinate-before.log`の2 failedで別途再現した。
- 中間の関連80件は`import-lineage-local.log`の79 passed / 1 failed。残った旧「0.9へ昇格」期待を新契約へ訂正した。
- 関連8ファイルの旧並行試験は`import-lineage-suite.log`、164 passed / 1 failed / 8 errors、401.04s。座標限定・二重解決除去前に開始した実行で、`test_import_modes.py::TestImportModes::test_append_keeps_all_existing` の幾何差分に続く面集計中に接続が切れ、PostgreSQL recovery modeとなった。後続8件は接続エラー。根本原因はこの証跡だけで断定せず、rootと幾何担当へ調査を引き継いだ。この実行を合格扱いせず、最新の最終全体試験とは区別する。

部材のPDF上の存在、符号や方向そのものの読違いは、寸法数値が正しくても防げるとは限らない。元図面・断面表・階・適用部材の対応を確認する必要がある。階段等のpropertiesはriser/tread/pitch_mmがmm、count/step_countが個数であり、通常寸法のmと混同しない。
