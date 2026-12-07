"""支えの候補を示す紙面の範囲・赤枠と、原文の照合。"""

import io
import math
import subprocess

from PIL import Image, ImageDraw

SIDE_PX = 1000
SIDE_LIMITS_PX = (900, 1100)
MIN_SIDE_PT = 70
SIDE_FACTOR = 3
REREAD_FACTOR = 1.6
FRAME_MARGIN_PX = 5
FRAME_WIDTH_PX = 3
NOT_SUPPORT = "支えではない"
EXCLUDED_TARGET = "支えの候補から外した四角"
SHOWN_FIELDS = ("周辺の文字", "赤い枠の大きさ_mm", "寸法が合うリストの部材", "リストにある断面の寸法_mm")


def square(mark, page_size, *, reread=False):
    x, y, right, bottom = mark
    side = max(MIN_SIDE_PT, SIDE_FACTOR * max(right - x, bottom - y))
    if reread:
        side *= REREAD_FACTOR
    left = max(0, min((x + right - side) / 2, page_size[0] - side))
    top = max(0, min((y + bottom - side) / 2, page_size[1] - side))
    return [left, top, left + side, top + side]


def crop_frame(box, pixels):
    """切り出しの画素と紙の pt の対応（render_region と画面の換算が使う唯一の式）。

    倍率は長い辺を pixels 画素にする。画素 (u, v) の紙の位置は ((原点_px + u) / 倍率)。
    """
    x, y, right, bottom = box
    scale = pixels / max(right - x, bottom - y)
    return {"box_pt": [x, y, right, bottom], "scale_px_per_pt": scale,
            "origin_px": [round(x * scale), round(y * scale)],
            "size_px": [round((right - x) * scale), round((bottom - y) * scale)]}


def paper_of(frame, pixel):
    """切り出しの画素 → 紙の pt。"""
    return [(origin + value) / frame["scale_px_per_pt"] for origin, value in zip(frame["origin_px"], pixel)]


def pixel_of(frame, point):
    """紙の pt → 切り出しの画素。"""
    return [value * frame["scale_px_per_pt"] - origin for origin, value in zip(frame["origin_px"], point)]


def render_region(pdf, page, box, pixels):
    """Poppler に出力範囲を指定し、高解像度で展開する画素数を制限する。"""
    frame = crop_frame(box, pixels)
    scale = frame["scale_px_per_pt"]
    args = ["pdftoppm", "-singlefile", "-f", str(page), "-l", str(page), "-r", str(72 * scale),
            "-x", str(frame["origin_px"][0]), "-y", str(frame["origin_px"][1]),
            "-W", str(frame["size_px"][0]), "-H", str(frame["size_px"][1]), "-"]
    try:
        result = subprocess.run(args, input=pdf, capture_output=True, check=True)
    except subprocess.CalledProcessError as exc:
        raise ValueError("支えの候補の範囲を原図から描けません") from exc
    with Image.open(io.BytesIO(result.stdout)) as image:
        return image.convert("RGB")


def framed_image(render, page, page_size, box, marks, *, reread):
    if not box or len(marks) != 1 or not getattr(render, "region", None):
        raise ValueError("支えの候補の原図・範囲・赤い枠がそろわない")
    x, y, right, bottom = box
    # 頁の台帳は紙面寸法を0.1mmで丸める（片側最大0.05mm）。
    rounding_pt = 0.05 * 72 / 25.4
    if not (0 <= x < right <= page_size[0] + rounding_pt and 0 <= y < bottom <= page_size[1] + rounding_pt
            and math.isclose(right - x, bottom - y)):
        raise ValueError("支えの候補を囲む正方形が頁に収まらない")
    a, b, c, d = marks[0]
    if not (x <= a < c <= right and y <= b < d <= bottom):
        raise ValueError("支えの候補の赤い枠が画像の外です")
    expected = square(marks[0], page_size, reread=reread)
    if any(abs(actual - wanted) > rounding_pt for actual, wanted in zip(box, expected)):
        raise ValueError("候補を示す範囲が規定の切り出しと合わない")
    part = render.region(page, box, SIDE_PX)
    if not all(SIDE_LIMITS_PX[0] <= n <= SIDE_LIMITS_PX[1] for n in part.size):
        raise ValueError("支えの候補の画像の画素数が範囲外です")
    sx, sy = part.width / (right - x), part.height / (bottom - y)
    left, top = round((a - x) * sx) - FRAME_MARGIN_PX, round((b - y) * sy) - FRAME_MARGIN_PX
    end, base = round((c - x) * sx) + FRAME_MARGIN_PX, round((d - y) * sy) + FRAME_MARGIN_PX
    if not (0 <= left < end < part.width and 0 <= top < base < part.height):
        raise ValueError("支えの候補の赤い枠が画像の外です")
    ImageDraw.Draw(part).rectangle((left, top, end, base), outline="red", width=FRAME_WIDTH_PX)
    return part


def answer_problem(answer, words):
    if answer["種類"] == NOT_SUPPORT and not answer["根拠"].strip():
        return "支えではないと判断した根拠が空です"
    word = answer["近くの文字"]
    if not word and answer["種類"] in ("不明", NOT_SUPPORT, "型枠に関係しない"):
        return None
    if not word or word not in words:
        return "近くの文字が周辺の文字の一語と一字一句合わない"
    return None
