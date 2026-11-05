# 基本RC部材の条文・設定・独立例・製品試験

確認日: 2026-10-06。対象は、直交配置・矩形断面の基本RC部材を、担当者が寸法・配置・数量根拠を確認する積算支援。
実案件の正解集合は未選定。本表は全条文への適合宣言、AI認識精度、実務での無検算提出の保証ではない。
10/4の接続試験を件数目的で繰り返さず、未検証だった「開口から保存体積まで」と「開口見込の型枠面」を今回の優先点とした。

## 状態の読み方

- **確認済**: 独立寸法から期待値を定め、名前を挙げた試験でその範囲を確認した。日付・ログが異なる試験は分ける。
- **実装存在だけ**: 式・設定・既存テストは見つかったが、この条文の独立例から製品経路までの照合は不足。
- **業務仕様待ち**: 適用対象、入力の意味、拾い方を決める必要がある。期待値を推測して数量を変更しない。
- **再現不具合**: 条文と条件を固定した独立例で差を再現した。是正済みなら前後の証拠を併記する。

同じ部材の「単体の式が合格」と「接続・開口・保存・帳票まで合格」は別の判定である。
テストの存在やSQL文字列の検査だけを「確認済」に格上げしない。

## 参照基準と設定

国交省の[積算基準類一覧](https://www.mlit.go.jp/gobuild/gobuild_tk2_000017.html)および
[数量基準の公式配布ページ](https://www.mlit.go.jp/gobuild/kijun_touitukijyun_s_a_suuryou_sekisan_kijyun.htm)を10/6に確認。
掲載されている公共建築数量積算基準は**令和5年改定（2023-03-29）**。
同じ一覧にある令和8年の単価・共通費等を数量基準の改定年として扱わない。

正典: [公共建築数量積算基準 PDF](https://www.mlit.go.jp/common/001178206.pdf)。以下のページはPDFファイルのページ番号ではなく印刷ページ。

| 根拠 | 本検証で固定する意味 |
|---|---|
| 第1編2(6)、印刷p1 | 四捨五入。原則2桁、途中2桁も電子データの数値利用も認める。閾値判定前の丸め方式は製品契約として別に固定する |
| 第1編2(7)、印刷p1 | 工事費内訳書の表示桁は別規定。DBの体積3桁を、そのまま公共内訳書の指定桁と呼ばない |
| 第4編第1章第2節、印刷p10–11 | 梁・床板等の内法や柱の階区分を定義。中心線長さの入力を無条件に内法長さとみなさない |
| 第4編第2章第2節1(1)1,4、印刷p12 | コンクリート断面寸法は3桁。開口体積は開口面積×厚さ、1箇所0.5㎡以下は原則控除しない |
| 同1(2)2、印刷p12 | 通常の接続の1㎡免除と、梁床板・同幅柱梁等の先側控除例外を区別 |
| 同1(2)3、印刷p12 | 型枠開口の0.5㎡境界と、開口見込を計測しない規定 |
| 同2(1)–(5)、印刷p12–14 | 基礎・基礎梁・柱・梁・床板・壁ごとの対象面。基礎梁底面は必要時、底盤と通常床板は別 |

設定の正典は `backend/src/services/calculation_constants.py` と案件・部材の保存値。
小開口の既定は0.5㎡、案件 `small_opening_threshold_m2` で変更可能。接続の既定は1㎡。
`edge_face_policy` は外周小口の扱い、`bottom_face_policy=exclude` は底面型枠不要の指定。
`STANDARD`・`NET`・`DIFF` と、設計図/施工図の `quantity_basis` は異なる概念である。
案件設定が基準の原則値と違う場合は、設定値と用途を明記して照合する。

## 部材別の検証表

テスト名はすべて `backend/tests/` 配下。A=積算式、B=幾何数量。
接続を含むBの10/4修正は **STANDARDかつ双方が未切除の6矩形面の直方体** に限定される。
切除・三角分割後や回転部材を、同じ「確認済」に含めない。

| 対象 | 条項・独立した基本例 | 製品の根拠/テスト | 状態と残り |
|---|---|---|---|
| FND 基礎 | 2(1)1。2×3×0.5なら側面5㎡、体積3m³、底面なし | A `_calc_foundation`。`test_estimation_integration.py::TestCalcFoundation` | **確認済: A単体**（10/6関連試験）。Bの基礎接続、斜面、布基礎区分は**実装存在だけ/別枠** |
| FGB 基礎梁 | 2(1)3。長さ5・幅0.3・高さ0.6なら側面6㎡。必要な底面1.5㎡は別判断 | A `_calc_foundation_beam` は常に底面込み。`TestCalcFoundationBeam` はこの既存式を固定 | **業務仕様待ち**: 土に接する底面、施工条件、内法入力、底盤との接続資格。7.5㎡の単体合格を一般の基準適合としない |
| COL 柱 | 2(2)、1(2)2。0.3角×3m=側面3.6㎡、同幅梁との接続0.3×0.6を控除して3.42㎡ | `test_estimation_precision.py::TestMlitContactExceptions`、`test_mlit_contacts.py::test_equal_width_column_deducts_its_actual_side` | **確認済: A/Bの限定接続**。異幅の一般接続全体、切除後の相手、基礎接続は網羅未了 |
| GIR 大梁 | 2(3)、1(2)2。長さ2・幅0.3・高さ0.6の側面+底面3㎡、片側床板接続0.4を引いて2.6㎡ | `test_beam_slab_first_side_regardless_of_one_m2`、A `TestBeamSlabContact` / `TestMlitContactExceptions` | **確認済: A/Bの限定接続**。元の長さが内法かを入力側で別に確定する |
| BEM 小梁 | 2(3)、第1章第2節(3)2。基本式は梁と同じ、接続先の定義は大梁等 | `test_equal_width_column_deducts_its_actual_side` のBEMパラメータ、A `test_beam_member_type_preserved` | **確認済: 同幅柱梁・単体式**。実務のGIR–BEM接続は**実装存在だけ**で、GIR–SLB例から網羅を推定しない |
| WAL 壁 | 2(5)、1(1)4、1(2)3。5×3×0.2、1×2開口なら型枠主面26㎡、体積2.6m³ | `test_rule_acceptance.py::test_adopted_and_saved_concrete_volume_deduct_large_opening[WAL]`。旧 `TestCalcWall` は主に型枠式 | **体積・B見込: 再現不具合→局所是正・確認済**。対象形状と設定は下記9ケースに限定 |
| SLB 床板 | 2(4)、1(1)4、1(2)3。5×3×0.2、1×2開口なら底面13㎡、体積2.6m³ | 同新テスト `[SLB]`、`TestSlabOpeningA/B`、`test_slab_bottom_excluded_still_deducts_opening_volume` | **体積・底面除外の独立: 確認済**。底盤の業務分類は別。旧表記SLAの開口は現行APIで未反映警告があり、SLBと同じ対応範囲にしない |

上の基本例のうちFND/FGBは説明用の独立式であり、その寸法そのものを新たに製品実行したとの意味ではない。
実行で確認した寸法は引用テストの入力に従う。FGBについては既存テストに通っていても、対象面の業務判断が未確定なので「基準適合確認済」にしない。

## 境界・位置・集合・丸め

| 検査軸 | 独立期待値/観測点 | 証拠 | 判定 |
|---|---|---|---|
| 開口0.5㎡の前/同/後 | 5×3×0.2に0.49 / 0.50 / 0.51㎡の開口。体積3 / 3 / 2.898m³ | 新 `test_opening_concrete_volume_below_at_above_half_m2`、WAL/SLB各3例 | **確認済**。修正前は直後の2例が失敗 |
| 型枠開口の境界 | WAL両面、SLB底面1面。壁0.5ちょうどは控除なし | `TestCalcWall::test_opening_exactly_half_not_deducted`、`TestSlabOpeningA`、新 `test_small_opening_restores_main_faces_without_adding_reveals` | **確認済: Aの当該例、B壁の0.49/0.50㎡**。Bは主面を戻し見込を加算しない。0.51㎡直後・全種別/全出力の組合せは未了 |
| 開口の設定値 | 0.49㎡に対しthreshold=.2なら0.098m³控除、.5なら控除なし | 新 `test_concrete_opening_uses_project_threshold` | **確認済: A**。設定を読む既存 `resolve_small_opening_threshold` を共用 |
| 正常な全面開口と浮動小数 | 3×3面に0.9㎡を10箇所。体積0が正常で、和9.000000000000002だけを理由にレビュー要求しない | 新 `test_full_opening_float_sum_does_not_require_review`、`rule-float-before.log` / `rule-float-after.log` | **確認済: A**。修正前2 failed、超過判定だけに1e-9㎡の許容を設定後、全27ケースpassed。数量式はこの許容で変更しない |
| 円形開口 | 直径1.2、面積π×0.6²を1回だけ厚さ0.2へ乗算。B主面は31.2−2π×0.6² | 新 `test_concrete_circle_uses_area_ssot_once`、`test_circle_reveal_is_excluded_with_documented_geometric_tolerance` | **確認済: A、Bの1配置**。Bは厳密円と多角形近似/最終丸めを合わせ絶対0.01㎡を許容。円形全般や接続との複合を保証しない |
| 通常接続1㎡の前/同/後 | 少なくとも0.99 / 1.00 / 1.01㎡、さらに1.001㎡の丸め順を固定する | A `_exceeds_connection_threshold` は2桁丸め後、B補正層は生の面積で比較。既存Aは0.21/1.05等 | **業務仕様待ち/実装存在だけ**。総則は途中丸めと電子数値の利用を許容するため、どちらが正解かをこの静的差だけで断定しない。A/B同じ判定契約を決めて新しい製品例が必要 |
| 1㎡例外の前/後 | 梁床板0.4/1.2㎡、同幅柱梁0.18㎡も先側控除 | 10/4 `mlit-contact-after.json` と `quantity-contacts-root-final.log`、独立probeの再実行なし（既存pytestは今回の全体実行に含む） | **確認済: 限定した3モデル**。1㎡ちょうどや基礎梁底盤・壁式構造の例外全般は網羅未了 |
| X/Y入替、Z離隔/部分接触 | 接触長さ×実際の重なり高さ。Zが離れれば0、部分接触は交差区間のみ | `test_beam_slab_requires_actual_lateral_contact`、`test_column_rule_is_limited_to_aligned_equal_width_contact`、A `TestMlitContactExceptions` | **確認済: 10/4の対象組合せ**。全7種の総当りではない |
| 同面重複 | 梁同側の1.5×0.2の接触が0.5×0.2重なれば合計0.5㎡でなく0.4㎡ | `test_overlapping_slabs_deduct_the_union_not_the_sum`、Aのslab/column union例 | **確認済: 矩形接触和集合**。開口登録の重複排除とは別規則 |
| 階違い | world-Zが同じでも別floor_idの部材は接触候補・切除対象にしない | `TestContactSearchIsFloorScoped` / `TestBooleanSubtractionIsFloorScoped`、10/4 `test_column_rule_is_limited_to_aligned_equal_width_contact[crossing_other_floor]` | **確認済: 既存製品規約の対象例**。上下階境界を跨ぐ部材の業務区分を自動判定した証明ではない |
| STANDARD/NET、純正0、規則世代 | STANDARDだけ先側例外。完全控除0を保存。旧hashは再計算、凍結量は保持 | `test_later_part_is_not_deducted_again_in_standard_mode`、`test_contact_deduction_zero_is_saved_with_its_reason`、`test_old_algorithm_hash_recalculates_without_touching_frozen_quantities` | **確認済: 10/4の例**。NETを契約数量と保証しない |
| 丸め関数/表示 | .005→.01、1.205→1.21等 | `test_jis_round.py`、10/4 `rounding-after.log`、READMEの丸め契約 | **確認済: 関数・下面表示の例** |
| 部材→階→種別→総量の順序 | 採用面積1.005×2件なら1.01+1.01=2.02。下面未丸め集計表示は2.01 | `build_breakdown_rows` / `rollup_classification`、`TestQuantityIsPreserved`。下面は `QuantityReadService` | **実装存在だけ: この独立例での全出力経路一致**。合計保存と下面表示を混ぜず、出力担当の製品照合へ接続する |

## 今回の再現結果と修正の境界

`test_rule_acceptance.py` の最初の実行: **5 failed / 5 passed**、`rule-acceptance-before.log`。
DBは専用 `formwork_test_rules_20261006`、Docker internal network内の使い捨てPostGIS。実DB・実案件・外部AIは使っていない。

| 再現点 | 修正前 | 独立期待値 | 状態 |
|---|---:|---:|---|
| WAL/SLBの0.51㎡開口後の体積 | 3.000 | 2.898m³ | A2関数を局所是正 |
| WAL/SLBの2㎡開口後の計算サービス戻り値/DB保存体積 | 3.000 / 3.000 | 2.600 / 2.600m³ | A2関数を局所是正。B算出後にAを通す経路で確認 |
| WALで外周小口include、1×2開口前後の型枠差 | 3.20 | 4.00㎡ | **局所是正後確認済**。縦見込2面×高さ2×厚さ0.2=0.8㎡の加算を除外 |
| 同じWALで外周小口exclude | 4.00 | 4.00㎡ | **確認済: この1例** |
| 同じWALへ別位置の2㎡と1㎡の開口 | 27.20 | 25.20㎡（外周小口include） | **局所是正後確認済**。第2開口の切除が失敗していた。下記の独立SQLで原因確認 |

体積修正は、既存Aの開口面積SSoTと案件閾値を使い、対象の開口面積×厚さを一度だけ控除する。
壁の型枠2面係数を体積に掛けない。底面不要でも体積控除は行う。控除は総体積を上限とし、超過時は `has_error` を返す。
保存経路は `needs_review=True` にし、エラー値の0を正常な数量確定として扱わない。面積ちょうどの全面開口による正常な0とは区別する。
長い根拠をレビュー欄へ保存すると、既存の500文字切出しが `varchar(255)` 制約に抵触することも新しいDB試験で再現した。
上限を255文字へ合わせ、超過の要確認理由を先頭に置く。詳細な式の根拠ログは別途残る。
正常入力の型枠面積、接続規則、Bの面分類、WS-G、帳票書式をこの局所修正で変更していない。

体積・レビュー保存の修正時点で、新規23ケースとA・底面関連試験: **126 passed / 2 deselected**、`rule-volume-final.log`。
除外2件は別件のB見込試験。この最終実行は `test_rule_acceptance.py`、`test_estimation_integration.py`、
`test_estimation_precision.py`、`test_bottom_face_policy.py` が対象で、backend全件成功の主張ではない。
途中の `rule-volume-after.log` は120 passed /26 deselected（`-k` がファイル名にも一致し、B見込2件と
`test_opening_subtraction.py` 全24件を除外）。`rule-volume-review-guard.log` はレビュー欄長さ制約の再現ログ。
これらを開口API全件の再実行成功と記載しない。
その後の浮動小数境界修正とB見込修正を含む `test_rule_acceptance.py` は **27 passed**、`rule-float-after.log`。

### Bの複数開口で追加検出した形状問題

`test_opening_reveal_acceptance.py::test_separate_openings_sum_their_reveals_once` は、
5×3×0.2mの壁に位置の離れた1×2mと1×1mの開口を置く。
`opening-multiple-sql-diagnosis.log` は実案件を使わないREAD ONLY SQLでの分離結果である。

| 中間状態 | 型/体積 | 次の切除 |
|---|---|---|
| 最初の開口を切除した立体 | PolyhedralSurface / 2.6m³ | 形状を保持すれば2個目も切除されて2.4m³ |
| 最初の差分に `ST_CollectionExtract(...,3)` を適用 | MultiPolygon | 2個目の `ST_3DDifference` が無効MultiPolygonの交差エラー |

製品の暫定差分関数はこの例外を捕捉して処理を継続するため、最初の開口だけが残る結果になっていた。
ここで確認したのは中間形状を維持する必要性であり、保留WS-Gパッチ全体の採用ではない。
局所是正は壁開口専用の差分処理に限定し、部材同士の差分関数を一括置換しない。
中間形状を立体として保持し、正当なemptyと計算失敗のNULLを区別する。

### Bの最終独立回帰

`test_opening_reveal_acceptance.py`: **9 passed / 30.14s**、`opening-reveal-final.log`。

| ケース | 固定した判定 |
|---|---|
| 大開口1×2m | 外周小口includeでB=27.2㎡。見込除外0.8㎡が戻り値と保存根拠の双方に残る |
| 0.49 / 0.50㎡ | 主面の小開口戻し後B=31.2㎡。見込0.28 / 0.20㎡を追加しない |
| 離れた複数開口 | B=25.2㎡。見込除外は1.2㎡ |
| 円形直径1.2m | 厳密円の主面期待値に対し絶対0.01㎡以内 |
| 別壁所属の開口 | 別理由で同じ位置に切除面を持つ対象壁へ、他壁の開口規則を適用しない |
| 外から元の外周面に接触 | 壁端面全体を開口solidが外から覆っても、元外周を除外しない。開口形状がensure処理で置換されていないことも確認 |
| NET | 既存の矩形例B=28.0㎡を保持し、STANDARDの見込除外を混入しない |
| 全面開口 | 旧保存B=99から0へ更新、正当emptyと数量0の根拠を保持 |

見込は同じ壁に属する開口境界で覆われ、元の外周にはなかった面だけを除外する。
同一平面を確認し、支配軸へ投影した面の交差で判定する。外周小口の案件設定とは分離する。
初期の立体全体との交差方式では円形のクエリが204秒経過した時点で停止した
（専用テストコンテナと専用DBの該当クエリのみ停止）。その方式を最終コードとして受け入れていない。
最終の円形1例は25.76秒、複数開口例は1.03秒。円形の数量試験合格は処理速度の受入完了を意味しない。
生成・切除・集計ごとの詳細な時間内訳、実案件規模の応答時間は別測定が必要である。

## 入力契約として残す事項

`backend/src/api/openings.py` の `OpeningCreate` はoffsetの部材内範囲・物理的重複を保証しない。
一括入力の `count` は同じoffsetで複数登録するため、座標が重なるだけでunionすると正規の箇所数指定を消してしまう。
今回のA体積は既存の「1登録=1箇所」の算術契約に合わせた。部材外の開口、同一物理開口の重複登録を検出して確定を止める仕組みの完成ではない。
総量超過のレビュー要求も、適正入力全般を保証したものではない。部材面積以内の二重登録や部材外の配置を、このガードだけでは検出できない。

次の受入準備は、(1) 基礎梁/底盤と内法入力の条件固定、(2) 通常接続1㎡の丸め判定統一、
(3) 箇所数入力と配置入力の区別を決めて外側/重複開口の確認方法を明示すること。
これらを合意する前に、不明な形状を0や検証済みに置き換えない。
