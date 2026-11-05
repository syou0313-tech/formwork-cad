# 円形開口の工程別測定と限定高速化

観測日: 2026-10-06 JST。合成データだけで実施。実案件の再計算・開発DB変更・外部AI呼出しは行っていない。

## 結果

壁5×3×0.2m、直径1.2mの円形開口を128分割した同一条件で、主な遅延は開口の立体差分だった。面積集計を近似する変更は行わず、資格を確認した一定厚の貫通開口だけを2D輪郭差分→押出へ置き換えた。

| 工程 | 変更前・円1壁 | 最終・円1壁 | 変更前・円10壁 | 最終・円10壁 |
|---|---:|---:|---:|---:|
| net_geometry全体 | 26.572秒 | 0.327秒 | 389.357秒 | 2.314秒 |
| うち開口差分SQL | 26.534秒 | 0.284秒 | 389.258秒 | 2.240秒 |
| 体積検証 | 初回比較では未測定 | 0.017秒 | 初回比較では未測定 | 0.139秒 |
| STANDARD面積集計 | 0.378秒 | 0.239秒 | 11.303秒 | 2.977秒 |
| NET面積集計 | 0.197秒 | 0.142秒 | 3.988秒 | 5.002秒 |

同じ隔離DB環境での観測値。別の合成試験も並行しており、負荷を揃えた厳密なベンチマークではない。表は工程ごとの計測であり、API全体の応答時間ではない。保存・体積検証と次回の`cache_hit`は別の最終局所試験で確認した。

- 1壁の保存値は変更前後ともSTANDARD **28.94㎡**、NET **29.48㎡**。
- 10壁でも全10件が同値。最終の元体積30.0m³、開口減算後27.73896156699m³。
- 円形開口は128側面＋2端面の130面を維持。円を簡略化して速度を得ていない。
- 三角分割表現は変更される。代表円壁で1044面→528面となるが、独立した境界面積と符号付き体積の比較差は1e-10未満。回帰試験の幾何許容は1e-8。

測定: [1壁・変更前](performance-circle-before.json)、[1壁・最終](performance-circle-final.json)、[10壁・変更前](performance-circle10-before.json)、[10壁・最終](performance-circle10-final.json)。再実行スクリプトは`backend/scripts/profile_opening_performance.py`。`--reference`は変更前の開口専用3D反復を固定して比較し、長時間になり得る旧体積検証は省く。

最終値は`ST_MakeSolid`によるsolidフラグ保全と微小面の適用除外を含む凍結ソースで再測定した。完了時刻は1壁が2026-10-06 08:24:46 JST、10壁が08:25:09 JST。両実行ともexit 0、stderrは空。計測前後で製品3ファイルと計測スクリプトのSHA-256が一致した（[前](performance-final-source-before.json)／[後](performance-final-source-after.json)／[検証結果](performance-final-measurement-check.json)）。

追補前の旧final測定は、[1壁](performance-circle-before-final-solid.json)・[10壁](performance-circle10-before-final-solid.json)および同名のstderrログを`before-final-solid`名で保全した。変更前の3D経路との比較証跡は元の`*-before.json`に残している。この再測定では製品コード・テスト・計測スクリプトを編集していない。

## 適用条件と失敗境界

`spatial_queries.py`の`CREATE_WALL_OPENING_DIFF_FUNC`は、差分前の壁が軸平行箱で、各開口が同じ向きの一定断面を壁厚以上に押し出した形状の場合だけ高速化する。対象壁自身と各開口について、正規押出形状の各面と頂点の巡回順・向き・一意性を確認する。面のbboxや体積一致だけでは資格を認めない。元頂点は変更せず、資格照合の許容は1e-9m。

非貫通、斜め、既に任意形状へ切除された対象、境界不一致は従来の3D経路へ戻す。NULL開口形状と3D演算の失敗は例外として上へ返す。逆向きの1面、bowtie面、欠面は独立検証で拒否され、高速処理の証跡は生成されなかった。全6面反転は旧3D経路が返却するが、高速結果として認定されない。

円・矩形混在、重なった開口、壁端をまたぐ開口、Y方向壁、全面開口を独立した面積・体積で検証した。閉境界の辺対応も検査している。旧SFCGALの三角面数・頂点順は実行間で変わる場合があり、EWKBの順序一致を変更前後の幾何同等性の根拠にはしていない。

## 体積検証の証跡

任意の閉じた三角面集合へ体積公式を適用する試作は、自己交差や逆向きの別shellを成功として扱う危険があるため削除した。最終実装は、資格内の高速経路が生成した立体だけを対象にする。

生成時に`pg_temp.wall_prism_results`へ、exact EWKBと`ST_Area(2D差分)×厚み`を記録する。検証は検索用hashとEWKBの両方が一致した場合だけその体積を使う。別形状・同hash異EWKB・別接続で証跡がない場合は従来の`ST_Volume`へ戻す。開口計算開始時に証跡を初期化し、業務テーブルや保存数量欄を証跡の代用にはしない。

境界試験で、WKTから再構築した高速結果のsolidフラグが失われ、証跡がない接続で体積0と評価される不具合を検出した。これは期待値の問題ではなく製品側の不具合であり、非emptyの生成結果に`ST_MakeSolid`を適用して修正した。期待体積2.6m³は変えていない。

