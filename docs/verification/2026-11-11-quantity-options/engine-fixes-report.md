# 数量の過大分の修正（計画 A）と 2 つの案件設定の土台 — 製品の修正の記録（2026-11-11）

計画: `docs/plans/2026-11-11-quantity-options-plan.md`（承認済み）の「A. 直すもの」1〜3 と、B の設定のうち
「同じ種類の部材が交わる所」「別の階に登録した部材との重なり」の既定値を決める関数。branch `feat/quantity-options`。
画面・API の検査・帳票は別の段（この記録の範囲外）。独立期待値と修正前の照合は同じフォルダの `oracle-report.md`（別の担当）。

## 1. 結論

- **端数**: 立体の座標を 0.5mm 格子の 10 進の値に最も近い 2 進の値へ揃えた。梁の上端 `0.09999999999999998` と床板の上端 `0.1` が一致し、梁の上の床板の薄い帯（底面として数えられていた）は残らない。
  指示の例の 4 引数 `ST_SnapToGrid` は **PostGIS 3.5.2 で POLYHEDRALSURFACE を扱えず `lwgeom_grid_in_place: Unsupported geometry type: PolyhedralSurface` で失敗する**（隔離 DB で確認・4 章）。代わりに小数 4 桁の文字列を経由して読み直す方式にした。
- **同じ種類の重なり**: `SAME_TYPE_ORDERED_TYPES` に WAL・SLB・HRW・SLA・DOM を足した。壁の T・L・十字、床板どうしの重なりは、梁と同じ順序キー（既定は東西に長い部材 → 南 → 西 → ID）で先の部材にだけ属する。種類の違う同じ順位の組（壁×手摺壁、床板×土間）は従来どおり確定前の確認に出す。
- **階をまたぐ判定**: 減算・接触・面・底受け・体積の根拠・編集直後の形状・確定前の確認の全経路で、「同じ階」の条件を「同じ案件で、立体の外接箱が交わり（`&&&`）、同じ階か高さの違う階」に置き換えた。**高さ（elevation）が同じ階どうしは互いに相手にしない**（未設定で全部の階が 0 のまま積み重なる案件の守り）。その組があれば確定前の確認に `FLOORS_SHARE_ELEVATION`（review）を出す。
- **設定の関数**: `resolve_same_type_order(settings)`（`same_type_order`・既定 `ew_first`）と `resolve_cross_floor(settings)`（`cross_floor_contacts`・既定 `True`）。両方を `QUANTITY_SETTING_KEYS` に登録（変えると要再計算）。
- **版**: `GEOMETRY_ALGORITHM_VERSION` を `geometry-v13-decimal-grid-same-type-walls-slabs-cross-floor` へ（端数だけの途中の commit では `geometry-v13-decimal-grid-solids`。どちらも旧版 `geometry-v12-standard-member-order` と違う文字列なので、保存済みの hash はすべて外れて作り直しになる）。
- 修正前（`ddf6a33`）と修正後で同じ例を計算した差（5 章）は、すべて手計算どおり。高さの同じ階・判定しない設定では値が変わらない。
- 試験: 最終の commit `6f094f8` の全体（隔離 DB）は **4,786 passed / 0 failed / 3 skipped、終了値 0**（6 章）。新しい試験 3 ファイル 30 件＋`test_mlit_contacts.py` に 1 件、直した既存試験 2 件（期待値の変更）＋説明文 6 か所。
  1 回目の全体試験で、ソースの指紋で守っている 2 か所が意図どおり止まった（数量の安全確認 `geometry_quantity_bridge` が
  `calculation_constants.py` の変更で保留 35 件、生 SQL の理由の一覧 `test_org_scope` が書き換えた SQL の指紋で 1 件）。
  見直したうえで照合値と理由を更新した（6.4）。
- commit: `38cbc37`（端数）、`6f094f8`（同じ種類・階をまたぐ・設定・照合値）、この記録の commit。push はしていない。
- 独立期待値（別の担当の `oracle_options.py`）を製品の関数で直接照合し、この記録の範囲の規則は全部一致（7 章。不一致は範囲外の基礎梁と柱だけ）。

## 2. 変えたもの（ファイル:行は最終の commit の時点）

