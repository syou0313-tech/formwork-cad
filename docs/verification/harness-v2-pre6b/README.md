# 段6の監査15〜28番の再現試験と修正案

完成の条件1。作業枝 `8a140ae8` の実装と、設計書 v2.66 の `steps.json`、`caution.json`、`record_schema.json`、`inputs.json`、`after.json` を照合した。以下の実装の行番号はこの作業枝の版を指す。特記のない実装ファイルは `backend/src/services/harness_v2/` 配下。

## 作り役が書き換える所

番号ごとの「試験」は `backend/tests/test_harness_v2_pre6b_*.py` にある。失敗の印は厳密に扱う。修正が入ると予期しない成功として報告されるので、該当の印を外して読取試験一式を流す。

### 15. 直上階と壁の高さ区間（中）

- `s6_stage.py:539` の `_height_for_wall`、`s6_stage.py:591` の `_wall` と呼び出しの `s6_stage.py:1588`。6-7・D36・D42・注意6-7。高さの台帳で実際の直上階を先に選ぶ。階の順には `s2_levels.py:72` の `floor_key` が使える。梁・床の平面接触を壁の長手に投影し、接触が変わる位置で区切る。確定した梁の下、梁が無い区間の床下、不明な直上階または仮の梁が掛かる区間を別に記録する。
- 高さが不足する区間は2-10bの数入力（I1）へつなぐ。壁端や面を指す確認は6-7の図上入力（I2）で受ける。台帳または壁区間の旧値・答え・根拠を保存し、その高さに頼った壁区間の両面、接続、開口控除と門の数を測り直す。
- 試験 `test_15_does_not_use_third_floor_above_an_unresolved_second_floor`、`test_15_measures_beam_and_slab_heights_over_their_own_wall_intervals`、`test_15_keeps_height_pending_where_a_provisional_beam_overlaps`。現行は3階床から6,200 mmを採り、部分梁で16.2㎡（期待17.4㎡）、仮の梁を飛ばして全面18㎡を出す。

### 16. 壁端の小口と接続箇所ごとの控除（中）

- `s6_geometry.py:186` の `contacts` と `s6_geometry.py:224` の `wall_faces`、`s6_stage.py:627` の柱接続の渡し方。6-7・D36・D42・注意6-7、設計書の基準1(2)2)。壁の両側と端面を壁の軸・面で区別する。確かめた露出端は片端でも小口にし、各辺の接触区間と相手を記録する。同じ相手でも離れた接点の合算を避けて、連続する1か所ごとに1.0㎡超を判定する。
- 試験 `test_16_marks_only_two_short_ends_of_a_free_wall`、`test_16_keeps_the_single_free_end_when_the_other_end_touches_a_column`、`test_16_applies_one_square_metre_limit_to_each_connected_contact`。現行は独立壁で小口4辺（期待2辺）、片端柱で0辺（期待1辺）、0.625㎡の接点2か所を1.25㎡として控除する。

### 17. 建具表の部分読取と未読升目の入力（中）

- `s6_details.py:80` の `joinery_table`、`s6_stage.py:1287` の `_read_joinery`、`s6_stage.py:1315` の `_enter_joinery_tables`、通常入口 `s6_stage.py:1596`。6-8a・D16・D48。罫線と他欄がある行は記号が空・崩れでも未読升目として保存する。物理行の位置、姿図、個数を含む原文、元頁の記録を渡す。
- 既存の `_enter_joinery_tables` が文字入力（I4）を問い番号と未読升目に結び、記号の原文または提示した行の訂正を受ける。図の升目・並びと確かめて、その未読行を差し替える。6-8aの同じ記号の個数、6-8bの種類、6-8の関係する壁と門を測り直す。画像の場合は既存のQ5の型を借りる。断面リスト向けの `after.json` のQ5固有手順と区別し、共通の記録と依存の手順を使う。
- 試験 `test_17_replaces_only_the_unread_row_and_preserves_its_cells`（空・崩れの2例）。読めた1行と未読1行の入力から、現行は未読0件。復元後は読めた行を保ち、姿図の位置と個数「2個」の原文付きで1行足す。

