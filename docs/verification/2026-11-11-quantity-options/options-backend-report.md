# 数量の選択肢（計画 B）: 区分の順序を変える 2 つの設定・設定の保存・積算準備・帳票 — 製品（backend）の修正の記録（2026-11-11）

計画: `docs/plans/2026-11-11-quantity-options-plan.md`（承認済み）の B「選べるようにするもの」と C の積算準備の部分。branch `feat/quantity-options`（前の段 `43c907c` から）。
前の段（端数・同じ種類の順序・階をまたぐ判定・`resolve_same_type_order`・`resolve_cross_floor`）は `engine-fixes-report.md`、独立期待値は `oracle-report.md`（別の担当）。
画面（`frontend/`）は別の担当が同時に作業しており、この記録の範囲外（触っていない）。

## 1. 結論

- **基礎梁と柱の取り合い**（`foundation_beam_column`）: 既定 `column_through`（柱を通す）。柱が基礎梁の「さきの部分」になり、基礎梁は柱の面から面まで（第4編第1章第2節: 基礎梁＝柱間をつなぐ横架材の内法部分、基礎柱＝独立基礎上面から基礎梁上面まで）。同じ幅の柱と基礎梁の接続部は通則(2)2)「同一幅の柱と梁等」として面積によらず柱で引く（独立期待値の判断 8.6 のとおり）。`beam_through` は前の製品の扱いそのまま（基礎梁が先・柱を切る・同一幅の規則は基礎梁に当てない）。入れ替わるのは柱と基礎梁の組だけで、ピットと柱・ピットと基礎梁などの順序は変えない。
- **構造の種類**（`structure_type`）: 既定 `rahmen`。`wall`（壁式構造）は区分の順序を 基礎 → 柱 → 壁（WAL・HRW）→ 小梁（GIR・BEM。壁の面から面まで）→ 床板（SLB・SLA・DOM。壁の内法）→ その他 → 階段 にし、壁が床板を貫く。通則(2)2)「壁式構造における壁と床板の接続部」は面積によらず引く（壁の面に床板が接する所＝`mlit_wall_slab_first`、床板の底面が壁に載る所＝`mlit_wall_slab_inner`）。壁と小梁の接続は 1.0㎡ で判定（列挙に無い）。
- 接続の範囲は「床板を先に切った部材（小梁など）が同じ面に接する所」を除いて測る（相手の立体は切られる前の形なので、そのままだと 6.0×0.15＝0.90㎡ を引いてしまう。正しくは小梁の幅を除いた 5.6×0.15＝0.84㎡）。
- **全経路**: 減算チェーン `build_priority_chain(settings)`（設定は必須の引数）、SQL の順序の式 `member_rank_sql`・`type_precedes_sql`・`precedes_sql`（バインド変数 `:wall_structure`・`:column_through`）を、全件・バッチ・個別の再試行・編集直後の作り直し・体積の根拠・面の接触（切られた面・NET/DIFF の相手）・確定前の確認が使う。数量の経路から `pg_temp.get_priority`（固定の順位）を外した。前の段の振る舞い（同じ種類の順序・階をまたぐ判定・高さが同じ階の守り）は変えていない（前の段の試験・照合が通る）。
- **API**: `PUT /api/projects/{id}` は 4 キーとも決めた値だけを受け付け、`null` はキーを外して既定に戻す。不正値は 422（日本語。`入力内容を確認してください: 案件の設定: 構造の種類は rahmen（ラーメン構造）か wall（壁式構造）を指定してください` など）。新しい 2 キーを `QUANTITY_SETTING_KEYS` に登録（要再計算の印・監査 SETTINGS_UPDATE・承認時の指紋）。要再計算は 4 つの設定については計算が使う値で比べる（既定を書く・外すだけでは立てない。既存の「同じ値での保存し直しでは立てない」の約束どおり）。監査は書いた値の変更を残す。
- **積算準備**: `calculation_settings`（常に）・`base_slab_candidates`・`floors_share_elevation` を契約どおりに返す（5 章）。1 クリックの操作が呼ぶ既存の一括変更は床板の `bottom_face_policy:'exclude'` を受け付け、書き換えた件数に加えて `updated_ids` を返すようにした。
- **帳票**: 固定の小口の 1 行を `calculation_rule_notes(settings)` に置き換え、4 つの設定（既定か案件の設定か）と小口の行を全帳票（汎用 CSV/Excel/PDF/DXF・国交省様式・根拠書の表紙・社内内訳書）に印字。幾何 B の根拠（`formwork_b` の input_values）に `calculation_options` を記録。
- **版**: `GEOMETRY_ALGORITHM_VERSION` を `geometry-v14-member-order-options-column-through` へ（既定が変わったため。保存済みの hash はすべて外れて作り直し）。
- **積算式 A**: A が持つ接続部の規則だけに 2 つの設定を通した（壁式構造の壁と床板・同一幅の柱と基礎梁）。区分の順序による内法の切り取りは A に元から無いので入れない（6 章）。数量の安全確認の照合値 `_CODE` は、照合の経路（隣接なしの孤立した直方体）が変わらないことを確かめてから更新した。
- **独立期待値**: 6 組の設定すべてで **678 / 678 一致**（8 章）。
- **全体試験**（隔離 DB・最終の `53773c7`）: **4,882 passed / 0 failed / 3 skipped、終了値 0**（1 回目 `6db7055` は既存の試験の差し替えの引数で 3 件失敗 → `53773c7` で直した。9 章）。
- commit: `3590fb8`（幾何・順序）・`956285f`（API・積算準備）・`6db7055`（帳票）・`53773c7`（既存の試験の差し替えの引数）と、この記録の commit。push はしていない。

