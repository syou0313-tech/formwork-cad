"""保存済み採用数量の確定条件。読取専用で、基準外と計算失敗を分ける。"""
from __future__ import annotations

import hashlib
import json
import math

from sqlalchemy import text

from src.db.geometry_hash import GEOMETRY_ALGORITHM_VERSION
from src.db.queries.spatial_queries import (
    _AXIS_ALIGNED_RECTANGLE_SQL,
    _GEOMETRY_CACHE_MEMBER_SCOPE_SQL,
    _GEOMETRY_CACHE_VALID_SQL,
    floor_elevation_sql,
    member_order_kind_sql,
    member_rank_sql,
    partner_floor_sql,
    precedes_sql,
    solid_dimensions_valid_sql,
)
from src.services.calculation_constants import (
    HYBRID_B_TYPES,
    OPENING_AWARE_TYPES,
    SAME_TYPE_ORDERED_TYPES,
    geometry_option_params,
    resolve_cross_floor,
)
from src.services.calculation_staleness import QUANTITY_SETTING_KEYS, staleness_of
from src.services.quantity_validation import EXTENT_COLUMNS, holds_whole_floor
from src.services.member_input_requirements import dimension_issue_message, missing_required_dimensions

SCOPE_VERSION = "1"

from src.services.quantity_validation import quantity_review_notes


_ORDERED_SQL = ", ".join(f"'{kind}'" for kind in SAME_TYPE_ORDERED_TYPES)
# 順位は順序の区分で比べる（底盤の印の床板は BSE・減算と同じ・2026-11-12）
_KIND_S = member_order_kind_sql("s")
_KIND_M = member_order_kind_sql("m")