### 18. 平面から独立に拾う建具の数・仮寸法（大）

- `s6_stage.py:1349` の `_raw_opening_marks` と `s6_stage.py:888` の `_door_ledger`。6-8a・D41・D48。開口形状、引出線、寸法線と記号をつなぎ、表の記号や既知の頭字と独立に1か所ずつ数える。似た文字を見ただけの候補と区別する。幅は対応した寸法線と記録を残す。窓の仮高さは名前付きの判断表、ドアの仮高さはその位置の床から上梁下までとし、出どころを明記する。今回照合した設計書には窓の既定高さの数値が示されていないため、試験では数値を固定していない。
- `_door_ledger` で建具の仮寸法の数入力（I1）と位置の図上入力（I2）をそれぞれ必要な箇所で受ける。内法・位置が照合できた記録だけを差し替え、同じ記号の個数と該当する壁、門を測り直す。表が無ければ仮の理由を残す。
- 試験 `test_18_reads_only_the_symbol_linked_to_the_opening_without_a_table`、`test_18_reads_a_named_provisional_height_and_keeps_the_question_open`（窓・ドア）。未知の頭字で原線から採れる1件が現行は0件。既知の窓・ドアは幅1,000 mmが届き、仮高さが空になる。ドアの試験で梁下は2,450 mm。

### 19. 建具寸法・個数の訂正と共通辞書（中〜大）

- `s6_stage.py:888` の `_door_ledger` と `s6_details.py:128` の `joinery_kind`、`s6_details.py:144` の `ask_joinery`、`pipeline.py:444` の通常入口。6-8b・D41・D48・D54。現行の寸法原文・個数が一致した時の台帳の確定と、確定辞書を使う時の名称との競合保留は維持する。幅・高さ・個数が照合できない時は6-8bの種類選択（I3）と同じ番号で追えるように、数（I1）と升目の原文訂正（I4）を提示する。
- `_door_ledger` は原文・頁・升目の根拠と数を照合して、訂正した表の行または指し直した平面の出現記録を差し替える。平面で数えた個数と表の個数は独立に再測定する。Q14と `after.json` の共通⑥⑦に従い、続く6-8で該当する開口・壁と門の建具件数を更新する。Q14で得た意味は仮、人が照合した意味は根拠番号つきの確定行として共通辞書に保存し、次回の通常入口で読み込む。保存部品の候補は `s1_page_roles.py:455` と `s2_notes.py:286`。試験の回答は原文の幅・高さ・個数と種類をひとつの問い番号に紐づけた合成の形。
- 試験 `test_19_corrects_table_dimensions_and_count_before_closing_and_saving_meaning`。表の未読幅と誤って取り込んだ2個を訂正すると、幅1,200 mm・高さ800 mm・個数1対1となる。現行は種類だけでも訂正付きでも照合0／1。対照の `test_19_uses_a_confirmed_dictionary_row_and_holds_a_conflict` はすでに通る。

### 20. 壁の内法と開口の位置・重複の検算（中〜大）

- `s6_stage.py:949` の `_wall_openings`、`s6_stage.py:1007` の `_net_openings`、通常入口 `s6_stage.py:1609`。6-8・D36・D47・D48・基準1(2)3)。文字位置は候補の根拠にし、開口の実際の縁を採る。確定壁の区間ごとの内法で矩形の包含を確認し、同一壁上の矩形同士の正の交差面積も確認する。範囲外・位置不足・仮の壁・重複は該当する根拠付きで保留。0.5㎡超の検算、両面の控除、拾わない見込み4辺を残す。
- `_wall_openings` に `answers` を渡し、開口の位置は図上入力（I2）、高さ・内法の数字は数入力（I1）で受ける。選択した線・点が当該図の当該壁の上にあるか、建具表の内法と合うかを確認する。開口の位置と旧値を差し替え、同じ壁の重複と純面積、その記録を使う検算を測り直す。`after.json` のQ14の流し直しもその建具の壁に限る。
- 試験 `test_20_holds_unverified_or_outside_opening`（4例）、`test_20_does_not_double_deduct_two_overlapping_openings`。重複2件の控除候補2.4㎡は外形15㎡未満でも保留する。対照の `test_20_deducts_one_verified_opening_on_both_faces` は現行で通り、1.2㎡控除後は13.8㎡。