### 2.1 端数（座標の格子）
| 場所 | 内容 |
|---|---|
| `backend/src/db/queries/spatial_queries.py:820` `snapped_footprint_sql` | 立体の元の 2D 輪郭（0.5mm 格子へ吸着して修復）。全件の生成・部材単体の再生成・空の判定が共用 |
| `spatial_queries.py:825` `generated_solid_sql(member_alias, floor_alias, footprint_sql=None)` | 押し出した立体を `ST_GeomFromText(ST_AsText(立体, 4), SRID)` で読み直し、`ST_MakeSolid` で包む。`footprint_sql` で輪郭を差し替えられる（同じ UPDATE で輪郭も書く単体の再生成用） |
| `spatial_queries.py:856` `GENERATE_SOLIDS` | 空の判定を `snapped_footprint_sql` に |
| `spatial_queries.py:1239` `UPDATE_MEMBER_GEOMETRY_FROM_PARAMS` | 複製していた式をやめ `generated_solid_sql(footprint_sql=_MEMBER_EDIT_FOOTPRINT_SQL)` に。吸着で輪郭が空になる部材は全件の生成と同じく前の立体を残す |

減算の結果は丸めていない（`solid_components` と `test_axis_box_difference.py:63` の規約どおり）。

### 2.2 同じ種類の重なり・順序の設定
| 場所 | 内容 |
|---|---|
| `backend/src/services/calculation_constants.py:120` | `SAME_TYPE_ORDERED_TYPES = ('FGB','GIR','BEM','SLA','SLB','DOM','WAL','HRW')`。根拠のコメント（第2章第2節 4)） |
| `calculation_constants.py:128` `resolve_same_type_order` | `'ew_first'`／`'ns_first'`。未設定・不正値は `'ew_first'` |
| `calculation_constants.py:152` `geometry_option_params` | SQL のバインド変数 `{ns_first, cross_floor}` を作る |
| `spatial_queries.py:610-629` | 順序キーの 1 番目を `(東西に長い) <> CAST(:ns_first AS boolean)` に。`same_type_filter_sql`・`precedes_sql` はこのキーを使う（全件・バッチ・個別の再試行・編集直後・体積の根拠が共通） |
| `backend/src/services/calculation_scope_review.py:65-75` | 内部重複の候補（`GENERAL_BOOLEAN_OVERLAP`）に載せる同じ種類の相手を、実際に引いた向き（相手が先）だけにした。種類の違う同じ順位の組は `SAME_PRIORITY_OVERLAP` のまま |

接続の規則（`spatial_queries.py` の `mlit_cut_face`）は変えていない。先の部材に切られてできた面（あとの壁の端・切り欠き）は同じ順位でも `get_priority(m2) <= get_priority(sf)` で接続部として面積によらず除かれる（試験で確認）。