# Composite text keeps every field (including exact EWKB). to_jsonb(member) would
# implicitly request GeoJSON, which PostGIS cannot produce for PolyhedralSurface.
# 重なりの候補の相手は、減算と同じ階の条件（partner_floor_sql・案件の設定 :cross_floor）と、
# 減算と同じ順序（precedes_sql: 区分の順序・構造の種類 :wall_structure・基礎梁と柱 :column_through・
# 同じ種類どうしの位置の順 :ns_first）で選ぶ（2026-11-11）。同じ種類の組は、実際に引いた向き
# （相手が先の部分）だけを載せる。同じ順位の別の種類の組（壁×手摺壁など）は順序を付けないので別に出す。
_MEMBERS = text(f"""
    SELECT m.id::text AS id, m.floor_id, f.name AS floor_name, m.name, m.type, m.width, m.height, m.depth,
           m.pos_x, m.pos_y, m.pos_z, f.elevation, m.relative_x, m.relative_y, m.is_anchor,
           m.is_locked, m.is_locked_by_approval, m.is_confirmed, m.needs_review, m.review_reason, m.review_source,
           m.confidence_score, m.ai_extracted, m.properties,
           m.grid_id_x, m.grid_id_y, m.offset_x, m.offset_y, m.offset_z,
           m.formwork_type, m.location_type, m.bottom_face_policy,
           m.source_drawing_id, m.source_page, m.source_bbox,
           m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume,
           m.geometry_hash, m.solid_geometry IS NOT NULL AS has_solid,
           m.geometry_hash IS NOT NULL
             AND ({_GEOMETRY_CACHE_MEMBER_SCOPE_SQL})
             AND NOT COALESCE(({_GEOMETRY_CACHE_VALID_SQL}), FALSE) AS obsolete_hash,
           m.geometry IS NOT NULL AND NOT ST_IsEmpty(m.geometry)
             AND NOT COALESCE(({_AXIS_ALIGNED_RECTANGLE_SQL}), FALSE) AS outside_shape,
           a.calculation_type AS a_reason_type, a.reasoning AS a_reason,
           b.input_values AS b_breakdown, b_error.reasoning AS b_error_reason,
           (SELECT jsonb_agg(jsonb_build_object('id',s.id,'name',s.name) ORDER BY s.id)
              FROM members s JOIN floors fs ON fs.id=s.floor_id
              WHERE {partner_floor_sql('fs', 'f')} AND s.id<>m.id
                AND COALESCE(s.is_deleted,false)=false
                AND ({solid_dimensions_valid_sql('m')}) AND ({solid_dimensions_valid_sql('s')})
                AND {precedes_sql('s', 'm')}
                AND s.solid_geometry &&& m.solid_geometry
                AND GREATEST(ST_XMin(s.solid_geometry),ST_XMin(m.solid_geometry))
                    < LEAST(ST_XMax(s.solid_geometry),ST_XMax(m.solid_geometry))
                AND GREATEST(ST_YMin(s.solid_geometry),ST_YMin(m.solid_geometry))
                    < LEAST(ST_YMax(s.solid_geometry),ST_YMax(m.solid_geometry))
                AND GREATEST(ST_ZMin(s.solid_geometry),ST_ZMin(m.solid_geometry))
                    < LEAST(ST_ZMax(s.solid_geometry),ST_ZMax(m.solid_geometry))
           ) AS boolean_overlap_members,
           (SELECT jsonb_agg(jsonb_build_object('id',s.id,'name',s.name) ORDER BY s.id)
              FROM members s JOIN floors fs ON fs.id=s.floor_id
              WHERE {partner_floor_sql('fs', 'f')} AND s.id<>m.id
                AND COALESCE(s.is_deleted,false)=false
                AND ({solid_dimensions_valid_sql('m')}) AND ({solid_dimensions_valid_sql('s')})
                AND {member_rank_sql(_KIND_S)} = {member_rank_sql(_KIND_M)}
                AND NOT ({_KIND_S} = {_KIND_M} AND {_KIND_M} IN ({_ORDERED_SQL}))
                AND s.solid_geometry &&& m.solid_geometry
                AND GREATEST(ST_XMin(s.solid_geometry),ST_XMin(m.solid_geometry))
                    < LEAST(ST_XMax(s.solid_geometry),ST_XMax(m.solid_geometry))
                AND GREATEST(ST_YMin(s.solid_geometry),ST_YMin(m.solid_geometry))
                    < LEAST(ST_YMax(s.solid_geometry),ST_YMax(m.solid_geometry))
                AND GREATEST(ST_ZMin(s.solid_geometry),ST_ZMin(m.solid_geometry))
                    < LEAST(ST_ZMax(s.solid_geometry),ST_ZMax(m.solid_geometry))
           ) AS same_priority_overlap_members,
           -- 高さ（elevation）が同じ別の階で、この部材と立体の外接箱が交わる部材がある階。
           -- 高さが同じ階どうしは重なり・接続を判定しない（spatial_queries.floor_pair_sql）ので、
           -- 外した組があることを確定前の確認に出す（FLOORS_SHARE_ELEVATION）。
           (SELECT jsonb_agg(DISTINCT fs.name)
              FROM members s JOIN floors fs ON fs.id=s.floor_id
              WHERE fs.project_id=f.project_id AND fs.id<>f.id
                AND {floor_elevation_sql('fs')} = {floor_elevation_sql('f')}
                AND COALESCE(s.is_deleted,false)=false
                AND ({solid_dimensions_valid_sql('m')}) AND ({solid_dimensions_valid_sql('s')})
                AND s.solid_geometry &&& m.solid_geometry
           ) AS same_elevation_floors,
           (SELECT count(*) FROM openings o WHERE o.member_id=m.id) AS opening_count,
           (SELECT count(*) FROM openings o WHERE o.member_id=m.id AND o.shape='circle') AS circle_count,
           encode(sha256(convert_to(m::text || f::text, 'UTF8')), 'hex') AS input_digest,
           (SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(o::text ORDER BY o.id)::text, '[]'), 'UTF8')), 'hex')
              FROM openings o WHERE o.member_id=m.id) AS openings_digest,
           (SELECT md5(COALESCE(jsonb_agg(to_jsonb(r) ORDER BY r.id)::text, '[]'))
              FROM calculation_reasons r WHERE r.member_id=m.id
                AND r.project_id=f.project_id) AS reasons_digest,
           -- 未解決の部材に依存する部材の判定に使う箱（quantity_validation.EXTENT_COLUMNS・2026-11-28）
           {EXTENT_COLUMNS}
    FROM members m JOIN floors f ON f.id=m.floor_id
    LEFT JOIN LATERAL (
        SELECT calculation_type, reasoning FROM calculation_reasons r
        WHERE r.member_id=m.id AND r.project_id=f.project_id
          AND calculation_type IN ('formwork', 'error')
        ORDER BY created_at DESC, id DESC LIMIT 1
    ) a ON true
    LEFT JOIN LATERAL (
        SELECT input_values FROM calculation_reasons r
        WHERE r.member_id=m.id AND r.project_id=f.project_id
          AND calculation_type='formwork_b'
        ORDER BY created_at DESC, id DESC LIMIT 1
    ) b ON true
    LEFT JOIN LATERAL (
        SELECT reasoning FROM calculation_reasons r
        WHERE r.member_id=m.id AND r.project_id=f.project_id
          AND calculation_type='formwork_b_error'
        ORDER BY created_at DESC, id DESC LIMIT 1
    ) b_error ON true
    WHERE f.project_id=CAST(:pid AS uuid) AND COALESCE(m.is_deleted,false)=false
    ORDER BY m.id
""")