## 2. 変えたもの（ファイル:行は最終の commit の時点）

### 2.1 設定と順序の単一情報源（`backend/src/services/calculation_constants.py`）
| 行 | 内容 |
|---|---|
| 163 `resolve_structure_type` | `'rahmen'`／`'wall'`。未設定・不正値（文字列以外・大文字など）は `'rahmen'` |
| 183 `COLUMN_THROUGH_ORDER = ('COL','FGB')`、186 `resolve_foundation_beam_column` | 柱を通す時に入れ替わる組。未設定・不正値は `'column_through'` |
| 196 `geometry_option_params` | SQL のバインド変数 `{ns_first, cross_floor, wall_structure, column_through}` |
| 214 `WALL_STRUCTURE_PRIORITY_MAP` | 壁式構造の順位（WAL・HRW 4、GIR 5、BEM 6、SLA・SLB・DOM 7。ほかはラーメンと同じ） |
| 226 `member_priority_map`、233 `member_precedes`、250 `member_cuts` | 種類の組の「さきの部分」（Python 側の正典。SQL 側と全組で照合する試験あり） |
| 257〜290 `QUANTITY_OPTION_DEFAULTS`・`_CHOICES`・`_TITLES`・`_LABELS`・`_ERRORS` | 既定・選べる値・表示名・422 の文言 |
| 292 `resolve_calculation_options`、302 `calculation_rule_notes`、320 `calculation_settings_summary` | 計算に使う 4 つの値・帳票の行・積算準備の 1 行の要約 |
| 62 `EDGE_FACE_RULE_NOTE` | 残す（`calculation_rule_notes` の最後の行）。帳票からの直接の使用はなくした |

### 2.2 SQL（`backend/src/db/queries/spatial_queries.py`）
| 行 | 内容 |
|---|---|
| 595 `build_priority_chain(settings)` | `member_cuts` から作る。設定は必須（渡し忘れは TypeError） |
| 625〜631 | `WALL_STRUCTURE_SQL`・`COLUMN_THROUGH_SQL`、規則名 `WALL_SLAB_RULES` |
| 634 `member_rank_sql`、648 `type_precedes_sql` | 順位と順序の式（CASE。`pg_temp` の関数を使わないので確定前の確認でも使える） |
| 704 `precedes_sql` | `type_precedes_sql`＋引かない組＋同じ種類の位置の順序 |
| 2470 | 切られた面（`mlit_cut_face`）の条件を `NOT type_precedes(sf, m2)` に（同じ順位を含む「相手があとの部分ではない」） |
| 2486〜2492 | 壁式構造の `mlit_wall_slab_first`・`mlit_wall_slab_inner` |
| 2500 | 同一幅の柱と梁等に、柱を通す時は基礎梁も含める |
| 2541 | NET/DIFF の相手（さきの部分だけ）を `type_precedes(m2, sf)` に |
| 2600〜2615 | 面の接触の SQL の既定値（試験・ベンチが直接実行する時）: `wall_structure=False`・`column_through=True` |
| 932 付近（`CALC_FORMWORK_AREAS_MAIN` の注記） | 使っていない旧版は固定の `pg_temp.get_priority` のままと明記（実行すると元から SQL エラー） |

### 2.3 計算の経路（`backend/src/services/spatial_calculation_service_v2.py`）
| 行 | 内容 |
|---|---|
| 109 `project_settings`、117 `geometry_options` | 案件の settings とバインド変数 |
| 404〜405 全件（`calculate_net_geometries_optimized`） | `build_priority_chain(settings)` |
| 1424・1454 編集直後（`refresh_cluster_geometry`） | 同上（被害部材の再計算の相手も設定の順序） |
| 1798〜1800 バッチ（`calculate_net_geometries_batch`）→ 個別の再試行（`_fallback_diff_by_type`）はこのチェーンを受け取る | 同上 |
| 体積の根拠（`_save_volume_before_openings`） | `precedes_sql` が設定を受けるので `**options` で同じ順序（コードの変更は無し） |
| 691〜693・727〜729 面の接触 | 4 つのバインド変数を渡す。`calculation_options` を作る |
| 846 `contact_shape`、856 `wall_slab_connections`、900・945 | 壁と床板の接続の範囲（先に切った部材の接触を除く）と、面積によらず引く規則 |
| 1128 | 根拠に `calculation_options`（4 つの値） |
| 1192・1234〜1237・1271・1306 | 根拠の文の印、`rule_applied` に「壁式構造の壁と床板は先側控除」、面の残らない部材の根拠にも `calculation_options` |