### 21. 壁未割当の開口を該当しうる壁へ伝える（中）

- `s6_stage.py:1349` の `_raw_opening_marks`、`s6_stage.py:949` の `_wall_openings`、`s6_stage.py:1007` の `_net_openings`。6-8の代替・D16・D47。開口の棟・図・階、近傍の候補壁、絞った根拠と問いを保持する。候補が絞れなければ同じ図・階の壁を影響候補とし、該当壁の純面積を仮にする。同じ壁と開口が互いの依存を循環参照しないよう、壁の形と純面積の依存を区別する。
- 位置確認を図上入力（I2）、候補壁の確定を選択（I3）として `_wall_openings` で受け、開口の所属と旧候補を差し替える。旧候補と確定壁の純面積・未割当数を再測定する。
- 試験 `test_21_propagates_an_unassigned_opening_only_to_the_candidate_walls`。候補壁2枚は仮、別階の1枚は確定のまま15㎡。現行は候補壁2枚にも確定の純面積を出す。

### 22. 階段詳細の文字片、平面の段線と付属部材（大）

- `s6_stage.py:1429` の `_read_stair_details`、`s6_stage.py:1377` の `_misc_observations`、`s6_stage.py:1034` の `_misc_rows`、`s6_details.py:176` の `stair_faces`。6-9・D36・D49・基準2(6)。詳細図の区画内で符号と個別寸法を結ぶ。平面の側線に挟まれる段線を原線番号で数え、階高と幅・水平長で仮寸法を出す。詳細断面でささらの段形と腰厚の要否、両側の接続を確認する。踊り場は床と開口の道、手すり壁は壁の道に渡す。
- 寸法・高さの確認は数入力（I1）を必要な記録へ受け、代替でも決められない部分の手拾い（I7）は `_misc_rows` で図番と式を照合する。答えを得た階段・付属部材の面と依存する集計を更新する。
- 試験 `test_22_reads_separate_dimension_labels_from_the_same_stair_detail`、`test_22_counts_actual_stair_treads_when_the_detail_is_missing`。詳細2区画が現行で0件、平面10本と階高1,800 mmから蹴上180 mmを得る経路も未接続。同一文字片の対照 `test_22_accepts_a_complete_dimension_note_as_a_control` はすでに通る。踊り場・手すり壁・ささらの断面連携は修正案の段階。

### 23. 小物の外形・断面・手拾い証明（大）

- `s6_stage.py:1377` の `_misc_observations`、通常入口 `s6_stage.py:1579`、`s6_stage.py:1027` の `manual_proof` と `s6_stage.py:1034` の `_misc_rows`、`s6_details.py:199` の `small_part`。6-9a・D49・D50、基準2(7)。伏図の細長い外形と詳細・リストの断面を同符号と範囲で結ぶ。種類不明でも、独立した外形の原線・切り出し・位置・候補を残す。手拾いの証明には通常・代替・最後の各道で調べた資料と実際に欠けた値を記録する。
- `_misc_rows` に種類選択（I3、得られない時はI4）を渡して該当候補の記録を差し替え、伏図実寸と断面の根拠を再照合する。それでも不能な箇所は手拾い（I7）で数量・根拠を受け、当該部材と帳票の数量・手拾い数を更新する。
- 試験 `test_23_joins_the_plan_length_to_the_detail_section_for_a_known_part`、`test_23_keeps_an_unclassified_outline_with_a_bounded_question`、`test_23_records_the_sources_and_missing_value_for_each_attempted_route`。伏図1,000 mm × 側面300 mm＝0.3㎡の候補、種類不明の外形1件、資料付き3経路の証明。現行は既知小物が仮、未知外形0件、証明の通常経路に調べた資料を持たない。