### 2.3 階をまたぐ判定と守り
| 場所 | 内容 |
|---|---|
| `spatial_queries.py:632` `floor_elevation_sql` | `ROUND(COALESCE(elevation,0)::numeric,3)`（立体を作る時と同じ 1mm） |
| `spatial_queries.py:637` `floor_pair_sql` | `(相手の階 = 測る階) OR (CAST(:cross_floor AS boolean) AND 相手の高さ <> 測る階の高さ)` |
| `spatial_queries.py:651` `partner_floor_sql` | floors の別名どうし。案件の一致も条件に入れる |
| `spatial_queries.py:1153` `IDENTIFY_VICTIM_MEMBERS` | 編集した部材と外接箱が交わる部材（別の階を含む）。`:fid` は不要になった |
| `spatial_queries.py:1192` `FIND_CLUSTER_SUBTRAHEND_IDS` | 編集直後の減算の相手 |
| `spatial_queries.py:1374` `BATCH_DIFF_BY_TYPE_SAFE` | 対象と相手の CTE に階の高さを持たせ、結合条件を `floor_pair_sql` に |
| `spatial_queries.py:1979` `scope_members`（面の接触の SQL・新設） | 面を測る部材（own）と、その階の部材と外接箱が交わる高さの違う階の部材。階ごとの版の相手の候補 |
| `spatial_queries.py:1998` `box_flags`・`:2019` `member_face_sources` | `scope_members` から作る。別の階の梁・床板の面も作る（梁と床板の先側の規則で相手の側の面を見るため） |
| `spatial_queries.py:2205` `mlit_beam_contacts` | 梁と床板の組を `floor_pair_sql` で選ぶ（どちらかが own の組だけ） |
| `spatial_queries.py:2466` 接触の LATERAL | `m2.floor_id = sf.floor_id` を `floor_pair_sql` に |
| `spatial_queries.py:2510` | 最後に `WHERE sf.is_own`（集計に出すのは own の面だけ） |
| `spatial_queries.py:2514-2546` | `_calc_face_contacts_sql(own_filter, own_filter_o)`。`CALC_FACE_CONTACTS` と `CALC_FACE_CONTACTS_ONE_FLOOR` は `cross_floor=True` を既定に持つ（試験とベンチが直接実行するため。積算は案件の値を必ず渡す） |
| `backend/src/services/spatial_calculation_service_v2.py:107` `geometry_options` | 案件の設定を読んでバインド変数を返す |
| `spatial_calculation_service_v2.py:395-452` 全件（`calculate_net_geometries_optimized`） | `find_sql`・`calc_sql` の相手の階を `partner_floor_sql` に |
| `spatial_calculation_service_v2.py:513-565` 体積の根拠 | 相手の階 `fs` を結合し、相手の立体の照合は **相手の階の高さ** で `generated_solid_sql('s','fs')` |
| `spatial_calculation_service_v2.py:672-714` 面の接触 | どのモードでも設定を読み、`cross_floor` を渡す |
| `spatial_calculation_service_v2.py:1337-1382` 編集直後（`refresh_cluster_geometry`） | 被害部材・減算の相手に設定を渡す |
| `spatial_calculation_service_v2.py:1712-1734` バッチ、`:1833-1890` 個別の再試行 | 同上 |
| `calculation_scope_review.py:61-109` | 重なりの候補 2 種の相手を `partner_floor_sql` に。部材ごとに「高さが同じ別の階で外接箱が交わる部材の階」`same_elevation_floors` を読む |
| `calculation_scope_review.py:150`、`:184` | `FLOORS_SHARE_ELEVATION`（review・案件単位）。文言「階の高さが同じ階があります。これらの階どうしは重なりの判定から外しました」、補足に対象の階と高さ（例「1F・2F（高さ 0.000m）」）。`cross_floor_contacts=false` の案件には出さない。積算準備（`api/readiness.py`）は確定前の確認の件数として表示する |
| `backend/src/services/calculation_staleness.py:99-100` | `QUANTITY_SETTING_KEYS` に 2 キー |
| `backend/src/tasks/calculation_tasks.py:327-338` | 処理時間の上限の根拠の説明を、外接箱による絞り込みと高さの同じ階の守りに書き換え、実測（8 章）を追記。上限の値は変えていない |
| `backend/src/db/geometry_hash.py:12` | 版の更新 |
| `backend/src/services/geometry_quantity_bridge.py:41-47` | 見直した計算のソースの指紋 `_CODE` のうち `calculation_constants.py` を新しい sha256 に更新し、理由を注記（6.4） |
| `backend/tests/test_org_scope.py:1051-1062`、`:1093-1112` | 書き換えた生 SQL の理由を追加・修正（6.4） |

## 3. 階をまたぐ判定の SQL の設計

- 立体は既に絶対座標（`pos_z` は階内の中心＋`floors.elevation`）。相手の条件は「同じ案件」「外接箱が交わる（`&&&`。GiST nd 索引 `idx_members_solid_geometry_gist_nd`）」「`floor_pair_sql`」の 3 つ。どの経路も同じ関数から SQL を作り、設定はバインド変数で受ける（値を文字列に埋め込まない。渡し忘れは SQL のエラーになる）。
- 守り: 高さを 1mm に丸めて同じ値の、別の階どうしは相手にしない。2026-08-02 に同じ階だけへ限った理由（全部の階が同じ高さの帯に積み重なっていた）は、高さが未設定（0）のまま複数の階に部材を入れた案件で今も起き得るので、その組み合わせだけを外す。確定前の確認には、実際に外接箱が交わる部材がある階の組だけを出す（離れた別棟を 0m の階に入れただけの案件には出さない）。
- 面の接触の階ごとの版（積算の経路）: 面を測るのはその階の部材（own）。相手の候補は `scope_members` に「その階の部材と外接箱が交わり、高さの違う階の部材」を足す（EXISTS ＋ `&&&`）。梁と床板の先側の規則は床板の側の面（切られた帯）を見るので、相手の階の梁・床板の面も作り、最後に `WHERE sf.is_own` で own の面だけを出す。全部の階を連結した結果が案件まるごとの版と行として一致することを試験で確かめた（`test_one_floor_queries_join_to_the_whole_project_query`）。
- 体積の根拠は、減算と同じ相手の集合で `axis_box_difference` を作り直して 10 進の体積を残す。別の階の相手は、その相手の階の高さで立体を作り直して照合する（測る部材の階を流用すると高さが違って照合が外れる）。