### 2.4 そのほか
| 場所 | 内容 |
|---|---|
| `calculation_scope_review.py:66`・`:80` | 内部重複の候補を `precedes_sql`、同じ順位を `member_rank_sql` で（それまでの固定の CASE の写しをやめた） |
| `calculation_staleness.py:103-104` | `QUANTITY_SETTING_KEYS` に `structure_type`「構造の種類」・`foundation_beam_column`「基礎梁と柱の取り合い」 |
| `calculation_staleness.py:259-282` | 要再計算の判定（4 つの設定は計算が使う値で比べる） |
| `api/projects.py:306-314`（検査）・`:655-658`（null でキーを外す） | 4 キーの検査。`cross_floor_contacts` は真偽値だけ（1・"false" は 422） |
| `core/error_handlers.py:65` | 422 の項目名 `settings` →「案件の設定」 |
| `api/readiness.py:33-123`・`:236-271` | 底盤の候補・高さが同じ階の読み出しと、3 つの項目 |
| `api/members.py:2156` | 一括変更の応答に `updated_ids` |
| `services/export_service.py`・`api/export.py`・`quantity_read_service.py`・`mlit_export_service.py`・`audit_report_service.py`・`internal_breakdown_export_service.py` | 帳票の積算の扱い（7 章） |
| `services/audit_service.py:140-147` | 控除内訳の判定の文に壁式構造の 2 つの規則 |
| `services/estimation_service.py:176`（`_threshold_side_deductions` の `always_types`）・`:749-752`（設定の読み）・`:1136-1222`（`_calc_column`）・`:1542`（`_calc_wall`）・`:1644`（`_calc_slab`） | 積算式 A（6 章） |
| `db/geometry_hash.py:12-17` | 版 v14 |
| `services/geometry_quantity_bridge.py:47-62` | 照合値の更新と理由（6 章） |

## 3. 区分の順序の表（4 つの組み合わせ。`build_priority_chain` の実際の値）

「→」は先の部分から順。同じ所に並ぶ種類は同じ順位（互いに引かない。同じ種類どうしは位置の順序）。

| 設定 | 順序 | 順位と逆にする組 |
|---|---|---|
| ラーメン・柱を通す（既定） | FND → FGB・PIT → COL → GIR → BEM → SLA・SLB・DOM → WAL・HRW → PAR・EVE → STR → RWL → OTH | 柱が基礎梁の先（COL→FGB） |
| ラーメン・基礎梁を通す | 同上 | なし（前の製品と同じ） |
| 壁式・柱を通す | FND → FGB・PIT → COL → WAL・HRW → GIR → BEM → SLA・SLB・DOM → PAR・EVE → STR → RWL → OTH | COL→FGB |
| 壁式・基礎梁を通す | 同上 | なし |

主な種類の「引く相手」（`build_priority_chain` の値。同じ種類は除いて表記）:

| 設定 | FGB ← | COL ← | WAL ← | GIR ← | SLB ← |
|---|---|---|---|---|---|
| ラーメン・柱を通す | FND・COL | FND・PIT | FND・FGB・PIT・COL・GIR・BEM・SLA・SLB・DOM | FND・FGB・PIT・COL | FND・FGB・PIT・GIR・BEM |
| ラーメン・基礎梁を通す | FND | FND・FGB・PIT | 同上 | 同上 | 同上 |
| 壁式・柱を通す | FND・COL | FND・PIT | FND・FGB・PIT・COL | FND・FGB・PIT・COL・WAL・HRW | FND・FGB・PIT・GIR・BEM・WAL・HRW |
| 壁式・基礎梁を通す | FND | FND・FGB・PIT | 同上 | 同上 | 同上 |

床板は柱で切らない（基準 (4)1)「柱との取り合い部分の床板の欠除はないものとする」）のはどの組でも同じ。

## 4. 面積によらず引く接続部（通則(2)2)）の実装

| 組 | 規則名 | どの設定で | 面 |
|---|---|---|---|
| 梁と床板 | `mlit_beam_slab_first` | 常に（従来） | 梁の側面 |
| 同一幅の柱と梁 | `mlit_equal_width_column_beam_first` | 常に（従来） | 柱の側面 |
| 同一幅の柱と基礎梁 | 同上 | 柱を通す時（既定）だけ | 柱の側面 |
| 壁式構造の壁と床板 | `mlit_wall_slab_first` | 壁式構造 | 壁の側面（床板 SLB・SLA・DOM が接する所） |
| 壁式構造の床板と壁 | `mlit_wall_slab_inner` | 壁式構造 | 床板の底面（壁 WAL・HRW に載る所。床板は壁の内法） |

