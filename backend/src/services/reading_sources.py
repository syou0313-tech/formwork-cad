"""読取確認の出所。取込時の原図・頁・範囲・伏図の階と、現在の所属階を区別する。"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass

from src.services.import_sources import ImportSource
from src.services.jww_regions import render_layout


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def origin_digest(member: dict) -> str | None:
    observation = _object(_object(member.get("ai_extracted")).get("reading_observation"))
    digest = _object(observation.get("source")).get("content_sha256") or observation.get("content_sha256")
    return digest.lower() if isinstance(digest, str) and re.fullmatch("[0-9a-fA-F]{64}", digest) else None


def page_box(value) -> tuple | None:
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or not all(type(v) in (int, float) and 0 <= v <= 1 for v in value)
            or value[0] >= value[2] or value[1] >= value[3]):
        return None
    return tuple(value)


@dataclass(frozen=True)
class ReviewSource:
    id: str
    drawing_id: str | None
    page: int
    rectangles: tuple
    plan_floor_id: str
    digest: str | None
    invalid: bool

    @classmethod
    def for_member(cls, member: dict) -> ReviewSource | None:
        ai = _object(member.get("ai_extracted"))
        drawing_id, page = member.get("source_drawing_id"), member.get("source_page")
        digest = origin_digest(member)
        if not (drawing_id or page is not None or ai.get("import_source_key") or digest):
            return None  # 位置で照合できる手入力
        floor = str(ai.get("plan_floor_id") or ai.get("import_floor_id") or member.get("floor_id"))
        observation = _object(_object(ai.get("reading_observation")).get("source"))
        regions = ai.get("jww_regions", observation.get("jww_regions"))
        valid_page = type(page) is int and page > 0
        invalid = not valid_page
        # 0 は内部の未特定値。実在する1頁目の承認状態や出所と結び付けない。
        page = page if valid_page else 0
        try:
            source = ImportSource.make(floor, drawing_id, page, digest or "", regions)
            rectangles = source.rectangles
            key = ai.get("import_source_key") or source.key
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid = True
            key, rectangles = ai.get("import_source_key"), ()
        # 同一原図番号でも、差し替え前後や階・切り出し位置が違えば印を引き継がない。
        token = json.dumps([floor, str(drawing_id), page, rectangles, key, digest, invalid], sort_keys=True)
        return cls(hashlib.sha256(token.encode()).hexdigest(), str(drawing_id) if drawing_id else None,
                   page, rectangles, floor, digest, invalid)


def _page_point(bounds: dict):
    """JWW の原図座標を、読取確認の全体画像と同じ余白・向きの比率へ変換する。"""
    from src.services.drawing_service import VIEW_BASE_LONG_SIDE

    width, height, pad, scale = render_layout(bounds, VIEW_BASE_LONG_SIDE)

    def point(x, y):
        return ((pad + (x - bounds["min_x"]) * scale) / width,
                (pad + (bounds["max_y"] - y) * scale) / height)
    return point


def region_boxes(source: ReviewSource, bounds: dict) -> list[list[float]]:
    point = _page_point(bounds)
    return [[*point(x1, y2), *point(x2, y1)] for x1, y1, x2, y2 in source.rectangles]


def jww_words(texts: list[tuple], bounds: dict, source: ReviewSource) -> list[dict]:
    """文字の挿入位置を使う。文字の中心や符号の指す部材の中心は推定しない。"""
    point = _page_point(bounds)
    words = []
    for text, x, y, height in texts:
        if source.rectangles and not any(x1 <= x <= x2 and y1 <= y <= y2
                                         for x1, y1, x2, y2 in source.rectangles):
            continue
        # 枠は挿入点を指す目印。原図の比率を切り出した画像の比率に置き換えない。
        px, py = point(x, y)
        right, bottom = point(x + height / 2, y - height / 2)
        dx, dy = min(px, 1 - px, right - px), min(py, 1 - py, bottom - py)
        if not (dx > 0 and dy > 0 and math.isfinite(dx) and math.isfinite(dy)):
            raise ValueError("原図上の文字の位置を確認できません")
        words.append({"text": text, "bbox_2d": [px - dx, py - dy, px + dx, py + dy]})
    return words
