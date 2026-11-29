"""AI応答の受け入れ検証ゲート（2026-07-30 import-trust WS-B）

背景（実測）:
- AIは「読めなかった」と言わず、空の答え（通り芯なし・寸法0.0）を成功として返す
- 旧実装は検証なしで受け入れ、replace の DELETE を通過してから内部エラーで落ちるか、
  矛盾したまま「AI解析完了」と表示していた（沈黙の3段: AI→システム→表示）

原則:
- ゲートは **DBに一切書く前**（スナップショット・DELETE・INSERT より前）に呼ぶ。
  却下＝顧客データ完全無傷、をパイプライン構造で保証する
- ハード却下は「明確な破綻」に限定し、判断が割れるものは要確認/警告で受理する
  （防御で業務を止めない。feedback_function_over_guards）
- 文言は error_codes に集約（コードで会話し、表示は日本語）
"""
from __future__ import annotations

from copy import deepcopy
import json
import logging
import math
from dataclasses import dataclass, field

from src.config import settings
from src.services.field_reading_evidence import member_field_readings
from src.core.error_codes import user_message

logger = logging.getLogger(__name__)

# 通り芯を参照して配置される部材型（_resolve_beam_geometry の対象と同一）。
# 正典は import_pipeline_service 側に置き、取込がスキップする部材とゲートが数える
# 部材がズレないようにする（相互参照になるため関数内 import で受け取る）
def _grid_ref_types() -> tuple[str, ...]:
    from src.services.import_pipeline_service import GRID_REF_TYPES as _t
    return _t


@dataclass
class GateFinding:
    code: str          # error_codes.py のコード
    severity: str      # "reject" | "review" | "warning"
    message: str       # 日本語（error_codes で組立済み）
    detail: dict | None = None

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity,
                "message": self.message, "detail": self.detail}


@dataclass
class GateResult:
    verdict: str                       # "ACCEPT" | "ACCEPT_WITH_WARNINGS" | "NEEDS_REVIEW" | "REJECT"
    findings: list[GateFinding] = field(default_factory=list)
    members_data: list[dict] = field(default_factory=list)  # 重複除去等クレンジング後