## 4. 端数の対策の検証（隔離 DB・最初に実施）

隔離のコンテナ `fwqo-snapcheck-db`（`postgis/postgis:17-3.5`、`--internal` の網、公開の DB とイメージは不使用）。版は POSTGIS 3.5.2・GEOS 3.9.0・SFCGAL 1.3.8（`docker-compose.dev.yml`・`prod.yml` の指定と同じイメージ名。公開中の DB の版そのものは触らない決まりのため未確認）。SQL と出力は `engine-evidence/snap-check*.sql`・`snap-check-output.txt`。

| 確認 | 結果 |
|---|---|
| 4 引数 `ST_SnapToGrid(立体, ST_MakePoint(0,0,0,0), .0005, .0005, .0005, 0)` | **失敗**: `lwgeom_grid_in_place: Unsupported geometry type: PolyhedralSurface`（面 1 枚の POLYGON Z には効く） |
| 案 A: 小数 4 桁の文字列を経由（採用） | 梁 0.1・床板 0.1 で一致。面の数・頂点の数・面の頂点の順（面ごとの文字列を比較）・閉じた立体（`ST_IsClosed`）・体積は元と同じ（6 形状: 梁・床板の箱、奇数 mm の高さ、32 角の円柱、L 字、遠い座標）。`CG_3DIntersection`・`CG_3DDifference` も動く |
| 案 B: 面ごとに 4 引数 `ST_SnapToGrid` をかけて組み直す | 上端は一致するが、座標が `k×0.0005` の 2 進の掛け算になる（例 0.5005 → 0.5005000000000001） |
| 2 進の掛け算と 10 進の値 | −200〜200m の格子点 800,001 個のうち 106,588 個（13%）で `k×0.0005` が 10 進の値に最も近い 2 進と違う（例 2.8 → 2.8000000000000003、0.35 → 0.35000000000000003） |

案 A を選んだ理由: 開口の立体は `opening_service` が小数 6 桁の文字列で作るので 10 進に最も近い 2 進の値になる。案 B だと戸の下端（壁の下端と同じ高さ）と壁の下端が 13% の高さで 2 進の 1 単位ずれ、戸の下に厚さ 1 単位の帯ができる。案 A なら一致する（`test_door_bottom_is_the_same_binary_value_as_the_wall_bottom`）。輪郭の XY は従来も 2D の吸着（`k×0.0005`）で、立体ではこれが 10 進の値に揃う（2D 輪郭そのものは変えていない。2D と立体の座標を厳密に比べる箇所は無いことを grep で確認）。
- 文字列の経由は |値| ≤ 1e-8 を指数表記で書き、丸めない。生成した立体の座標は 0 か |値| ≥ 0.0005 なので起きない（下端は numeric で格子の値、上端は「下端＋高さ」で、和が 0 なら 2 進でも 0）。
- 処理時間: 文字列の経由だけの時間は測れていない（3,000 個の箱で試した `count(*)` の測り方は式を評価しない可能性があり、根拠にしない）。立体の生成を含む計算全体の時間は 8 章。
- 開口の押し出し（`opening_service.py:395-409`）: Z は「壁の下端＋offset」を小数 6 桁に丸めた 10 進の値で、案 A の壁と一致する。変更なし。
- 壁の再押し出し（`spatial_queries.py` の `subtract_wall_openings`）: 世界の Z は 2D の差の頂点の写しで、元の立体と開口の値を保つ。厚さの方向の片面だけ「下端＋厚さ」の 2 進の足し算で 1 単位ずれ得るが、従来からで、接触の判定は 1mm の押し込みと 1e-6 の許容で行うので数量に影響しない。変更なし。

## 5. 修正前（`ddf6a33`）と修正後の同じ例の値

`engine-evidence/scene_values_test.py` を両方のソースに置いて隔離 DB で計算（`run_source.py`）。記録 `scene-values-before-ddf6a33.json`・`scene-values-after.json`。面積㎡／体積m³。