壁と床板の接続の範囲: 接触は相手の元の立体で測るので、相手を先に切った部材（`member_cuts`。小梁・壁・基礎など。床板を切らない柱は除く）が同じ面に接している所を、同じ面の 2 次元の範囲で差し引く。根拠の行には引いた面積（`contact_area`）に加えて、元の立体で測った面積（`measured_contact_area`）と除いた相手（`excluded_earlier_parts`）を残す。

## 5. API・積算準備の契約（実装どおり）

### 5.1 `PUT /api/projects/{id}` の `settings`
| キー | 受け付ける値 | 既定 |
|---|---|---|
| `structure_type` | `"rahmen"`・`"wall"` | `"rahmen"` |
| `same_type_order` | `"ew_first"`・`"ns_first"` | `"ew_first"` |
| `foundation_beam_column` | `"column_through"`・`"beam_through"` | `"column_through"` |
| `cross_floor_contacts` | `true`・`false`（真偽値だけ） | `true` |

- `null`: キーを外す（既定に戻す）。外したことは監査に残り、既定と違う値を外した時だけ要再計算になる（元からキーが無ければ何も変わらない）。
- 不正値: 422、`error.code = "VALIDATION_ERROR"`、`error.details.errors[0] = {"field":"settings","label":"案件の設定","reason":"<日本語の文>"}`、`error.message` は「入力内容を確認してください: 案件の設定: <文>」。案件は変えない。
- 要再計算の印（`calculation_staleness.stale_reason_for_settings`）: 4 つの設定は計算が使う値（`resolve_*`）の前後で比べる。既定と同じ値を書いた・既定と同じ値のキーを外した・不正な保存値を既定に直しただけでは立てない（数量が変わらない）。既定と違う値への変更・既定と違う値を外す時は立てる。理由は「構造の種類の変更」の形。ほかのキー（安全率など）は従来どおり書いた値で比べる。
- 監査（SETTINGS_UPDATE）は書いた値そのものの前後を残す（未設定 → 既定と同じ値、も残る）。承認時の指紋も書いた値で作る（`calculation_scope_review.build_scope_review` が `QUANTITY_SETTING_KEYS` の値を入れる。既定を明示しただけでも指紋は変わる＝保守的な側）。

### 5.2 `GET /api/projects/{id}/readiness` の項目（ほかの項目と同じく `count` も持つ）
```json
{"key":"calculation_settings","level":"ok","label_ja":"積算の設定","count":null,
 "hint_ja":"構造の種類: ラーメン構造／同じ種類の部材が交わる所: 東西方向の部材を先に計る／基礎梁と柱の取り合い: 柱を通す（基礎梁は柱の面から面まで）／別の階に登録した部材との重なり・接続: 判定する",
 "settings":{"structure_type":{"value":"rahmen","default":"rahmen"},"same_type_order":{"value":"ew_first","default":"ew_first"},
             "foundation_beam_column":{"value":"column_through","default":"column_through"},"cross_floor_contacts":{"value":true,"default":true}}}
{"key":"base_slab_candidates","level":"warning","label_ja":"底盤の可能性がある床板","count":<件数>,
 "hint_ja":"地面に打つ底盤・土間は、底面型枠を「計上しない」にしてください（基準 第4編第2章第2節 (1)4)②）",
 "members":[{"id","floor_id","floor_name","name","reasons":["案件の床板で最も低い位置にあります（下端 -0.300m）", "名前に「FS」を含みます", "取込で地盤上の床と判定されています", "上に壁が立っています（W1）"]}]}
{"key":"floors_share_elevation","level":"warning","label_ja":"高さが同じ階があります","count":<階の数>,
 "hint_ja":"これらの階どうしは重なりの判定から外しています。階の高さを確かめてください",
 "floors":[{"id","name","elevation"}]}
```
- `calculation_settings` は常に出す。`value` は計算が使う値（`resolve_*`。保存値が不正なら既定）。`hint_ja` は既定と違う設定に「（変更）」を付ける。
- `base_slab_candidates`: 床板（SLB・SLA・DOM）のうち `bottom_face_policy` が NULL のもので、次のどれか: 案件の床板（指定済みも含む全部）で最も低い下端（1mm 以内）／名前に FS・耐圧・底盤・基礎スラブを含む（NFKC で全角・小文字もそろえる）／`properties.on_ground` が true／上に壁（WAL）が立つ（壁の下端が床板の上端と 1mm 以内・平面の矩形が面積で重なる。階をまたいで絶対高さで比べる）。部材は変えない。
- `floors_share_elevation`: 高さ（1mm に丸める）が同じ別の階がある階を全部。`cross_floor_contacts=false` の案件では出さない（どの階どうしも判定しないため）。
- 1 クリックの操作: `PATCH /api/floors/{floor_id}/members/bulk-update`（`{"member_ids":[...],"updates":{"bottom_face_policy":"exclude"}}`）。床板にも従来から使える。応答は `message`・`updated_count`・`skipped_count`・`updated_fields` に `updated_ids`（実際に書き換えた部材）を足した。ロック中は書き換えず `skipped_count` に入る。

## 6. 積算式 A の扱い（判断）

