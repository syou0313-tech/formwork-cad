
import asyncio
import hashlib
import logging
import math
import re
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from typing import Any, Dict
from uuid import UUID

from PIL import Image

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.db.models import Anchor, Floor, Member
from src.services.ai_vision_service import AIVisionService
from src.services.reading_contract import reading_observation
from src.services.calculation_staleness import mark_stale, refresh_stale_time
from src.services.coordinate_resolver_service import CoordinateResolverService
from src.services.drawing_preprocess_service import (
    DrawingPreprocessService, MAX_PDF_TILED_LONG_SIDE,
)
from src.services.formwork_classification_service import FormworkClassificationService
from src.services.image_tiling_service import DEFAULT_MAX_TILES
from src.services.import_sources import ImportSource, keep_protected
from src.services.import_value_contract import with_import_contract
from src.services.import_reading_adoption import (
    adopt_basis_candidate,
    anchor_grid_position,
    apply_span_from_length,
    center_from_adopted_top,
    placement_offsets,
    relative_from_grid,
    unplaced_mark,
    split_variable_members,
)
from src.services.jww_preprocess_service import (
    MAX_JWW_LONG_SIDE,
    MAX_JWW_RENDER_ENTITIES,
)
from src.services.operation_log_service import build_entry, log_operations
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.services.value_contract import VALUE_CONTRACT_KEY

logger = logging.getLogger(__name__)

_POST_COMMIT_WARNING = (
    "部材の取込データは保存済みです。同じ図面を再取込しないでください。"
    "再計算を実行するか、必要なら取込前スナップショットから復元してください"
)


def _f_or_none(value):
    """監査ログ（JSONB）へ入れる数値。Decimal/None を素の float/None にする"""
    return None if value is None else float(value)

# 通り芯を参照して長さ・位置が決まる部材型（正典）。
# 受け入れゲート（extraction_validation_service）も同じ定義を使い、
# 「取込側でスキップされる部材」と「ゲートが数える部材」を必ず一致させる。
# 2026-07-31: 壁を追加（従来は梁系のみで、壁の長さは AI の引き算任せだった）
GRID_REF_TYPES = ("GIR", "BEM", "FGB", "WAL")