### 24. 地盤に接する面と外周の区間（中〜大）

- `s6_stage.py:1377` の `_misc_observations`（基礎は1410行付近）、`s6_stage.py:1074` の `_misc_rows` の地盤面、`s6_details.py:211` の `ground_face`。6-9b・D36・D40・注意6-9b。底面・側面を相手ごとに記録し、捨てコンクリートと対応する注記・敷地境界の根拠を渡す。位置の確かな外周は近接する部分に区切り、距離が不明な外周の候補には問いを出す。候補段階では地盤接触の確定を避ける。
- 6-9bの選択（I3）を `_misc_rows` で確認した面の記録番号と対応付ける。該当区間だけ前の値と出どころを差し替え、接する面の検算と型枠の有無を測り直す。
- 試験 `test_24_does_not_assume_ground_contact_on_every_side_without_an_outline`、`test_24_uses_blinding_at_the_bottom_and_the_earth_cast_note_only_at_its_side`、`test_24_does_not_extend_an_exterior_question_across_an_entire_partially_exterior_edge`。現行は根拠不明の地盤側面4件、捨てコンクリートの底面0件。外周との重なりがx=1,300 mmまでの一辺をx=1,900 mmまで扱う。

### 25. 実寸、紙面、採用した原線の根拠（中）

- `s6_stage.py:42` の `make_record`、`s6_stage.py:673` の `_drawn_slab_edges`、`s6_stage.py:697` の `_outline`、`s6_stage.py:949` の `_wall_openings` と輪郭組み立ての `s6_stage.py:1498`。6-10・D16・D73。閉じない外形にも採用した実寸線から箱を作る。壁の開口の箱は長手・高さの見付を建物平面の座標と混同せず、壁の実寸軸と厚さから建物座標へ写す。紙の箱は原図に残す。
- `s4_stage.py:399` の原線番号と実寸線の対から、輪郭に採用した原線の図・頁内番号・区間を残す。`s0_intake.py:152` の共通欄検査に加え、位置が必須の形・開口に必要な根拠が欠けた時は不明として残す。
- 試験 `test_25_keeps_open_outline_bounds_and_original_line_identity`、`test_25_keeps_each_used_line_and_excludes_unrelated_ink_from_a_closed_outline`、`test_25_keeps_elevation_coordinates_separate_from_the_building_and_paper_boxes`。閉じない外形の実寸箱は [100, 200, 500, 600]、閉じた外形の採用原線は4本、開口の建物座標の箱は [2100, 3000, 3100, 3200]。現行で前者と開口の箱が空、閉じた輪郭も原線番号が空。

### 26. 上面・下面も含む接続検算（中〜大）

- `s6_stage.py:1126` の `_contact_pass`、支え形の `s6_stage.py:1533` 付近、門の母集団を作る `s6_stage.py:1626`。6-10・6-門①・D36・D55。部材の型と形状から必要な面と辺の一覧を独立に作る。相手が既知・不明・欠落を面と辺単位で検査し、必要面が揃った部材数／対象部材数を門に出す。足りない面・辺の内訳を保持する。
- 試験 `test_26_counts_a_column_missing_both_horizontal_faces_as_zero_of_one`。側面4辺を引き渡す柱1本で、上面・下面がなければ接続0／1。現行は1／1。修正時に既存の `backend/tests/test_harness_v2_s6.py:221` の同じ旧期待も見直す。

### 27. 検算ごとの件数と確定した記録の割合（中）