- A を採用するのは、幾何 B を持たない型（STR・PIT・RWL・EVE・特殊型枠）と、B の値が無い時の代わり（確定前の確認に FORMULA_FALLBACK が出る）だけ。A は部材ごとの入力の箱で計算し、区分の順序による内法の切り取り（B の立体の減算）を持たない。
- A が持つのは接続部の判定なので、2 つの設定のうち接続部の規則に効く所だけを A にも通した（A/B で同じ resolve を通す既存の約束 `resolve_small_opening_threshold` と同じ）:
  - 柱を通す時: `_calc_column` が同じ幅で取り付く基礎梁を「同一幅の柱と梁等」として面積によらず引く。幅の違う基礎梁と、基礎梁を通す時は従来どおり「梁以外の接続」の 1.0㎡ 判定（柱の 4 面）のまま（基礎梁を梁と同じ取り付きの判定に全部移すと、柱の面に沿って並ぶ基礎梁の接続を見なくなるため、同じ幅の取り付きだけを移した）。
  - 壁式構造: `_calc_wall` が床板（SLB・SLA・DOM）との接続を面積によらず引く、`_calc_slab` が壁（WAL・HRW）に載る底面を面積によらず除く。
- 入れていないもの（理由）: 区分の順序による長さ・体積の切り取り（A に元から無い）、同じ種類の順序と別の階の判定（A の隣接は同じ階の部材だけで、重なりの帰属を持たない）。A だけで計算する型（階段・ピット・擁壁・庇・特殊型枠）は隣接を見ないので、4 つの設定はどれも効かない。
- 数量の安全確認（`geometry_quantity_bridge`）の照合値 `_CODE`: `estimation_service.py` の変更は隣接部材のループの中と既定値つきの引数の追加だけで、照合は隣接を空にして呼ぶので新しい分岐に入らない。`calculation_constants.py` は名前の追加だけで、A が以前から使う 6 つの名前の値は変えていない（`git diff` の削除行で確認）。ほかの 3 ファイルの sha256 は元のまま。→ 2 ファイルの照合値を更新し、理由をコードに注記した。照合の試験（`test_geometry_quantity_bridge.py` など）は 9 章。

## 7. 帳票の積算の扱い

`calculation_rule_notes(settings)` の例（既定の案件）:
```
構造の種類: ラーメン構造（既定・基準どおり）
同じ種類の部材が交わる所: 東西方向の部材を先に計る（既定・基準どおり）
基礎梁と柱の取り合い: 柱を通す（基礎梁は柱の面から面まで）（既定・基準どおり）
別の階に登録した部材との重なり・接続: 判定する（既定・基準どおり）
小口: 公共建築数量積算基準による。床板は底面のみ、梁・壁は接続していない端のみ計上
```
案件で選んだ値は「構造の種類: 壁式構造（案件の設定。既定はラーメン構造）」の形。

| 帳票 | 印字する所 | 出所 |
|---|---|---|
| 汎用 CSV | 各行の列「積算の扱い」（5 行を「 ／ 」でつなぐ。列名を「小口の扱い」から変えた） | `api/export.py` が案件の設定から作り `result["calculation_rule_notes"]` に入れる |
| 汎用 Excel | Summary シートに「積算の扱い」を 1 行ずつ | 同上 |
| 汎用 PDF | 各ページの見出しの注意の下に 1 行ずつ | 同上 |
| 汎用 DXF | 注記の文字（70 字ずつ） | 同上 |
| 国交省様式 3 種 | 基準の行のセル（数量の基準・帳票の状態の下） | `QuantityReadService.read_project_quantities` の `calculation_rule_notes` |
| 根拠書（PDF） | 表紙の「積算の扱い:」の下に 1 行ずつ。`build_report_data` の戻り値にも | 同上 |
| 社内内訳書 | 冒頭のサマリのセル（3 行目） | 同上 |
| 幾何 B の根拠 | `formwork_b` の input_values `calculation_options`（面の残らない部材の根拠にも） | 計算時の案件の設定 |

案件の設定を渡さない直接の呼び出し（試験など）は既定の扱いを印字する。要再計算の時は従来どおり帳票の状態の注意が出る（印字は今の設定、数量は前の計算の値）。

## 8. 独立期待値との照合（補助・HTTP なし）

前の段と同じ方法（`engine-fixes-report.md` 7 章）で、別の担当の `oracle_options.py`（変更せず写して読み込み、起動時の自己検査は問題 0）を全 6 組で製品の関数に直接通した。手順 `options-evidence/run_oracle_inprocess.py`（凍結したソース・隔離 DB・`--internal` の網）、試験 `options-evidence/oracle_inprocess_all_test.py`、結果 `options-evidence/runs/oracle2/oracle-inprocess-options.json`（commit `6db7055` と同じソース。最終の `53773c7` は試験 1 ファイルだけの変更で `backend/src` は同じ。実行時に backend が HEAD と一致することを `git diff HEAD -- backend` で確認。記録 `oracle2.log`）。コミット前の作業中の状態でも同じ 678 / 678 だった（その記録は最終のソースと違うので残していない）。