| 例 | 部材 | 修正前 | 修正後 | 手計算 |
|---|---|---|---|---|
| T 字（東西の壁 6×0.2×3、南北の壁 0.2×4 を芯まで） | 南北の壁 | 24.6 / 2.4 | **24.0 / 2.34** | 内法 3.9m: 3.9×3×2＋端 0.6 |
| 同・南北が先（`ns_first`） | 東西の壁 | 37.2 / 3.6 | **36.6 / 3.54** | 北面 2.9×3×2、切り欠き 3 面は接続部 |
| L 字（5m×2 を互いの芯まで） | 南北の壁 | 30.9 / 3.0 | **30.6 / 2.97** | 西 15＋東 14.7＋北端 0.6＋南端の空き 0.3 |
| 十字（6m×2） | 南北の壁 | 37.2 / 3.6 | **36.0 / 3.48** | 2 本×(2.9×3×2＋0.6) |
| 床板どうし（4×3 を 1m 重ねる） | 東の床板 | 12.0 / 2.4 | **9.0 / 1.8** | 3×3 |
| 1F の壁（3.5m）と 2F に登録した大梁（下端 2.8） | 壁 | 43.4 / 4.2 | **34.72 / 3.36** | 6×2.8×2＋0.2×2.8×2 |
| | 大梁 | 11.36 | **10.16** | 底 2.4 − 壁 1.2（1.0㎡ 超） |
| 2F の床板が 1F の壁に載る | 床板 | 24.0 | **22.8** | 24 − 1.2 |
| 同上・`cross_floor_contacts=false` | 壁／大梁 | 43.4／11.36 | 43.4／11.36 | 従来どおり |
| 同上・両方の階が高さ 0（守り） | 壁／大梁 | 43.4／11.36 | 43.4／11.36 | 高さが同じ階は判定しない |
| 端数（床板の中の大梁・上端 0.1） | 床板 | 12.0 | **11.1** | 4×3 − 3×0.3（修正前は薄い帯の下面 0.9 が 1.0㎡ 以下で残った） |
| | 立体の上端 | 梁 0.09999999999999998・床板 0.09999999999999999 | 両方 0.1 | |
| 戸（壁の下端 2.8） | 壁 | 21.6 / 2.04 | 21.6 / 2.04 | 変わらない（案 A の確認） |

## 6. 試験

### 6.1 結果（隔離 DB・`run_full_backend_worktree.py`・イメージ `formwork-cad-backend:constraints-check-20261110`）

| 実行 | 内容 | 結果 | 記録（`engine-runs/`） |
|---|---|---|---|
| focused1 | 既存の関係する 15 ファイル（試験を直す前） | 322 passed / **2 failed**（同じ種類の床板 2 件・6.2 で直した） | `backend-focused1-junit.xml`・`-result.json` |
| new1 | 新しい 3 ファイル＋直した `test_mlit_contacts.py` | 78 passed | `backend-new1-*` |
| commit 1 の途中の状態 | `ddf6a33`＋端数の修正だけ＋`test_solid_decimal_grid.py`、関係する 9 ファイル | 221 passed（`engine-evidence/run_source.py` で実行） | なし（scratch） |
| full1 | 全件（照合値を直す前） | 4,750 passed / **36 failed** / 3 skipped、終了値 1、1,560 秒 | `backend-full1-*` |
| fixed1 | full1 で落ちた 6 ファイル（照合値・理由を更新した後） | 289 passed、終了値 0 | `backend-fixed1-*` |
| commit 1 の途中の状態 | 同じ 6 ファイル | 289 passed | なし（scratch） |
| full2 | 全件（最終の `6f094f8`） | **4,786 passed / 0 failed / 3 skipped、終了値 0**、1,515 秒。skip は従来と同じ 3 件（隔離 DB に実案件の表が無い・Redis に届かない・取込の専用 DB が無い）。凍結したソースと worktree の一致・片付け・網の内部指定はすべて真 | `backend-full2-*` |

`*.log` は git の対象外（`.gitignore`）。終了値・件数は `*-result.json` の `exit_code`・`test_suites`。

### 6.2 直した既存の試験（旧 → 新と基準の根拠）

