"""JWWの表示範囲。原点と座標系は図面のまま保ち、画像のY軸だけを反転する。"""

import math
from typing import Any

from PIL import Image, ImageDraw

MAX_REGIONS = 16
Region = dict[str, float]


def normalize_regions(regions: list[Region] | None, bounds: Region) -> list[Region]:
    """逆方向のドラッグと余白にはみ出した選択を原図の範囲内にそろえる。"""
    if regions is None:
        return []
    if not isinstance(regions, list) or len(regions) > MAX_REGIONS:
        raise ValueError(f"JWWの選択範囲は{MAX_REGIONS}か所まで指定できます")

    result = []
    for region in regions:
        if not isinstance(region, dict):
            raise ValueError("JWWの選択範囲を矩形で指定してください")
        coords = [region.get(key) for key in ("x1", "y1", "x2", "y2")]
        if not all(type(v) is int or (type(v) is float and math.isfinite(v)) for v in coords):
            raise ValueError("JWWの選択範囲には有限の座標が必要です")
        x1, y1, x2, y2 = coords
        left, right = max(bounds["min_x"], min(x1, x2)), min(bounds["max_x"], max(x1, x2))
        bottom, top = max(bounds["min_y"], min(y1, y2)), min(bounds["max_y"], max(y1, y2))
        if left >= right or bottom >= top:
            raise ValueError("JWWの選択範囲に原図が含まれるように指定してください")
        result.append({"x1": left, "y1": bottom, "x2": right, "y2": top})
    return result


def enclosing_bounds(regions: list[Region]) -> Region:
    left = min(r["x1"] for r in regions)
    right = max(r["x2"] for r in regions)
    bottom = min(r["y1"] for r in regions)
    top = max(r["y2"] for r in regions)
    return {
        "min_x": left, "min_y": bottom, "max_x": right, "max_y": top,
        "width": right - left, "height": top - bottom,
    }


