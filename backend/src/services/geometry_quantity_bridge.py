"""Bounded review proposals from independently validated, isolated box inputs.

INTERNAL ONLY: this is not a model-output schema or an approval endpoint. The
caller must independently establish facts, validation IDs, section mappings and
the complete potential-contact inventory. These assertions are not authenticated
here. Phase-four matching never supplies world coordinates or input approval.

Only existing formula-A methods for isolated axis-aligned boxes are reused.
Connected, opening-bearing, sloped, ambiguous and incomplete inputs stay null.
No DB, AI, adoption, CSG, source-file freshness or harness transition occurs.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, TypedDict

from src.services.drawing_correspondence import (
    _evidence, _manifest, resolve_drawing_correspondence,
)
from src.services.import_harness_contract import (
    HarnessContractError, Limits, canonical_digest, canonical_json, validate_unit_id,
)

BRIDGE_VERSION = "geometry-quantity-bridge-v1"
INPUT_VERSION = "validated-box-input-v1"
RULE_VERSION = "R5-isolated-box-scope-2026-11-09"
MAX_MEMBERS = 128
GEOMETRY_FIELDS = (
    "shape", "axis_basis", "dimension_basis", "width_m", "depth_m", "height_m",
    "center_x_m", "center_y_m", "center_z_m", "floor_elevation_m",
)
CONTEXT_FIELDS = ("connections", "openings", "construction", "bottom_policy",
                  "slopes", "haunches", "special_faces")
SECTION_FIELDS = ("width_mm", "depth_mm", "thickness_mm", "diameter_mm")
_KIND = {"COL": "column", "GIR": "beam", "BEM": "beam", "WAL": "wall",
         "SLB": "slab", "FND": "foundation", "FGB": "beam"}
# 見直した計算のソースの指紋。変わると数量を出さずに保留する（意図した守り）。
# 2026-11-11 calculation_constants.py を見直して更新: 変わったのは SAME_TYPE_ORDERED_TYPES と
# 案件設定の関数（resolve_same_type_order・resolve_cross_floor・geometry_option_params）だけで、
# 積算式 A（estimation_service・bottom_formwork・formwork_result）はどれも使わない（import と grep で確認）。
# 孤立した直方体だけを扱うこの照合の結果は変わらない。
# 記録: docs/verification/2026-11-11-quantity-options/engine-fixes-report.md
# 2026-11-11（選択肢の段）estimation_service.py と calculation_constants.py を見直して更新:
#   estimation_service の変更は隣接部材のループの中と引数の追加だけ（_calc_column の column_through・
#   _calc_wall/_calc_slab の wall_structure・_threshold_side_deductions の always_types。どれも既定値つき）。
#   この照合は _calculate で隣接を空（[] / 既定の ()）にして呼ぶので、新しい分岐に入らない。
#   calculation_constants の変更は名前の追加だけで、A が以前から使う値（CONNECTION_THRESHOLD・
#   HYBRID_B_TYPES・OPENING_AWARE_TYPES・SMALL_OPENING_THRESHOLD・opening_deduction_area・
#   resolve_small_opening_threshold）は変えていない（git diff の削除行で確認）。
#   bottom_formwork・formwork_result・jis_round は変えていない（sha256 が元のまま）。
#   記録: docs/verification/2026-11-11-quantity-options/options-backend-report.md
# 2026-11-11（型枠の区分を面ごとに持つ段）estimation_service.py を見直して更新:
#   変わったのは、内訳の行を組む所と集計だけ（build_breakdown_rows が採用済みの面積を区分ごとの行へ分ける・
#   rollup_classification の行の名前・rollup_classes の追加・build_summary の区分ごとの合計と階の名前）と、
#   calculate_project の部材の読み出しに 2 列（side_class・bottom_class）を足したこと。
#   EstimationService のメソッド 17 個のうち、中身が変わったのは calculate_project だけ。この照合が呼ぶ
#   _calc_column・_calc_beam・_calc_wall・_calc_slab・_calc_foundation・_calc_foundation_beam と、ほかの
#   内部のメソッド 10 個は 1 文字も変わっていない（メソッドごとのソースの sha256 を、変更前の版 4d53372 と比べて確認）。
#   calculation_constants・bottom_formwork・formwork_result・jis_round は変えていない（sha256 が元のまま）。
#   記録: docs/verification/2026-11-11-real-reading/README.md「全体試験で見つかったこと」
# 2026-11-12（底盤・計画の追記 6 の確認 F2）calculation_constants.py・estimation_service.py と仕様書を見直して更新:
#   calculation_constants の変更は、順序の区分の表 ORDER_KIND_PRIORITY_MAP（部材の種類の表 PRIORITY_MAP に底盤 BSE を
#   足したもの。PRIORITY_MAP は変えていない）・壁式構造の表への BSE・NO_SUBTRACTION_PAIRS と SAME_TYPE_ORDERED_TYPES への
#   BSE・底盤の値（BASE_SLAB_*・'base'）・BOTTOM_FACE_EXCLUDED_POLICIES・member_order_kind の追加と、
#   member_priority_map がラーメン構造で ORDER_KIND_PRIORITY_MAP を返すことだけ。
#   積算式 A（estimation_service）の変更は _calc_slab の 1 か所だけ: 底面を外す判定に 'base' を足し（'exclude' と同じ値）、
#   'base' の時の理由の文を「底盤指定」にした。'include'・'exclude'・未設定の数量と理由の文は変わらない
#   （git diff の削除行で確認）。この照合は床板に 'base' も受ける（_verify_isolated_rounding は 'include' 以外を 0 とする）。
#   A が使うほかの値（CONNECTION_THRESHOLD・HYBRID_B_TYPES・OPENING_AWARE_TYPES・SMALL_OPENING_THRESHOLD など）は変えていない。
#   レビューの後（同じ日）: calculation_constants に base_slab_policy_error を足し、ORDER_KIND_PRIORITY_MAP を
#   {**PRIORITY_MAP, 'BSE': 3.5} の 1 行にした（引く値は同じ）。A の _threshold_side_deductions は、壁式構造の
#   「壁と床板の接続」を底盤（'base'）に当てない（1.0㎡ の判定へ）。孤立した直方体の照合は隣を空で呼ぶので通らない。
#   仕様書 formwork_calculation_explanation.md は 2.3b の底盤の 2 項だけ。孤立した直方体の照合の結果は変わらない。
#   記録: docs/verification/completion-condition-1/README.md
# 2026-11-12（計画の追記 7 の確認 H・接続を見る押し出し）calculation_constants.py と仕様書を見直して更新:
#   calculation_constants は CONTACT_PROBE_M（0.00025・幾何 B の接続の押し出し）とその説明を足しただけ（ほかの値・関数は
#   変えていない）。estimation_service（積算式 A）は変えていない（レビューの指摘で、A の押し出しは 1mm のままにした）。
#   この照合の結果は変わらない。仕様書 formwork_calculation_explanation.md は 2.3 の 2 項（床の外形の帯の条件・接しているかの
#   見方）を足しただけ。記録: docs/verification/completion-condition-1/README.md
# 2026-11-13（計画の追記 10・読取の誤差のすき間）calculation_constants.py と仕様書を見直して更新:
#   calculation_constants は CONTACT_GAP_M（0.002）と CONTACT_REACH_M（0.00225・幾何 B の接続の届く距離）とその説明を
#   足しただけ（ほかの値・関数は変えていない。git diff の追加行だけ）。estimation_service（積算式 A）は変えていない
#   （sha256 が元のまま。A はこの 2 つの値を使わない）。この照合の結果は変わらない。仕様書 formwork_calculation_explanation.md
#   は 2.3 の接しているかの見方の段落に、2mm 以下のすき間の扱いを足しただけ。
#   記録: docs/verification/completion-condition-1/README.md
# 2026-11-14（最下階の柱・基礎柱・翔さんの承認 16:5x）estimation_service.py を見直して更新:
#   calculate_project に、柱の高さを最下階の柱の決め（services/lowest_column.py・形の計算と同じ部品）で差し替える
#   前処理を足しただけ（_ColumnView・_column_with_decided_bottom・_column_decision_note と、柱を測る呼び出し・柱の体積を
#   測る呼び出しの 2 か所）。
#   _calc_column ほか部材の式・しきい値・丸めは変えていない（git diff の追加行だけ）。この照合は隣の無い孤立した直方体を
#   測るので、決めは「何も接しない（今のまま）」で結果は変わらない。記録: docs/verification/2026-11-14-lowest-column/README.md
#   calculation_constants.py は、積算の設定に「最下階の柱と基礎柱」（lowest_column_bottom・既定 standard）を 1 つ足しただけ
#   （LOWEST_COLUMN_*・resolve_lowest_column_bottom・選択肢／表題／文言／不正値の文／既定の表へ 1 行ずつ。ほかの値・関数は
#   変えていない）。A のしきい値・丸めは変わらない。
# 2026-11-14（最下階の柱・code-review の直し）estimation_service.py を見直して更新:
#   柱の写しを、隣の部材の計算に渡す同じ階の部材の一覧にも入れた（基礎梁の端・側面の接続が延ばした柱を見る）。
#   写しを作るかの判定を、決めの「元の下端 − 決めた下端」の差にした（丸めていない部材の値と丸めた決めを比べない）。
#   _calc_column ほか部材の式・しきい値・丸めは変えていない（calculate_project の前処理の並べ替えと
#   _column_with_decided_bottom の中だけ）。この照合は隣の無い孤立した直方体を測るので結果は変わらない。
# 2026-11-14（最下階の柱・壁打ちの 7 点）estimation_service.py を見直して更新:
#   柱が無い案件では柱の決めを読まない。人が固定した柱は記録した決めを使う（形の計算と同じ）。延ばした柱と、延ばした
#   高さの範囲にある別の階の部材を互いの隣として渡す（_absolute_box・_cross_floor_neighbors）。部材の式・しきい値・
#   丸めは変えていない（calculate_project の前処理と隣の一覧だけ）。この照合は隣の無い孤立した直方体を測るので結果は
#   変わらない。
# 2026-11-19（第 15 回・壁の重なりと開口の体積）estimation_service.py を見直して更新:
#   _apply_concrete_geometry の「部材重複と開口の体積控除が併存」の守りの中だけを変えた。形の計算の体積の根拠に
#   開口の立体と「重なりと開口を両方引いた残り」が 10 進であり、開口の立体が A の開口控除の体積と一致する時だけ、
#   交わりを重なりの側から除いて体積を出す（_overlap_inside_openings）。それ以外は今までどおり止める。
#   部材の式・しきい値・丸め・型枠の面積は変えていない。この照合は開口も重なりも無い孤立した直方体を測るので
#   結果は変わらない。仕様書 formwork_calculation_explanation.md は 2.1 に 1 段落（体積の扱いの説明）。
# 2026-11-19（計画 A-3 の (a)・相手の壁の開口の空き）estimation_service.py を見直して更新:
#   接続の範囲を相手の部材で測る _side_contacts_of・_bottom_contact_of を足し（相手の壁の、下限を超える開口の空きを
#   範囲から除く・services/opening_voids.py）、柱・梁・壁の端と長手・床板の底の接続の呼び出しをそれに替えた。
#   calculate_project は空きを読み、部材の計算をその範囲の中で行う（opening_voids_scope）。部材の式・しきい値・丸めは
#   変えていない。この照合は隣の無い孤立した直方体を測るので（相手が無い＝空きも無い）結果は変わらない。
#   仕様書 formwork_calculation_explanation.md は 2.3 に「相手の壁の開口の空き」の 1 段落を足しただけ。
#   記録: docs/verification/completion-condition-1/README.md（2026-11-19）
# 2026-11-19（第 17 回・上の 2 つの統合）翔さんの答え（開口の空きは接続でない＝(a) 数える）で feat/wall-opening-voids を
#   feat/wall-bands へ統合した。2 つの直しは別の関数（_apply_concrete_geometry と接続の範囲）で、手で直した所は無い（自動の統合）。
#   部材の式・しきい値・丸めは変えていない。孤立した直方体の照合の結果は変わらない。
# 2026-11-24（第 105 回・決定 16・問 C-008）calculation_constants.py を見直して更新: 足したのは案件の設定
#   「土間が接する基礎梁の側面」（SLAB_BEAM_CONTACT_*・resolve_slab_beam_contact）と、積算の設定の表 4 つ・
#   resolve_calculation_options への 1 項目だけ（git diff の削除行は docstring の「5 つ」→「6 つ」の 1 行）。
#   積算式 A（estimation_service・bottom_formwork・formwork_result・jis_round）はどれも使わない。効くのは形の計算 B の
#   補正層（spatial_calculation_service_v2）で、既定（引く）の数量は変わらない。孤立した直方体の照合の結果は変わらない。
#   仕様書 formwork_calculation_explanation.md は 2.3d（この設定の 1 節）を足しただけ（RULE_DOCUMENTS の指紋を更新）。
# 2026-11-28（読取のハーネスの段 1 の (3)・W4）estimation_service.py を見直して更新: calculate_project の入口で、
#   天端を読めないまま 0 で置いた部材（value_sources.placed_zero_tops）を、図面との対応が未解決の部材と同じ見送りの
#   一覧（evidence_errors）に足す数行と、その部材の下面の理由の記号を「図面との対応が未解決」でなく計算の入力の不足にする
#   1 行だけ（階ごとには外さない）。部材の式・しきい値・丸めは変えていない。
#   この照合は読みの記録の無い孤立した直方体を測るので（候補にならない）結果は変わらない。
# 2026-11-28（読取のハーネスの段 1 の (4)・W4）estimation_service.py を見直して更新: 部材を読む SQL に、依存の判定に使う
#   箱の列（quantity_validation.EXTENT_COLUMNS）を足し、見送りの一覧を evidence_quantity_errors(..., provisional=天端が
#   不明の部材) で作る数行と、積算式 A の隣から外す部材を「見送りの一覧」から「未解決の部材と天端が不明の部材」に変える
#   1 行だけ。部材の式・しきい値・丸めは変えていない。この照合は読みの記録の無い孤立した直方体を測るので結果は変わらない。
# 2026-11-28（優先表 順 0 の ②・決定 15）estimation_service.py を見直して更新: 部材を読む SQL に relative_x・relative_y・
#   is_anchor を足し、位置を読めないまま仮に置いた部材（value_sources.unplaced_positions）を見送りの一覧
#   （evidence_quantity_errors(..., unplaced=...)）と積算式 A の隣から外す部材に足す数行だけ。部材の式・しきい値・丸めは
#   変えていない。この照合は読みの記録の無い孤立した直方体を測るので（取込の印が無く候補にならない）結果は変わらない。
# 2026-11-28（優先表 順 0 の ③・決定 15）estimation_service.py を見直して更新: 積算式 A の隣から外す部材に、値の契約で
#   不明の値がある部材（member_input_review.build_input_status の value_blocking）を足す 1 行だけ（見送りの一覧は
#   evidence_quantity_errors が statuses から作る）。部材の式・しきい値・丸めは変えていない。この照合は読みの記録も
#   値の契約も無い孤立した直方体を測るので結果は変わらない。
# 2026-11-28（優先表 順 0 の ⑤・決定 15）calculation_constants.py と仕様書を見直して更新: 区分の順序の表 PRIORITY_MAP の
#   階段（STR 9 → 8）とパラペット・庇（PAR・EVE 8 → 9）を入れ替えた（基準 第1章第2節「…壁、階段及びその他」）と注記だけ。
#   積算式 A（estimation_service）は区分の順序の表を使わず、変えていない（sha256 が元のまま）。しきい値・丸めは不変。
#   この照合は隣の無い孤立した直方体を測るので結果は変わらない。仕様書は 2.3b に 1 項を足しただけ。
# 2026-11-28（優先表 順 0 の ⑥・決定 15）estimation_service.py と仕様書を見直して更新: 計算の入口で
#   wall_carried_beam_top.load_wall_carried_beam_tops を 1 回読み、合流点（傾斜上面の後）で、階の中間にある壁付きの梁の
#   上面（通則(2)5)）の面積を梁の gross・net に足す数行だけ。梁の式（_calc_beam）・しきい値・丸めは変えていない。
#   足すのは上に壁が続く梁だけなので、隣の無い孤立した直方体を測るこの照合の結果は変わらない。仕様書は 2.5.2 を足した。
# 2026-11-29（板 T-X0 の (2)・決定 22「分からない値は仮で進める」）estimation_service.py と bottom_formwork.py を見直して
#   更新: calculate_project の中だけを変えた。見送りの理由がある部材のうち、値を持たない種類（天端が 0 のまま・位置が
#   仮のまま・値の契約で寸法が不明・quantity_validation.no_value_members）でない部材を、同じ部材の式（_calc_* は呼び方も
#   引数も同じ）で仮に計算し、仮の印（needs_review・根拠の先頭の文・calculation_status "provisional"）を付けて保存する
#   数行と、その部材にだけ渡す隣の一覧（原図との対応が未解決の部材の形も含める写し）を作る数行、採用の判定を
#   quantity_validation.quantity_status に寄せた数行だけ。仮でない部材の隣は前と同じ一覧で、式・しきい値・丸めは
#   変えていない（git diff に _calc_* の定義・呼び出しの行は無い）。bottom_formwork.py は応答の型（BottomFormworkRow・
#   BottomFormworkSummary）に仮の印と件数の欄を足しただけで、底の面積の式は変えていない。この照合は読みの記録の無い
#   孤立した直方体を測るので（見送りの理由が無く仮にならない）結果は変わらない。試験: tests/test_provisional_hold.py
# 2026-11-29（第 171 回・候補の幅・判断表 ER-GEN-17）estimation_service.py を見直して更新: calculate_project の部材の式の
#   振り分け（_calc_* の呼び出し・傾斜上面・壁付きの梁の上面）を、引数も順も同じまま閉じた関数 formula に移し（git diff -w で
#   _calc_* の定義と呼び出しの引数は不変）、仮の部材の候補の幅を測る _candidate_ranges・_CandidateView を足し、幅を根拠の
#   input_values（candidate_range）と根拠の文の 2 行目に足しただけ。保存の数量・採用・合計は今の値のまま。式・しきい値・丸めは
#   変えていない。この照合は読みの記録の無い孤立した直方体を測るので（仮にならず幅も作らない）結果は変わらない。
#   試験: tests/test_provisional_range.py
# 2026-11-29（第 174 回・板 T-K0 の 2 まとまり目・拾う工区）estimation_service.py を見直して更新: calculate_project の採用値を
#   決めた後に、拾う工区の取り分（work_zones.Selection・範囲外は合計に入れず、またぐ部材は按分）を当てる数行と、build_summary に
#   zone_parts の引数（面の区分の按分）を足しただけ。git diff に _calc_* の定義・呼び出し・しきい値・丸めの行は無い。部材の保存値は
#   変えない。工区の決めごとが無い案件（この照合を含む）は前と同じ結果。試験: tests/test_work_zones.py
# 2026-11-29（第 177 回・板 T-K0 の 4 まとまり目・拾う工区）estimation_service.py と bottom_formwork.py を見直して更新:
#   build_summary の補助の項目の母数（壁・基礎の水平延長）に、境をまたぐ壁の延長を拾う側だけにする work_zones.selected_length を
#   当てた 2 行と、底受けの応答の型に工区の欄（work_zone・zone_net_area_m2）を足しただけ。git diff に _calc_* の定義・呼び出し・
#   しきい値・丸めの行は無い。工区の決めごとが無い案件（この照合を含む）は前と同じ結果。試験: tests/test_work_zones.py
_CODE = {
    "services/estimation_service.py": "4740914206618ca171551b06675f4c0e75e342a132afd7c0a123c21ae35f4a62",
    "services/calculation_constants.py": "050bd5bd6553d383a0854d589a210be407d0af0b60910e78e1af7d5eb68b6595",
    "services/bottom_formwork.py": "5abb6743e9af1dd0de5df3925eebeedaeb5e8ffa932d228fc0b2fe353f695c64",
    "services/formwork_result.py": "52832dbfd1ea9c20b6ef6e6f1aac0c90bd455add5db5a94290f569909eb1d883",
    "utils/jis_round.py": "8a433068c393a28bfcb98a00cfd4fe77d4d0aef9c12a135e35cf958a4047537c",
}
RULE_DOCUMENTS = [
    {"path": "docs/verification/2026-11-06-standard-quantities/standard-excerpt.txt",
     "sha256": "66950ebff78f31ffacb4f22e37460a35eb4c4fd33cf764f36bb0e1eb12456f4b",
     "url": "https://www.mlit.go.jp/common/001178206.pdf"},
    {"path": "docs/formwork_calculation_explanation.md",
     "sha256": "a8d78910bdcb50a127e5c1b447fc6d64f34ec6c228c2a6d07c4658826047f5dd"},
    {"path": "docs/bottom-formwork-area.md",
     "sha256": "19749546fc9e0145c2aa73dff7b13e63470b7097051a36d745f7b05fd862f71d"},
]
LIMITATIONS = [
    "independent_caller_facts_validation_ids_and_inventory_not_authenticated",
    "source_authorization_freshness_and_revision_semantics_not_checked",
    "proposal_only_no_approval_adoption_or_persistence",
    "isolated_axis_aligned_boxes_only_no_contacts_openings_slopes_or_csg",
    "formula_a_only_not_general_geometry_b_or_full_standard_certification",
    "explicit_section_mapping_required_no_inferred_axis_swap",
    "source_rule_hashes_identify_reviewed_snapshots_not_current_document_checks",
    "generic_harness_sidecar_guards_must_not_be_bypassed",
]


class VerifiedFact(TypedDict):
    state: Literal["verified", "unknown", "conflict", "not_applicable"]
    value: Any
    evidence_ids: list[str]
    alternatives: list[dict]
    validation_id: str | None


class ValidatedBoxInput(TypedDict):
    schema_version: str
    correspondence_digest: str
    trusted_evidence: list[dict]
    inventory: dict
    members: list[dict]


def _fail(code: str, path: str = "$") -> None:
    raise HarnessContractError(code, path)


def _object(value: Any, keys: set[str], path: str) -> None:
    if type(value) is not dict or set(value) != keys:
        _fail("invalid_geometry_object", path)


def _refs(value: Any, registry: dict, path: str, *, required=False) -> None:
    if type(value) is not list or any(type(x) is not str for x in value):
        _fail("invalid_geometry_evidence", path)
    if len(value) != len(set(value)) or any(x not in registry for x in value):
        _fail("unknown_or_duplicate_geometry_evidence", path)
    if required and not value:
        _fail("geometry_evidence_required", path)


def _fact(value: Any, registry: dict, path: str) -> None:
    _object(value, {"state", "value", "evidence_ids", "alternatives", "validation_id"}, path)
    state = value["state"]
    if type(state) is not str or state not in ("verified", "unknown", "conflict", "not_applicable"):
        _fail("invalid_geometry_fact_state", path)
    _refs(value["evidence_ids"], registry, path, required=state != "unknown")
    if type(value["alternatives"]) is not list:
        _fail("invalid_geometry_alternatives", path)
    if state == "verified":
        if value["value"] is None or type(value["validation_id"]) is not str:
            _fail("independent_validation_required", path)
        validate_unit_id(value["validation_id"])
    elif value["value"] is not None or value["validation_id"] is not None:
        _fail("unresolved_geometry_must_be_null", path)
    if state != "conflict":
        if value["alternatives"]:
            _fail("unexpected_geometry_alternatives", path)
    else:
        if len(value["alternatives"]) < 2:
            _fail("geometry_conflict_alternatives_required", path)
        covered, values = set(), []
        for alt in value["alternatives"]:
            _object(alt, {"value", "evidence_ids"}, path)
            _refs(alt["evidence_ids"], registry, path, required=True)
            if alt["value"] is None or alt["value"] in values:
                _fail("invalid_geometry_alternative", path)
            values.append(alt["value"])
            covered.update(alt["evidence_ids"])
        if covered != set(value["evidence_ids"]):
            _fail("geometry_conflict_evidence_mismatch", path)


def geometry_input_digest(correspondence_request: dict, *, limits: Limits = Limits()) -> str:
    return canonical_digest(correspondence_request, limits)


def _validated_input(raw: Any, correspondence: dict, digest: str, limits: Limits) -> dict:
    _object(raw, {"schema_version", "correspondence_digest", "trusted_evidence", "inventory", "members"}, "$")
    if raw["schema_version"] != INPUT_VERSION:
        _fail("invalid_geometry_schema")
    if raw["correspondence_digest"] != digest:
        _fail("stale_correspondence_binding")
    registry = _evidence(raw["trusted_evidence"], _manifest(correspondence["source_manifest"]))
    inventory = raw["inventory"]
    _object(inventory, {"state", "scope", "instance_observation_ids", "evidence_ids", "validation_id"}, "$.inventory")
    if inventory["state"] not in ("verified_complete", "unknown", "conflict"):
        _fail("invalid_inventory_state")
    if type(inventory["scope"]) is not str:
        _fail("invalid_inventory_scope")
    _refs(inventory["evidence_ids"], registry, "$.inventory",
          required=inventory["state"] == "verified_complete")
    if inventory["state"] == "verified_complete":
        if type(inventory["validation_id"]) is not str:
            _fail("independent_inventory_validation_required")
        validate_unit_id(inventory["validation_id"])
    elif inventory["validation_id"] is not None:
        _fail("unresolved_inventory_validation_must_be_null")
    ids = inventory["instance_observation_ids"]
    if type(ids) is not list or any(type(x) is not str for x in ids):
        _fail("invalid_inventory_instances")
    if len(ids) != len(set(ids)):
        _fail("duplicate_inventory_instances")
    if type(raw["members"]) is not list or len(raw["members"]) > MAX_MEMBERS:
        _fail("geometry_member_limit")
    known_ids = {row["id"] for row in correspondence["instances"]}
    members = {}
    for row in raw["members"]:
        _object(row, {"instance_observation_id", "member_type", "floor", "revision", "scope",
                      "geometry", "context", "section_bindings"}, "$.members")
        identity = row["instance_observation_id"]
        if type(identity) is not str or identity not in known_ids:
            _fail("unknown_geometry_instance")
        if identity in members:
            _fail("duplicate_geometry_instance")
        _object(row["geometry"], set(GEOMETRY_FIELDS), "$.geometry")
        _object(row["context"], set(CONTEXT_FIELDS), "$.context")
        facts = {key: row[key] for key in ("member_type", "floor", "revision", "scope", "section_bindings")}
        facts.update(row["geometry"])
        facts.update(row["context"])
        for key, value in facts.items():
            _fact(value, registry, "$." + identity + "." + key)
            if value["state"] != "verified":
                continue
            data = value["value"]
            if key in GEOMETRY_FIELDS[3:]:
                if type(data) not in (int, float):
                    _fail("invalid_geometry_number", "$." + key)
                maximum = 1000 if key in ("width_m", "depth_m", "height_m") else 100000
                if abs(data) > maximum or (key in ("width_m", "depth_m", "height_m") and data <= 0):
                    _fail("geometry_number_out_of_bounds", "$." + key)
            elif key == "section_bindings":
                _object(data, set(SECTION_FIELDS), "$.section_bindings")
                if any(v not in (None, "width_m", "depth_m", "height_m") for v in data.values()):
                    _fail("invalid_section_binding")
                targets = [v for v in data.values() if v is not None]
                if len(targets) != len(set(targets)):
                    _fail("duplicate_section_binding")
            elif type(data) is not str or not data or len(data) > 128:
                _fail("invalid_geometry_text", "$." + key)
        members[identity] = row
    return members


def _ready_facts(row: dict) -> tuple[dict, list[str]]:
    facts = {key: row[key] for key in ("member_type", "floor", "revision", "scope", "section_bindings")}
    facts.update(row["geometry"])
    facts.update(row["context"])
    return ({key: value["value"] for key, value in facts.items()},
            [key + "_" + value["state"] for key, value in facts.items() if value["state"] != "verified"])


def _box(values: dict) -> tuple[Decimal, ...] | None:
    names = ("width_m", "depth_m", "height_m", "center_x_m", "center_y_m", "center_z_m", "floor_elevation_m")
    if any(type(values.get(key)) not in (int, float) for key in names):
        return None
    w, d, h, x, y, z, elevation = [Decimal(str(values[key])) for key in names]
    return x-w/2, x+w/2, y-d/2, y+d/2, elevation+z-h/2, elevation+z+h/2


def _potential_contact(a: tuple, b: tuple) -> bool:
    # Conservative safety gate, NOT a contact-area or construction rule.
    # Floor labels never exclude a neighbor. A <=1 mm gap is unresolved.
    margin = Decimal("0.001")
    return all(min(a[i+1], b[i+1]) + margin >= max(a[i], b[i]) for i in (0, 2, 4))


def _engine_version_current() -> bool:
    source_root = Path(__file__).resolve().parents[1]
    try:
        return all(hashlib.sha256((source_root / path).read_bytes()).hexdigest() == sha
                   for path, sha in _CODE.items())
    except OSError:
        return False


def _verify_isolated_rounding(values: dict, area: float, volume: float) -> None:
    """Independent exact guard only: never replace existing engine outputs.

    Decimal arithmetic is limited to the already-qualified isolated rectangular
    scope. A disagreement makes the result unresolved, not a second calculator
    or a silent correction of existing project quantities.
    """
    w, d, h = (Decimal(str(values[key])) for key in ("width_m", "depth_m", "height_m"))
    kind, bottom = values["member_type"], values["bottom_policy"]
    if kind == "SLB":
        expected_area = w*d if bottom == "include" else Decimal(0)
    else:
        expected_area = 2*(w+d)*h
        if kind in ("GIR", "BEM") or (kind == "FGB" and bottom == "include"):
            expected_area += w*d
    expected_volume = w*d*h
    for exact, actual, digits in ((expected_area, area, 2), (expected_volume, volume, 3)):
        expected = exact.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        if Decimal(str(actual)) != expected:
            _fail("legacy_formula_decimal_rounding_mismatch")


def _calculate(values: dict, identity: str, run: str) -> dict:
    # Import only after the explicit facts, source binding and isolation gates.
    from src.services.estimation_service import EstimationService
    from src.services.bottom_formwork import bottom_formwork
    from src.utils.jis_round import jis_round

    member = SimpleNamespace(id=identity, name=identity, type=values["member_type"],
        width=values["width_m"], depth=values["depth_m"], height=values["height_m"],
        pos_x=values["center_x_m"], pos_y=values["center_y_m"],
        pos_z=values["floor_elevation_m"] + values["center_z_m"],
        bottom_face_policy=values["bottom_policy"])
    args = (member, member.width, member.height, member.depth)
    dispatch = {"COL": ("_calc_column", ([],)), "GIR": ("_calc_beam", ([],)),
                "BEM": ("_calc_beam", ([],)), "WAL": ("_calc_wall", ([],)),
                "SLB": ("_calc_slab", ([],)), "FND": ("_calc_foundation", ()),
                "FGB": ("_calc_foundation_beam", ([],))}
    method, extra = dispatch[member.type]
    result = getattr(EstimationService, method)(*args, *extra)
    numeric = (result.gross_area, result.deduction, result.net_area, result.concrete_volume)
    if result.has_error or any(type(x) not in (int, float) or x < 0 for x in numeric):
        _fail("existing_engine_calculation_failed")
    if any(not Decimal(str(x)).is_finite() for x in numeric):
        _fail("existing_engine_calculation_failed")
    if result.deduction != 0 or abs(result.gross_area - result.net_area) > 1e-10:
        _fail("unexpected_isolated_box_deduction")
    rounded_area = jis_round(result.net_area, 2)
    rounded_volume = jis_round(result.concrete_volume, 3)
    _verify_isolated_rounding(values, rounded_area, rounded_volume)
    bottom = deepcopy(result.bottom_formwork)
    if bottom is None:
        bottom = bottom_formwork("formula_a", reason="NO_BOTTOM_IN_FORMULA")
    # Existing helper adds a clock timestamp. Bind the proposal to its immutable
    # request digest instead, without changing any numeric fields or reasons.
    bottom["calculation_run"] = run
    return {"formwork_area_m2": rounded_area,
            "concrete_volume_m3": rounded_volume,
            "raw": {"gross_area_m2": result.gross_area, "deduction_m2": result.deduction,
                    "net_area_m2": result.net_area, "concrete_volume_m3": result.concrete_volume},
            "bottom_reference": bottom, "formula": "EstimationService." + method,
            "engine_reasons": deepcopy(result.reasons)}


def propose_geometry_quantities(
    correspondence_request: dict, *, validated_geometry: ValidatedBoxInput | None = None,
    limits: Limits = Limits(),
) -> dict:
    """Return reproducible review proposals, never approved/adoptable quantities.

    center_z_m is the member center relative to floor_elevation_m, in the same
    independent world XY/Z coordinate frame for EVERY potential neighbor. Input
    dimensions/positions must be on the existing 1 mm contract grid. Inventory
    completeness is a caller assertion about the full scope across all floors,
    not merely the rows present in an AI result. Unsupported input is preserved.

    Known section values require explicit, independently verified section-to-world
    dimension bindings. This function checks numbers; it does not authenticate
    a person's review or infer the meaning of local drawing axes.
    """
    canonical_json({"correspondence_request": correspondence_request,
                    "validated_geometry": validated_geometry}, limits)
    _object(correspondence_request, {"member_types", "instances", "source_manifest", "trusted_evidence"}, "$.correspondence")
    if type(correspondence_request["instances"]) is not list:
        _fail("invalid_geometry_instances")
    if len(correspondence_request["instances"]) > MAX_MEMBERS:
        _fail("geometry_member_limit")
    original = deepcopy(correspondence_request)
    verified = deepcopy(validated_geometry)
    correspondence = resolve_drawing_correspondence(**original, limits=limits)
    digest = geometry_input_digest(original, limits=limits)
    members = {} if verified is None else _validated_input(verified, correspondence, digest, limits)
    run = canonical_digest({"bridge": BRIDGE_VERSION, "rule_version": RULE_VERSION,
                            "engine_sources": _CODE, "rule_documents": RULE_DOCUMENTS,
                            "correspondence": original, "validated_geometry": verified}, limits)
    types = {row["id"]: row for row in original["member_types"]}
    instances = {row["id"]: row for row in original["instances"]}
    expected_ids = set(instances)
    inventory_ok = (verified is not None and verified["inventory"]["state"] == "verified_complete"
        and verified["inventory"]["scope"] == "all_potential_contacts_across_floors"
        and set(verified["inventory"]["instance_observation_ids"]) == expected_ids
        and set(members) == expected_ids)
    registry = {} if verified is None else {item["id"]: item for item in verified["trusted_evidence"]}
    manifest = {(item["document_id"], item["source_sha256"].lower()): item
                for item in original["source_manifest"]}
    values, boxes, issues = {}, {}, {}
    for candidate in correspondence["candidates"]:
        identity = candidate["instance_observation_id"]
        reasons = []
        row = members.get(identity)
        if not inventory_ok:
            reasons.append("potential_contact_inventory_unverified_or_incomplete")
        if candidate["status"] != "proposed":
            reasons.append("correspondence_" + candidate["status"])
        if row is None:
            reasons.append("independently_validated_geometry_missing")
            values[identity], boxes[identity], issues[identity] = {}, None, reasons
            continue
        facts, missing = _ready_facts(row)
        values[identity] = facts
        reasons.extend(missing)
        boxes[identity] = _box(facts)
        kind = facts["member_type"]
        if kind not in _KIND:
            reasons.append("unsupported_member_type")
        if candidate["member_type_observation_id"] is not None:
            typ = types[candidate["member_type_observation_id"]]
            if _KIND.get(kind) != typ["member_kind"]:
                reasons.append("source_member_kind_mismatch")
            for name in ("floor", "revision", "scope"):
                if facts[name] != instances[identity][name]["value"] or facts[name] != typ[name]["value"]:
                    reasons.append("source_" + name + "_mismatch")
            bindings = facts["section_bindings"]
            for name in SECTION_FIELDS:
                section = typ["cross_section"][name]
                if section["state"] in ("unknown", "conflict"):
                    reasons.append("source_section_" + name + "_" + section["state"])
                elif section["state"] == "observed":
                    target = bindings.get(name) if type(bindings) is dict else None
                    if name == "diameter_mm" or target is None:
                        reasons.append("unsupported_or_unbound_section_" + name)
                    elif (type(facts[target]) not in (int, float) or
                          Decimal(str(section["value"]))/1000 != Decimal(str(facts[target]))):
                        reasons.append("source_section_" + name + "_mismatch")
            for name, fact in typ["section_axes"].items():
                if fact["state"] != "observed":
                    reasons.append("source_section_axis_" + name + "_" + fact["state"])
            axis_values = [typ["section_axes"][name]["value"] for name in ("width_axis", "depth_axis")]
            if axis_values[0] == axis_values[1]:
                reasons.append("source_section_axes_contradictory")
            global_axes = {"world-x": "width_m", "world-y": "depth_m", "world-z": "height_m"}
            for axis_name, section_name in (("width_axis", "width_mm"), ("depth_axis", "depth_mm")):
                axis = typ["section_axes"][axis_name]["value"]
                if axis in global_axes and type(bindings) is dict and bindings[section_name] != global_axes[axis]:
                    reasons.append("source_section_axis_binding_mismatch")
                elif axis not in (*global_axes, "local-width", "local-depth"):
                    reasons.append("source_section_axis_semantics_unsupported")
            orientation = instances[identity]["orientation_degrees"]
            if orientation["state"] != "observed" or orientation["value"] not in (0, 90, 180, 270):
                reasons.append("source_orientation_unresolved_or_unsupported")
        for name, required in (("shape", "axis_aligned_box"), ("axis_basis", "world_xy"),
                               ("dimension_basis", "isolated_outer_dimensions"),
                               ("connections", "none"), ("openings", "none"),
                               ("construction", "ordinary_cast_in_place"),
                               ("slopes", "none"), ("haunches", "none"), ("special_faces", "none")):
            if facts[name] != required:
                reasons.append("unsupported_" + name)
        policy = facts["bottom_policy"]
        allowed = (("include", "exclude", "base") if kind == "SLB" else ("include", "exclude") if kind == "FGB" else
                   ("include",) if kind in ("GIR", "BEM") else ("not_applicable",))
        if policy not in allowed:
            reasons.append("bottom_policy_missing_or_incompatible")
        for key in GEOMETRY_FIELDS[3:]:
            if type(facts[key]) in (int, float) and Decimal(str(facts[key]))*1000 % 1 != 0:
                reasons.append("geometry_below_millimetre_precision:" + key)
        for fact in [row[key] for key in ("member_type", "floor", "revision", "scope", "section_bindings")] + list(row["geometry"].values()) + list(row["context"].values()):
            for ref in fact["evidence_ids"]:
                source = manifest[(registry[ref]["document_id"], registry[ref]["source_sha256"].lower())]
                if source["revision_id"] != facts["revision"] or source["scope_id"] != facts["scope"]:
                    reasons.append("geometry_evidence_revision_or_scope_mismatch")
        if verified is not None:
            inventory_contexts = {
                (manifest[(registry[ref]["document_id"], registry[ref]["source_sha256"].lower())]["revision_id"],
                 manifest[(registry[ref]["document_id"], registry[ref]["source_sha256"].lower())]["scope_id"])
                for ref in verified["inventory"]["evidence_ids"]
            }
            if (facts["revision"], facts["scope"]) not in inventory_contexts:
                reasons.append("inventory_evidence_revision_or_scope_mismatch")
        if (facts["shape"] != "axis_aligned_box" or facts["axis_basis"] != "world_xy"
                or facts["dimension_basis"] != "isolated_outer_dimensions"
                or facts["slopes"] != "none" or facts["haunches"] != "none"
                or candidate["status"] != "proposed"
                or any(reason.startswith(("source_", "unsupported_or_unbound_section_", "geometry_evidence_", "floor_")) for reason in reasons)):
            boxes[identity] = None
        issues[identity] = reasons
    # Missing/invalid spatial input might conceal a contact with ANY member,
    # including members with a different floor label or a failed correspondence.
    if any(box is None for box in boxes.values()):
        for reasons in issues.values():
            reasons.append("potential_neighbor_geometry_unresolved")
    identities = sorted(boxes)
    for index, left in enumerate(identities):
        for right in identities[index+1:]:
            if boxes[left] is not None and boxes[right] is not None and _potential_contact(boxes[left], boxes[right]):
                issues[left].append("potential_3d_contact_or_overlap:" + right)
                issues[right].append("potential_3d_contact_or_overlap:" + left)
    engine_current = _engine_version_current()
    output = []
    for candidate in correspondence["candidates"]:
        identity = candidate["instance_observation_id"]
        reasons = issues[identity]
        if not engine_current:
            reasons.append("reviewed_engine_source_version_unavailable_or_changed")
        quantity = None
        if not reasons:
            try:
                quantity = _calculate(values[identity], identity, run)
                canonical_json(quantity, limits, kind="output")
            except HarnessContractError as exc:
                quantity = None
                reasons.append(exc.code)
            except Exception:
                # Existing calculators encode many failures as zero. Never expose
                # those values as completed quantities, even with engine reasons.
                quantity = None
                reasons.append("existing_engine_calculation_failed")
        output.append({
            "instance_observation_id": identity, "instance_id": candidate["instance_id"],
            "member_type_observation_id": candidate["member_type_observation_id"],
            "status": "ready_for_review" if quantity is not None else "unresolved",
            "confirmation": "unconfirmed", "authority": "proposal_only",
            "adoption_permitted": False, "requires_review": True,
            "unresolved_reasons": sorted(set(reasons)), "quantities": quantity,
            "validated_input": deepcopy(members.get(identity)),
            "correspondence_review_reasons": deepcopy(candidate["review_reasons"]),
            "source_documents": deepcopy(original["source_manifest"]),
            "rule_version": RULE_VERSION, "rule_documents": deepcopy(RULE_DOCUMENTS),
            "code_version": BRIDGE_VERSION, "input_digest": run,
        })
    ready = bool(output) and all(row["status"] == "ready_for_review" for row in output)
    totals = None
    if ready:
        # Sum the already rounded member quantities, never round a raw aggregate.
        totals = {key: float(sum(Decimal(str(row["quantities"][key])) for row in output))
                  for key in ("formwork_area_m2", "concrete_volume_m3")}
    result = {
        "schema_version": BRIDGE_VERSION, "authority": "proposal_only",
        "confirmation": "unconfirmed", "requires_review": True, "adoption_permitted": False,
        "status": "ready_for_review" if ready else "unresolved",
        "correspondence_digest": digest, "input_digest": run,
        "correspondence": correspondence, "validated_geometry": verified,
        "members": output, "totals": totals,
        "rule_version": RULE_VERSION, "rule_documents": deepcopy(RULE_DOCUMENTS),
        "engine_sources": [{"path": "backend/src/" + path, "sha256": sha} for path, sha in _CODE.items()],
        "limitations": list(LIMITATIONS),
    }
    canonical_json(result, limits, kind="output")
    return result