| 試験 | 旧 | 新 | 根拠 |
|---|---|---|---|
| `test_mlit_contacts.py::test_column_cut_beam_unions_overlapping_slab_contacts` | 床板 2 枚（SLB×SLB）の帯が 1×0.2 重なり `overlap_removed_amount == .2` | 2 通りに分けた: SLB×SLB は東の床板が西の床板に切られて帯が重ならず **0.0**、SLB×SLA（種類が違い順序を付けない）は従来の **0.2**。梁の面積 2.6・接続部控除 0.76 は両方とも同じ | 第2章第2節 4)「さきに計測・計算した部分に属する」。種類が違う同じ順位の組は確認に出す（計画 A-2） |
| `test_mlit_contacts.py::test_overlapping_slabs_deduct_the_union_not_the_sum` | SLB×SLB で和集合 | 和集合の試験として残すため 2 枚目を SLA に（期待値は同じ 2.96・0.4・0.2） | 同上 |
| `test_mlit_contacts.py` 新設 `test_overlapping_slabs_of_one_type_keep_the_overlap_in_the_first_slab` | − | SLB×SLB: 梁 2.96、西の床板 1.5、東 0.5、帯 0.3＋0.1 で重なり 0、控除行の合計が接続部控除と一致 | 同上 |
| `test_spatial_calculation_v2.py` の `TestContactSearchIsFloorScoped`・`TestBooleanSubtractionIsFloorScoped`、`test_mlit_contacts.py` の `other_floor`・`crossing_other_floor` | 「別の階とは判定しない」 | **期待値は変えず**、説明を「高さが同じ（どちらも 0）階の守り」に直した（どの試験も 2 つの階の高さが 0） | 計画 A-3 の守り |

変えなかったもの（確認した結果）: `test_concrete_geometry_adoption.py:241`（壁×手摺壁は種類が違うので確認に出たまま・通過）、`test_estimation_standard_rules.py:47/75/89`（積算式 A の試験。A は今回の範囲外で変えていない・通過）、階ごとのクエリのモック 6 本（`CALC_FACE_CONTACTS_ONE_FLOOR` と `LIST_FLOORS_ORDERED` を同一性で見分ける作りのまま、設定は `fetchone` の `settings={}` で既定になる・通過）、`test_geometry_generation_precision.py`（0.5mm の差と hash の試験。立体は 1e-12 の許容で比べるので通過）。

### 6.3 新しい試験（期待値の導き方は各試験の説明文）

- `backend/tests/test_same_type_overlap.py`（21 件）: 型の一覧、`resolve_same_type_order`（6）、`resolve_cross_floor`（6）、2 キーで要再計算（2）、T 字（既定・東西が先）と確認表示の向き、T 字の南北が先、L 字、十字、床板どうし、床板×土間は確認に出る。
- `backend/tests/test_cross_floor_quantities.py`（6 件）: 2F の大梁の下端までの壁と体積の根拠（10 進 4.2→3.36）、1F の壁に載る 2F の床板（1.0㎡ 超を引く）、`cross_floor_contacts=false`、高さが同じ階の守りと `FLOORS_SHARE_ELEVATION`、階ごとの版の連結＝案件まるごとの版、編集直後の形状も別の階の梁を見る。
- `backend/tests/test_solid_decimal_grid.py`（3 件）: 梁と床板の上端の一致と床板 11.1・梁 4.53、全件の生成と単体の再生成の EWKB の一致と座標が 10 進 4 桁、戸の下端と壁の下端（2.8）の 2 進の一致。

### 6.4 1 回目の全体試験で止まった 2 つの守りと、見直した結果