def _num(value, default: float) -> float:
    """Gemini応答の数値フィールドを安全にfloat化する。

    response_schema で nullable 宣言したフィールドは「キーが存在して値が null」が
    正常応答のため、m.get(key, default) では防げず float(None) で取込全体が死ぬ。
    """
    if value is None:
        return float(default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


_TILE_QUANTITY_FIELDS = frozenset({
    "width", "depth", "height", "length_m", "pos_z",
    "properties.count", "properties.step_count", "properties.pitch_mm",
    "properties.riser", "properties.tread", "relative_x", "relative_y",
})
_TILE_LOCATOR_FIELDS = frozenset({
    "grid_x", "grid_y", "grid_location", "direction",
})
_TILE_CONFLICT_FIELDS = (
    _TILE_QUANTITY_FIELDS | _TILE_LOCATOR_FIELDS | {"endpoints", "properties.on_ground"}
)
# 数量の値の範囲。図形の数の上限（MAX_JWW_RENDER_ENTITIES）とは意味が違うので、2026-12-11 の引き上げ前の値で固定する
_MAX_TILE_CONFLICT_QUANTITY_ABS = 1_000_000
_MAX_TILE_LOCATOR_LENGTH = 80
_MAX_TILED_OBSERVATION_COUNT = 1_000_000 * DEFAULT_MAX_TILES
_SAFE_DIAGNOSTIC_CODE = re.compile(r"^[EW]_[A-Z0-9_]{1,80}$")
_SECRET_LIKE_DIAGNOSTIC = re.compile(
    r"(?:api[\s_-]*key|access[\s_-]*token|authorization|bearer(?:\s|$)|"
    r"password|passwd|secret|AIza[0-9A-Za-z_-]{16,}|sk-[0-9A-Za-z_-]{8,})",
    re.IGNORECASE,
)
_UNSAFE_DIAGNOSTIC_VALUE = object()


def _safe_diagnostic_text(value: Any, *, max_length: int) -> str | None:
    """Return a short non-secret diagnostic label, never arbitrary AI payload."""

    if not isinstance(value, str):
        return None
    text_value = value.strip()
    if (
        not text_value
        or len(text_value) > max_length
        or _SECRET_LIKE_DIAGNOSTIC.search(text_value)
        or any(unicodedata.category(char).startswith("C") for char in text_value)
    ):
        return None
    return text_value


def _safe_diagnostic_value(field: str, value: Any) -> Any:
    """Allow only the documented value shape for each tile-conflict field."""

    if field == "properties.on_ground":
        return value if value is None or type(value) is bool else _UNSAFE_DIAGNOSTIC_VALUE
    if field in _TILE_QUANTITY_FIELDS:
        if value is None:
            return None
        if type(value) not in (int, float):
            return _UNSAFE_DIAGNOSTIC_VALUE
        if isinstance(value, float) and not math.isfinite(value):
            return _UNSAFE_DIAGNOSTIC_VALUE
        if (
            value < -_MAX_TILE_CONFLICT_QUANTITY_ABS
            or value > _MAX_TILE_CONFLICT_QUANTITY_ABS
        ):
            return _UNSAFE_DIAGNOSTIC_VALUE
        return value
    if field in _TILE_LOCATOR_FIELDS:
        text_value = _safe_diagnostic_text(
            value, max_length=_MAX_TILE_LOCATOR_LENGTH,
        )
        return text_value if text_value is not None else _UNSAFE_DIAGNOSTIC_VALUE
    if field == "endpoints":
        if not isinstance(value, list) or len(value) != 2:
            return _UNSAFE_DIAGNOSTIC_VALUE
        endpoints = [
            _safe_diagnostic_text(item, max_length=_MAX_TILE_LOCATOR_LENGTH)
            for item in value
        ]
        if any(endpoint is None for endpoint in endpoints):
            return _UNSAFE_DIAGNOSTIC_VALUE
        return endpoints
    return _UNSAFE_DIAGNOSTIC_VALUE


def _safe_bounded_int(
    value: Any,
    *,
    maximum: int,
    minimum: int = 0,
) -> int | None:
    """Validate an integer without float/string conversion of attacker-sized ints."""

    if type(value) is not int:
        return None
    if value < minimum or value > maximum:
        return None
    return value


def _safe_tile_findings(raw_findings: Any) -> list[dict[str, Any]]:
    """内部タイル実装の既知findingだけを再構成して業務結果へ渡す。"""

    if not isinstance(raw_findings, list):
        return []
    from src.core.error_codes import user_message

    safe: list[dict[str, Any]] = []
    for raw in raw_findings[:100]:
        if not isinstance(raw, dict):
            continue
        code = raw.get("code")
        severity = raw.get("severity")
        detail = raw.get("detail")
        if not isinstance(detail, dict):
            detail = {}

        if code == "W_TILE_CONFLICT" and severity == "review":
            identity = _safe_diagnostic_text(
                detail.get("identity"), max_length=240,
            )
            conflicts = detail.get("conflicts")
            if identity is None or not isinstance(conflicts, list):
                continue
            clean_conflicts: list[dict[str, Any]] = []
            for conflict in conflicts[:50]:
                if not isinstance(conflict, dict):
                    continue
                field = conflict.get("field")
                if field not in _TILE_CONFLICT_FIELDS:
                    continue
                tile_ids = [
                    tile_id for tile_id in conflict.get("tile_ids", [])[:20]
                    if _safe_bounded_int(
                        tile_id, maximum=DEFAULT_MAX_TILES - 1,
                    ) is not None
                ] if isinstance(conflict.get("tile_ids"), list) else []
                chosen_value = _safe_diagnostic_value(
                    field, conflict.get("chosen_value"),
                )
                chosen_tile_id = _safe_bounded_int(
                    conflict.get("chosen_tile_id"),
                    maximum=DEFAULT_MAX_TILES - 1,
                )
                chosen_item_index = _safe_bounded_int(
                    conflict.get("chosen_item_index"),
                    maximum=MAX_JWW_RENDER_ENTITIES - 1,
                )
                if (
                    chosen_value is _UNSAFE_DIAGNOSTIC_VALUE
                    or chosen_tile_id is None
                    or chosen_item_index is None
                ):
                    continue
                clean_choices = []
                raw_choices = conflict.get("choices")
                if isinstance(raw_choices, list):
                    for choice in raw_choices[:20]:
                        if not isinstance(choice, dict):
                            continue
                        tile_id = _safe_bounded_int(
                            choice.get("tile_id"),
                            maximum=DEFAULT_MAX_TILES - 1,
                        )
                        item_index = _safe_bounded_int(
                            choice.get("item_index"),
                            maximum=MAX_JWW_RENDER_ENTITIES - 1,
                        )
                        value = _safe_diagnostic_value(field, choice.get("value"))
                        if (
                            tile_id is None
                            or item_index is None
                            or value is _UNSAFE_DIAGNOSTIC_VALUE
                        ):
                            continue
                        clean_choices.append({
                            "tile_id": tile_id,
                            "item_index": item_index,
                            "value": value,
                        })
                if len(clean_choices) < 2:
                    continue
                clean_conflicts.append({
                    "field": field,
                    "tile_ids": tile_ids,
                    "chosen_value": chosen_value,
                    "chosen_tile_id": chosen_tile_id,
                    "chosen_item_index": chosen_item_index,
                    "choices": clean_choices,
                })
            if not clean_conflicts:
                continue
            page_tile_ids = [
                tile_id for tile_id in detail.get("tile_ids", [])[:20]
                if _safe_bounded_int(
                    tile_id, maximum=DEFAULT_MAX_TILES - 1,
                ) is not None
            ] if isinstance(detail.get("tile_ids"), list) else []
            fields = "・".join(item["field"] for item in clean_conflicts)
            safe.append({
                "code": code,
                "severity": "review",
                "message": user_message(code, identity=identity, fields=fields),
                "detail": {
                    "identity": identity,
                    "tile_ids": page_tile_ids,
                    "conflicts": clean_conflicts,
                },
            })
        elif code == "E_TILE_INCOMPLETE" and severity == "reject":
            tile_id = detail.get("tile_id")
            if not isinstance(tile_id, int) or isinstance(tile_id, bool) or tile_id < 0:
                continue
            source_code = detail.get("source_error_code")
            if not isinstance(source_code, str) or not _SAFE_DIAGNOSTIC_CODE.fullmatch(
                source_code
            ):
                source_code = "E_INTERNAL"
            safe.append({
                "code": code,
                "severity": "reject",
                "message": user_message(code, tile_id=tile_id),
                "detail": {
                    "tile_id": tile_id,
                    "row": detail.get("row") if isinstance(detail.get("row"), int) else None,
                    "col": detail.get("col") if isinstance(detail.get("col"), int) else None,
                    "source_error_code": source_code,
                },
            })
        elif code == "E_TILE_CONTEXT_CONFLICT" and severity == "reject":
            reason = detail.get("reason")
            safe.append({
                "code": code,
                "severity": "reject",
                "message": user_message(code),
                "detail": {
                    "reason": reason
                    if isinstance(reason, str)
                    and re.fullmatch(r"[a-z0-9_:-]{1,100}", reason)
                    else "context_validation_failed"
                },
            })
    return safe


def _jww_read_adjusted_warning(preprocess_meta: Any) -> dict[str, Any] | None:
    """JWW を読む時に補正・許容したことを、取込の警告（要確認）にする。

    ブロック定義の時刻を直して読んだ数と、文字化けを許した画層名の欄を、前処理の meta から拾う。
    meta に入れるだけでは人に届かないので、取込の警告として残す（2026-12-11 点検の指摘）。
    """
    if not isinstance(preprocess_meta, dict) or preprocess_meta.get("source") != "jww":
        return None
    corrections = preprocess_meta.get("block_time_corrections")
    if not isinstance(corrections, int) or isinstance(corrections, bool) or corrections < 0:
        corrections = 0
    fields = preprocess_meta.get("tolerated_decode_fields")
    if not isinstance(fields, list) or not all(isinstance(f, str) for f in fields):
        fields = []
    if not corrections and not fields:
        return None
    from src.core.error_codes import user_message
    parts = []
    if corrections:
        parts.append(f"ブロック定義の時刻の形を {corrections} 件直した")
    if fields:
        parts.append(f"文字化けした画層名 {len(fields)} 件をそのまま使った")
    return {
        "code": "W_JWW_READ_ADJUSTED", "severity": "review",
        "message": user_message("W_JWW_READ_ADJUSTED", details="・".join(parts)),
        "detail": {"block_time_corrections": corrections, "tolerated_decode_fields": list(fields)},
    }


def _safe_tiled_import(
    raw_summary: Any,
    preprocess_meta: dict[str, Any],
) -> dict[str, Any]:
    summary: dict[str, Any] = {"enabled": True}
    max_page_side = (
        MAX_PDF_TILED_LONG_SIDE
        if isinstance(preprocess_meta, dict) and preprocess_meta.get("source") == "pdf" else MAX_JWW_LONG_SIDE
    )
    if isinstance(raw_summary, dict):
        count_limits = {
            "tile_count": DEFAULT_MAX_TILES,
            "raw_observation_count": _MAX_TILED_OBSERVATION_COUNT,
            "duplicate_count": _MAX_TILED_OBSERVATION_COUNT,
            "conflict_count": _MAX_TILED_OBSERVATION_COUNT,
        }
        for key, maximum in count_limits.items():
            value = _safe_bounded_int(raw_summary.get(key), maximum=maximum)
            if value is not None:
                summary[key] = value
        page_size = raw_summary.get("page_size")
        if isinstance(page_size, dict):
            width = _safe_bounded_int(
                page_size.get("width_px"), maximum=max_page_side, minimum=1,
            )
            height = _safe_bounded_int(
                page_size.get("height_px"), maximum=max_page_side, minimum=1,
            )
            if width is not None and height is not None:
                summary["page_size"] = {"width_px": width, "height_px": height}
    if isinstance(preprocess_meta, dict):
        preprocess_limits = {
            "render_long_side": (1, max_page_side),
            "entity_count": (0, MAX_JWW_RENDER_ENTITIES),
        }
        for key, (minimum, maximum) in preprocess_limits.items():
            value = _safe_bounded_int(
                preprocess_meta.get(key), minimum=minimum, maximum=maximum,
            )
            if value is not None:
                summary[key] = value
    return summary


class ImportPipelineService:
    """
    Import Pipeline — アンカーベース座標系対応

    処理フロー:
    1. AI抽出（図面 → アンカー基準の部材リスト + 建物寸法）
    2. Anchorテーブルに建物寸法を記録
    3. 部材をDBに登録（pickup_order・relative_x/y付き）
    3b. 梁のgrid情報から座標・スパンを解決
    4. 座標解決（アンカー(0,0)基準で絶対座標を算出）
    5. 検証（建物寸法とBounding Boxの整合性チェック）
    6. 積算実行
    """

    @staticmethod
    def _build_grid_coords(building_dims: dict) -> tuple[list[float], list[float]]:
        """grid_spacings から累積座標リストを構築

        `or []` が必須: response_schema で nullable 宣言済みのキーは
        「キーが存在して値が null」が正常応答のため .get(key, []) では防げず、
        None のイテレートで取込全体が死ぬ（2026-07-30 実測・_num と同型のバグ）
        """
        x_spacings = building_dims.get("grid_spacings_x") or []
        y_spacings = building_dims.get("grid_spacings_y") or []

        x_coords = [0.0]
        for s in x_spacings:
            x_coords.append(x_coords[-1] + float(s))

        y_coords = [0.0]
        for s in y_spacings:
            y_coords.append(y_coords[-1] + float(s))

        return x_coords, y_coords

    @staticmethod
    def _resolve_grid_index(grid_label: str, grid_count: int) -> int | None:
        """通り芯ラベル → インデックス。

        対応形式: 丸数字(①-⑳)・数字・単独アルファベット・
        実図面標準の X1/Y1 形式（全角・区切り記号つき含む。2026-07-28 追加。
        旧実装は X1 形式を解決できず梁スパン計算が無言でスキップされていた）
        """
        if not grid_label:
            return None

        # 丸数字 ①-⑳（NFKC 正規化で数字になる前に原文で判定）
        circled = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
        if grid_label in circled:
            return circled.index(grid_label)

        # 全角（Ｘ１ 等）→ 半角へ正規化
        label = unicodedata.normalize("NFKC", str(grid_label)).strip().upper()

        # X1 / Y1 形式（軸接頭辞 + 番号。X-1 / X 1 の区切りも許容）
        m = re.fullmatch(r"[XY]\s*[-‐－]?\s*(\d+)", label)
        if m:
            return int(m.group(1)) - 1

        # 数字 (1, 2, ...)
        if label.isdigit():
            return int(label) - 1

        # アルファベット (A, B, C, ...)
        if len(label) == 1 and label.isalpha():
            return ord(label) - ord('A')

        return None

    @staticmethod
    def _build_grid_maps(
        building_dims: dict,
        conflicts: list[dict] | None = None,
    ) -> tuple[dict[str, float] | None, dict[str, float] | None]:
        """grid_labels_x/y（ラベル×座標の対応表・WS-D）→ {正規化ラベル: 座標} 辞書。

        表が無い（旧プロンプトの応答・mock）場合は None ＝レガシー添字解決へフォールバック。
        正規化は符号表と同じ規則（NFKC・大文字化・空白/ハイフン除去）で、
        「Ｘ３」「X-3」「X 3」を全て「X3」に寄せる

        conflicts: 同一正規化ラベルに**異なる座標**が来た事実の収集先（2026-08-06）。
        従来は後勝ちで黙って上書きし、「X1=0.00」と「X1=0.20」の併存が
        どちらかの座標のまま数量確定していた。解決動作（後勝ち）は変えず、
        検出だけを取込警告へ流す（どちらが図面の正かは人しか決められない）。
        """
        from src.services.member_schedule_service import normalize_symbol

        def build(axis: str, labels) -> dict[str, float] | None:
            if not labels:
                return None
            result: dict[str, float] = {}
            for item in labels:
                if not isinstance(item, dict):
                    continue
                label = normalize_symbol(str(item.get("label") or ""))
                pos = item.get("position")
                if not label or pos is None:
                    continue
                try:
                    value = float(pos)
                except (TypeError, ValueError):
                    continue
                if (conflicts is not None and label in result
                        and abs(result[label] - value) > 1e-9):
                    conflicts.append({
                        "axis": axis, "label": label,
                        "dropped": result[label], "kept": value,
                    })
                result[label] = value
            return result or None

        return (build("X", building_dims.get("grid_labels_x")),
                build("Y", building_dims.get("grid_labels_y")))

    @staticmethod
    def _resolve_grid_position(
        grid_label: str, grid_map: dict[str, float] | None, coords: list[float],
    ) -> float | None:
        """通り芯ラベル → 座標(m)。

        - ラベル表（grid_map）がある場合: **完全一致のみ**。表に無いラベルは None
          （添字への暗黙フォールバックは「X5=5番目」バグの再導入になるため行わない）
        - ラベル表が無い場合: レガシー添字解決（丸数字・数字・アルファベット・X1形式）
        """
        from src.services.member_schedule_service import normalize_symbol

        if grid_map is not None:
            return grid_map.get(normalize_symbol(str(grid_label)))
        idx = ImportPipelineService._resolve_grid_index(grid_label, len(coords))
        if idx is None or idx >= len(coords):
            return None
        return coords[idx]

    # 高さが「階高」で決まる立上り部材（伏図には高さが描かれない）
    VERTICAL_TYPES = ("COL", "WAL", "PAR", "HRW", "RWL")

    @staticmethod
    async def _resolve_floor_height(db: AsyncSession, floor_id: UUID) -> float | None:
        """当該階の階高（＝直上階の登録高さとの差）。導けなければ None。

        伏図に柱・壁の高さは描かれていないため、AI は height を返せない
        （プロンプト STEP3 にも柱の height 指示は無い）。唯一根拠のある値は
        階の登録高さ（Floor.elevation）の差なので、それがあれば使う。
        """
        floor = (await db.execute(
            select(Floor).where(Floor.id == floor_id)
        )).scalar_one_or_none()
        if floor is None:
            return None

        rows = (await db.execute(
            select(Floor.elevation).where(Floor.project_id == floor.project_id)
        )).scalars().all()
        above = [e for e in rows if e is not None and e > (floor.elevation or 0.0)]
        if not above:
            return None   # 最上階／単一階＝上が無いので階高を決められない
        height = min(above) - (floor.elevation or 0.0)
        return height if height > 0 else None

    @staticmethod
    def _resolve_member_height(m: dict, floor_height: float | None) -> tuple[float, bool]:
        """部材の高さと「要レビューにすべきか」を返す。

        未読値を数量へ変える3m補完を行わない。0は未入力であり確定寸法ではない。
        """
        evidence = m.get("input_evidence") or {}
        if isinstance(evidence, dict) and isinstance(evidence.get("variable_height"), dict):
            m["_height_source"] = "variable_unresolved"
            return 0.0, True
        declared = _num(m.get("height"), 0.0)
        if declared > 0:
            return declared, False

        if m.get("type") in ImportPipelineService.VERTICAL_TYPES and floor_height:
            m["_height_source"] = "floor_elevation"
            return floor_height, True

        m["_height_source"] = "missing"
        return 0.0, True

    @staticmethod
    def _fit_pedestals(members: list) -> int:
        """台の柱（properties.column_role＝pedestal・読取が図から計って足した物）の高さと中心の高さを、同じ頁で取り付く
        基礎梁の一番高い天端〜一番低い下端にする（pedestal_extent・ER-DRW-39）。天端の決まらない梁は使わない。

        取り付く基礎梁が無い台は高さを 0（未入力）にし、要確認の理由に書く（階の高さの既定のまま基礎柱を数えない）。
        登録前の部材（ORM）を書き換え、値の契約を作り直す。戻り値は高さを決めた台の数。"""
        from src.services.pedestal_fills import PEDESTAL_ROLE, PEDESTAL_RULE, pedestal_extent

        pedestals = [m for m in members if m.type == "COL" and (m.properties or {}).get("column_role") == PEDESTAL_ROLE]
        if not pedestals:
            return 0
        beams = []
        for m in members:
            extracted = m.ai_extracted if isinstance(m.ai_extracted, dict) else {}
            if m.type != "FGB" or not m.height or extracted.get("level_source") in (None, "unresolved"):
                continue
            w, d, h = float(m.width or 0), float(m.depth or 0), float(m.height)
            x, y, z = float(m.pos_x or 0), float(m.pos_y or 0), float(m.pos_z or 0)
            beams.append((x - w / 2, x + w / 2, y - d / 2, y + d / 2, z - h / 2, z + h / 2))
        fitted = 0
        for m in pedestals:
            w, d = float(m.width or 0), float(m.depth or 0)
            x, y = float(m.pos_x or 0), float(m.pos_y or 0)
            extent = pedestal_extent((x - w / 2, x + w / 2, y - d / 2, y + d / 2), beams)
            extracted = dict(m.ai_extracted or {})
            evidence = dict(extracted.get("input_evidence") or {})
            pedestal = dict(evidence.get("pedestal") or {})
            derived = dict(extracted.get("derived") or {})
            if extent is None or extent[0] - extent[1] <= 0.001:
                m.height = 0.0
                pedestal["extent"] = "no_foundation_beam"
                extracted["height_source"] = "missing"
                m.review_reason = ((m.review_reason or "") + "。台に取り付く基礎梁（天端の決まった物）が無く、"
                                   "台の高さを決められません")[:255]
            else:
                top, bottom = extent
                m.height, m.pos_z = round(top - bottom, 6), round((top + bottom) / 2, 6)
                pedestal.update({"extent": "foundation_beams", "top_m": round(top, 4), "bottom_m": round(bottom, 4)})
                extracted.update({"height_source": "pedestal_beams", "level_source": "pedestal_beams"})
                fitted += 1
            pedestal["rule"] = PEDESTAL_RULE
            derived.update({"height": m.height, "pos_z": m.pos_z})
            evidence["pedestal"] = pedestal
            extracted.update({"input_evidence": evidence, "derived": derived})
            m.ai_extracted = extracted
            m.properties = with_import_contract(m)
        return fitted

    @staticmethod
    def _resolve_member_level(evidence: dict, height: float) -> tuple[float, str]:
        """意味の分かるFL相対値だけを中心Zへ写す。未知の0を原図の0と混同しない。"""
        level = evidence.get("level") or {}
        reference, value = level.get("reference"), level.get("value_m")
        if (level.get("datum") != "floor" or value is None
                or reference not in ("top", "bottom", "center")
                or evidence.get("variable_height") is not None):
            return 0.0, "unresolved"
        candidates = evidence.get("dimension_candidates") or []
        heights = {c.get("height") for c in candidates if isinstance(c, dict) and c.get("height") is not None}
        if reference != "center" and (
            height <= 0 or len(heights) > 1
            or any(not math.isclose(value, height, rel_tol=0, abs_tol=1e-9) for value in heights)
        ):
            return 0.0, "unresolved"
        center = value - height / 2 if reference == "top" else value + height / 2 if reference == "bottom" else value
        if not math.isfinite(center):
            return 0.0, "unresolved"
        return float(center), f"floor_{reference}"

    @staticmethod
    async def _plan_label_reading(db: AsyncSession, project_id: UUID, words: list[dict[str, Any]],
                                  floor_id: UUID | None = None, fallback: bool = False,
                                  no_box_words: list[dict[str, Any]] | None = None):
        """符号の一覧を使う読取を選ぶか。選ばない時は None。

        選ぶ時は {"labels": 符号の候補, "stats": 件数の内訳, "column_marks": 柱の符号の図から取り出した
        「通り芯の交点 → 柱の符号」（無ければ None）, "steel_symbols": 符号表で鉄骨になっている符号,
        "plan_notes": 伏図の注記の決まり, "floor_name": 取り込む階の名前,
        "work_zone": 人が 1 つ選んだ拾う工区の決めごと（無ければ None＝全部を読む）}
        """
        from src.db.models import MemberSchedule
        from src.services.label_anchored_extraction_service import (
            LabelAnchoredExtractionService, schedule_types_by_symbol,
        )
        from src.services.drawing_text_reading import plan_notes
        from src.services.member_schedule_service import STEEL_TYPE
        rows = (await db.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project_id)
        )).scalars().all()
        schedule_types = schedule_types_by_symbol(rows)
        # 位置の枠の無い語は候補にならず、符号の形の物だけ件数が stats に残る（no_box_words・C0 (3)）
        labels, stats = LabelAnchoredExtractionService.candidate_labels(words + list(no_box_words or []),
                                                                        schedule_types)
        if not LabelAnchoredExtractionService.applicable(labels, fallback=fallback):
            return None
        project_settings = (await db.execute(
            text("SELECT settings FROM projects WHERE id = :pid"), {"pid": str(project_id)})).scalar()
        marks = ((project_settings or {}).get("column_marks") or {}).get("marks")
        floor_name = (await db.execute(
            text("SELECT name FROM floors WHERE id = :fid"), {"fid": str(floor_id)})).scalar() if floor_id else None
        # 人が拾う工区を 1 つ選んだ案件は、境の向こうの次の通り芯より先の符号を AI に聞かない（板 T-K0 の (4)・ER-SRC-28）
        from src.services.work_zones import load_read_spec
        return {"labels": labels, "stats": stats, "column_marks": marks if isinstance(marks, dict) else None,
                "steel_symbols": {symbol for symbol, types in schedule_types.items() if types <= {STEEL_TYPE}},
                "plan_notes": plan_notes(words), "floor_name": floor_name,
                "work_zone": await load_read_spec(db, project_id)}

    @staticmethod
    def _reanchor(members_data: list[dict[str, Any]]) -> bool:
        """位置の基準の柱（アンカー）が一覧から外れた時に、残った柱から基準を選び直す。

        部材の位置は「基準の柱からの距離」で持っている。基準の柱だけが消えると、どの部材も位置が解決されず、
        原点に重なったまま積算に進む（2026-11-11 実測: 柱 72 本が鉄骨として外れ、282 部材の位置が壊れた）。
        選び方は読取と同じ（南側の一番右の柱）。全部材の距離を、新しい基準からの距離に直す。
        基準にできる柱（位置の分かる柱）が残っていなければ False。
        """
        if any(m.get("is_anchor") for m in members_data):
            return True
        candidates = [m for m in members_data if m.get("type") == "COL"
                      and isinstance(m.get("relative_x"), (int, float)) and isinstance(m.get("relative_y"), (int, float))]
        if not candidates:
            return False
        anchor = min(candidates, key=lambda m: (round(float(m["relative_y"]), 3), -float(m["relative_x"])))
        shift_x, shift_y = float(anchor["relative_x"]), float(anchor["relative_y"])
        for m in members_data:
            if isinstance(m.get("relative_x"), (int, float)):
                m["relative_x"] = round(float(m["relative_x"]) - shift_x, 6)
            if isinstance(m.get("relative_y"), (int, float)):
                m["relative_y"] = round(float(m["relative_y"]) - shift_y, 6)
        anchor["is_anchor"] = True
        return True

    @staticmethod
    def _label_reading_warnings(reading: dict[str, Any]) -> list[dict[str, Any]]:
        """符号の一覧を使う読取で、人が確かめる必要のあること（部材にしなかった符号・仮に入れた値）"""
        from src.core.error_codes import user_message
        found: list[dict[str, Any]] = []

        def add(code: str, severity: str, detail: dict[str, Any], **params: Any) -> None:
            found.append({"code": code, "severity": severity,
                          "message": user_message(code, **params), "detail": detail})

        if reading.get("unplaced"):
            symbols = reading.get("unplaced_symbols") or []
            add("W_LABEL_READING_UNPLACED", "review",
                {"count": reading["unplaced"], "symbols": symbols,
                 # 置けなかった符号の文字の位置（頁に対する割合）と、位置が文字と合わずに外した件数
                 "labels": reading.get("unplaced_labels") or [],
                 "position_mismatch": int(reading.get("position_mismatch") or 0)},
                count=reading["unplaced"], names="・".join(symbols[:10]))
        skipped = reading.get("not_member_in_schedule") or []
        if skipped:
            names = sorted({item["symbol"] for item in skipped})
            # 件数は切り詰める前の数（記録の位置の一覧は 100 件まで・C0 (3)）
            count = max(len(skipped), int(reading.get("not_member_in_schedule_count") or 0))
            add("W_LABEL_READING_NOT_MEMBER", "review", {"count": count, "symbols": names, "labels": skipped},
                count=count, names="・".join(names[:10]))
        if reading.get("default_levels"):
            add("W_LABEL_READING_DEFAULT_LEVELS", "review",
                {"count": reading["default_levels"], "from_notes": int(reading.get("beam_tops_from_notes") or 0),
                 "special": int(reading.get("beam_tops_special") or 0)},
                count=reading["default_levels"])
        unknown = reading.get("symbols_not_in_schedule") or []
        if unknown:
            count = max(len(unknown), int(reading.get("symbols_not_in_schedule_count") or 0))
            add("W_LABEL_READING_UNKNOWN_SYMBOLS", "review", {"symbols": unknown, "count": count},
                count=count, names="・".join(unknown[:10]))
        from_plan = reading.get("sections_from_plan_reading")
        if from_plan:
            # 断面リストの頁が無く、同じ頁の従来の読取から符号ごとにそろった断面を仮に入れた（ER-DRW-45）。割れた項目は入れない
            splits = from_plan.get("splits") or []
            add("W_SECTIONS_FROM_PLAN_READING", "review", from_plan,
                members=int(from_plan.get("members") or 0),
                names="・".join((from_plan.get("symbols") or [])[:10]) or "なし",
                splits=int(from_plan.get("splits_count") or 0),
                split_names="・".join(sorted({f"{s['symbol']} の {s['field']}" for s in splits})[:10]) or "なし")
        if reading.get("estimated_spans"):
            add("W_LABEL_READING_ESTIMATED_SPANS", "review", {"count": reading["estimated_spans"]},
                count=reading["estimated_spans"])
        if reading.get("columns_without_symbol"):
            places = reading.get("columns_without_symbol_at") or []
            if reading.get("column_key_used"):
                # 柱の符号の図は読み込み済みなのに、その交点に符号が無い（柱でない物を柱と読んだか、符号の図に無い柱）
                add("W_LABEL_READING_COLUMNS_NOT_IN_KEY", "review",
                    {"count": reading["columns_without_symbol"], "grid_locations": places},
                    count=reading["columns_without_symbol"], names="・".join(places[:10]))
            else:
                add("W_LABEL_READING_COLUMN_NAMES", "review", {"count": reading["columns_without_symbol"]},
                    count=reading["columns_without_symbol"])
        if reading.get("slabs_default_symbol"):
            add("W_LABEL_READING_BAY_SLABS", "review",
                {"count": reading["slabs_default_symbol"], "symbol": reading.get("default_slab_symbol"),
                 "area_m2": reading.get("slab_area_from_bays"),
                 # 1 枚に載る小さな図の特記を当てた区画の数と、当てられなかった図（ER-DRW-40）
                 **({"figure_slab_notes": reading["figure_slab_notes"],
                     "figure_slab_unplaced": reading.get("figure_slab_unplaced") or []}
                    if reading.get("figure_slab_notes") else {})},
                count=reading["slabs_default_symbol"], symbol=reading.get("default_slab_symbol") or "?")
        if reading.get("slabs_without_symbol"):
            add("W_LABEL_READING_BAY_SLABS_UNNAMED", "review", {"count": reading["slabs_without_symbol"]},
                count=reading["slabs_without_symbol"])
        if reading.get("bay_voids"):
            texts = reading.get("bay_void_texts") or []
            add("W_LABEL_READING_BAY_VOIDS", "review",
                {"count": reading["bay_voids"], "texts": texts, "area_m2": reading.get("bay_void_area")},
                count=reading["bay_voids"], names="・".join(texts[:10]))
        if reading.get("bay_open_regions"):
            # 梁で閉じない区画は床板の候補にしない（建物の外も含む）。黙って捨てない（2026-11-12・計画の追記 9）
            add("W_LABEL_READING_BAY_OPEN", "review",
                {"count": reading["bay_open_regions"], "area_m2": reading.get("bay_open_area")},
                count=reading["bay_open_regions"], area=reading.get("bay_open_area") or 0)
        if reading.get("bay_voids_by_ai"):
            add("W_LABEL_READING_BAY_VOIDS_BY_AI", "review",
                {"count": reading["bay_voids_by_ai"], "area_m2": reading.get("bay_void_area_by_ai")},
                count=reading["bay_voids_by_ai"], area=reading.get("bay_void_area_by_ai") or 0)
        if reading.get("bay_ai_unknown"):
            add("W_LABEL_READING_BAY_UNCHECKED", "review", {"count": reading["bay_ai_unknown"]},
                count=reading["bay_ai_unknown"])
        if reading.get("region_check") == "failed":
            add("W_LABEL_READING_REGION_CHECK_FAILED", "review", {})
        if reading.get("walls_without_symbol"):
            add("W_LABEL_READING_WALLS_BY_AI", "review",
                {"count": reading["walls_without_symbol"], "symbol": reading.get("default_wall_symbol")},
                count=reading["walls_without_symbol"], symbol=reading.get("default_wall_symbol") or "未入力")
        if reading.get("bay_symbol_conflicts"):
            add("W_LABEL_READING_BAY_CONFLICT", "review", {"count": reading["bay_symbol_conflicts"]},
                count=reading["bay_symbol_conflicts"])
        if reading.get("column_name_conflicts"):
            names = reading["column_name_conflicts"]
            count = max(len(names), int(reading.get("column_name_conflict_count") or 0))
            add("W_LABEL_READING_COLUMN_NAME_CONFLICT", "review", {"count": count, "columns": names},
                count=count, names="・".join(names[:10]))
        if reading.get("columns_only_in_key"):
            places = reading.get("columns_only_in_key_at") or []
            add("W_LABEL_READING_COLUMNS_NOT_READ", "review",
                {"count": reading["columns_only_in_key"], "grid_locations": places},
                count=reading["columns_only_in_key"], names="・".join(places[:10]))
        if reading.get("column_answers_off_grid"):
            # AI が答えた柱の通り芯の名前が頁の通り芯に無く、柱にしなかった（C0 (3)・黙って捨てない）
            places = reading.get("column_answers_off_grid_at") or []
            add("W_LABEL_READING_COLUMNS_OFF_GRID", "review",
                {"count": reading["column_answers_off_grid"], "grid_locations": places},
                count=reading["column_answers_off_grid"], names="・".join(places[:10]))
        if reading.get("walls_answer_cut"):
            add("W_LABEL_READING_WALLS_CUT", "review",
                {"count": reading["walls_answer_cut"], "answered": int(reading.get("walls_answered") or 0)},
                count=reading["walls_answer_cut"], answered=int(reading.get("walls_answered") or 0))
        steel_count = int(reading.get("steel_skipped") or 0) + int(reading.get("steel_columns") or 0)
        if steel_count:
            symbols = sorted(set((reading.get("steel_symbols") or []) + (reading.get("steel_column_symbols") or [])))
            add("W_STEEL_MEMBERS_SKIPPED", "warning", {"count": steel_count, "symbols": symbols},
                count=steel_count, names="・".join(symbols[:10]))
        return found

    @staticmethod
    def _cap_text_evidence(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """AI へ渡す文字の候補の上限（2,000 語・24,000 文字）。_extract_pdf_text_evidence(full=False) と同じ切り方"""
        capped: list[dict[str, Any]] = []
        text_length = 0
        for word in words:
            capped.append(word)
            text_length += len(str(word.get("text") or ""))
            if len(capped) >= 2000 or text_length >= 24000:
                break
        return capped

    @staticmethod
    def _extract_pdf_text_evidence(data: bytes, page: int, full: bool = False,
                                   dropped: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """既存Popplerから選択頁の文字候補を得る。画像経路を壊さない任意の補助。

        full=False: AI へ渡す文字の候補（先頭から 2,000 語・24,000 文字まで。従来どおり）。
        full=True:  頁の文字をすべて返す。符号の一覧・図名・柱の符号の図は文字の全量から決めるので、途中で切ると
                    切れた先の符号が黙って消える（部材にならず、警告も出ない）。大きさの歯止めは、下の 2MB の検査。
        """
        if not DrawingPreprocessService.is_pdf(data):
            return []
        try:
            with tempfile.TemporaryDirectory(prefix="cad-pdf-text-") as directory:
                source = Path(directory) / "source.pdf"
                target = Path(directory) / "words.html"
                source.write_bytes(data)
                subprocess.run(
                    ["pdftotext", "-f", str(page), "-l", str(page), "-bbox-layout", "-enc", "UTF-8",
                     str(source), str(target)], check=True, timeout=8,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                if target.stat().st_size > 2_000_000:
                    return []
                document = ET.fromstring(target.read_bytes())
                info = subprocess.run(
                    ["pdfinfo", "-f", str(page), "-l", str(page), str(source)],
                    check=True, timeout=8, capture_output=True, text=True,
                ).stdout
                rotation = re.search(r"^Page\s+\d+\s+rot:\s+(-?\d+)", info, re.MULTILINE)
                rotated_quarter = bool(rotation) and int(rotation.group(1)) % 180 == 90
            page_node = next(node for node in document.iter() if node.tag.rsplit("}", 1)[-1] == "page")
            width, height = float(page_node.attrib["width"]), float(page_node.attrib["height"])
            if width <= 0 or height <= 0:
                return []
            # 横向きの図面を「縦置き＋回転」で持つ PDF（Distiller などの既定）は、文字の座標が
            # 回した後の向きで出るのに、page の幅と高さは回す前のまま出る。そのまま割ると、位置が
            # 縦横とも別の倍率でずれ、幅をはみ出す右側の文字は捨てられる（実図面の A3 横で実測:
            # 795 語中 145 語が欠け、通り芯の記号の位置が 0.08〜0.23 ずれた）。画像と同じ向きの枠で割る。
            if rotated_quarter:
                width, height = height, width
            words: list[dict[str, Any]] = []
            text_length = 0
            for node in page_node.iter():
                if node.tag.rsplit("}", 1)[-1] != "word":
                    continue
                value = "".join(node.itertext()).strip()[:256]
                bbox = ImportPipelineService._normalize_bbox([
                    float(node.attrib["xMin"]) / width, float(node.attrib["yMin"]) / height,
                    float(node.attrib["xMax"]) / width, float(node.attrib["yMax"]) / height,
                ])
                if value and bbox:
                    words.append({"text": value, "bbox_2d": bbox})
                    text_length += len(value)
                elif value and dropped is not None:
                    # 位置の枠が壊れて（面積 0・範囲外）使えない語。返す一覧には入れず、渡された入れ物に残す
                    # （符号の候補を作る所が、符号の形の語の件数を取込の記録に残す・C0 (3)・黙って捨てない）
                    dropped.append({"text": value})
                if not full and (len(words) >= 2000 or text_length >= 24000):
                    break
            return words
        except (OSError, ValueError, KeyError, StopIteration, ET.ParseError, subprocess.SubprocessError):
            logger.info("PDF埋込文字候補を取得できないため画像の読取を継続します")
            return []

    @staticmethod
    def _resolve_beam_geometry(
        member_data: dict,
        x_coords: list[float],
        y_coords: list[float],
        x_map: dict[str, float] | None = None,
        y_map: dict[str, float] | None = None,
    ) -> dict:
        """from_grid/to_grid から梁・壁のスパン（長さ）と中心座標を計算

        長さを AI の算術に任せず通り芯座標から機械的に決める。
        役割分担（拾うのがAI／計算するのが幾何）に沿って、AI は「どの通り芯から
        どの通り芯までか」だけを読み、長さの計算はここで行う。
        2026-07-31 に壁（WAL）も対象へ追加（従来は梁系のみで、壁の長さは AI の
        引き算任せ＝「X5=5番目」と同類の誤りが残る経路だった）。
        """
        from_grid = member_data.get("from_grid")
        to_grid = member_data.get("to_grid")
        direction = member_data.get("direction")

        if not from_grid or not to_grid:
            apply_span_from_length(member_data)
            return member_data

        if direction == "X":
            coords, grid_map = x_coords, x_map
        elif direction == "Y":
            coords, grid_map = y_coords, y_map
        else:
            # 両端ラベルがあっても方向未解決なら断面Dを梁長として採用しない。
            apply_span_from_length(member_data)
            return member_data

        from_pos = ImportPipelineService._resolve_grid_position(from_grid, grid_map, coords)
        to_pos = ImportPipelineService._resolve_grid_position(to_grid, grid_map, coords)

        if from_pos is None or to_pos is None:
            # 無言スキップにしない: ログ＋要レビュー化（寸法が図面と食い違う源になるため）。
            # 件数は受け入れゲートが同じ規則で集計し、比率超過なら取込ごと却下する
            logger.warning(
                f"通り芯ラベルを解決できずスパン計算をスキップ: "
                f"{member_data.get('name')} from={from_grid} to={to_grid} "
                f"(ラベル表{'あり' if grid_map is not None else 'なし'})")
            apply_span_from_length(member_data)
            member_data["confidence"] = min(_num(member_data.get("confidence"), 0.5), 0.5)
            return member_data

        # 通り芯座標は間隔の累積和なので、差分に浮動小数点誤差が乗る
        # （実測: 78.2 - 72.1 = 6.1000000000000085）。図面の寸法は mm 単位なので
        # μm 精度へ丸めても情報は落ちず、DB と照合画面に出る値が図面どおりになる
        span = round(abs(to_pos - from_pos), 6)
        center = round((from_pos + to_pos) / 2, 6)

        if member_data.get("type") == "WAL":
            # 壁の断面は「厚み」1値のみ（梁のような b×D ではない）。
            # _calc_wall の契約は 長さ=max(width,depth) / 厚=min(width,depth) なので、
            # 進行方向の軸へスパン、直交軸へ厚みを入れる。
            # 伏図プロンプトは「壁厚は depth」、例示データは width が厚みと割れているため、
            # 申告された2値のうち薄い方を厚みとして採る（どちらの流儀でも壊れない）
            dims = [float(v) for v in (member_data.get("width"), member_data.get("depth"))
                    if v not in (None, "") and float(v) > 0]
            thickness = min(dims) if dims else None

            if direction == "X":
                member_data["width"] = span
                member_data["depth"] = thickness
                member_data["_center_x"] = center
            else:
                member_data["depth"] = span
                member_data["width"] = thickness
                member_data["_center_y"] = center

            if not thickness:
                logger.warning(
                    f"壁厚が読めていない: {member_data.get('name')} — 要レビューへ")
                member_data["confidence"] = min(
                    _num(member_data.get("confidence"), 0.5), 0.5)
            return member_data

        # AI の申告契約（プロンプト STEP4・response_schema）:
        #   width = 梁幅 b ／ depth = 梁せい D ／ height = 梁成（= D）
        # 一方 _calc_beam / _calc_foundation_beam の契約は
        #   スパン = max(width, depth) ／ 梁幅 = min(width, depth) ／ せい = height
        # 旧実装は X 方向で width（＝b）をスパンで上書きしており、**梁幅 b が
        # どこにも残らず、min(width, depth) が「せい」を拾って底面幅に化けていた**
        # （実測: 幅0.4×せい0.7×スパン6.0 の梁が X 方向 12.6m² / Y 方向 10.8m² と
        #   向きだけで 16.7% ズレる。3Dソリッドの Y 方向厚みも同じ理由で太っていた）。
        # スパンを入れる軸の断面寸法を、もう一方の軸へ退避してから上書きする。
        section_b = member_data.get("width")    # 断面の幅 b
        section_d = member_data.get("depth")    # 断面のせい D
        height = member_data.get("height")

        if direction == "X":
            member_data["width"] = span
            member_data["depth"] = section_b    # 幅 b を退避（旧実装はここで b を捨てていた）
            member_data["_center_x"] = center
        elif direction == "Y":
            member_data["depth"] = span
            member_data["_center_y"] = center   # width は b のまま＝退避不要

        # せいは height が正典。未申告なら断面の D で補う（3.0m 既定への転落を防ぐ）
        if not height and section_d:
            member_data["height"] = section_d
            member_data["_height_source"] = "section_depth"

        # 断面寸法が読めていない梁は「黙って 0 や既定値で計算される」ことを避け、
        # 通り芯未解決と同じ扱いで要レビューへ落とす（沈黙ゼロ）
        if not section_b or not member_data.get("height"):
            logger.warning(
                f"梁の断面寸法が不足（幅={section_b} せい={member_data.get('height')}）: "
                f"{member_data.get('name')} — 要レビューへ")
            member_data["confidence"] = min(_num(member_data.get("confidence"), 0.5), 0.5)

        return member_data

    @staticmethod
    def _normalize_bbox(value) -> list | None:
        """AI の bbox_2d を [x_min, y_min, x_max, y_max]（0.0-1.0）に正規化する。

        壊れた値（要素数違い・数値でない・範囲外・面積0）は保存しない。
        枠が図面のどこかにズレて出るくらいなら「出所なし」の方が誠実
        （間違った位置に赤枠を出すと、検算する人間を逆に欺く）。
        """
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            return None
        try:
            nums = [float(v) for v in value]
        except (TypeError, ValueError):
            return None
        if any(n != n or n < -0.05 or n > 1.05 for n in nums):  # NaN・明らかな範囲外
            return None
        x0, y0, x1, y1 = nums
        # 逆転して返ってくることがあるため昇順に整える
        x0, x1 = min(x0, x1), max(x0, x1)
        y0, y1 = min(y0, y1), max(y0, y1)
        if (x1 - x0) <= 0 or (y1 - y0) <= 0:
            return None
        clamp = lambda n: max(0.0, min(1.0, n))  # noqa: E731
        return [clamp(x0), clamp(y0), clamp(x1), clamp(y1)]

    @staticmethod
    def _normalize_properties(value) -> dict | None:
        """AI の properties（部材固有の属性）を保存できる形に整える。

        Gemini の応答スキーマは全キー nullable のため、値なしのキーが null で
        並んだ dict が普通に返る。null だけの dict をそのまま保存すると
        「入力済み」に見えてしまうので、値のあるキーだけを残し、
        何も残らなければ NULL（＝未入力）にする。
        dict 以外（文字列・配列）は解釈しない＝捨てる（推測で数量に効く値を作らない）。
        """
        if not isinstance(value, dict):
            return None
        # 人の採用・編集履歴と値の契約をAI応答から偽装できないよう、この入口では受け取らない。
        cleaned = {k: v for k, v in value.items()
                   if v is not None and k not in {"human_modified", "input_review", "copied_from_floor_id", VALUE_CONTRACT_KEY}}
        return cleaned or None

    @staticmethod
    async def _assert_not_approved(db: AsyncSession, project_id: UUID, *, floor_id: UUID | None = None,
                                   drawing_id: UUID | None = None) -> None:
        """承認（確定）済みなら取込を中止する（書き込み直前の再判定）

        入口の依存（require_project_editable）はリクエスト受付時にしか効かない。
        非同期取込は数分〜1時間走るので、その間に承認されると
        **承認後に部材が増える**（新規 INSERT は MEMBER_WRITABLE_PREDICATE の対象外）。

        ConflictError（409）で上げる。承認済みプロジェクトへの書込拒否と同じ扱い。
        """
        from src.core.exceptions import ConflictError

        row = (await db.execute(
            text("""
                SELECT settings FROM projects
                WHERE id = :pid
                  AND (CAST(:floor AS uuid) IS NULL OR EXISTS (
                      SELECT 1 FROM floors WHERE id = :floor AND project_id = :pid))
                  AND (CAST(:drawing AS uuid) IS NULL OR EXISTS (
                      SELECT 1 FROM drawings WHERE id = :drawing AND project_id = :pid))
                FOR UPDATE
            """),
            {"pid": project_id, "floor": floor_id, "drawing": drawing_id},
        )).first()
        if row is None:
            raise ConflictError(message="案件・階・図面の組み合わせを確認できないため、取込を中止しました。")
        if (row.settings or {}).get("status") == "approved":
            raise ConflictError(
                message=(
                    "取込の実行中にこのプロジェクトが承認（確定）されたため、"
                    "部材を登録せずに中止しました。"
                    "承認を取り消してから取込をやり直してください"
                    "（確定した数量が黙って増えることを防ぐための制限です）"
                ),
                details={"project_id": str(project_id)},
            )

    @staticmethod
    async def run_import_pipeline(
        db: AsyncSession,
        project_id: UUID,
        image_data: bytes,
        floor_id: UUID,
        use_mock: bool = False,
        page: int = 1,
        mode: str = "replace",
        drawing_id: UUID | None = None,
        validated_page_count: int | None = None,
        progress=None,
        run_calculation: bool = True,
        enable_pdf_tiling: bool = False,
        spend=None,
        jww_regions: list[dict] | None = None,
    ) -> Dict[str, Any]:
        """アンカーベース・インポートパイプラインを実行

        page: PDF・複数ページTIFFで解析対象とするページ番号（JWWは1固定）。
              202頁級の大型ファイルでも指定ページだけを画像化する
        drawing_id: 保管済み図面から取り込んだ場合の図面ID。部材の出所として記録し、
              内訳書の数量を図面上で検算できるようにする（3-3 視覚トレーサビリティ）。
              都度アップロードの時は原本のハッシュと頁で特定する
        jww_regions: 同じ頁に複数の図がある時、今回選んだ範囲の組を一つの出所として扱う
        validated_page_count: DrawingServiceで全頁検証済みの場合の頁数。多頁処理で
              全フレーム検証を頁ごとに繰り返さず、選択頁だけを画像化する
        progress: TaskProgressReporter（WS-C）。celery 経路が渡し、各段の進捗を
              background_tasks 行へ即時反映する。None＝進捗を書かない（同期経路・テスト互換）
        run_calculation: False で最終の立体計算・積算をスキップ（WS-E の複数頁一括取込が
              全頁登録後に1回だけ計算するための分離。既定 True＝単頁経路は従来どおり）
        enable_pdf_tiling: 実験的なPDF分割読取。明示True時のみ。既定は既存単一画像方式。
              API/Celery公開前に実モデルの精度・費用と頁coverageの受入が必要。
        spend: 費用の上限の番（AISpendGuard）。一括取込は全頁で同じ番を渡す（1 回の取込の上限）。
              渡されない呼出し（単頁の同期経路など）は、ここで 1 回分の番を作る
        """
        from src.services.task_progress import NullProgressReporter, TaskInactiveError
        progress = progress or NullProgressReporter()
        logger.info(f"Starting Anchor-Based Import Pipeline for Project {project_id} (page={page})")

        # APIキーの解決: project → organization の登録キー（管理画面でDB登録）を優先。
        # Anthropic の実読取は組織キーが必須。Gemini と mock の挙動は従来どおり。
        api_key = None
        model_pro = None
        model_flash = None
        if not use_mock:
            from src.services.settings_service import SettingsService
            org_row = (await db.execute(
                text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": str(project_id)},
            )).first()
            api_key = await SettingsService.get_drawing_ai_api_key(
                db, org_row[0] if org_row else None)
            if org_row:
                model_pro, model_flash = await SettingsService.get_ai_models(db, org_row[0])

        # on_status: 429待機・モデル切替の実況を進捗へ（単頁経路・2026-08-06 S5。
        # progress は既定 NullProgressReporter＝note() も無害な no-op。
        # note を持たない独自レポーター（テスト等のダックタイピング）は None＝実況なしで通す）
        ai_service = AIVisionService(api_key=api_key, model_pro=model_pro,
                                     model_flash=model_flash,
                                     on_status=getattr(progress, "note", None))
        if not use_mock:
            from src.services.ai_spend import AISpendGuard, bind_spend
            if spend is None and org_row:
                from src.db.session import async_session_maker
                spend = AISpendGuard(async_session_maker, org_row[0], project_id=project_id)
            if spend is not None:
                spend.start_page(page)
                bind_spend(ai_service, spend)

        # 1. AI抽出
        preprocess_meta: dict[str, Any] = {}
        pdf_text_evidence: list[dict[str, Any]] = []
        pdf_words: list[dict[str, Any]] = []
        use_tiled_extraction = False
        use_label_reading = False
        if use_mock:
            logger.info("Using AI Vision Mock Data")
            extraction_result = ai_service.mock_extraction()
        else:
            # 前処理: JWW→内部描画／PDF・TIFF等→指定ページPNG／画像→実体MIME判定
            # （旧実装は PDF の生バイトを image/png として Gemini へ送り壊れていた）
            await progress.report("PREPROCESS", 5, "図面を画像化しています")
            try:
                prepare_kwargs = {
                    "page": page,
                    # 正典取込だけが大判JWWの8K描画を要求する。分類・サムネイル等の
                    # prepare_image呼出しは既定Falseのまま変わらない。
                    "enable_large_jww_tiling": True,
                }
                if enable_pdf_tiling is True:
                    prepare_kwargs["enable_pdf_tiling"] = True
                if jww_regions:
                    prepare_kwargs["jww_regions"] = jww_regions
                if validated_page_count is not None:
                    prepare_kwargs["validated_page_count"] = validated_page_count
                image_bytes, mime_type, meta = await asyncio.to_thread(
                    DrawingPreprocessService.prepare_image, image_data, **prepare_kwargs,
                )
            except ValueError as e:
                from src.core.error_codes import user_message
                return {"status": "FAILED", "step": "PREPROCESS",
                        "error": user_message("E_PREPROCESS", reason=str(e)),
                        "error_code": "E_PREPROCESS", "error_detail": str(e),
                        "data_committed": False, "calculation_completed": False,
                        "members_created": 0, "snapshot_id": None}

            logger.info(f"Calling Real AI Vision Service ({mime_type}, {meta})")
            preprocess_meta = meta if isinstance(meta, dict) else {}
            use_tiled_extraction = bool(
                (preprocess_meta.get("source") == "jww"
                 or (preprocess_meta.get("source") == "pdf" and enable_pdf_tiling is True))
                and preprocess_meta.get("use_tiled_extraction") is True
            )
            if use_tiled_extraction:
                # 循環importを避け、従来の単一画像利用者がタイル依存を読み込まずに
                # 済むよう本番分岐の中だけでロードする。
                from src.services.tiled_extraction_service import TiledExtractionService

                extraction_result = await TiledExtractionService().extract(
                    image_bytes,
                    ai_service,
                    project_id,
                    progress=progress,
                )
            else:
                # 頁の文字はすべて取り出す（符号の一覧は全量から作る）。従来の読取で AI へ渡す分だけ上限で切る
                no_box_words: list[dict[str, Any]] = []
                pdf_words = await asyncio.to_thread(
                    ImportPipelineService._extract_pdf_text_evidence, image_data, page, True, no_box_words)
                pdf_text_evidence = ImportPipelineService._cap_text_evidence(pdf_words)
                # 文字の層があり、部材の符号が多い頁は、符号の一覧を使う読取に切り替える。
                # 従来の読取（全部材を 1 回で答えさせる）は、80 部材前後で応答が上限に達する。
                label_plan = None
                if pdf_words and preprocess_meta.get("source") == "pdf":
                    label_plan = await ImportPipelineService._plan_label_reading(
                        db, project_id, pdf_words, floor_id, no_box_words=no_box_words)
                async def read_by_labels(plan: dict[str, Any]) -> dict[str, Any]:
                    from src.services.label_anchored_extraction_service import (
                        LabelAnchoredExtractionService,
                    )
                    labels, label_stats = plan["labels"], plan["stats"]
                    await progress.report(
                        "AI_EXTRACT", 12,
                        f"図面の文字から符号 {len(labels)} 個を取り出しました。AIが位置を読んでいます",
                    )
                    with Image.open(BytesIO(image_bytes)) as rendered:
                        image_size = rendered.size
                    return await LabelAnchoredExtractionService().extract(
                        image_bytes, image_size, pdf_words, labels, label_stats,
                        ai_service, project_id, progress=progress,
                        column_marks=plan["column_marks"], steel_symbols=plan["steel_symbols"],
                        plan_notes=plan["plan_notes"], floor_name=plan["floor_name"],
                        work_zone=plan.get("work_zone"))

                if label_plan is not None:
                    use_label_reading = True
                    extraction_result = await read_by_labels(label_plan)
                else:
                    await progress.report(
                        "AI_EXTRACT", 15,
                        "AIが図面を解析しています（1頁 6〜10分が目安です）",
                    )
                    extra = {"pdf_text_evidence": pdf_text_evidence} if pdf_text_evidence else {}
                    extraction_result = await ai_service.extract_anchor_layout(
                        image_bytes, project_id, mime_type=mime_type, **extra)
                    # 従来の読取が出力の上限で切れた頁（部材が多い）は、文字の層があれば符号の一覧を使う読取で読み直す。
                    # 符号表が無くても読めるが、断面は入らない（符号表に無い符号として警告に出る）
                    if (not extraction_result.get("success") and extraction_result.get("error_code") == "E_AI_TRUNCATED"
                            and pdf_words and preprocess_meta.get("source") == "pdf"):
                        retry_plan = await ImportPipelineService._plan_label_reading(
                            db, project_id, pdf_words, floor_id, fallback=True, no_box_words=no_box_words)
                        if retry_plan is not None:
                            logger.info("従来の読取が上限で切れたため、符号の一覧を使う読取で読み直す")
                            use_label_reading = True
                            extraction_result = await read_by_labels(retry_plan)
                    elif (extraction_result.get("success") and settings.LABEL_READING_WITHOUT_SCHEDULE
                            and pdf_words and preprocess_meta.get("source") == "pdf"):
                        # 断面リストの頁が無い図面（符号表にある符号が頁に 1 つも無い）でも、符号の形の文字が多い伏図は
                        # 符号の一覧を使う読取で読み直し、両端・支えをコードで決める。断面は今読んだ従来の読取から
                        # 符号ごとにそろった値だけを仮に渡す（板 T-X1 の (2)・ER-DRW-45）。読み直しが失敗したら従来の読取のまま
                        no_list_plan = await ImportPipelineService._plan_label_reading(
                            db, project_id, pdf_words, floor_id, fallback=True, no_box_words=no_box_words)
                        if no_list_plan is not None and not no_list_plan["stats"].get("in_schedule"):
                            from src.services.plan_sections import fill_sections, sections_by_symbol
                            sections, splits = sections_by_symbol(extraction_result.get("members") or [])
                            relabelled = await read_by_labels(no_list_plan)
                            if relabelled.get("success"):
                                logger.info("断面リストの無い伏図を、符号の一覧を使う読取で読み直した")
                                summary = fill_sections(relabelled.get("members") or [], sections, splits)
                                relabelled.setdefault("label_reading", {})["sections_from_plan_reading"] = summary
                                use_label_reading = True
                                extraction_result = relabelled
                            else:
                                logger.warning("断面リストの無い伏図の読み直しが失敗したため、従来の読取のまま: %s",
                                               relabelled.get("error_code"))
                                extraction_result["label_reading_without_schedule"] = {
                                    "error_code": relabelled.get("error_code"), "error": relabelled.get("error"),
                                    # 通り芯の段で止まった時の AI の答えの数（ER-DRW-48）。無い段の失敗では None
                                    "grid_answer": relabelled.get("grid_answer")}

        # 費用の上限で要求を 1 つでも止めた頁は、頁ごと失敗にする（読み直し・区画の確かめだけが止まった時も、質を落として通さない）
        stopped = spend.page_failure() if spend is not None else None
        if stopped is not None:
            extraction_result = {**extraction_result, **stopped}
        # JWW を補って読んだことは、取込の終わり方（失敗・却下・成功）に関係なく人へ届ける（2026-12-12 点検）
        jww_adjusted = _jww_read_adjusted_warning(preprocess_meta)
        from src.services.jww_selection import region_warning
        jww_adjusted_warnings = [w for w in (jww_adjusted, region_warning(preprocess_meta)) if w]
        if not extraction_result.get("success"):
            failure = {
                "status": "FAILED",
                "warnings": list(jww_adjusted_warnings),
                "step": extraction_result.get("step") or "AI_VISION",
                "error": extraction_result.get("error"),
                "error_code": extraction_result.get("error_code"),
                "error_detail": extraction_result.get("error_detail"),
                "data_committed": False,
                "calculation_completed": False,
                "members_created": 0,
                "snapshot_id": None,
            }
            if stopped is not None:
                from src.services.import_resume import stopped_import
                failure["cost_limit"] = await stopped_import(
                    db, spend, drawing_id=drawing_id, mode=mode, default_floor_id=floor_id,
                    pages=[{"page": page, "role": "FLOOR_PLAN", "floor_id": str(floor_id),
                            **({"jww_regions": jww_regions,
                                "jww_sha256": hashlib.sha256(image_data).hexdigest()} if jww_regions else {})}])
            if use_tiled_extraction:
                failure["tile_findings"] = _safe_tile_findings(
                    extraction_result.get("tile_findings")
                )
                failure["tiled_import"] = _safe_tiled_import(
                    extraction_result.get("tiled_import"), preprocess_meta,
                )
                # タイルcoreが返さない任意の詳細文字列は業務結果へ流さない。
                detail = failure.get("error_detail")
                if not (
                    isinstance(detail, str)
                    and re.fullmatch(r"[a-zA-Z0-9_:-]{1,120}", detail)
                ):
                    failure["error_detail"] = None
            return failure

        await progress.report("VALIDATE", 45, "読み取り結果を検証しています")

        tiled_import = (
            _safe_tiled_import(extraction_result.get("tiled_import"), preprocess_meta)
            if use_tiled_extraction else None
        )
        tile_findings = (
            _safe_tile_findings(extraction_result.get("tile_findings"))
            if use_tiled_extraction else []
        )
        tile_warnings = [
            finding for finding in tile_findings
            if finding["code"] == "W_TILE_CONFLICT"
            and finding["severity"] == "review"
        ]

        members_data = extraction_result.get("members") or []
        for member_data in members_data:
            member_data["_plan_read"] = {
                field: member_data.get(field) for field in
                ("width", "depth", "height", "confidence", "name", "type",
                 "relative_x", "relative_y", "pos_z", "is_anchor", "length_m",
                 "properties", "bbox_2d", "input_evidence")
            }
        building_dims = extraction_result.get("building_dimensions") or {}
        logger.info(f"AI extracted {len(members_data)} members, building: {building_dims}")

        # 1c. 受け入れ検証ゲート（WS-B・2026-07-30）
        # 位置が生命線: replace のスナップショット・DELETE・INSERT の **前**。
        # 却下＝DBに一切書かない＝顧客データ完全無傷、を構造で保証する
        from src.services.extraction_validation_service import ExtractionValidationService
        grid_label_conflicts: list[dict] = []
        gate = ExtractionValidationService.validate_numeric_input(extraction_result)
        if gate is None:
            x_coords, y_coords = ImportPipelineService._build_grid_coords(building_dims)
            x_map, y_map = ImportPipelineService._build_grid_maps(
                building_dims, conflicts=grid_label_conflicts)
            gate = ExtractionValidationService.validate(
                extraction_result, x_coords, y_coords, x_map=x_map, y_map=y_map)
        gate_verdict = gate.verdict
        if tile_warnings and gate_verdict in ("ACCEPT", "ACCEPT_WITH_WARNINGS"):
            gate_verdict = "NEEDS_REVIEW"
        if gate.verdict == "REJECT":
            reject_codes = [f.code for f in gate.findings if f.severity == "reject"]
            logger.warning(f"取込却下（VALIDATION_GATE）: {reject_codes}")
            first = next(f for f in gate.findings if f.severity == "reject")
            rejected = {
                "status": "REJECTED",
                "step": "VALIDATION_GATE",
                "error": first.message,
                "error_code": first.code,
                "errors": [f.as_dict() for f in gate.findings],
                "warnings": [*tile_warnings, *jww_adjusted_warnings],
                "data_committed": False,
                "calculation_completed": False,
                "members_created": 0,
                "snapshot_id": None,
            }
            if use_tiled_extraction:
                rejected["tiled_import"] = tiled_import
                rejected["tile_findings"] = tile_findings
            return rejected
        members_data = gate.members_data
        # Runtime-bound source context; model-supplied drawing IDs are never trusted.
        source_sha256 = hashlib.sha256(image_data).hexdigest()
        # 原図の外へ出た選択は描画時に切り詰められる。同じ画像を別の出所として増やさない。
        source = ImportSource.make(
            floor_id, drawing_id, page, source_sha256, preprocess_meta.get("jww_regions") or jww_regions)
        unlocated = 0
        for member_data in members_data:
            local_evidence = member_data.get("input_evidence")
            selection = preprocess_meta.get("jww_regions")
            if selection:
                from src.services.jww_regions import remap_field_readings, to_full_bbox
                local_bbox = ImportPipelineService._normalize_bbox(member_data.get("bbox_2d"))
                member_data["bbox_2d"] = to_full_bbox(local_bbox, preprocess_meta)
                if member_data["bbox_2d"] is None:
                    unlocated += 1
                mapped = remap_field_readings(local_evidence, preprocess_meta)
                if mapped is not None:
                    member_data["input_evidence"] = mapped
            member_data["_reading_observation"] = reading_observation(
                member_data, drawing_id=str(drawing_id) if drawing_id else None,
                page=page, content_sha256=source_sha256,
                source_format=preprocess_meta.get("source") or ("synthetic" if use_mock else "unknown"),
                extraction_mode=("tiled" if use_tiled_extraction
                                 else "label" if use_label_reading else "single"),
            )
            # 伏図を読む要求に実際に送った読取の知識の版（`reading/knowledge.py`）。代役の読取では送らないので None
            sent_knowledge = getattr(ai_service, "reading_knowledge", None)
            member_data["_reading_observation"]["knowledge"] = dict(sent_knowledge) if sent_knowledge else None
            member_data["input_evidence"] = ExtractionValidationService.normalize_input_evidence(member_data)
            if selection:
                # 元の文字・単位・タイルの控えは、画面で使う原図座標と区別して残す。
                member_data["input_evidence"]["raw_input_evidence"] = local_evidence
                member_data["_reading_observation"]["source"].update(
                    jww_regions=selection, selection_bbox_2d=local_bbox)
        # AIの確信度と人の原図確認は独立。後段の計算で成功しても確定入力にはしない。
        gate_verdict = "NEEDS_REVIEW"
        warnings: list[dict] = [
            *(f.as_dict() for f in gate.findings),
            *tile_warnings,
        ]
        if unlocated:
            warnings.append({
                "code": "W_JWW_POSITION_UNKNOWN", "severity": "review",
                "message": f"{unlocated}件の部材の位置を原図に対応付けられません。範囲と原図を照合してください。",
                "detail": {"count": unlocated},
            })
        label_reading = extraction_result.get("label_reading") if use_label_reading else None
        if label_reading:
            warnings.extend(ImportPipelineService._label_reading_warnings(label_reading))
        reread_failure = extraction_result.get("label_reading_without_schedule")
        if reread_failure:
            # 断面リストの無い伏図の読み直し（ER-DRW-45）をやめて従来の読取のままにした理由を、黙って捨てずに残す。
            # 両端・支えをコードで決める読み方が、この頁に届かなかったことを人と見張りが知る
            from src.core.error_codes import user_message as _um
            warnings.append({
                "code": "W_LABEL_REREAD_FALLBACK", "severity": "review",
                "message": _um("W_LABEL_REREAD_FALLBACK",
                               reason=reread_failure.get("error") or _um(reread_failure.get("error_code") or "E_AI_PARSE")),
                "detail": dict(reread_failure),
            })

        # 同一通り芯ラベルに異なる座標（後勝ちの黙殺上書きの検出・2026-08-06）。
        # 取込警告に載せると readiness の「直近の取込に警告」チップで自動的に人へ届く
        if grid_label_conflicts:
            from src.core.error_codes import user_message as _um
            names = "・".join(
                f"{c['axis']}軸 {c['label']}（{c['dropped']:.2f}m→{c['kept']:.2f}m）"
                for c in grid_label_conflicts[:5])
            warnings.append({
                "code": "W_GRID_LABEL_CONFLICT", "severity": "review",
                "message": _um("W_GRID_LABEL_CONFLICT", names=names),
                "detail": {"conflicts": grid_label_conflicts},
            })

        warnings.extend(jww_adjusted_warnings)

        # 1b. 符号表（断面リスト読み取り結果）で寸法を引当てる（2段階読み取りの第2段）。
        # 伏図には符号のみで断面寸法が載らないのが実図面の標準のため、
        # 事前に読み込んだ member_schedules の寸法を符号（name）で確定させる。
        # 表が空のまま取り込んだ事実は警告として恒久記録する（W_SCHEDULE_EMPTY・P10）
        from src.core.error_codes import user_message
        from src.services.member_schedule_service import MemberScheduleService
        await progress.report("SCHEDULE_MATCH", 50, "符号表と照合しています")
        snapshot_id: UUID | None = None
        data_committed = False
        new_members: list[Member] = []
        resolved_count = 0
        validation: dict[str, Any] | None = None
        audit_entries: list[dict] = []

        try:
            # 却下時はここで取ったロックを開放し、呼出元が読み込んだ階などは失効させない。
            async with db.begin_nested() as schedule_guard:
                # 符号表を読み始める前に案件をロックし、部材登録まで断面の更新と直列化する。
                await ImportPipelineService._assert_not_approved(
                    db, project_id, floor_id=floor_id, drawing_id=drawing_id)
                # 階別断面（段階2-3）: この伏図がどの階かを鍵にして引き当てる。
                # 同一符号C1でも 9F=900×900 / 2F=900×1000 と断面が違うのが実図面の標準。
                schedule_floor_scope = await MemberScheduleService.floor_scope_for_floor(db, floor_id)
                members_data, schedule_matched, schedule_rows = (
                    await MemberScheduleService.apply_to_members(
                        db, project_id, members_data, floor_scope=schedule_floor_scope,
                    )
                )
                # 符号表で鉄骨の部材になっている符号は、型枠の部材にしない（数えたうえで人へ知らせる）
                steel_members = [m for m in members_data if m.get("_schedule_status") == "steel"]
                if steel_members:
                    members_data = [m for m in members_data if m.get("_schedule_status") != "steel"]
                    steel_names = sorted({str(m.get("name") or "?") for m in steel_members})
                    warnings.append({
                        "code": "W_STEEL_MEMBERS_SKIPPED", "severity": "warning",
                        "message": user_message("W_STEEL_MEMBERS_SKIPPED", count=len(steel_members),
                                                names="・".join(steel_names[:10])),
                        "detail": {"count": len(steel_members), "symbols": steel_names},
                    })
                    # 位置の基準の柱が鉄骨として外れた時は、残った柱から選び直す。選べなければ何も書かずに却下する
                    # （基準の無いまま登録すると、部材の位置が解決されず原点に重なる）
                    if any(m.get("is_anchor") for m in steel_members) and not ImportPipelineService._reanchor(members_data):
                        logger.warning("取込却下（SCHEDULE_MATCH）: 位置の基準の柱が鉄骨で、代わりの柱が無い")
                        finding = {"code": "E_ANCHOR_IS_STEEL", "severity": "reject",
                                   "message": user_message("E_ANCHOR_IS_STEEL", names="・".join(steel_names[:10])),
                                   "detail": {"symbols": steel_names}}
                        await schedule_guard.rollback()
                        return {
                            "status": "REJECTED", "step": "SCHEDULE_MATCH",
                            "error": finding["message"], "error_code": finding["code"],
                            "errors": [finding], "warnings": warnings,
                            "data_committed": False, "calculation_completed": False,
                            "members_created": 0, "snapshot_id": None,
                        }
                type_mismatches = [m for m in members_data if m.get("_schedule_status") == "type_mismatch"]
                if type_mismatches:
                    gate_verdict = "NEEDS_REVIEW"
                    warnings.append({
                        "code": "W_SCHEDULE_TYPE_MISMATCH", "severity": "review",
                        "message": user_message("W_SCHEDULE_TYPE_MISMATCH", count=len(type_mismatches)),
                        "detail": {"count": len(type_mismatches)},
                    })
                if schedule_rows == 0 and not use_mock:
                    warnings.append({
                        "code": "W_SCHEDULE_EMPTY", "severity": "warning",
                        "message": user_message("W_SCHEDULE_EMPTY"), "detail": None,
                    })
                # 「表に符号はあるが、この階の断面も共通の断面も無い」部材。
                # 他階の断面で埋めると数量が黙って狂うため引当てず、人へ届ける（沈黙させない）
                floor_miss = [m for m in members_data
                              if m.get("_schedule_status") == "unresolved_floor"]
                if floor_miss:
                    miss_names = sorted({str(m.get("name") or "?") for m in floor_miss})
                    warnings.append({
                        "code": "W_SCHEDULE_FLOOR_MISS", "severity": "review",
                        "message": user_message(
                            "W_SCHEDULE_FLOOR_MISS",
                            floor=schedule_floor_scope or "不明",
                            count=len(floor_miss),
                            names="・".join(miss_names[:10]),
                        ),
                        "detail": {"floor_scope": schedule_floor_scope, "symbols": miss_names},
                    })

            from src.services import floor_origin_alignment, plan_vertical_members
            vertical_settings = await plan_vertical_members.project_settings(db, project_id)
            _vertical_below = plan_vertical_members.effective(vertical_settings) == plan_vertical_members.BELOW

            # 画像を渡さない従来のデモだけは、出所のない未確定の初期データを入れ替える。
            empty_demo = use_mock and not image_data and not drawing_id and not jww_regions and mode == "replace"
            previous, overlapping = await source.previous(db, project_id, empty_demo=empty_demo)
            doomed = [row for row in previous if row.writable]
            protected = len(previous) - len(doomed)
            if overlapping:
                warnings.append({
                    "code": "W_IMPORT_REGION_OVERLAP", "severity": "review",
                    "message": user_message("W_IMPORT_REGION_OVERLAP", count=overlapping),
                    "detail": {"count": overlapping},
                })

            # 追記でも同じ出所の再読なら、寸法線や部材を入れ替える前に退避する。
            if mode == "replace" or previous:
                from src.db.models import Snapshot
                from src.services.snapshot_service import SnapshotService

                snapshot_data = await SnapshotService.build_project_data(db, project_id)
                snapshot = Snapshot(
                    project_id=project_id,
                    name="自動保存 (AI取込前)",
                    description=f"AI取込（置き換え・page {page}）実行前の自動保存",
                    data=snapshot_data,
                )
                db.add(snapshot)
                await db.flush()
                snapshot_id = snapshot.id

            # 階・頁・範囲のどれかが異なる寸法線や、旧版の案件全体の寸法線を残す。
            removed_anchors = (await db.execute(text("""
                DELETE FROM anchors
                WHERE project_id = :pid AND type IN ('WIDTH', 'DEPTH')
                  AND ((floor_id = :fid AND source_key = :source)
                       OR (:demo AND floor_id IS NULL AND source_key IS NULL))
                RETURNING type, length
            """), {"pid": project_id, "fid": floor_id, "source": source.key, "demo": empty_demo})).all()
            for axis, column in (("WIDTH", "width"), ("DEPTH", "depth")):
                length = building_dims.get(column)
                if length:
                    db.add(Anchor(
                        project_id=project_id, floor_id=floor_id, source_key=source.key, type=axis,
                        is_partial=bool(source.rectangles),
                        start_x=0.0, start_y=0.0,
                        end_x=length if axis == "WIDTH" else 0.0,
                        end_y=length if axis == "DEPTH" else 0.0,
                        length=length, original_length=length, confidence=1.0,
                    ))

            # previous で書き込み可否をロック下で判定した行だけを削除する。
            if doomed:
                await db.execute(text("""
                    DELETE FROM members m USING floors f
                    WHERE m.floor_id = f.id AND f.project_id = :pid AND m.id = ANY(:ids)
                """), {"pid": project_id, "ids": [row.id for row in doomed]})
                audit_entries.extend(build_entry(
                    user_id=None, project_id=project_id, action_type="DELETE",
                    target_table="members", target_id=row.id, target_name=row.name,
                    old_value={
                        "name": row.name, "type": row.type,
                        "width": _f_or_none(row.width), "depth": _f_or_none(row.depth),
                        "height": _f_or_none(row.height), "pos_x": _f_or_none(row.pos_x),
                        "pos_y": _f_or_none(row.pos_y), "pos_z": _f_or_none(row.pos_z),
                    },
                    ai_instruction=f"図面の取込（置き換え・page {page}）による削除",
                ) for row in doomed)
                warnings.append({
                    "code": "W_IMPORT_SOURCE_REPLACED", "severity": "info",
                    "message": user_message("W_IMPORT_SOURCE_REPLACED", count=len(doomed)),
                    "detail": {"count": len(doomed)},
                })

            # 3b. grid座標テーブル（ゲート（1c）で構築済みのものを使用）
            logger.info(f"Grid coords: X={x_coords}, Y={y_coords}")
            await progress.report("REGISTER", 60, "部材を登録しています")

            # 立上り部材の高さは伏図に描かれていない（柱の高さ指示はプロンプトにも無い）。
            # 階高から導く場合も根拠付き仮値。導けない高さは未入力0のまま残す。
            floor_height = await ImportPipelineService._resolve_floor_height(db, floor_id)
            if floor_height:
                logger.info(f"階高 {floor_height:.3f} m を高さ未申告部材の既定に使用")

            # 案件の拾い基準（構造／施工）。読取の候補から寸法と天端の初期値を選ぶ
            _project_basis = (await db.execute(text(
                "SELECT quantity_basis FROM projects WHERE id = :pid"), {"pid": project_id})).scalar()

            def _x_position(label):
                return ImportPipelineService._resolve_grid_position(label, x_map, x_coords) if label else None

            def _y_position(label):
                return ImportPipelineService._resolve_grid_position(label, y_map, y_coords) if label else None

            def _grid_position(label, direction):
                return _x_position(label) if direction == "X" else _y_position(label)

            members_data = split_variable_members(members_data, _grid_position)
            _anchor_x, _anchor_y = anchor_grid_position(members_data, _x_position, _y_position)
            candidates, skipped = keep_protected(previous, members_data)
            if protected:
                warnings.append({
                    "code": "W_IMPORT_SOURCE_PROTECTED", "severity": "review",
                    "message": user_message("W_IMPORT_SOURCE_PROTECTED", count=protected, skipped=skipped),
                    "detail": {"count": protected, "skipped": skipped},
                })

            for m in candidates:
                # 「AIが読んだ寸法」は幾何処理より前に控えておく。
                # 後段はスパンを width/depth へ代入するため、処理後の値を ai_extracted に
                # 記録すると、照合モーダルが「AIはスパンを幅として読んだ」かのように
                # 人間へ見せてしまう（チェック役に渡す証拠が汚れる）。
                # 符号表引当（第1段）は AI 読み取りの一部なのでここでは確定済みでよい。
                read_dims = {
                    "width": m.get("width"),
                    "depth": m.get("depth"),
                    "height": m.get("height"),
                }

                adopt_basis_candidate(m, _project_basis)
                # 梁系(GIR/BEM/FGB)と壁(WAL)で from_grid/to_grid があれば長さ・座標を解決
                if m.get("type") in GRID_REF_TYPES:
                    if m.get("from_grid") and m.get("to_grid"):
                        m = ImportPipelineService._resolve_beam_geometry(
                            m, x_coords, y_coords, x_map=x_map, y_map=y_map)
                    else:
                        apply_span_from_length(m)
                relative_from_grid(m, _anchor_x, _anchor_y, _x_position, _y_position)
                _offset_x, _offset_y = placement_offsets(m)

                # 型枠区分（段階1-3）: 部材型から機械的に決まる部位だけを入れる。
                # ここは「新規登録する部材の初期値」であり、既存部材の区分は触らない。
                # replace は確定済み・ロック済みを削除しないので、人が直した区分は
                # 再取込でも戻らない（DELETE 条件と同じ思想）。
                # 打放（EXPOSED）は判定根拠が未確定のため一切設定しない＝既定 NORMAL。
                _location_type = FormworkClassificationService.location_type_for(
                    m.get("type"))

                _w = _num(m.get("width"), 0.0)
                _d = _num(m.get("depth"), 0.0)
                _conf = _num(m.get("confidence"), 0.5)
                _h, _h_review = ImportPipelineService._resolve_member_height(
                    m, floor_height)
                if _h_review:
                    _conf = min(_conf, 0.5)
                evidence = m["input_evidence"]
                _adopted_center = center_from_adopted_top(m, evidence, _h)
                if _adopted_center is not None:
                    _z, _z_source = _adopted_center, "basis_candidate_top"
                else:
                    _z, _z_source = ImportPipelineService._resolve_member_level(evidence, _h)
                if _z_source == "unresolved" and "level.center" not in evidence["unresolved_fields"]:
                    evidence["unresolved_fields"].append("level.center")

                # 階別断面が引き当たらなかった部材（他階にはあるがこの階に無い）。
                # 既定値で埋めず「断面の根拠が無い」ことを部材に残す
                _sched_status = m.get("_schedule_status")
                _sched_miss = _sched_status == "unresolved_floor"
                _review_reason = "原図と照合し、寸法・位置・高さの基準と適用範囲を確認してください"
                if m.get("_input_review_reason"):
                    _review_reason += "。" + m["_input_review_reason"]
                if _sched_miss:
                    _conf = min(_conf, 0.5)
                    _review_reason = (
                        f"符号表に {schedule_floor_scope or '当該階'} の断面が無い符号です"
                        f"（他階: {'・'.join(m.get('_schedule_other_scopes') or [])}）。"
                        "他階の断面は流用していません。断面を確認してください"
                    )[:255]
                _review_reason = _review_reason[:255]
                _source_bbox = ImportPipelineService._normalize_bbox(m.get("bbox_2d"))
                # 位置を読めなかった向きは仮の位置（原点か通り芯の座標系の中心）で置き、印を残す（計算の入口が外す・
                # 2026-11-28・優先表 順 0 の ②。それまでは仮の位置の箱のまま接触・重複の控除と数量に入っていた）
                _pos_x, _pos_y = _num(m.get("_center_x"), 0.0), _num(m.get("_center_y"), 0.0)
                _unplaced = unplaced_mark(m, _pos_x, _pos_y)

                new_member = Member(
                    floor_id=floor_id,
                    type=m.get("type", "OTH"),
                    name=m.get("name", "Unknown"),
                    # スキーマで nullable 宣言済みのため null は正常応答。float(None) で
                    # 取込全体が死なないよう _num で防御する
                    width=_w,
                    depth=_d,
                    height=_h,
                    is_anchor=bool(m.get("is_anchor") or False),
                    # nullableの読取位置を原図の0へ変換せず、仮表示posと区別する。
                    relative_x=float(m["relative_x"]) if m.get("relative_x") is not None else None,
                    relative_y=float(m["relative_y"]) if m.get("relative_y") is not None else None,
                    pickup_order=m.get("pickup_order"),
                    # 確信度なし＝「AIが自信を示していない」。1.0既定はレビュー網から
                    # 抜ける逆転バグのため、要レビュー側(0.5)に倒す
                    confidence_score=_conf,
                    pos_x=_pos_x,
                    pos_y=_pos_y,
                    pos_z=_z,
                    offset_x=_offset_x,
                    offset_y=_offset_y,
                    # 地盤や捨てコンの上に打つ床は底盤の扱いで底面を拾わない（基準 (1)4)②）。人が戻せる
                    bottom_face_policy=("exclude" if m.get("type") in ("SLB", "SLA")
                                        and (m.get("properties") or {}).get("on_ground") is True else None),
                    # 部位区分（基礎部/地上部/設備基礎）。formwork_type は設定しない
                    # （DB 既定 NORMAL のまま＝打放は人間が決める）
                    location_type=_location_type,
                    # 断面の根拠が無い部材は要確認で登録する（段階2-3）。
                    # このフラグは積算を流しても消えない（spatial_queries の
                    # SCHEDULE_GAP_PREDICATE が「積算が立てたフラグだけを消す」よう
                    # 判定する）。人が is_confirmed にした時だけ再掲されなくなる。
                    # 判定材料として ai_extracted 側にも schedule_status を残す
                    is_confirmed=False,
                    needs_review=True,
                    review_reason=_review_reason,
                    # 図面出所（3-3 視覚トレーサビリティ）。
                    # 人間が寸法を直しても ai_extracted は取込時の値のまま残すため、
                    # 「AIは何と読み、人はどう直したか」が後から並べて見られる
                    source_drawing_id=drawing_id,
                    source_page=page,
                    source_bbox=_source_bbox,
                    # 部材固有の属性（段階1-2）。AI が STEP11 で読む階段の
                    # step_count / riser / tread はここに入って初めて数量に効く
                    # （保存先が無いと段型枠を計上できず階段が約41%過小になる）
                    properties=ImportPipelineService._normalize_properties(
                        m.get("properties")),
                    ai_extracted={
                        **source.evidence(),
                        # AIが読んだ寸法そのもの（幾何処理で上書きされる前の値）。
                        # 人間が「AIは何と読んだか」を検算するための証拠なので、
                        # システムが導出した値で塗り替えない
                        "width": read_dims["width"],
                        "depth": read_dims["depth"],
                        "height": read_dims["height"],
                        # 幾何処理で確定した値（通り芯から導いたスパン等）。
                        # 読み取り値と並べて「どこが導出されたか」が分かるようにする
                        "derived": {"width": _w, "depth": _d, "height": _h, "pos_z": _z},
                        # 伏図と断面表を別々に追えるよう、引当前と適用表の証拠を保持。
                        "plan_read": m.get("_plan_read", read_dims),
                        "reading_observation": m.get("_reading_observation"),
                        "schedule_evidence": m.get("_schedule_evidence"),
                        "input_review_reason": _review_reason,
                        "input_evidence": evidence,
                        "input_evidence_alternatives": m.get("_input_evidence_alternatives"),
                        "level_source": _z_source,
                        # 位置を読めなかった向きと仮の位置（無ければ鍵ごと無い）
                        **({"position_unresolved": _unplaced} if _unplaced else {}),
                        "pdf_text_candidates": [word for word in (pdf_words if use_label_reading else pdf_text_evidence)
                            if _source_bbox
                            and _source_bbox[0] <= (word["bbox_2d"][0] + word["bbox_2d"][2]) / 2 <= _source_bbox[2]
                            and _source_bbox[1] <= (word["bbox_2d"][1] + word["bbox_2d"][3]) / 2 <= _source_bbox[3]][:40],
                        # 高さの出所（申告値 / 断面D / 階高 / 未入力 / 可変で未解決）。
                        # 「この高さは何を根拠に入ったのか」を後から人間が追えるようにする
                        "height_source": m.get("_height_source", "declared"),
                        # 部位区分の出所（部材型から機械判定 / 既定のまま）。
                        # 「この基礎部は何を根拠に入ったのか」を人間が後から追える
                        "location_type_source":
                            FormworkClassificationService.location_type_source(m.get("type")),
                        "confidence": _conf,
                        "name": m.get("name"),
                        "type": m.get("type"),
                        # 符号表（断面リスト）で寸法を確定した場合はその符号を残す。
                        # 「この寸法は伏図でなく断面リスト由来」が照合時に分かる
                        "schedule_symbol": m.get("_schedule_symbol"),
                        # 階別断面のどれを使ったか（段階2-3）。
                        #   schedule_scope        … 実際に使った階（"2F" / "共通"）
                        #   schedule_scope_source … floor=その階 / common=共通で代用
                        #   schedule_status       … matched / unresolved_floor / missing
                        # 「共通で代用した」を消えない記録にするため ai_extracted に置く
                        # （needs_review の再判定材料にもなる＝SCHEDULE_GAP_PREDICATE）
                        "schedule_scope": m.get("_schedule_scope"),
                        "schedule_scope_source": m.get("_schedule_scope_source"),
                        "schedule_status": _sched_status,
                        "schedule_floor_requested": schedule_floor_scope,
                    },
                )
                # 値の契約（読取のハーネス 段 1 の (2)）。2 系統の読みとも、ここで同じ形にして properties に置く
                new_member.properties = with_import_contract(new_member)
                db.add(new_member)
                new_members.append(new_member)

            # 鉄骨の柱の下の RC の台（ER-DRW-39）: 高さを、同じ頁の取り付く基礎梁の一番高い天端〜一番低い下端にする
            ImportPipelineService._fit_pedestals(new_members)
            await db.flush()
            logger.info(f"Inserted {len(new_members)} members to DB")

            # 取込監査は削除監査と同じリストへ蓄積し、snapshot/anchors/delete/insert/
            # staleと一緒に log_operations の1回のcommitで確定する。
            if new_members or previous or removed_anchors:
                audit_entries.append(build_entry(
                    user_id=None,
                    project_id=project_id,
                    action_type="IMPORT",
                    target_table="drawings",
                    target_id=drawing_id,
                    target_name=f"page {page}",
                    old_value=None,
                    new_value={
                        "floor_id": str(floor_id),
                        "inserted_member_count": len(new_members),
                        **source.evidence(),
                        "previous_dimensions": {a.type: a.length for a in removed_anchors},
                        "replaced_member_count": len(doomed),
                        "protected_member_count": protected,
                        "skipped_duplicates": skipped,
                        "overlapping_region_members": overlapping,
                        "mode": mode,
                    },
                    ai_instruction=f"図面の取込（page {page}・{mode}）",
                ))

            await mark_stale(
                db, project_id, f"図面の取込（部材{len(new_members)}件）",
            )
            # 外部セッションのcancel状態を、破壊的commitの直前で確認する。
            # NullProgressReporterはno-opなので、タスク行を持たない直呼びも同じ経路を通る。
            await progress.ensure_active()
            await log_operations(db, audit_entries)
            data_committed = True

            # 4. 座標解決
            logger.info("Resolving coordinates from anchor...")
            await progress.report("RESOLVE", 70, "座標を解決しています")
            resolved_count = await CoordinateResolverService.resolve_coordinates(
                db, project_id, member_ids=[member.id for member in new_members], floor_id=floor_id)
            logger.info(f"Resolved {resolved_count} members")

            # 5. 検証（第2ゲート: AI申告寸法 vs 配置実測。乖離が閾値超なら要確認警告）
            validation = await CoordinateResolverService.validate_total_length(
                db, project_id, floor_id=floor_id, source_key=source.key)
            if validation.get("status") == "WARNING":
                logger.warning(f"Dimension validation warning: {validation.get('message')}")
                ai_dims = validation.get("ai_dimensions") or {}
                ratio = max(
                    (float(validation.get("diff_x") or 0.0) / float(ai_dims["width"]))
                    if ai_dims.get("width") else 0.0,
                    (float(validation.get("diff_y") or 0.0) / float(ai_dims["depth"]))
                    if ai_dims.get("depth") else 0.0,
                )
                if ratio > settings.IMPORT_DIM_MISMATCH_RATIO:
                    calc_dims = validation.get("calculated_dimensions") or {}
                    warnings.append({
                        "code": "W_DIM_MISMATCH", "severity": "review",
                        "message": user_message(
                            "W_DIM_MISMATCH",
                            ai=f"{ai_dims.get('width') or 0:.2f}×{ai_dims.get('depth') or 0:.2f}",
                            actual=(
                                f"{calc_dims.get('width', 0):.2f}×"
                                f"{calc_dims.get('depth', 0):.2f}"
                            ),
                            pct=round(ratio * 100),
                        ),
                        "detail": validation,
                    })

            # 5a. 柱リストでこの階に無い符号の柱（下の階で終わる柱が、伏図に枠だけで描かれたもの）を外す。
            #     座標の解決の後に行う（位置の基準の柱が含まれていても、解決は済んでいる）。復元できる削除の印
            ended_columns = await plan_vertical_members.remove_columns_ending_below(
                db, project_id, floor_id, [member.id for member in new_members])
            if ended_columns["removed"]:
                await db.commit()
                warnings.append({
                    "code": "W_COLUMNS_END_BELOW", "severity": "review",
                    "message": user_message(
                        "W_COLUMNS_END_BELOW", count=ended_columns["removed"],
                        names="・".join(f"{name} {count} 本" for name, count in
                                        list(ended_columns["symbols"].items())[:10])),
                    "detail": ended_columns,
                })

            # 5a'. 階の位置をそろえる（2026-11-11）。頁ごとに位置の基準の柱が違うと、階ごとに原点がずれる
            #      （実務の構造図で、上の階が 1 スパンずれていた）。同じ名前の通り芯がほかの階と同じ位置に
            #      なるように、この取込で作った部材をまとめて平行移動する。下の階へ移す前に行う
            #      （移す時の「同じ位置の柱」の判定が、そろった位置で働くように）
            origin = await floor_origin_alignment.align_new_members(
                db, project_id, floor_id, [member.id for member in new_members])
            if origin["moved"]:
                await db.commit()
                warnings.append({
                    "code": "W_FLOOR_ORIGIN_ALIGNED", "severity": "info",
                    "message": user_message("W_FLOOR_ORIGIN_ALIGNED", count=origin["moved"],
                                            dx=f"{origin['dx']:+.3f}", dy=f"{origin['dy']:+.3f}"),
                    "detail": origin,
                })
            unaligned = floor_origin_alignment.unaligned_reasons(origin)
            if source.rectangles:
                # 部分図には独自の原点がある。同じ階に別の部材があるのに共通の通り芯が
                # 足りない場合、仮の原点がたまたま一致しても位置が確かめられたとは限らない。
                unknown_axes = [axis for axis, data in origin.get("axes", {}).items()
                                if data.get("status") == "too_few"]
                if unknown_axes and await db.scalar(text("""
                    SELECT EXISTS (
                        SELECT 1 FROM members
                        WHERE floor_id = :fid AND is_deleted IS NOT TRUE
                          AND ai_extracted->>'import_source_key' IS DISTINCT FROM :source
                    )
                """), {"fid": floor_id, "source": source.key}):
                    unaligned.append("・".join(unknown_axes) + "方向で別の図と共通の通り芯が不足しています。"
                                     "部分図の原点と部材の重なりを確認してください")
            if unaligned:
                warnings.append({
                    "code": "W_FLOOR_ORIGIN_UNALIGNED", "severity": "review",
                    "message": user_message("W_FLOOR_ORIGIN_UNALIGNED", reasons="／".join(unaligned)),
                    "detail": origin,
                })
            # この階に前からある部材（位置を通り芯で確かめられなかったもの）と、動かせなかったこの取込の部材
            not_moved = int(origin.get("kept_unchecked") or 0) + int(origin.get("skipped") or 0)
            if origin["moved"] and not_moved:
                warnings.append({
                    "code": "W_FLOOR_ORIGIN_KEPT_MEMBERS", "severity": "review",
                    "message": user_message("W_FLOOR_ORIGIN_KEPT_MEMBERS", count=not_moved),
                    "detail": {"kept_unchecked": origin.get("kept_unchecked"), "skipped": origin.get("skipped")},
                })

            # 5b. 伏図の柱・壁の階（2026-11-11）。人が案件の設定で「下の階」を選んでいる時だけ、この階の伏図から読んだ
            #     未確認の柱・壁を 1 つ下の階へ移す。座標の解決の後に行う（位置の基準の柱と解決の範囲を変えない）
            if _vertical_below:
                vertical_move = await plan_vertical_members.move_floor_verticals_below(
                    db, project_id, floor_id, member_ids=[member.id for member in new_members])
                await db.commit()
                if vertical_move["moved"] or vertical_move["duplicates_removed"]:
                    warnings.append({
                        "code": "W_PLAN_VERTICALS_BELOW", "severity": "review",
                        "message": user_message("W_PLAN_VERTICALS_BELOW", count=vertical_move["moved"],
                                                reason="案件の設定で「下の階」を選択"),
                        "detail": vertical_move,
                    })
                unresolved = vertical_move.get("unresolved_duplicates", 0)
                if unresolved:
                    warnings.append({
                        "code": "W_JWW_POSITION_REVIEW", "severity": "review",
                        "message": f"別の読取範囲と同じ位置にある柱・壁{unresolved}件を残しました。"
                                   "範囲ごとに基準点が異なるため、原図で位置と数量の重複を確認してください。",
                        "detail": {"count": unresolved},
                    })

            # 5b'. 要再計算の印の時刻を、この取込で部材を動かし終えた時刻に進める（2026-11-15・処理担当の洗い出し 7）。
            #      印は部材を入れた時（上の mark_stale）に立てたが、その後の座標の解決・柱の外し・位置合わせ・下の階への
            #      移動も部材を変える。その間に始まった再計算は、動く前の部材を読んだのに、印の時刻より後に始まったので
            #      印を下ろせてしまう（clear_stale は計算の開始より古い印だけを下ろす）。ここで時刻を進めれば下ろせない。
            #      理由は今のまま（その間に変えた設定の理由を消さない）
            await refresh_stale_time(db, project_id, f"図面の取込（部材{len(new_members)}件）")

            # 5c. 取込で捨てた・飛ばした物を案件に記録する（黙って捨てない・2026-11-12・計画の追記 9）。
            #     見張りが読む（床の網羅の材料・部材にならない符号の疑い）。記録に失敗しても取込は止めず、知らせる
            await db.commit()   # ここまでの取込の作業を確定する（記録の失敗の巻き戻しで消さないように）
            try:
                from src.services.watches import import_discards
                await import_discards.record_page(db, project_id, floor_id, drawing_id, page, mode,
                                                  label_reading, warnings, source=source)
            except Exception:
                logger.exception("取込で捨てた物の記録に失敗しました")
                await db.rollback()
                warnings.append({"code": "W_IMPORT_DISCARDS_NOT_RECORDED", "severity": "review",
                                 "message": user_message("W_IMPORT_DISCARDS_NOT_RECORDED"), "detail": {}})

            # 5d. 頁の中の断面の図を通りごとに読む（読取のハーネス 段 2・W5 の (5)・2026-11-28）。読むだけで、部材と
            #     数量の列は変えない（候補と質問を案件の設定 section_readings に残す）。失敗しても取込は止めず、知らせる
            if not use_mock and pdf_words and preprocess_meta.get("source") == "pdf":
                try:
                    from src.services.reading.sections import read_import_page
                    await progress.report("RESOLVE", 72, "図面の中の断面の図を通りごとに読んでいます")
                    section_warning = await read_import_page(db, project_id, drawing_id, floor_id, page,
                                                             image_data, pdf_words, ai_service, progress)
                except Exception as exc:  # noqa: BLE001 — 断面の読みは補いの読み。取込の結果は守る
                    if isinstance(exc, TaskInactiveError):
                        raise
                    logger.exception("断面の図の読みに失敗しました")
                    await db.rollback()
                    section_warning = {"code": "W_SECTION_READING_FAILED", "severity": "review",
                                       "message": "図面の中の断面の図を読めませんでした。断面の腰壁・立上りは読取確認で確かめてください",
                                       "detail": {"page": page, "reason": type(exc).__name__}}
                if section_warning:
                    warnings.append(section_warning)

            # 6. 積算実行（一括取込では最終頁の後に1回だけ実行される）
            if run_calculation:
                logger.info("Running Spatial Calculation...")
                await progress.report(
                    "CALC", 75, "立体計算を実行しています（最も時間がかかる工程です）")
                calc_result = await SpatialCalculationServiceV2.run_full_pipeline(db, project_id)
            else:
                logger.info("Skipping Spatial Calculation (batch mode: run once at the end)")
                calc_result = {"skipped": True}

            success = {
                "status": "SUCCESS",
                "data_committed": True,
                "calculation_completed": bool(run_calculation),
                "members_created": len(new_members),
                "snapshot_id": str(snapshot_id) if snapshot_id else None,
                "extracted_count": len(members_data),
                "schedule_matched": schedule_matched,
                "building_dimensions": building_dims,
                "resolved_count": resolved_count,
                "dimension_validation": validation,
                "warnings": warnings,
                "gate_verdict": gate_verdict,
                "calculation_result": calc_result
            }
            if use_tiled_extraction:
                success["tiled_import"] = tiled_import
                success["tile_findings"] = tile_findings
            if label_reading:
                success["label_reading"] = label_reading
            return success

        except Exception as e:
            logger.exception(f"Pipeline failed: {e}")
            await db.rollback()
            if data_committed:
                partial_warnings = [
                    *warnings,
                    {
                        "code": "E_IMPORT_POST_COMMIT",
                        "severity": "warning",
                        "message": _POST_COMMIT_WARNING,
                    },
                ]
                partial = {
                    "status": "PARTIAL",
                    "step": "POST_COMMIT",
                    "error": str(e),
                    "error_code": "E_IMPORT_POST_COMMIT",
                    "warning": _POST_COMMIT_WARNING,
                    "warnings": partial_warnings,
                    "data_committed": True,
                    "calculation_completed": False,
                    "members_created": len(new_members),
                    "extracted_count": len(members_data),
                    "schedule_matched": schedule_matched,
                    "snapshot_id": str(snapshot_id) if snapshot_id else None,
                    "resolved_count": resolved_count,
                    "dimension_validation": validation,
                }
                if use_tiled_extraction:
                    partial["tiled_import"] = tiled_import
                    partial["tile_findings"] = tile_findings
                return partial
            # ensure_activeの専用例外はworkerまで伝播し、cancelled終端をgeneric FAILEDで
            # 上書きしない。型の直接importを避け、独自reporterの例外も同じ意味で伝える。
            if isinstance(e, TaskInactiveError):
                raise
            failed = {
                "status": "FAILED", "step": "PIPELINE_EXEC", "error": str(e),
                "data_committed": False, "calculation_completed": False,
                "members_created": 0,
                "snapshot_id": None,
            }
            if use_tiled_extraction:
                failed["warnings"] = warnings
                failed["tiled_import"] = tiled_import
                failed["tile_findings"] = tile_findings
            return failed