def _finite(value) -> bool:
    return value is not None and math.isfinite(float(value))


def _off_grid(value, step: float) -> bool:
    return _finite(value) and abs(float(value) - round(float(value) / step) * step) > 1e-9


def _floors_sharing_elevation(rows: list[dict]) -> list[str]:
    """高さが同じで、部材の外接箱が交わる別の階の組（表示用・高さごと）。"""
    groups: dict[float, set] = {}
    for row in rows:
        others = row.get("same_elevation_floors") or []
        if not others:
            continue
        elevation = round(float(row["elevation"] or 0), 3)
        groups.setdefault(elevation, set()).update([row.get("floor_name"), *others])
    return [f"{'・'.join(sorted(str(name) for name in names if name is not None))}"
            f"（高さ {elevation:.3f}m）" for elevation, names in sorted(groups.items())]


def _floors_sharing_elevation_list(rows: list[dict]) -> list[dict]:
    """高さが同じで、部材の外接箱が交わる別の階がある階（積算準備の一覧用）。

    交わりは相互なので、関わる階にはどちらにも same_elevation_floors を持つ部材がある。
    積算準備（readiness の floors_share_elevation）がこの一覧を使い、判定を 1 か所にそろえる。
    """
    floors: dict[str, dict] = {}
    for row in rows:
        if not row.get("same_elevation_floors") or row.get("floor_id") is None:
            continue
        floors.setdefault(str(row["floor_id"]), {
            "id": str(row["floor_id"]), "name": row.get("floor_name"),
            "elevation": float(row["elevation"]) if row.get("elevation") is not None else 0.0})
    return sorted(floors.values(), key=lambda f: (round(f["elevation"], 3), str(f["name"]), f["id"]))