- [証跡条件の独立検証](prism-volume-review.json): 正常、empty、左右分離、Y壁、逆面、bowtie、欠面、非貫通、exact EWKB条件。
- [実fast出力保存→別engineでの検証](fast-output-fallback-review.json): 異なるbackend PID、証跡表なしから実verifyを実行し、元3.0／net2.6m³を確認。
- 先行の[proof-fallback-review.json](proof-fallback-review.json)は単純押出形状を用いた検証であり、実fast出力のsolidフラグ問題までは検出できなかった。上記の後続検証で補った。

## 接触数量の是正

三角分割が変わるだけで1㎡判定が変わる既存問題を検出した。箱形WALの元外周鉛直面に限り、同じ部材・同じ外周平面・同じ接触相手の片を集め、STANDARDの資格を判定する。一般接触はA式と同じ`jis_round(...,2)>1.0`。別相手や別平面は合算しない。NET、他部材、任意形状の集計単位は変更していない。

さらに、資格を満たす二つの柱が部分的に重なるケースで、面積単純加算と面全体clampだけでは1.58㎡の過大控除が生じた。WAL元箱外周と箱形相手に限定し、投影した接触polygonのうち資格済みのものだけを面内でunionするよう修正した。既存の外向き1mm nudge条件を保持する。

- 一柱の独立例: 旧三角片25.39／新三角片25.38という差を検出後、正しい1接続の判定へ揃え、双方 **23.95㎡**。
- 部分的に重なる二柱: 控除7.95㎡だったものを独立期待の **6.37㎡**へ修正。採用Bは **22.57㎡**。
- 根拠には`contact_plane`、`contact_group_area`、`contact_threshold_unit`、重複除外面積を残す。

[独立oracle](wall-contact-oracle.json)、[union修正前](wall-contact-union-before.log)、[修正後](wall-contact-union-after.log)、[詳細](calculation-contract.md)。

## 微小円の制限

直径0.06mでは、既存の「1e-4㎡以下の面片を除外する」ルールが三角分割に依存し、旧NET31.19㎡と高速経路NET31.22㎡の差が出た。全境界面積は一致しており、幾何精度ではなく既存集計フィルタの問題である。

今回そのフィルタ全体の意味は変えず、2D差分境界辺×壁厚/4が1e-4㎡以下となる微小見込を高速化の対象から外した。再検証では旧経路とfallbackがともにSTANDARD31.20／NET31.19㎡、除外片514枚・0.037864968654㎡で一致した。処理時間も約26秒のまま残る。

**微小円のNET精度は未受入。旧NETの欠落を解消したという意味ではない。** 性能と精度の無条件保証はできない。

[微小円・変更前](prism-tiny-before.json)、[適用除外後](prism-tiny-after.json)。

追加診断では、exact EWKB証跡のあるprismだけ微小面下限を下げる最小案を評価したが、不採用とした。φ0.03では同じ保存形状が証跡あり31.21㎡／別接続の証跡なし31.20㎡となり、一時証跡の寿命で数量が変わった。製品のguardとフィルタは変更していない（[独立式・生値・別接続の証跡](micro-prism-filter-review.md)）。

現NETは面法線による方向選別を含む限定契約であり、円の全内周施工数量の証明ではない。全内周を正解と推定した採用面の変更、任意meshのフィルタ変更、永続metadata追加へは広げていない。

## 最終局所検証と監査

- [performance-prism-final.log](performance-prism-final.log): 14 passed。独立境界面積/体積、円128分割、混在/重複/端またぎ/Y方向、従来fallback、保存・cache、証跡欠如・同hash異形状・別run初期化・empty、微小円fallback。
- [performance-org-scope-final.log](performance-org-scope-final.log): 34 passed。新しい監査項目は接続内temp証跡のTRUNCATEと生成関数内INSERTの2件。業務membersのUPDATEは、従来と同じproject限定SELECTで取得した主キーのみを更新する。
- [performance-union-targeted.log](performance-union-targeted.log): 関連49 passed。後続の最終nudge条件および資格済み/未資格混在はrules担当の[wall-contact-union-after.log](wall-contact-union-after.log)で2 passed。
- `test_wall_contact_units.py`は独立担当が18ケースを整備。接続単位、表示丸め境界、候補重複、別相手/別平面、旧新幾何oracle、polygon unionを検証する。
- `git diff --check`成功。実案件の再計算や保存値移行は実行していない。計算世代の更新は親担当の`geometry-v6-input-contact-contract`に含まれる。

途中ログは保持している。初期の自作試験にはNET見込の手計算誤り、存在しないcache列名、検証dataclassの属性名誤りがあり、製品結果を独立式・既存定義へ照らして試験を訂正した。一方、証跡不在時の体積0は上記の製品不具合として修正した。`performance-proof-org-final.log`の4失敗はその体積境界3件と未登録SQL監査1件であり、最終の14件・34件の結果と区別する。

この文書の検証は局所結果。backend全体の最終成否は親担当が別途実行する統合ログを参照する。