| 組 | 案件 | 一致 / 部材 | 前の段（`6f094f8`）の同じ照合 |
|---|---|---|---|
| default | new・guard・std1106 | **181 / 181** | 173 / 181（FBA・FBB の 6 と FC-FGB・FC-COL） |
| explicit_default | new・guard | **51 / 51** | 45 / 51 |
| ns_first | new・guard・std1106 | **181 / 181** | 173 / 181 |
| same_floor | new・guard | **51 / 51** | 45 / 51 |
| beam_through | new・guard・std1106 | **181 / 181** | （前の段は未実施。修正前 `ddf6a33` の HTTP 照合は 165 / 181） |
| wall | new・guard | **33 / 33** | （前の段は未実施。修正前 18 / 33） |
| 計 | | **678 / 678** | |

規則ごと: N1 108/108、N2 40/40、N2 守り 32/32、N3 12/12、N4 30/30、N5 48/48、N6 18/18、11-06 の回帰 390/390。採用値の出所は B の型 660 件がすべて `geometry_b`、階段 18 件は `estimation_a`。計算の状態は 678 件とも `calculated`。実行後に `fwqo` のコンテナ・網が残っていないことを確認。
確定前の確認のコード（組・案件ごと）: 高さ 0.0m の 1F と 1F-B を持つ案件 guard でだけ `FLOORS_SHARE_ELEVATION` が出て、`same_floor` では出ない（前の段と同じ）。
独立期待値と食い違った所は無い。**HTTP → 処理担当の経路での照合（`isolated_stack.py`）はこの段では行っていない**（完了条件は期待値の担当の手順）。

## 9. 試験

### 9.0 結果（隔離 DB・`run_full_backend_worktree.py`・イメージ `formwork-cad-backend:constraints-check-20261110`）

| 実行 | 内容 | 結果 | 記録（`engine-runs/`） |
|---|---|---|---|
| options-focus1 | 新しい試験 2 ファイル（この時は帳票の試験も同じファイル）＋前の段の 2 ファイル。作業中の状態 | 108 passed、終了値 0 | `backend-options-focus1-*` |
| options-focus2 | 新しい 3 ファイル＋関係する既存 22 ファイル（接触・底面・照合値・生 SQL の理由・積算準備・帳票・控除内訳・前の段の試験など）。作業中の状態 | **770 passed / 0 failed**、終了値 0、370 秒 | `backend-options-focus2-*` |
| options-focus3 | 要再計算の比べ方と積算式 A の基礎梁を直した後の 14 ファイル（数量の安全確認の照合 5 ファイル・`test_projects.py` を含む）。作業中の状態 | **530 passed / 0 failed**、終了値 0、195 秒 | `backend-options-focus3-*` |
| options-full1 | 全件（`6db7055`） | 4,879 passed / **3 failed** / 3 skipped、終了値 1、1,895 秒。失敗は `test_quantity_safety_gate.py` の 3 件だけ（9.2） | `backend-options-full1-*` |
| options-fixed1 | 直した `test_quantity_safety_gate.py`（`53773c7`） | 99 passed、終了値 0 | `backend-options-fixed1-*` |
| options-full2 | 全件（最終の `53773c7`） | **4,882 passed / 0 failed / 3 skipped、終了値 0**、1,840 秒。skip は前の段と同じ 3 件（隔離 DB に実案件の表が無い・Redis に届かない・取込の専用 DB が無い）。凍結したソースと worktree の一致・作業中の変更なし・公開側の契約ファイルの不変・イメージの不変・片付け・網の内部指定はすべて真 | `backend-options-full2-*` |

作業中の状態の実行（focus1〜3）は、実行を始めた時の worktree の backend を写して凍結したソースで流した（`frozen_unchanged` は真）。記録の `git_head` は実行を始めた時の HEAD（画面の担当の commit が途中で入ったので focus2・3 は `33eefa3`）で、backend の変更は未コミットだった。focus2・3 は実行中に私が backend を直したので `current_matches_fixed` が偽（凍結したソースの結果としては有効。最終の判断は full2）。
`*.log` は git の対象外（`.gitignore`）。件数と終了値は `*-result.json` の `test_suites`・`exit_code`。

