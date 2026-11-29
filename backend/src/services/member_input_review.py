"""AI候補と人の確認を分離する。原読取は不変、確認は採用入力に結び付ける。"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math

from src.services.member_evidence_review import (
    RESOLUTIONS_KEY, REVISION_KEY, build_evidence_review, reject_evidence_property_write,
)
from src.services.value_contract import VALUE_CONTRACT_KEY
from src.services.base_slab_defaults import BASE_SLAB_DEFAULT_KEY
from src.services.member_input_requirements import DIMENSION_LABELS_JA, missing_required_dimensions, required_dimension_fields

INPUT_FIELDS = (
    "id", "floor_id", "name", "type", "width", "depth", "height", "pos_x", "pos_y", "pos_z",
    "grid_id_x", "grid_id_y", "offset_x", "offset_y", "offset_z",
    "formwork_type", "location_type", "bottom_face_policy",
    "source_drawing_id", "source_page", "source_bbox",
)
_NUMERIC_FIELDS = {"width", "depth", "height", "pos_x", "pos_y", "pos_z", "offset_x", "offset_y", "offset_z"}
# 見張りの答え（床の候補）で作った部材の印。何の答えで作ったかを残し、「梁と床板の上下」の見張りが作った床板を
# 二重に聞かないために使う。サーバーだけが付ける（画面からは書けない・消せない。複製した部材にも引き継がない）
WATCH_FILL_KEY = "watch_fill"


# DXF は高さも標高も持たない。底面を階基準に置く取込の規約を、高さが入った時に中心へ換算する印
DXF_Z_BOTTOM_AT_FLOOR = "bottom_at_floor"


def value(member, key, default=None):
    return member.get(key, default) if hasattr(member, "get") else getattr(member, key, default)


def _dict(raw):
    return raw if isinstance(raw, dict) else {}


def requires_input_review(member) -> bool:
    return bool(value(member, "ai_extracted") or value(member, "source_drawing_id")
                or _dict(value(member, "properties")).get("input_review"))


def input_fingerprint(member) -> str:
    data = {}
    for key in INPUT_FIELDS:
        raw = value(member, key)
        if key in _NUMERIC_FIELDS and raw is not None:
            raw = float(raw)
        data[key] = getattr(raw, "value", raw)
    data["properties"] = {k: v for k, v in _dict(value(member, "properties")).items()
                          if k not in ("input_confirmation", "human_modified", RESOLUTIONS_KEY)}
    review = _dict(data["properties"].get("input_review"))
    if review:
        data["properties"]["input_review"] = {k: v for k, v in review.items()
                                                 if k not in ("dimensions_checked", "position_checked")}
    data["evidence"] = value(member, "ai_extracted")
    data["source_context"] = value(member, "_evidence_source_context")
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
        default=str, separators=(",", ":")).encode()).hexdigest()


def _legacy_manual_confirmation_matches(member, confirmation) -> bool:
    """Only source-free manual v1 proofs have a complete old evidence baseline."""
    if (confirmation.get("version") != 1 or value(member, "ai_extracted")
            or value(member, "source_drawing_id")
            or _dict(value(member, "properties")).get(RESOLUTIONS_KEY)):
        return False
    data = {}
    for key in INPUT_FIELDS:
        if key in ("id", "floor_id"):
            continue
        raw = value(member, key)
        if key in _NUMERIC_FIELDS and raw is not None:
            raw = float(raw)
        data[key] = getattr(raw, "value", raw)
    data["properties"] = {k: v for k, v in _dict(value(member, "properties")).items()
                          if k not in ("input_confirmation", "human_modified")}
    data["evidence"] = None
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
        default=str, separators=(",", ":")).encode()).hexdigest()
    return confirmation.get("fingerprint") == fingerprint


def review_center_z(review: dict, height) -> float | None:
    """FL相対の天端/下端を中心へ換算。0mは有効、未入力は換算しない。"""
    raw = review.get("level_value_m")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return None
    if review.get("level_datum") != "floor":
        return None
    reference = review.get("level_reference")
    if reference == "center":
        return float(raw)
    if (reference not in ("top", "bottom") or isinstance(height, bool)
            or not isinstance(height, (int, float)) or not math.isfinite(height) or height <= 0):
        return None
    return float(raw) + (-1 if reference == "top" else 1) * float(height) / 2


def follow_dxf_floor_z(member, explicit_z: bool) -> None:
    """DXF 取込の部材の中心高さを、人が入れた高さへ追従させる。

    人が Z を直接入れたら印を下ろし、以後は動かさない。高さが未入力へ戻れば中心も 0 へ戻す。
    """
    properties = _dict(value(member, "properties"))
    info = _dict(properties.get("dxf_import"))
    if info.get("z_basis") != DXF_Z_BOTTOM_AT_FLOOR:
        return
    if explicit_z:
        member.properties = {**properties, "dxf_import": {k: v for k, v in info.items() if k != "z_basis"}}
        return
    height = value(member, "height")
    valid = height is not None and math.isfinite(float(height)) and float(height) > 0
    member.pos_z = member.offset_z = float(height) / 2 if valid else 0.0


def contract_unknowns(member) -> list[dict]:
    """取込の時に保存した値の契約（properties.value_contract）のうち、計算に使えない「不明」の値（2026-11-28・優先表 順 0 の ③）。

    計算の入口（estimation_service・calculation_service・quantity_read_service・積算準備）は、どれもこの関数を
    build_input_status から読む。不明の値は、その値が取込の時のまま（人が直していない）の時だけ数える。
    次の 3 つの理由は、ここで数えない（決めた範囲は decided.md 2026-11-28 第 133 回・第 138 回）:
      「値はあるが出どころが無い」… 値は図面の部材の枠から来ている。根拠の枠は読取のハーネスの段 2 で付ける
      「読めないまま 0 で置いている」… 人が 0 を答えにした操作の記録を見る value_sources.placed_zero_tops が外す
      「値が入っていない」… 寸法の不足（missing_required_dimensions）が、その部材だけを外す（階を止めない今の決まり）
    人が数量を固定した部材（手動・承認の凍結）は数えない（人の答え）。人が原図と照合して確定すると解ける。ただし今の値が
    契約の型・範囲に合わない時（problem）は、確定では解けない（入力確認の課題にして、値を直すまで確定させない）。
    """
    if value(member, "is_locked") or value(member, "is_locked_by_approval"):
        return []
    from src.services.import_value_contract import stored_contract
    from src.services.value_contract import value_problem
    from src.services.value_sources import FIELD_LABELS, FIELDS, UNKNOWN_REASONS, _number, _same, top_of

    elsewhere = {UNKNOWN_REASONS[key] for key in ("no_evidence", "placed_zero", "empty")}
    properties = _dict(value(member, "properties"))
    found = []
    for field in FIELDS:
        contract = stored_contract(properties, field)
        if contract is None or contract.known:
            continue
        reasons = [reason for reason in contract.reasons if reason not in elsewhere]
        if not reasons:
            continue
        row = {"pos_z": value(member, "pos_z"), "height": value(member, "height")}
        now = top_of(row) if field == "level" else _number(value(member, field))
        # 取込の時の値は、不明にした時に候補の先頭へ残る（値の無い不明は、今も値が無ければ同じ）
        imported = contract.candidates[0].value if contract.candidates else None
        if imported is None:
            same = now is None or (field != "level" and now <= 0)
        else:
            same = _number(imported) is not None and now is not None and _same(now, imported)
        if same:
            # 今の値が契約の型・範囲に合わない時は、確定でなく値を直す（入力確認の課題にする・build_input_status）
            problem = value_problem(field, "m", now) if now is not None else None
            found.append({"field": field, "label": FIELD_LABELS[field], "reasons": reasons, "problem": problem})
    return found


def build_input_status(member, quantity_basis=None) -> dict:
    properties = _dict(value(member, "properties"))
    review = _dict(properties.get("input_review"))
    kind = str(getattr(value(member, "type"), "value", value(member, "type")))
    missing = missing_required_dimensions(kind, value(member, "width"), value(member, "depth"),
                                           value(member, "height"), properties)
    issues = [f"{DIMENSION_LABELS_JA.get(field, field)}が未入力または正の有限数ではありません" for field in missing]
    required = requires_input_review(member)
    if required:
        if review.get("basis") not in ("design", "shop", "custom"):
            issues.append("構造寸法・施工寸法・個別条件のどれを採用するか選択してください")
        elif quantity_basis and review["basis"] not in (quantity_basis, "custom"):
            issues.append("採用寸法の区分が案件の拾い基準と異なります。個別条件なら根拠を記録してください")
        if not isinstance(review.get("note"), str) or not review["note"].strip():
            issues.append("採用寸法の根拠（原図の注記や参照資料）を記入してください")
        if review.get("dimensions_checked") is not True:
            issues.append("寸法と部材種別を原図と照合してください")
        if review.get("position_checked") is not True:
            issues.append("配置・偏心・高さ基準を原図と照合してください")
        center = review_center_z(review, value(member, "height"))
        if center is None:
            issues.append("高さの基準（天端・下端・中心）と階基準の標高を入力してください")
        elif value(member, "pos_z") is None or abs(float(value(member, "pos_z")) - center) > 1e-9:
            issues.append("採用標高と保存済みの中心高さが一致しません。保存して再確認してください")
        evidence = _dict(_dict(value(member, "ai_extracted")).get("input_evidence"))
        if evidence.get("variable_height") and not str(review.get("shape_note") or "").strip():
            issues.append("可変断面です。部材を分割するか、採用形状と別途検算の根拠を記録してください")
    fingerprint = input_fingerprint(member)
    evidence_review = build_evidence_review(member, fingerprint)
    issues.extend(issue["message"] for issue in evidence_review["issues"] if not issue["resolved"])
    confirmation = _dict(properties.get("input_confirmation"))
    confirmed = bool(value(member, "is_confirmed"))
    if required:
        confirmed = confirmed and (confirmation.get("fingerprint") == fingerprint
                                   or _legacy_manual_confirmation_matches(member, confirmation))
        if quantity_basis:
            confirmed = confirmed and confirmation.get("quantity_basis") == quantity_basis
    # 取込の値の契約で「不明」の値（人が値を直すか、原図と照合して確定すると解ける・優先表 順 0 の ③）
    unknown_values = contract_unknowns(member)
    issues.extend(f"{item['label']}の値が使えません（{item['problem']}）。読取確認で値を直してください"
                  for item in unknown_values if item["problem"])
    value_blocking = bool(unknown_values) and not (required and confirmed and not any(i["problem"] for i in unknown_values))
    confirmed = bool(confirmed and not issues)
    return {"required_fields": list(required_dimension_fields(kind, properties)),
            "missing_fields": missing, "issues": issues, "confirmation_required": required,
            "can_confirm": not issues, "is_confirmed": confirmed,
            # 画面が入力確認の時に expected_input_fingerprint として送り返す
            "input_fingerprint": fingerprint, "evidence_review": evidence_review,
            "quantity_blocking": evidence_review["quantity_blocking"],
            # 値の契約の不明（quantity_validation.evidence_quantity_errors が、その部材と依存する部材を外す）
            "value_unknowns": unknown_values, "value_blocking": value_blocking}


def confirm_input(member, user_id, quantity_basis) -> None:
    """呼出元でアクセス権を確認し、変更と同一トランザクションで監査記録する。"""
    from fastapi import HTTPException
    state = build_input_status(member, quantity_basis)
    if not state["can_confirm"]:
        raise HTTPException(status_code=422, detail="入力を確認できません: " + " / ".join(state["issues"]))
    member.properties = {**_dict(value(member, "properties")), "human_modified": True,
                         "input_confirmation": {"version": 2, "fingerprint": input_fingerprint(member),
                             "quantity_basis": quantity_basis, "user_id": str(user_id),
                             "confirmed_at": datetime.now(timezone.utc).isoformat()}}
    member.is_confirmed = True
    # 人が立てた別の業務上の注意は消さない。
    if value(member, "review_source") != "human":
        member.needs_review = False
        member.review_reason = None


def human_properties(incoming, saved=None) -> dict:
    """確認印はクライアントから作成・改ざんできない。編集保護とは別の情報。"""
    reject_evidence_property_write(incoming, saved)
    result = dict(_dict(incoming))
    for key in (RESOLUTIONS_KEY, REVISION_KEY, WATCH_FILL_KEY, VALUE_CONTRACT_KEY, BASE_SLAB_DEFAULT_KEY):
        result.pop(key, None)
        if key in _dict(saved):
            result[key] = saved[key]
    result.pop("input_confirmation", None)
    if _dict(saved).get("input_confirmation"):
        result["input_confirmation"] = saved["input_confirmation"]
    result["human_modified"] = True
    return result