class ExtractionValidationService:

    @staticmethod
    def normalize_input_evidence(member: dict) -> dict:
        """読取候補を数量入力へ昇格させず、表示可能な有限・有限長の根拠にする。"""
        original = member.get("input_evidence")
        raw = original if isinstance(original, dict) else {}
        unresolved = []
        if original is not None and not isinstance(original, dict):
            unresolved.append("input_evidence.malformed")

        def label(value, limit=4096):
            return value.strip()[:limit] or None if isinstance(value, str) else None

        def number(value):
            if value is None or isinstance(value, bool):
                return None
            try:
                result = float(value)
            except (TypeError, ValueError, OverflowError):
                return None
            return result if math.isfinite(result) else None

        raw_unresolved = raw.get("unresolved_fields")
        if isinstance(raw_unresolved, list):
            if len(raw_unresolved) > 32 or any(isinstance(item, str) and len(item.strip()) > 100 for item in raw_unresolved):
                unresolved.append("unresolved_fields.truncated")
            if any(not isinstance(item, str) or not item.strip() for item in raw_unresolved):
                unresolved.append("unresolved_fields.malformed")
            unresolved.extend(text for item in raw_unresolved[:32]
                              if (text := label(item, 100)))
        elif raw_unresolved is not None:
            unresolved.append("unresolved_fields.malformed")
            if isinstance(raw_unresolved, str) and label(raw_unresolved, 100):
                unresolved.append(label(raw_unresolved, 100))
        candidates = []
        raw_candidates = raw.get("dimension_candidates")
        if raw_candidates is not None and not isinstance(raw_candidates, list):
            unresolved.append("dimension_candidates.malformed")
        if isinstance(raw_candidates, list):
            if len(raw_candidates) > 8:
                unresolved.append("dimension_candidates.truncated")
            for item in raw_candidates[:8]:
                if not isinstance(item, dict):
                    unresolved.append("dimension_candidates.malformed")
                    continue
                candidate = {"basis": item.get("basis") if item.get("basis") in
                             ("design", "shop", "unknown") else "unknown"}
                candidate.update({key: number(item.get(key)) for key in ("width", "depth", "height")})
                if number(item.get("top_m")) is not None:
                    candidate["top_m"] = number(item.get("top_m"))
                if label(item.get("source_text")):
                    candidate["source_text"] = label(item["source_text"])
                candidates.append(candidate)
        if not candidates:
            candidates = [{"basis": "unknown", **{
                key: number(member.get(key)) for key in ("width", "depth", "height")}}]
        basis_variants = {}
        for candidate in candidates:
            basis_variants.setdefault(candidate["basis"], set()).add(
                tuple(candidate.get(k) for k in ("width", "depth", "height", "top_m")))
        if any(len(variants) > 1 for variants in basis_variants.values()):
            unresolved.append("dimensions.same_basis_conflict")
        variants = {(c["width"], c["depth"], c["height"]) for c in candidates}
        if any(c["basis"] == "unknown" for c in candidates) or len(variants) > 1:
            unresolved.append("dimensions.basis")
        for key in ("width", "depth", "height"):
            if not number(member.get(key)):
                unresolved.append(key)

        source_level = raw.get("level")
        source_level = source_level if isinstance(source_level, dict) else {}
        level = {
            "reference": source_level.get("reference") if source_level.get("reference") in
                         ("top", "bottom", "center", "unknown") else "unknown",
            "value_m": number(source_level.get("value_m")) if source_level else number(member.get("pos_z")),
            "datum": source_level.get("datum") if source_level.get("datum") in
                     ("floor", "global", "unknown") else "unknown",
        }
        for key in ("reference", "datum"):
            if level[key] == "unknown":
                unresolved.append(f"level.{key}")
        if level["value_m"] is None:
            unresolved.append("level.value_m")
        elif level["datum"] == "global":
            unresolved.append("level.floor_conversion")

        raw_placement = raw.get("placement")
        raw_placement = raw_placement if isinstance(raw_placement, dict) else {}
        placement = {key: label(raw_placement.get(key, member.get(key)), 100) for key in
                     ("grid_x", "grid_y", "grid_location", "from_grid", "to_grid", "direction")}
        placement.update({key: number(raw_placement.get(key)) for key in ("offset_x_m", "offset_y_m")})
        placement["source_text"] = label(raw_placement.get("source_text"))
        variable = raw.get("variable_height")
        if isinstance(variable, dict):
            variable = {"source_text": label(variable.get("source_text")),
                        "min_m": number(variable.get("min_m")), "max_m": number(variable.get("max_m")),
                        "segments": [{key: number(segment.get(key)) for key in
                                      ("start_m", "end_m", "start_height_m", "end_height_m",
                                       "start_top_m", "end_top_m")}
                                     for segment in (variable.get("segments") or [])[:32]
                                     if isinstance(segment, dict)]
                        if isinstance(variable.get("segments"), list) else []}
            unresolved.append("variable_height")
        else:
            if variable is not None:
                variable = {"source_text": label(variable), "min_m": None, "max_m": None, "segments": []}
                unresolved.append("variable_height")
        field_readings, field_issues = member_field_readings(member)
        unresolved.extend(field_issues)
        return {"version": 1, "raw_input_evidence": deepcopy(original),
                "field_readings": field_readings,
                "source_text": label(raw.get("source_text")),
                "dimension_candidates": candidates, "level": level, "placement": placement,
                "variable_height": variable, "unresolved_fields": list(dict.fromkeys(unresolved))}

    @staticmethod
    def validate_numeric_input(extraction_result: dict) -> GateResult | None:
        """単位契約に沿う数値だけを受理し、不正値を既定寸法へ変換しない。"""
        invalid: list[str] = []

        def check(value, path: str, *, minimum=None, maximum=None, positive=False, integer=False):
            if value is None:
                return  # nullable は符号表・階高で後段が解決する既存契約。
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                invalid.append(path)
                return
            if (isinstance(value, bool) or not math.isfinite(number)
                    or (minimum is not None and number < minimum)
                    or (maximum is not None and number > maximum)
                    or (positive and number <= 0)
                    or (integer and not number.is_integer())):
                invalid.append(path)

        dims = extraction_result.get("building_dimensions") or {}
        for key in ("width", "depth"):
            check(dims.get(key), f"building_dimensions.{key}", minimum=0)
        for axis in ("x", "y"):
            for index, spacing in enumerate(dims.get(f"grid_spacings_{axis}") or []):
                check(spacing, f"grid_spacings_{axis}[{index}]", positive=True)
            for index, grid in enumerate(dims.get(f"grid_labels_{axis}") or []):
                if isinstance(grid, dict):
                    check(grid.get("position"), f"grid_labels_{axis}[{index}].position")
        for index, member in enumerate(extraction_result.get("members") or []):
            for key in ("width", "depth", "height", "length_m"):
                check(member.get(key), f"members[{index}].{key}", minimum=0)
            for key in ("relative_x", "relative_y", "pos_z"):
                check(member.get(key), f"members[{index}].{key}")
            check(member.get("confidence"), f"members[{index}].confidence", minimum=0, maximum=1)
            properties = member.get("properties") or {}
            if isinstance(properties, dict):
                if properties.get("on_ground") is not None and type(properties["on_ground"]) is not bool:
                    invalid.append(f"members[{index}].properties.on_ground")
                for key in ("count", "step_count"):
                    check(properties.get(key), f"members[{index}].properties.{key}",
                          positive=True, integer=True)
                for key in ("pitch_mm", "riser", "tread"):
                    check(properties.get(key), f"members[{index}].properties.{key}", positive=True)
            evidence = member.get("input_evidence")
            if isinstance(evidence, dict):
                prefix = f"members[{index}].input_evidence"
                level = evidence.get("level")
                if isinstance(level, dict):
                    check(level.get("value_m"), f"{prefix}.level.value_m")
                placement = evidence.get("placement")
                if isinstance(placement, dict):
                    for key in ("offset_x_m", "offset_y_m"):
                        check(placement.get(key), f"{prefix}.placement.{key}")
                candidates = evidence.get("dimension_candidates")
                if isinstance(candidates, list):
                    for candidate_index, candidate in enumerate(candidates):
                        if isinstance(candidate, dict):
                            check(candidate.get("top_m"),
                                  f"{prefix}.dimension_candidates[{candidate_index}].top_m")
                            for key in ("width", "depth", "height"):
                                check(candidate.get(key), f"{prefix}.dimension_candidates[{candidate_index}].{key}", minimum=0)
                variable = evidence.get("variable_height")
                if isinstance(variable, dict):
                    for key in ("min_m", "max_m"):
                        check(variable.get(key), f"{prefix}.variable_height.{key}", minimum=0)
                    segments = variable.get("segments")
                    if isinstance(segments, list):
                        for segment_index, segment in enumerate(segments):
                            if isinstance(segment, dict):
                                for key in ("start_m", "end_m", "start_height_m", "end_height_m"):
                                    check(segment.get(key), f"{prefix}.variable_height.segments[{segment_index}].{key}", minimum=0)
        if not invalid:
            return None
        return GateResult(verdict="REJECT", findings=[GateFinding(
            code="E_INPUT_NUMBER", severity="reject",
            message=user_message("E_INPUT_NUMBER", fields="・".join(invalid[:5])),
            detail={"fields": invalid},
        )])

    # 根拠のうち「どこで読んだか」だけを表す鍵（同じ値を別の所で読んだかの比べでは見ない）
    _LOCATION_KEYS = frozenset(("x", "y", "bbox_2d", "bbox", "local_bbox_2d", "tile_id", "item_index",
                                "tile_sources", "field_reading_index", "bbox_coordinate_space",
                                "duplicate_labels"))
    _QUANTITY_FIELDS = ("width", "depth", "height", "length_m", "properties",
                        "from_grid", "to_grid", "grid_x", "grid_y", "direction")

    @staticmethod
    def _value_leaves(value, key=None, out=None) -> set:
        """根拠の中の値（読んだ数値・文字・高さの基準など）の集まり。位置の鍵と入れ子の深さは見ない"""
        out = set() if out is None else out
        if isinstance(value, dict):
            for name, item in value.items():
                if name not in ExtractionValidationService._LOCATION_KEYS:
                    ExtractionValidationService._value_leaves(item, name, out)
        elif isinstance(value, (list, tuple)):
            for item in value:
                ExtractionValidationService._value_leaves(item, key, out)
        elif value is not None:
            out.add((key, json.dumps(value, ensure_ascii=False, sort_keys=True)))
        return out

    @staticmethod
    def _same_range_other_label(kept: dict, other: dict) -> bool:
        """同じ範囲を、同じ符号の別の文字から読んだだけか（2026-11-29・判断表 ER-SLB-07）。

        床板は梁等の内法の範囲で 1 枚に拾う（基準 第4編第1章第2節(4)）。1 つの区画に同じ符号が何か所も書かれ、
        AI が文字ごとに同じ範囲を答えると、同じ部材が文字の数だけできる。範囲（頁の上の枠）・寸法・読んだ値が
        すべて同じで、両方の文字がその範囲の中にある時だけ同じ部材とみる。文字が範囲の外にある・値が 1 つでも違う・
        文字の位置か範囲の無い読みは、今までどおり食い違いとして残す。
        """
        # 床板だけ（柱・基礎は、近くの同じ符号の 2 本に AI が同じ枠を答えると 1 本が消えるので、食い違いのまま確かめる）
        if kept.get("type") != "SLB" or other.get("type") != "SLB":
            return False
        box = kept.get("bbox_2d")
        if not isinstance(box, (list, tuple)) or len(box) != 4 or list(other.get("bbox_2d") or []) != list(box):
            return False
        if any(kept.get(name) != other.get(name) for name in ExtractionValidationService._QUANTITY_FIELDS):
            return False
        evidences = [e for e in (kept.get("input_evidence"), other.get("input_evidence")) if isinstance(e, dict)]
        if len(evidences) != 2:
            return False
        labels = [e.get("label") for e in evidences]
        try:
            x0, y0, x1, y1 = (float(v) for v in box)
            for label in labels:
                if not isinstance(label, dict) or not label.get("text"):
                    return False
                x, y = float(label["x"]), float(label["y"])
                if not (math.isfinite(x) and math.isfinite(y) and x0 <= x <= x1 and y0 <= y <= y1):
                    return False
        except (KeyError, TypeError, ValueError):
            return False
        leaves = ExtractionValidationService._value_leaves
        return leaves(evidences[0]) == leaves(evidences[1])

    @staticmethod
    def _member_position_key(member: dict) -> tuple | None:
        """位置不明を原点と同一視せず、高さ・通り芯・向きを部材同定へ含める。"""
        coordinates = []
        for key in ("relative_x", "relative_y", "pos_z"):
            value = member.get(key)
            if value is None and key != "pos_z":
                return None
            if value is None:
                coordinates.append(None)
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                return None
            if isinstance(value, bool) or not math.isfinite(number):
                return None
            coordinates.append(number)
        return (
            member.get("type"), member.get("name"), *coordinates,
            *(member.get(key) for key in
              ("direction", "from_grid", "to_grid", "grid_x", "grid_y", "grid_location")),
        )

    @staticmethod
    def validate(
        extraction_result: dict,
        x_coords: list[float],
        y_coords: list[float],
        x_map: dict[str, float] | None = None,
        y_map: dict[str, float] | None = None,
    ) -> GateResult:
        """AI抽出結果を受け入れ可能か判定する（純粋関数・DBに触らない）

        x_map/y_map: 通り芯ラベル×座標の対応表（WS-D）。ある場合は完全一致で
        参照を判定し、無い場合はレガシー添字解決で判定する（取込側と同一規則）
        """
        numeric_error = ExtractionValidationService.validate_numeric_input(extraction_result)
        if numeric_error is not None:
            return numeric_error
        findings: list[GateFinding] = []
        members = list(extraction_result.get("members") or [])
        dims = extraction_result.get("building_dimensions") or {}

        # --- ページ種別の自己申告（WS-D でプロンプトに追加。存在する場合のみ判定） ---
        page_type = extraction_result.get("page_type")
        if page_type and page_type not in ("FLOOR_PLAN", "PLAN"):
            findings.append(GateFinding(
                code="E_PAGE_NOT_PLAN", severity="reject",
                message=user_message("E_PAGE_NOT_PLAN", page_type=page_type),
                detail={"page_type": page_type,
                        "reason": extraction_result.get("page_type_reason")},
            ))

        # --- 部材0件 ---
        if not members:
            findings.append(GateFinding(
                code="E_NO_MEMBERS", severity="reject",
                message=user_message("E_NO_MEMBERS"),
            ))

        # --- 建物寸法 ---
        width = dims.get("width")
        depth = dims.get("depth")
        if members and (not width or not depth or float(width) <= 0 or float(depth) <= 0):
            findings.append(GateFinding(
                code="E_DIM_ZERO", severity="reject",
                message=user_message("E_DIM_ZERO"),
                detail={"width": width, "depth": depth},
            ))

        # --- 通り芯と参照整合 ---
        grids_present = (len(x_coords) > 1 or len(y_coords) > 1
                         or bool(x_map) or bool(y_map))
        ref_beams = [m for m in members
                     if m.get("type") in _grid_ref_types()
                     and (m.get("from_grid") or m.get("to_grid"))]
        if not grids_present:
            if ref_beams:
                # 梁が通り芯を参照するのに通り芯が読めていない＝配置が決められない
                findings.append(GateFinding(
                    code="E_GRID_NONE", severity="reject",
                    message=user_message("E_GRID_NONE"),
                    detail={"referencing_beams": [m.get("name") for m in ref_beams]},
                ))
            elif members:
                findings.append(GateFinding(
                    code="W_GRID_NONE", severity="warning",
                    message=user_message("W_GRID_NONE"),
                ))
        elif ref_beams:
            unresolved = ExtractionValidationService._unresolved_grid_refs(
                ref_beams, x_coords, y_coords, x_map, y_map)
            # 率は「参照が1つでも解決できない部材」の割合（分子・分母とも部材単位。
            # ラベル数で数えると from/to 両方不明の梁が2重計上され率が1を超え得る）
            unresolved_members = {name for name, _ in unresolved}
            ratio = len(unresolved_members) / len(ref_beams)
            if ratio > settings.IMPORT_GRID_UNRESOLVED_RATIO:
                labels = sorted({lbl for _, lbl in unresolved})
                findings.append(GateFinding(
                    code="E_GRID_RANGE", severity="reject",
                    message=user_message("E_GRID_RANGE", labels="・".join(labels)),
                    detail={"unresolved": [{"member": n, "label": l} for n, l in unresolved],
                            "ratio": round(ratio, 3)},
                ))
            elif unresolved_members:
                findings.append(GateFinding(
                    code="W_GRID_REF_PARTIAL", severity="review",
                    message=user_message("W_GRID_REF_PARTIAL", count=len(unresolved_members)),
                    detail={"unresolved": [{"member": n, "label": l} for n, l in unresolved]},
                ))

        # --- 柱0本（伏図で柱ゼロは拾い漏れの兆候。壁式構造もあるため却下はしない） ---
        if members and not any(m.get("type") == "COL" for m in members):
            findings.append(GateFinding(
                code="W_NO_COLUMNS", severity="review",
                message=user_message("W_NO_COLUMNS"),
            ))

        # --- 同一部材・同一数量入力だけを重複除去する ---
        cleaned: list[dict] = []
        seen: dict[tuple, dict[str, dict]] = {}
        dropped: list[str] = []
        conflicts: list[str] = []
        for m in members:
            key = ExtractionValidationService._member_position_key(m)
            signature = json.dumps(
                {field: m.get(field) for field in ("width", "depth", "height", "length_m", "properties", "input_evidence",
                                                        "from_grid", "to_grid", "grid_x", "grid_y", "direction")},
                sort_keys=True, ensure_ascii=False,
            )
            candidates = seen.setdefault(key, {}) if key is not None else {}
            if signature in candidates:
                dropped.append(str(m.get("name")))
                continue
            # 同じ範囲を同じ符号の別の文字から読んだだけの物（根拠の文字の位置だけが違う）は 1 つにまとめ、
            # 文字は残す（2026-11-29・判断表 ER-SLB-07）
            same = next((c for c in candidates.values()
                         if ExtractionValidationService._same_range_other_label(c, m)), None)
            if same is not None:
                same["input_evidence"].setdefault("duplicate_labels", []).append(
                    dict(m["input_evidence"]["label"]))
                candidates[signature] = same     # 同じ中身の読みがまた来たら、ただの重複として落とす（文字を 2 回残さない）
                dropped.append(str(m.get("name")))
                continue
            if candidates:
                conflicts.append(str(m.get("name")))
                for candidate in [*candidates.values(), m]:
                    confidence = candidate.get("confidence")
                    candidate["confidence"] = min(
                        float(confidence) if confidence is not None else 0.5, 0.5)
                    candidate["_input_review_reason"] = (
                        "同じ位置・符号で寸法や個数の異なる候補があります。図面と照合してください"
                    )
                    evidence = ExtractionValidationService.normalize_input_evidence(candidate)
                    evidence["unresolved_fields"] = list(dict.fromkeys([
                        *evidence["unresolved_fields"], "member.duplicate_conflict",
                    ]))
                    candidate["input_evidence"] = evidence
            candidates[signature] = m
            cleaned.append(m)
        if dropped:
            findings.append(GateFinding(
                code="W_DUP_MEMBER", severity="warning",
                message=user_message("W_DUP_MEMBER", count=len(dropped), names="・".join(dropped)),
                detail={"dropped": dropped},
            ))
        if conflicts:
            findings.append(GateFinding(
                code="W_DUP_MEMBER_CONFLICT", severity="review",
                message=user_message("W_DUP_MEMBER_CONFLICT", count=len(conflicts)),
                detail={"members": conflicts},
            ))

        unexpanded = []
        for member in cleaned:
            properties = member.get("properties") or {}
            count = properties.get("count") if isinstance(properties, dict) else None
            if count is not None and float(count) > 1:
                unexpanded.append(str(member.get("name")))
                reason = (
                    "本数が個別部材へ未展開のため、自動数量に本数は反映されていません。"
                    "図面に基づく個別位置の入力・展開が必要です"
                )
                member["_input_review_reason"] = "。".join(
                    filter(None, [member.get("_input_review_reason"), reason]))
                confidence = member.get("confidence")
                member["confidence"] = min(float(confidence) if confidence is not None else 0.5, 0.5)
        if unexpanded:
            findings.append(GateFinding(
                code="W_MEMBER_COUNT_UNEXPANDED", severity="review",
                message=user_message("W_MEMBER_COUNT_UNEXPANDED", count=len(unexpanded)),
                detail={"members": unexpanded},
            ))

        unknown_positions = []
        for member in cleaned:
            # 通り芯によるスパン計算だけではアンカー基準のXY位置は確定しない。
            # タイルの通り芯配置等で解決済みなら、この時点で両相対座標がある。
            if member.get("is_anchor") is True:
                continue
            missing = [key for key in ("relative_x", "relative_y")
                       if member.get(key) is None]
            if not missing:
                continue
            unknown_positions.append({"member": member.get("name"), "fields": missing})
            reason = "位置の読み取りが未確定です。原点の仮表示を配置の根拠にせず、図面で位置を確認してください"
            member["_input_review_reason"] = "。".join(
                filter(None, [member.get("_input_review_reason"), reason]))
            confidence = member.get("confidence")
            member["confidence"] = min(float(confidence) if confidence is not None else 0.5, 0.5)
        if unknown_positions:
            findings.append(GateFinding(
                code="W_MEMBER_POSITION_UNKNOWN", severity="review",
                message=user_message("W_MEMBER_POSITION_UNKNOWN", count=len(unknown_positions)),
                detail={"members": unknown_positions},
            ))

        # --- モデルフォールバックの伝搬（WS-A: pro 不可で flash 解析した事実を人間に届ける） ---
        if extraction_result.get("model_fallback"):
            findings.append(GateFinding(
                code="W_MODEL_FALLBACK", severity="warning",
                message=user_message("W_MODEL_FALLBACK"),
                detail={"model_used": extraction_result.get("model_used")},
            ))

        # --- 判定 ---
        if any(f.severity == "reject" for f in findings):
            verdict = "REJECT"
        elif any(f.severity == "review" for f in findings):
            verdict = "NEEDS_REVIEW"
        elif findings:
            verdict = "ACCEPT_WITH_WARNINGS"
        else:
            verdict = "ACCEPT"

        return GateResult(verdict=verdict, findings=findings, members_data=cleaned)

    @staticmethod
    def _unresolved_grid_refs(
        ref_beams: list[dict],
        x_coords: list[float],
        y_coords: list[float],
        x_map: dict[str, float] | None = None,
        y_map: dict[str, float] | None = None,
    ) -> list[tuple[str, str]]:
        """解決できない通り芯参照 (部材名, ラベル) を列挙する。

        判定は _resolve_beam_geometry と同一規則（同じ部材が取込側で
        スキップされるものだけを数える）。import_pipeline_service とは
        相互参照になるため関数内 import（モジュール循環の回避）
        """
        from src.services.import_pipeline_service import ImportPipelineService

        unresolved: list[tuple[str, str]] = []
        for m in ref_beams:
            direction = m.get("direction")
            if direction == "X":
                coords, grid_map = x_coords, x_map
            elif direction == "Y":
                coords, grid_map = y_coords, y_map
            else:
                # 方向不明は配置不能＝未解決として数える
                unresolved.append((str(m.get("name")), str(m.get("from_grid") or m.get("to_grid"))))
                continue
            for label in (m.get("from_grid"), m.get("to_grid")):
                if not label:
                    continue
                pos = ImportPipelineService._resolve_grid_position(label, grid_map, coords)
                if pos is None:
                    unresolved.append((str(m.get("name")), str(label)))
        return unresolved