### 9.1 新しい試験（期待値は各試験の説明文に式。独立期待値の FBA・FBB・FC・WT1・WT2 群と同じ寸法・同じ手計算）
- `backend/tests/test_member_order_options.py`（51 件）: 設定の読み方（`resolve_structure_type`・`resolve_foundation_beam_column`）、バインド変数 4 つ、順序の表（基準の区分と入れ替わる組）、4 組の減算チェーン、チェーンの設定は必須、SQL の順位・順序の式と Python の表の全組（17×17×4）の一致、面の接触の SQL の既定値と規則名、FBA・FBB・FC の柱を通す／基礎梁を通す、WT1（バッチと全件の両方の経路）・WT2 のラーメン／壁式構造、壁に載る床板（壁式構造は 0.80㎡ も引く）、根拠の `calculation_options`、編集直後の作り直し、個別の再試行、確定前の確認の内部重複の候補、積算式 A（同一幅の柱と基礎梁は柱を通す時だけ面積によらず・幅の違う基礎梁はどちらの設定でも 1.0㎡ 判定・壁式構造の壁と床板・壁に載る床板）、控除内訳の文。
- `backend/tests/test_quantity_options_api.py`（42 件）: 8 通りの値の保存と監査（要再計算は既定と違う値の時だけ）、`null` でキーを外す（既定と違う値は要再計算・既定と同じ値は印なし、2 回目は変更なし）、要再計算の比べ方（計算が使う値）、不正値 15 通りの 422（文言・案件が変わらない・監査なし）、2 キーの登録、承認時の指紋（4 キー）、積算準備の 3 項目（底盤の 4 つの理由・全角の名前・指定済みは問わない・2F の床板と壁・一括変更で候補から外れる・最も低いは指定済みも含めて比べる）、高さが同じ階（1mm に丸める・判定しない設定では出さない）。
- `backend/tests/test_calculation_rule_notes.py`（3 件）: 帳票の行の文、設定を渡さない呼び出しは既定、壁式構造の案件で CSV・Excel・DXF・PDF・国交省様式・社内内訳書・根拠書（データと PDF）・保存数量の読み出しの全部に印字。

### 9.2 直した既存の試験
| 試験 | 旧 → 新 | 根拠 |
|---|---|---|
| `test_same_type_overlap.py::test_resolve_cross_floor_is_on_unless_explicitly_false` | `geometry_option_params` の戻り値に `wall_structure: False`・`column_through: True` を足した | バインド変数が 2 つ増えた（既定はラーメン構造・柱を通す） |
| `test_quantity_safety_gate.py::test_recalculation_response_cannot_invent_held_volume`（2 件）・`::test_unlocked_saved_geometry_area_cannot_bypass_recalculation_gate`（1 件） | 積算式 A の代わりに差し替える `lambda *a:` を `lambda *a, **k:` に（中身と期待値は同じ） | `calculate_project` が `_calc_column` に案件の設定 `column_through` を名前つきで渡すようになり、位置の引数だけの差し替えが TypeError になった（full1 で検出）。数量の期待値の変更ではない |

基礎梁を柱より先にする前提の既存の試験は見つからなかった（FGB と COL を一緒に計算する試験を grep で洗い、全体試験でも落ちたのは上の差し替えだけ）。前の段の試験（同じ種類の順序・階をまたぐ判定・端数）は期待値を変えずに通る。

## 10. 判断したこと（理由は基準の条文）

1. **柱を通す時、同じ幅の柱と基礎梁は「同一幅の柱と梁等」**: 依頼の指示と独立期待値の判断 8.6 のとおり。通則(2)2) が「基礎梁等と底盤」を並べて基礎梁にも梁と同じ接続の扱いをしていること、基礎梁も「横架材の内法部分」と定義されていること。反対の読みなら FC-COL は 1.92㎡（主担当か翔さんの確認が残る）。基礎梁を通す時は前の製品のまま（基礎梁が先なので柱側の同一幅の規則は当てない）。
2. **柱を通す時に入れ替えるのは柱と基礎梁の組だけ**: 第1章第2節の定義が決めるのは基礎梁と柱の関係だけ。ピットは柱の先のまま（ピットと基礎梁は引き合わない）。順位の数を付け替えるとピットと柱・ピットと基礎梁の関係まで変わるので、組の入れ替えとして実装した（減算は元の立体どうしなので、順序が推移的でなくても形は決まる）。
3. **壁式構造の柱**: 壁式構造の区分に柱は無い。入力された時はラーメン構造と同じく基礎のあと・壁の前に置いた（壁を切る）。大梁と小梁の順（大梁が先）、パラペット・庇・階段の位置も変えない。
4. **壁式構造の「壁」は WAL と HRW、「床板」は SLB・SLA・DOM**（依頼の区分の表のとおり。手すり壁は壁に準ずる (6)）。
5. **壁に載る床板の底面も面積によらず除く**（`mlit_wall_slab_inner`）: 壁式構造の床板は「壁又は壁梁に接する内法」（第2節 2(4)1) 但し書き）で、壁の高さは各階の床板上面間（第2節 3)）。壁を床板の下端までで入力した時に、壁に載る底面を床板として数えない。独立期待値は壁式構造の階またぎを作っていないので、製品の試験（同じ階・0.80㎡）で固定した。
6. **接続の範囲は先に切った部材の接触を除く**: WT1・WT2 の壁の面の床板は、小梁の幅だけ欠けて 5.6×0.15＝0.84㎡（独立期待値と一致）。
7. **積算式 A** は 6 章。
8. **高さが同じ階の項目は、別の階を判定する設定の時だけ**。
9. **要再計算は計算が使う値で比べ、承認時の指紋と監査は書いた値で作る**: `api/projects.py` の注記「同じ値での保存し直しでは立てない（意味の無いバッジを出すと、本物の警告まで無視されるようになる）」に合わせた。画面の「既定に戻す」で既定と同じ値のキーを外しても印は立たない（画面の担当の記録 `frontend-report.md` は「立つ見込み」と書いているので、この段で変わったことを伝える）。前の段の 2 キー（同じ種類の順序・別の階の判定）も同じ比べ方になった。