def render_layout(bounds: Region, long_side: int) -> tuple[int, int, int, float]:
    """全体表示・拡大表示・照合枠で同じ余白と縮尺を使う。"""
    width, height = bounds["width"], bounds["height"]
    longest = max(width, height)
    if not math.isfinite(longest) or longest <= 0:
        raise ValueError("JWWの描画範囲を確認してください")
    margin = max(16, long_side // 100)
    # 遠くの線で図面が極端に細長い場合も、範囲を選び直せる全体像を残す。
    pixels_x = max(4 * margin, round(long_side * (width / longest)))
    pixels_y = max(4 * margin, round(long_side * (height / longest)))
    scale = min((pixels_x - 2 * margin) / width, (pixels_y - 2 * margin) / height)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("JWWの描画範囲が小さすぎます。範囲を選び直してください")
    return pixels_x, pixels_y, margin, scale


def to_full_bbox(bbox: list[float], meta: dict) -> list[float] | None:
    """選択画像の左上基準の枠を、原図の標準ビューで使う0〜1の枠に戻す。"""
    if not isinstance(meta, dict) or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    if not all(type(v) in (int, float) and 0 <= v <= 1 for v in bbox):
        return None
    left, top, right, bottom = bbox
    if left >= right or top >= bottom:
        return None
    if not meta.get("jww_regions"):
        return list(bbox)

    # drawing_service も描画サービスを参照するので、循環 import は避ける。
    from src.services.drawing_service import VIEW_BASE_LONG_SIDE

    try:
        original = meta["original_bbox"]
        view = meta["bbox"]
        image_w, image_h = meta["image_width"], meta["image_height"]
        margin, scale = meta["margin_pixels"], meta["scale_pixels_per_unit"]
        x1 = view["min_x"] + (image_w * left - margin) / scale
        y2 = view["max_y"] - (image_h * top - margin) / scale
        x2 = view["min_x"] + (image_w * right - margin) / scale
        y1 = view["max_y"] - (image_h * bottom - margin) / scale
        # 選択した矩形の間や余白だけにある枠を出所にしない。
        if not any(x1 < r["x2"] and x2 > r["x1"] and y1 < r["y2"] and y2 > r["y1"]
                   for r in meta["jww_regions"]):
            return None
        width, height, pad, ratio = render_layout(original, VIEW_BASE_LONG_SIDE)
        result = [
            (pad + (x1 - original["min_x"]) * ratio) / width,
            (pad + (original["max_y"] - y2) * ratio) / height,
            (pad + (x2 - original["min_x"]) * ratio) / width,
            (pad + (original["max_y"] - y1) * ratio) / height,
        ]
    except (TypeError, KeyError, ValueError, ArithmeticError):
        return None
    if not all(math.isfinite(v) for v in result):
        return None
    result = [min(1.0, max(v, 0.0)) for v in result]
    return result if result[0] < result[2] and result[1] < result[3] else None


def remap_field_readings(evidence: Any, meta: dict) -> dict | None:
    """寸法文字も部材枠と同じ原図座標へ。正規化前に処理し、範囲外は位置不足として扱う。"""
    if not isinstance(evidence, dict) or not isinstance(evidence.get("field_readings"), list):
        return None
    mapped = []
    for raw in evidence["field_readings"]:
        if (not isinstance(raw, dict) or raw.get("source_scope") != "current_view"
                or raw.get("bbox_coordinate_space") not in (None, "page")):
            mapped.append(raw)
            continue
        mapped.append({**raw, "bbox_2d": to_full_bbox(raw.get("bbox_2d"), meta),
                       "bbox_coordinate_space": "page"})
    return {**evidence, "field_readings": mapped}


def _sample_points(entities: list[dict[str, Any]]):
    # 数百万要素でも提案用の座標リストは小さく保つ。描画自体は全数を使う。
    stride = max(1, math.ceil(len(entities) / 4096))
    for obj in entities[::stride]:
        kind = obj["type"]
        if kind in ("LINE", "SOLID"):
            for i in range(1, 3 if kind == "LINE" else 5):
                yield obj[f"x{i}"], obj[f"y{i}"]
        elif kind in ("POINT", "TEXT"):
            yield obj["x"], obj["y"]
        elif kind == "FILLED_POLYGON":
            points = obj["points"]
            for p in points[::max(1, math.ceil(len(points) / 8))]:
                yield p["x"], p["y"]
        elif kind in ("CIRCLE", "ELLIPSE"):
            x, y = float(obj["center_x"]), float(obj["center_y"])
            radius = (float(obj["radius"]) if kind == "CIRCLE" else
                      math.hypot(float(obj["major_axis_x"]), float(obj["major_axis_y"])))
            yield x - radius, y - radius
            yield x + radius, y + radius


def suggest_region(entities: list[dict[str, Any]], bounds: Region) -> Region | None:
    """大部分の図形が原図のごく一部に固まるときだけ、余白込みの候補を返す。"""
    try:
        points = [(float(x), float(y)) for x, y in _sample_points(entities)]
    except (KeyError, TypeError, ValueError, OverflowError):
        # 不正な要素は従来どおり描画側で検査し、図形の種類に合った理由を示す。
        return None
    if len(points) < 5:
        return None

    # 遠い補助線が両側まで伸びた場合にも、中央の分布から図面の大きさを推定する。
    trim = len(points) // 5
    xs, ys = (sorted(axis) for axis in zip(*points))
    left, right = xs[trim], xs[-trim - 1]
    bottom, top = ys[trim], ys[-trim - 1]
    span = max(right - left, top - bottom)
    whole = max(bounds["width"], bounds["height"])
    if span <= 0 or span * 8 > whole:
        return None
    nearby = [(x, y) for x, y in points
              if left - span <= x <= right + span and bottom - span <= y <= top + span]
    if len(nearby) < len(points) * 0.8:
        return None
    near_x, near_y = zip(*nearby)
    width, height = max(near_x) - min(near_x), max(near_y) - min(near_y)
    if max(width, height) * 8 > whole or min(width, height) <= 0:
        return None

    pad = max(width, height) * 0.05
    return {
        "x1": max(bounds["min_x"], min(near_x) - pad),
        "y1": max(bounds["min_y"], min(near_y) - pad),
        "x2": min(bounds["max_x"], max(near_x) + pad),
        "y2": min(bounds["max_y"], max(near_y) + pad),
    }


def mask_regions(image: Image.Image, regions: list[Region], point) -> None:
    """個別の矩形からはみ出す部分を白くする。重複部分は一度だけ描画済み。"""
    outside = Image.new("1", image.size, 1)
    draw = ImageDraw.Draw(outside)
    for index, region in enumerate(regions, 1):
        start = point(region["x1"], region["y2"])
        end = point(region["x2"], region["y1"])
        left, top = start
        right, bottom = end
        if left == right or top == bottom:
            raise ValueError("選択範囲が小さすぎます。範囲を分けて取り込んでください")
        # 白紙の範囲が別の範囲の線で見逃されないよう、各矩形を確認する。
        # 図形はすべて無彩色。8K画像を丸ごと複製せず、128行ずつ赤成分だけを調べる。
        for y in range(top, bottom + 1, 128):
            strip = image.crop((left, y, right + 1, min(y + 128, bottom + 1)))
            if strip.getextrema()[0][0] < 255:
                break
        else:
            raise ValueError(
                f"{index}番目の選択範囲に表示できる図形がありません。範囲を選び直してください"
            )
        draw.rectangle((start, end), fill=0)
    image.paste("white", (0, 0, *image.size), outside)


def clip_path(points: list[tuple[int, int]], size: tuple[int, int]) -> list[tuple[int, int]]:
    """線分または塗りの輪郭を画面端で切る。巨大な画面外座標を描画器に渡さない。"""
    width, height = size
    if all(0 <= x < width and 0 <= y < height for x, y in points):
        return points
    closed = len(points) > 2
    for axis, edge, sign in ((0, 0, 1), (0, width - 1, -1), (1, 0, 1), (1, height - 1, -1)):
        if not points:
            break
        clipped = []
        start = points[-1] if closed else None
        for end in points:
            inside = sign * (end[axis] - edge) >= 0
            if start is not None and (sign * (start[axis] - edge) >= 0) != inside:
                # 交点は元の直線上。端点だけを個別に丸めると斜線の角度が変わる。
                other = 1 - axis
                offset = (edge - start[axis]) * (end[other] - start[other])
                cross = start[other] + round(offset / (end[axis] - start[axis]))
                clipped.append((edge, cross) if axis == 0 else (cross, edge))
            if inside:
                clipped.append(end)
            start = end
        points = clipped
    return points


def draw_large_circle(draw, size, rect, ink):
    """拡大後に画像より大きい円は、見えている行と列だけで円周を求める。"""
    left, top, right, bottom = rect
    width, height = size
    if right < 0 or bottom < 0 or left >= width or top >= height:
        return
    cx, cy = (left + right) // 2, (top + bottom) // 2
    radius = (right - left) // 2
    for x in range(max(0, cx - radius), min(width, cx + radius + 1)):
        offset = math.isqrt(radius ** 2 - (x - cx) ** 2)
        for y in (cy - offset, cy + offset):
            if 0 <= y < height:
                draw.point((x, y), fill=ink)
    for y in range(max(0, cy - radius), min(height, cy + radius + 1)):
        offset = math.isqrt(radius ** 2 - (y - cy) ** 2)
        for x in (cx - offset, cx + offset):
            if 0 <= x < width:
                draw.point((x, y), fill=ink)
