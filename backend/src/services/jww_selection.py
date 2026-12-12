"""JWWの原本と読取範囲を結び付ける。プレビューと本取込の入力契約を共通化する。"""
from __future__ import annotations

import base64
import hashlib
import threading
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from src.services.jww_preprocess_service import JwwPreprocessService


class SelectionConflict(ValueError):
    """プレビュー時と異なる図面を処理しようとした。"""


class JwwRegion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    x1: FiniteFloat
    y1: FiniteFloat
    x2: FiniteFloat
    y2: FiniteFloat

    @model_validator(mode="after")
    def positive_bounds(self):
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("選択範囲の左下と右上を確認してください。")
        return self


class JwwSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    regions: list[JwwRegion] = Field(min_length=1, max_length=16)

    def checked(self, content: bytes) -> list[dict[str, float]]:
        if not JwwPreprocessService.is_jww(content):
            raise ValueError("範囲指定はJWWだけに使用できます。")
        if hashlib.sha256(content).hexdigest() != self.source_sha256:
            raise SelectionConflict("原図が変更されました。もう一度範囲を確認してください。")
        # 選択順と重複に依存しない。小数の丸めと整数化は行わない。
        keys = ("x1", "y1", "x2", "y2")
        rects = {tuple(getattr(r, k) or 0.0 for k in keys) for r in self.regions}
        return [dict(zip(keys, rect)) for rect in sorted(rects)]


def parse_selection(raw: str | None) -> JwwSelection | None:
    if raw is None:
        return None
    if len(raw) > 8192:
        raise ValueError("選択範囲のデータが大きすぎます。")
    try:
        return JwwSelection.model_validate_json(raw)
    except ValueError:
        raise ValueError("JWWの選択範囲を確認してください。最大16範囲まで指定できます。") from None


# 1枚で数GB使う図面があり、二重押下でも同じAPIプロセスで2枚展開しない。
_preview_slot = threading.BoundedSemaphore(1)


def preview(content: bytes, selection: JwwSelection | None) -> dict[str, Any]:
    if not JwwPreprocessService.is_jww(content):
        raise ValueError("JWW図面を選んでください。")
    regions = selection.checked(content) if selection else None
    if not _preview_slot.acquire(blocking=False):
        raise BlockingIOError("別の図面を準備しています。少し待って再表示してください。")
    try:
        png, meta = JwwPreprocessService.render_png(content, long_side=1800, jww_regions=regions)
        return {
            "image": base64.b64encode(png).decode("ascii"),
            "source_sha256": hashlib.sha256(content).hexdigest(),
            **{k: meta.get(k) for k in (
                "bbox", "original_bbox", "suggested_region", "jww_region_warning",
                "margin_pixels", "scale_pixels_per_unit", "image_width", "image_height", "entity_count",
                "jww_regions",
            )},
        }
    finally:
        _preview_slot.release()


def region_warning(meta: dict | None) -> dict | None:
    if not isinstance(meta, dict) or meta.get("source") != "jww":
        return None
    if not meta.get("jww_region_warning") and not meta.get("jww_regions"):
        return None
    return {
        "code": "W_JWW_REGION",
        "severity": "warning",
        "message": meta.get("jww_region_warning") or "選択した範囲だけを読みました。範囲外や境界の部材を原図と照合してください。",
        "detail": {"regions": meta.get("jww_regions") or [], "bbox": meta.get("bbox")},
    }