- `s6_stage.py:1141` の `exit_gate`、測定を作る `s6_stage.py:1629`。6-門①②・D16・D55・D71。三つの検算は現行どおり個別に数え、別に確定行／対象行の件数と割合を算出する。部材・建具など段が渡す判定対象の識別子を定め、門や審査の集計自身を分母に含めない。測定対象なしの理由は、対象外と資料不足を区別する。
- `gates.py:21` の既定95%と暫定上限20を踏まえ、確定割合と開いた項目の集計に設定を適用する。`run_stage` がすでに取る `min_ratio`・`max_open` を通常入口の案件設定へつなぐ。D71に従い、保留が記録されている件数不足は仮で進め、確定値・引き渡しの形の誤りは上流原因とする。
- 試験 `test_27_counts_confirmed_rows_once_independently_of_the_three_checks`。検算は各1／1、確定は1／2、設定75%のため仮で進める。現行表示は100%。

### 28. 審査で確かめた原因と管理の再測定（大）

- `s6_stage.py:1167` の `_review`、`s6_stage.py:1641` の審査と `s6_stage.py:1651` の管理回答、`pipeline.py:444` の通常入口。6-門③④・D32・D38・D54・D55・D71。指摘の数字と相手を記録から独立に再測定できるよう、梁長に加えて辺の不足、輪郭幅、壁面積、階の根拠を照合する。確定した引き渡し値の誤りを確かめた時は、門に原因・件数・対象の記録番号を渡して停止する。検算不能な指摘は人の確認へ、仮の不足は保留件数へ送る。
- 審査の理由付き入力（I6）は `gates.py:102` の `take_review_answer`、門の管理回答は `gates.py:131` の `accept_management` に渡す。`after.json` のQ12に従い、審査の指摘は値を直接差し替えない。「直す」の回答は原因の記録番号から最上流の段を辿り、通常入口の再測定につなぐ。上流の記録を直して門の再測定で原因が消えた時に閉じる。「このままでよい」の理由も記録する。
- 試験 `test_28_stops_for_verified_wrong_width_and_reopens_after_i6_and_remeasurement`。外周から測れる柱幅20 mmに対し、70 mmを確定として渡した1件を代役が指摘する。現行の独立検算は「未」。修正後は原因1件で停止し、理由付き回答で断面の段から再測定して閉じる。

## つなぎ目の穴

S2→S6 `s6_stage.py:539` で壁の高さをすぐ上の階と接触区間に結び、不明区間を高さ台帳の確認に渡す。

→S6 `s6_details.py:80` と `s6_stage.py:1287` の間で部分的な未読升目と、その行への人の回答を渡す。

→S6 `s6_stage.py:1349` と `s6_stage.py:888` の間で独立の建具出現数・仮寸法、表の訂正根拠を渡す。

S6→次段 `pipeline.py:444` で人が確定した建具の意味を共通辞書に結び、通常の読込で再利用する。

→S6 `s6_stage.py:949` へ位置回答を渡し、未割当と重複を候補壁へ結び付ける。

→S6 `s6_stage.py:1377` へ原線と詳細・注記の関係を渡し、階段・小物・地盤面の合成前に根拠を選ぶ。

S6→次段 `s6_stage.py:1126` と `s6_stage.py:1141` で必要面の不足と記録の確定割合を門に渡す。

S6→上流 `s6_stage.py:1651` から審査で確認した原因を管理の回答と最上流の再測定に結ぶ。

## 自分で決めた事

- 試験で使う寸法、記号、位置、回答の形は合成例。特に壁の見付座標は壁に沿った距離と階の床からの高さ、根拠の実寸箱は建物の平面とした。
- 設計・監査が指す欠陥は14件とも再現を優先した。既存で成立する建具辞書・単一開口・単一文字片の階段は対照試験にした。追加の試験35件のうち、正常な対照3件と、指摘を再現する失敗予定32件。
- 読取の外部呼び出し、実棟の数量差、読めなかった数量をソフトが自分で指摘した分は未測定。図面の読み方・答えの棚・反省の台帳への追記の代わりに、今回の守りを合成試験に残した。新しい判断用の型や指示文、人工知能への新規の問いは0件。