def build_scope_review(project, rows: list[dict], coverage: dict | None = None, watch: dict | None = None) -> dict:
    """判定と確認指紋。指紋は問題一覧だけでなく入力・数量・計算根拠にも結び付ける。"""
    issues = []
    from src.services.member_input_review import build_input_status

    def add(code, level, message, hint, row=None):
        issues.append({"code": code, "level": level,
                       "member_id": row["id"] if row else None,
                       "member_name": row["name"] if row else None,
                       "message_ja": message, "hint_ja": hint})

    if staleness_of(project):
        add("RECALCULATION_REQUIRED", "blocker", "入力変更後の数量が未計算です",
            "積算を再実行してから確認してください")
    if not rows:
        add("NO_MEMBERS", "blocker", "確定する部材がありません", "部材を取り込み、積算してください")
    if coverage and coverage["required"] and not coverage["is_confirmed"]:
        add("DRAWING_COVERAGE_REVIEW_REQUIRED", "blocker", "図面全体の拾い範囲の確認が未完了です",
            "拾い漏れ・重複・対象外領域を原図全体と照合し、確認結果を記録してください")
    totals = (watch or {}).get("totals") or {}
    if totals.get("unresolved"):
        # 見落としの疑い（2026-11-12・計画の追記 9）。段 1・2 は止めない（気づきすぎの確かめが済むまで）。
        # 文に件数や㎡を入れない（答えるたびに確認の指紋が変わらないように。数は積算準備と見張りの画面で見せる）
        add("WATCH_SUSPICIONS_UNRESOLVED", "review", "片付いていない見落としの疑いがあります",
            "見落としの疑いの一覧で、部材を足すか、答える（別途・除外・理由を付けて受け入れる）かしてください。"
            "別途・除外の答えは帳票の見積条件に出ます")
    shared = _floors_sharing_elevation(rows) if resolve_cross_floor(project.settings) else []
    if shared:
        add("FLOORS_SHARE_ELEVATION", "review",
            "階の高さが同じ階があります。これらの階どうしは重なりの判定から外しました",
            "対象: " + "、".join(shared) + "。階の高さが未設定（同じ値）のままだと、別の階に登録した"
            "部材どうしの重なり・接続を判定できません。各階の高さを入力して再計算するか、"
            "外した重なりを別途検算して根拠を記録してください")

    statuses, without_dimensions, adopted_rows = {}, set(), []
    for row in rows:
        locked = bool(row["is_locked"])
        input_status = build_input_status(row, quantity_basis=project.quantity_basis)
        statuses[str(row["id"])] = input_status
        missing = missing_required_dimensions(
            row["type"], row["width"], row["depth"], row["height"], row["properties"])
        if missing:
            without_dimensions.add(str(row["id"]))
        uses_b = not locked and row["type"] in HYBRID_B_TYPES and row["formwork_area_sfcgal"] is not None
        adopted_rows.append({**row, "formwork_area": row["formwork_area_sfcgal"] if uses_b else row["formwork_area"]})
        if missing:
            add("MISSING_REQUIRED_DIMENSIONS", "blocker", "積算に必要な寸法が不足しています",
                dimension_issue_message(missing) + "。寸法を訂正して再計算してください", row)
        adopted = adopted_rows[-1]["formwork_area"]
        if (not _finite(adopted) or float(adopted) < 0
                or not _finite(row["concrete_volume"]) or float(row["concrete_volume"]) < 0):
            add("QUANTITY_UNAVAILABLE", "blocker", "採用数量が未計算または不正です",
                "再計算し、面積と体積を確認してください", row)

        review_reason = row["review_reason"] or ""
        calculation_error = bool(row.get("b_error_reason")) or row["a_reason_type"] == "error" or (
            row["needs_review"] and row["review_source"] != "human" and any(marker in review_reason
                for marker in ("計算エラー", "計算スキップ", "計算不可")))
        if not locked and calculation_error:
            add("CALCULATION_ERROR", "blocker", "部材の計算が失敗しています",
                row.get("b_error_reason") or row["a_reason"] or review_reason or "入力を修正して再計算してください", row)

        ai = row["ai_extracted"] if isinstance(row["ai_extracted"], dict) else {}
        if not input_status["is_confirmed"] and (
            input_status["confirmation_required"]
            or ai.get("input_review_reason") or ai.get("schedule_status") == "unresolved_floor"
            or (row["needs_review"] and not calculation_error)
            or (not locked and row["confidence_score"] is not None and row["confidence_score"] < .7)
        ):
            add("INPUT_REVIEW_REQUIRED", "blocker", "部材の入力確認が未完了です",
                "、".join(input_status["issues"]) or ai.get("input_review_reason")
                or review_reason or "図面・寸法を確認し、部材を確認済みにしてください", row)

        evidence = ai.get("input_evidence") if isinstance(ai.get("input_evidence"), dict) else {}
        if evidence.get("variable_height"):
            add("VARIABLE_HEIGHT_FORMULA", "review", "可変厚さ・高さを持つ部材に一定断面の式を使用しています",
                "採用した寸法と区画分割を原図で確認し、単純柱状の計算式を使える根拠を記録してください", row)

        properties = row["properties"] if isinstance(row["properties"], dict) else {}
        if row["type"] == "STR":
            if not missing:
                for note in quantity_review_notes(properties, "STR"):
                    add("STAIR_FACE_NOT_COUNTED", "review", note,
                        "階段詳細で入力するか、計上しない根拠を記録してください", row)
        else:
            for note in quantity_review_notes(properties):
                add("PARTITION_FORMWORK_REVIEW", "review", note,
                    "体積の一致だけで型枠を確定せず、施工する面と切断面の扱いを検算し、採用根拠を記録してください", row)
        try:
            repeated = (row["type"] in ("BEM", "GIR") and not isinstance(properties.get("count"), bool)
                        and float(properties.get("count", 1)) > 1)
        except (TypeError, ValueError):
            repeated = False
        if repeated:
            add("REPEATED_MEMBER_COUNT", "review" if input_status["is_confirmed"] else "blocker",
                "複数本の表記を持つ梁が1部材として登録されています",
                "配置を確認して本数分の部材を登録するか、現在の部材数と採用合計を別途照合してください。"
                "図面との照合後に部材を確認済みにし、採用根拠を記録してください", row)

        if not locked and row["obsolete_hash"]:
            add("CALCULATION_VERSION_CHANGED", "blocker", "計算方式または形状が保存数量と一致しません",
                "現在の計算方式で再計算してください。基準外の承認では省略できません", row)
        elif uses_b and not row["geometry_hash"]:
            add("UNVERSIONED_GEOMETRY", "review", "幾何計算の版が未記録です",
                "再計算するか、保存数量を別途検算した根拠を記録してください", row)

        if row["opening_count"] and row["type"] not in OPENING_AWARE_TYPES:
            add("UNREFLECTED_OPENINGS", "review", "この部材の開口は自動数量に反映されません",
                "種別を修正するか、開口の扱いと採用数量を別途検算した根拠を記録してください", row)
        if row["type"] in ("OTH", "OPN"):
            add("GENERIC_FORMULA", "review", "部材専用の積算式がないため汎用式を使用しています",
                "周長×高さの式がこの部材に適用できるか確認し、採用根拠を記録してください", row)
        if not locked and row["type"] in HYBRID_B_TYPES and not uses_b:
            add("FORMULA_FALLBACK", "review", "幾何計算値がなく積算式の値を採用しています",
                "接触・重複控除が採用数量に反映されているか検算し、根拠を記録してください", row)
        if uses_b and row["outside_shape"]:
            add("OUTSIDE_VERIFIED_SHAPE", "review", "軸に平行な矩形以外の形状です",
                "この形状は現在の数量照合範囲外です。別途検算した採用根拠を記録してください", row)
        if uses_b and row.get("boolean_overlap_members"):
            others = "、".join(str(other["name"]) for other in row["boolean_overlap_members"])
            add("GENERAL_BOOLEAN_OVERLAP", "review", "立体の内部重複による差分控除は別途検算が必要です",
                f"相手部材: {others}。内部重複候補を原図と照合し、採用面積・体積と控除量を別途検算して根拠を記録してください。"
                "一般立体の分断や差分失敗を自動保証していません。境界だけの接触はこの判定の対象外です", row)
        if uses_b and row.get("same_priority_overlap_members"):
            others = "、".join(str(other["name"]) for other in row["same_priority_overlap_members"])
            add("SAME_PRIORITY_OVERLAP", "review", "自動控除の対象外となる部材同士に重なりの候補があります",
                f"相手部材: {others}。この部材同士の重複体積は自動控除していません。"
                "接続面で内法部材へ分割するか、重複を含めた採用数量を別途検算して根拠を記録してください。"
                "非矩形は外接範囲の候補判定です。境界だけの接触は対象外です", row)
        if uses_b and row["type"] == "WAL" and row["circle_count"]:
            add("CIRCULAR_OPENING_APPROXIMATION", "review", "円形開口を多角形で近似しています",
                "128辺の近似計算です。実際の円との0.01㎡単位の一致は別途照合し、採用根拠を記録してください", row)
        if uses_b and (any(_off_grid(row[k], .001) for k in ("width", "height", "depth", "elevation"))
                       or any(_off_grid(row[k], .0005) for k in ("pos_x", "pos_y", "pos_z"))):
            add("GEOMETRY_INPUT_PRECISION", "review", "幾何計算の入力精度より細かい数値があります",
                "パラメータから生成する幾何形状は寸法・階高さを1mm、位置を0.5mm単位へ丸めます。影響を検算し採用根拠を記録してください", row)
        breakdown = row["b_breakdown"] if isinstance(row["b_breakdown"], dict) else {}
        if uses_b and breakdown.get("undetermined_contacts"):
            add("UNDETERMINED_CONTACT", "review", "接触控除を判定できない箇所があります",
                "判定不能箇所は控除されていません。計算根拠の相手部材を検算し採用根拠を記録してください", row)

    issues.sort(key=lambda i: (i["member_id"] or "", i["code"]))
    settings = project.settings or {}
    fingerprint_data = {
        "version": SCOPE_VERSION, "algorithm": GEOMETRY_ALGORITHM_VERSION,
        "project_id": str(project.id), "quantity_basis": project.quantity_basis,
        "settings": {key: settings.get(key) for key in QUANTITY_SETTING_KEYS},
        "stale": staleness_of(project), "issues": issues,
        "drawing_coverage": ({key: coverage.get(key) for key in
                              ("required", "fingerprint", "is_confirmed", "review")} if coverage else None),
        "members": [{key: row[key] for key in ("id", "input_digest", "openings_digest", "reasons_digest")}
                    for row in rows],
    }
    fingerprint = hashlib.sha256(json.dumps(fingerprint_data, sort_keys=True,
        ensure_ascii=False, default=str, separators=(",", ":")).encode()).hexdigest()
    blockers = sum(i["level"] == "blocker" for i in issues)
    reviews = sum(i["level"] == "review" for i in issues)
    return {"version": SCOPE_VERSION, "fingerprint": fingerprint,
            "adopted_basis": "saved_standard", "issues": issues,
            "summary": {"blockers": blockers, "reviews": reviews,
                        "can_approve": blockers == 0, "requires_scope_review": reviews > 0},
            # 質問の表示用。承認の指紋や判定を変えず、部材名が重複していても階と不足欄をたどれるようにする。
            "missing_dimensions": {
                str(row["id"]): {"floor_id": str(row["floor_id"]) if row.get("floor_id") else None,
                                 "floor_name": row.get("floor_name"), "type": row["type"],
                                 "fields": statuses[str(row["id"])]["missing_fields"],
                                 "locked": bool(row["is_locked"])}
                for row in rows if str(row["id"]) in without_dimensions
            },
            # 指紋の外（表示用）。FLOORS_SHARE_ELEVATION と同じ判定の階の一覧（積算準備が使う）
            "floors_share_elevation": (_floors_sharing_elevation_list(rows)
                                       if resolve_cross_floor(project.settings) else []),
            # 指紋の外（表示用）。寸法の不足・図面との対応の未解決で、小計に入っていない部材（積算準備が使う）
            "not_in_total": _not_in_total(adopted_rows, statuses, without_dimensions,
                                          stale=staleness_of(project) is not None),
            # 指紋の外。見張りの合計・区切りの値・疑いごとの状態（積算準備と承認の記録が使う）
            "watch": _watch_record(watch)}