## 11. 残したこと・不確かなこと

- 判断 10.1（同一幅の柱と基礎梁）は主担当か翔さんの確認が要る（独立期待値の担当と同じ指摘）。
- 壁式構造での柱・基礎梁、壁式構造での階またぎは独立期待値に無い（`oracle-report.md` 8 章 10）。製品は 3 章の順序で計算する。
- 底盤の候補の「上に壁が立つ」は、上の階の普通の床板（壁が載る）も候補に出す（契約どおり）。案件によっては候補が多くなる。人が「計上する」を選べば候補から外れる。土間（DOM）は底面を元から数えないので、候補にしても数量は変わらない（契約に DOM が含まれるので出している）。
- 既存の案件: 版 v14 で全部材が作り直しの対象になり、再計算するまで `CALCULATION_VERSION_CHANGED` が出て承認は止まる。未承認の案件に要再計算の印を付ける作業（`mark_rule_change_stale.py`）は反映の段。
- 仕様の正典 `docs/formwork_calculation_explanation.md` には設定の説明を足していない（数量の安全確認が文書の sha256 を照合しているため、足すなら照合値の見直しと一緒に）。
- 使っていない旧版 `CALC_FORMWORK_AREAS_MAIN` は固定の `pg_temp.get_priority` のまま（元から実行すると SQL エラー。注記した）。
- 画面が表示する新しい規則名（`mlit_wall_slab_first`・`mlit_wall_slab_inner`）と根拠の新しい欄（`calculation_options`・`measured_contact_area`・`excluded_earlier_parts`）は画面の担当へ伝える。
- 文言の差（画面の担当の記録の指摘）: 画面の選択肢は「柱を通す（基礎梁は柱の面まで）」、帳票・積算準備の要約は「柱を通す（基礎梁は柱の面から面まで）」。意味は同じ。そろえるかは主担当の判断。
- 壁式構造で壁梁を大梁（GIR）として入力すると、壁でなく小梁として扱う（壁に切られる・壁と床板の規則は当てない）。壁梁は壁（WAL）で入力する前提（依頼の区分「壁（壁梁を含む: WAL, HRW）」のとおり）。
- 底盤の候補の 1 クリック（`bottom_face_policy='exclude'`）は入力の指紋を変えるので、その部材の「確認済み」が外れる（既存の一括変更と同じ動き。画面の担当の記録の指摘）。
- 隔離の HTTP → 処理担当の経路での独立期待値の照合（`isolated_stack.py`）と、画面とつないだ実画面の確認はこの段では行っていない（計画の手順 4・5）。

## 12. commit

| commit | 内容 |
|---|---|
| `3590fb8` | feat(geometry): 区分の順序を案件の設定で決め、基礎梁と柱は柱を通す・壁式構造を選べるようにする（calculation_constants・spatial_queries・spatial_calculation_service_v2・calculation_scope_review・estimation_service・geometry_hash・geometry_quantity_bridge・audit_service、試験 `test_member_order_options.py`・`test_same_type_overlap.py`） |
| `956285f` | feat(api): 積算の設定 4 つを決めた値だけ保存し、積算準備に設定・底盤の候補・高さが同じ階を出す（projects・error_handlers・calculation_staleness・readiness・members、試験 `test_quantity_options_api.py`） |
| `6db7055` | feat(export): 帳票に積算の扱い（案件の設定と既定かどうか・小口）を印字する（export_service・export・quantity_read_service・mlit・audit_report・internal_breakdown、試験 `test_calculation_rule_notes.py`） |
| `53773c7` | test(quantity): 積算式 A の代わりの部品が名前つきの引数を受け取れるようにする（`test_quantity_safety_gate.py` の 2 か所） |
| （この記録の commit） | docs(verification): この記録・独立期待値の全 6 組の照合の手順と結果・隔離の試験の記録 |

push はしていない。`frontend/` には触れていない（画面の担当の commit `f119453`・`d4c8b73`・`6f1c499`・`33eefa3` は別）。

## 13. 再現の手順

```bash
cd docs/verification/2026-11-11-quantity-options
python3 run_full_backend_worktree.py <label>                         # 全件（この段では約 31 分・隔離）
python3 run_full_backend_worktree.py <label> tests/test_member_order_options.py tests/test_quantity_options_api.py tests/test_calculation_rule_notes.py
python3 options-evidence/run_oracle_inprocess.py <label>             # 独立期待値の全 6 組（約 2 分）→ options-evidence/runs/<label>/
```
隔離のコンテナ・網は `fwqo-engine-*`（`run_source.py` は `fwqo-engine-ba-*`）で、終了時に止めて消す。公開中の `formwork-*-dev`・その DB・`:latest` には触れていない。AI の提供元へは送っていない（網は `--internal`）。