| 守り | 止まった試験 | 原因 | 見直した内容と対処 |
|---|---|---|---|
| 数量の安全確認 `geometry_quantity_bridge._engine_version_current`（見直した計算のソースの sha256 が一致しないと数量を出さず保留） | `test_geometry_quantity_adversarial.py` 18、`test_geometry_quantity_bridge.py` 11、`test_geometry_quantity_integration.py` 3、`test_offline_comparison_adapters.py` 2、`test_independent_reading_integration.py` 1（すべて `reviewed_engine_source_version_unavailable_or_changed`） | 指示どおり `calculation_constants.py` を変えたため | 照合しているのは積算式 A（`estimation_service`・`bottom_formwork`・`formwork_result`・`jis_round`）で、孤立した直方体だけを扱う。A が `calculation_constants` から import するのは `CONNECTION_THRESHOLD`・`HYBRID_B_TYPES`・`OPENING_AWARE_TYPES`・`SMALL_OPENING_THRESHOLD`・`opening_deduction_area`・`resolve_small_opening_threshold` だけで、変えた名前（`SAME_TYPE_ORDERED_TYPES` と 3 つの関数）はどこからも使っていない（grep で 0 件）。ほかの 4 ファイルの sha256 は照合値と同じ。→ `calculation_constants.py` の照合値だけを `5a6f68e2…62268` に更新し、理由をコードに注記 |
| 生 SQL の理由の一覧 `test_org_scope::TestRawSqlWritesAreScoped`（WHERE に案件・組織の縛りが見えない書込は、SQL 本文の指紋ごとに理由が要る） | `test_unscoped_raw_writes_have_a_written_reason` 1 | 全件の経路の `calc_sql`（`UPDATE members ... WHERE id = :t_id`）の副問い合わせの `s.floor_id = members.floor_id` を `partner_floor_sql` に置き換え、走査から縛りの語が見えなくなった | 更新先 `t_id` は同じループの `find_sql`（`WHERE f.project_id = :project_id`）の部材、引く相手は `fs.project_id = ft.project_id` で同じ案件、と名指しして追加。指紋が変わらない 4 件（個別の再試行、編集直後の 2 件、面の接触の SQL）は理由の「同じ floor_id」を実態に合わせて書き直した |

## 7. 独立期待値との照合（補助・HTTP なし）

別の担当の独立期待値 `oracle_options.py`（製品コードを使わない・変更せずに読み込み、`--self-check` は問題 0）を、
製品の関数を直接呼ぶ形で照合した。`isolated_stack.py` は API の口を 127.0.0.1 に公開するので、この担当の決まり
（公開する口を作らない）に合わせて使っていない。部材・階・原点・設定は `run_set` と同じで、作成は ORM、計算は
処理担当と同じ 2 つの呼び出し（`run_optimized_pipeline(force_recalc=True)`＋`EstimationService.calculate_project`）、
読み出しは `GET /calculation` と同じ `CalculationService.get_formwork_report`。手順 `engine-evidence/oracle_inprocess_test.py`、
結果 `engine-evidence/oracle-inprocess-after.json`。**HTTP → 処理担当の経路での照合は、期待値の担当の手順で別に行う**（完了条件はそちら）。

| 設定の組 | 案件 | 一致 / 部材 | 不一致 |
|---|---|---|---|
| default | new・guard・std1106 | 173 / 181 | N4 の 6 部材、11-06 の FC-FGB・FC-COL |
| explicit_default（2 つの既定を明示） | new・guard | 45 / 51 | N4 の 6 部材 |
| ns_first | new・guard・std1106 | 173 / 181 | 同上（N4 の 6、FC-FGB・FC-COL） |
| same_floor（`cross_floor_contacts: false`） | new・guard | 45 / 51 | N4 の 6 部材 |

規則ごと: N1 同じ種類 72/72、N2 階をまたぐ 32/32、N2 守り 24/24、N3 端数 8/8、N5 8 部材×4＝32/32、N6 12/12、11-06 の回帰 256/260、N4 0/24。
不一致 28 件はすべて N4「基礎梁と柱の取り合い（既定＝柱を通す）」で、この記録の範囲外（計画 B の次の段）。
確定前の確認には、高さ 0.0m の 1F と 1F-B を持つ案件 guard でだけ `FLOORS_SHARE_ELEVATION` が出て、`same_floor` の組では出ない。

## 8. 処理時間の観察

隔離 DB の合成の骨組み（6×5 本の柱、外周の壁、梁は上の階に登録して下の階の柱の上部に下がる、床板）を 1・3・5 階で本番と同じ `run_optimized_pipeline(force_recalc=True)` で計算（`engine-evidence/bench_floors_test.py`、記録 `bench-synthetic-*.json`）。秒数は同じ条件でも ±25% 動く（`calculation_tasks.py` の記録）。修正前のソースは設定を読まないので「on/off」は同じ処理の 2 回。

| 階 | 部材 | 修正前（2 回） | 修正後・判定する | 修正後・判定しない | 合計面積（修正後 判定する／しない） |
|---|---|---|---|---|---|
| 1 | 48 | 4.18 / 2.66 秒 | 4.74 秒 | 3.34 秒 | 932.40 / 932.40 |
| 3 | 282 | 59.51 / 56.42 秒 | 62.22 秒 | 60.09 秒 | 4,563.52 / 4,949.04 |
| 5 | 516 | 102.18 / 107.93 秒 | 130.14 秒 | 124.98 秒 | 8,194.64 / 8,965.68 |