def _not_in_total(rows: list[dict], statuses: dict, without_dimensions: set[str], *, stale: bool = False) -> dict | None:
    """小計に入っていない部材の件数と、直す部材（名前 5 つまで・最初に開く階・直す所）。集計（calculation_service）と
    同じ判定。無ければ None。rows の formwork_area は採用した面積にして渡す"""
    from src.services.member_evidence_review import PLACEHOLDER_NAMES, SETTLED_IN_REVIEW
    from src.services.quantity_validation import (calculation_row_errors, saved_evidence_errors, skipped_for_evidence,
                                                  skipped_for_unknown_top, skipped_for_unplaced)

    evidence, no_value = saved_evidence_errors(rows, statuses)
    failed = {str(row["id"]) for row in rows if calculation_row_errors(row)}
    # 見送りの理由が残っても、値を持つ種類で仮の値が保存されている部材は小計に入っている（仮・quantity_status と同じ判定・
    # 2026-11-29 板 T-X0）。直す部材の案内は同じに出す（確かめると仮が外れる）
    excluded = without_dimensions | failed | (set(evidence) & no_value)
    provisional = set(evidence) - excluded
    if not excluded and not provisional:
        return None
    # 直す部材: 寸法が無い・図面との対応が未解決・その部材自身の計算の失敗。関係する部材が未解決のために計算を
    # 見送っただけの部材は、直す物が無い（数えると、無関係の部材を開いて行き止まりになる・2026-11-24 W1-e）
    # 寸法の無い部材は計算の失敗でなく寸法の不足。積算のやり直しが要る間（stale）は、保存値が無いだけ・
    # 前の積算が見送っただけの部材は、直した後の積算で決まる（前の積算の理由を今の失敗に数えない）
    broken = {str(row["id"]) for row in rows if str(row["id"]) in failed - without_dimensions and not skipped_for_evidence(row)
              and not (stale and not row["is_locked"] and row["b_error_reason"] is None and (
                  row["a_reason_type"] != "error" or (row["a_reason"] or "").startswith("計算スキップ: ")))}
    # 天端が不明で外した部材は、要再計算の間も、今も天端が 0 のまま（読取確認で入れていない）なら直す所に数える
    # （前の積算の理由だけで外すと、ほかの部材を直した後に「積算するだけ」と案内し、1 本ずつ積算が要る・2026-11-28 レビュー）
    from src.services.value_sources import left_at_zero_now
    broken |= {str(row["id"]) for row in rows if str(row["id"]) in failed and skipped_for_unknown_top(row)
               and left_at_zero_now(row)}
    # 位置が読めないまま仮に置いた部材も同じ（今も仮の位置のままなら直す所。動かしていれば積算で決まる・2026-11-28 順 0 の ②）
    from src.services.value_sources import unplaced_now
    broken |= {str(row["id"]) for row in rows if str(row["id"]) in failed and skipped_for_unplaced(row)
               and unplaced_now(row)}
    # 値の契約で不明の値がある部材は、要再計算の間も、今も不明のまま（build_input_status が今の値で見る）なら直す所
    own = [row for row in rows if str(row["id"]) in without_dimensions | broken
           or statuses[str(row["id"])].get("quantity_blocking") or statuses[str(row["id"])].get("value_blocking")]
    if not own:     # 全部片付いていて、積算のやり直しだけが残る
        return {"excluded": len(excluded), "provisional": len(provisional), "to_fix": 0, "elsewhere": 0, "names": [],
                "target": "calculate", "blocks_floor": False, "member_id": None, "floor_id": None, "floor_name": None}

    def fixable_in_review(row) -> bool:
        # 読取確認で直せるのは、寸法・位置・天端と、その照合の印、寸法の候補の食い違い（今の値で確かめる）だけ（階段の段数・
        # ほかの読みの食い違いの根拠・ロックの解除・計算の失敗は、部材のプロパティ欄で直す）
        state = statuses[str(row["id"])]
        # 根拠を登録する項目は、登録済みでも読取確認の「確認」では通らない（画面の needsEvidenceRegistration と同じ）
        issues = state.get("evidence_review", {}).get("issues", [])
        unnamed = (str(row["name"] or "").strip() in PLACEHOLDER_NAMES       # 読取確認に符号の欄は無い
                   and any(i.get("code") == "name" and not i.get("resolved") for i in issues))
        # 天端が不明で外した部材は、読取確認で天端を入れれば入る（その部材自身の計算の失敗ではない・W4 の (3)）
        return (not row["is_locked"] and row["type"] != "STR"
                and (str(row["id"]) not in broken or skipped_for_unknown_top(row)) and not unnamed
                and all(i.get("resolution_kind") == "typed_input"
                        or (i.get("code") in SETTLED_IN_REVIEW and row["source_drawing_id"] and row["source_page"])
                        for i in issues))

    own.sort(key=lambda row: (float(row.get("elevation") or 0), str(row.get("floor_name")), str(row["id"])))
    in_review = [row for row in own if fixable_in_review(row)]
    first = (in_review or own)[0]
    return {"excluded": len(excluded), "provisional": len(provisional), "to_fix": len(own),
            "elsewhere": len(own) - len(in_review),
            "names": sorted({str(row["name"]) for row in own if row.get("name")})[:5],
            # 図面との対応が未解決の部材は、同じ階の全部と、別の階で接する部材・柱の下端の決めに効く時の柱を小計から外す
            # （寸法の無い部材は、その部材だけが外れる。値だけが割れている部材は、接する部材だけ・
            # quantity_validation.evidence_quantity_errors と holds_whole_floor）
            "blocks_floor": any(holds_whole_floor(row, statuses[str(row["id"])]) for row in in_review),
            "target": "review" if in_review else "member", "member_id": str(first["id"]),
            "floor_id": str(first["floor_id"]) if first.get("floor_id") else None, "floor_name": first.get("floor_name")}


def _watch_record(watch: dict | None) -> dict | None:
    if not watch:
        return None
    keep = ("key", "kind", "title", "low_m2", "high_m2", "state", "chosen", "resolved", "condition")
    return {"version": watch.get("version"), "totals": watch.get("totals"), "thresholds": watch.get("thresholds"),
            "error": watch.get("error"), "failed_watches": watch.get("failed_watches") or [],
            "suspicions": [{key: row.get(key) for key in keep} for row in watch.get("suspicions") or []]}


async def project_calculation_scope(db, project, *, coverage: dict | None = None, watch: dict | None = None) -> dict:
    """呼出元で組織のアクセスを確認済みの案件だけを読む。保存値は更新しない。
    coverage・watch は同じ要求の中で作った頁の確かめ・見張りの結果（渡さなければここで作る）"""
    rows = [dict(row) for row in
            (await db.execute(_MEMBERS, {"pid": str(project.id),
                                         **geometry_option_params(project.settings)})).mappings().all()]
    from src.services.member_evidence_review import attach_evidence_source_contexts
    await attach_evidence_source_contexts(db, rows, project.id)
    if coverage is None:
        from src.services.drawing_coverage_review import project_drawing_coverage
        coverage = await project_drawing_coverage(db, project)
    if watch is None:
        from src.services.watches.service import run_watches
        watch = await run_watches(db, project)
    return build_scope_review(project, rows, coverage=coverage, watch=watch)