- 判定するで重いのは差分（柱が上の階の梁を切る、梁が壁を切る分の実際の形の計算）: 5 階で 99.2 秒（判定しない 76.6 秒、修正前 60.8・68.8 秒）。面の接触は判定する方が速い（8.27 秒 対 16.13 秒。切られた部材の面が減る）。
- 0.25 秒/部材で、処理時間の上限（soft 1800 秒）の根拠 0.55 秒/部材の内側。785 部材の実案件の複製での計測は計画 4 の段（公開 DB にあるため今回は測っていない）。
- 実行計画（`engine-evidence/explain-cross-floor.txt`）: どの候補探索も `&&&` の外接箱で絞る。この規模では PostgreSQL は索引でなく入れ子の結合と結合条件を選ぶ（判定しない設定は従来どおり階の一致の hash 結合）。部材が増えれば GiST nd 索引を使える形のまま。

## 9. 残したこと・不確かなこと

- 積算式 A（`estimation_service.py:756-761` の `floor_members`）は今も同じ階の部材だけを隣接に使い、同じ種類の順序も持たない。A を採用するのは幾何 B を持たない型（階段・ピット・擁壁・庇・特殊型枠）と B が無い時の代わりだけ。計画の経路一覧に無く、変えていない。A と B の扱いを揃えるかは判断が要る。
- `validate_structural_integrity`（支えの数の検査・数量ではない）と `apply_auto_snap`（積算の経路では呼ばれない）は同じ階のまま。使っていない `CALC_FORMWORK_AREAS_MAIN` は説明だけ直した。
- 守りは高さを 1mm に丸めて比べる。0.5mm 未満しか違わない階どうしは同じ高さとみなす。
- 既存の案件: 版の更新で全部材が作り直しの対象になり、再計算するまで確定前の確認に `CALCULATION_VERSION_CHANGED` が出て承認は止まる。未承認の案件に要再計算の印を付ける作業（`mark_rule_change_stale.py`）は反映の段。
- 2 つの設定の API の検査・画面・帳票への印字は別の段。修正前の製品は未知のキーも保存する（`oracle-report.md` 1 章）。
- 合成の骨組みでは判定するで合計面積が 8.6% 減った（梁を上の階に登録した入力の形の例）。実案件の増減は計画 4 の複製で確かめる。
- 数量の安全確認の照合値（`geometry_quantity_bridge._CODE`）の更新は、見直しの判断を含む（6.4）。主担当の確認を勧める。
- 部材単体の再生成は、全件の生成と同じく明示の非矩形の輪郭も 0.5mm 格子へ吸着してから立体にする（従来は吸着せず、全件の生成と食い違い得た）。2D 輪郭そのものは書き換えない。
- （推測・試験していない）壁の端まで届く開口では、開口の XY（小数 6 桁）と壁の端の XY が修正前は 2 進で 1 単位ずれ得た。立体の XY が 10 進の値に揃ったので、格子上の位置なら一致するはず。格子から外れた開口の位置は対象外。

## 10. 再現の手順

```bash
cd docs/verification/2026-11-11-quantity-options
python3 run_full_backend_worktree.py full1                 # 全件（約 25 分）
python3 run_full_backend_worktree.py new1 tests/test_same_type_overlap.py tests/test_cross_floor_quantities.py tests/test_solid_decimal_grid.py
# 修正前後の同じ例: engine-evidence/scene_values_test.py を <source>/backend/tests/test_zz_scene_values.py として置き、
# python3 engine-evidence/run_source.py <source>/backend <out> <label> tests/test_zz_scene_values.py
# 合成の多階の時間: bench_floors_test.py → tests/test_zz_bench_floors.py（explain_test.py はこの名前を import する）
# 独立期待値: oracle_inprocess_test.py → tests/test_zz_oracle_inprocess.py。oracle_options.py と
#   2026-11-06-standard-quantities/oracle.py を tests/qo/<同じフォルダ名>/ に写して置く
# <source> は `git archive <commit> backend` を展開したもの（修正前は ddf6a33）。出力は <out>/*.json
```

隔離のコンテナ・網は名前が `fwqo-engine-*`（`run_source.py` は `fwqo-engine-ba-*`）で、終了時に止めて消す。公開中の `formwork-*-dev`・その DB・`:latest` には触れていない。AI の提供元へは送っていない（網は `--internal`）。
