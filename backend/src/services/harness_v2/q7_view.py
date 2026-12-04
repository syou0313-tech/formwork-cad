"""符号と梁の問いに使う色・記号、紙面の切り出しと短い端の印。"""

import math

from PIL import Image, ImageDraw, ImageFont

LABELS = "ABCDEF"
COLOURS = ("赤", "青", "緑", "だいだい", "紫", "青緑")
RGB = ((230, 0, 0), (0, 90, 255), (0, 150, 0), (235, 130, 0), (150, 0, 200), (0, 160, 170))
SIDE_PT = 110
SIDE_PX = 1100
EDGE_PX = 40
MARK_PX = 46
WIDTH_PX = 5
LETTER_PX = 30
FRAME_PX = 4
FRAME_MARGIN_PT = 0.7
OTHER = ("どれでもない", "不明")
FIELDS = ("符号", "符号の文字の向き", "リストの幅_mm", "候補")


def square(symbol, bounds):
    # 紙端では同じ大きさのまま頁の内側に寄せる。
    left, top = ((symbol[i] + symbol[i + 2] - SIDE_PT) / 2 for i in (0, 1))
    if bounds:
        left = max(bounds[0], min(left, bounds[2] - SIDE_PT))
        top = max(bounds[1], min(top, bounds[3] - SIDE_PT))
    return [max(0, left), max(0, top), max(0, left) + SIDE_PT, max(0, top) + SIDE_PT]


def _clip(a, b, width, height):
    """画面を横切る線も、端点の投影と同じ向きで切る。"""
    low, high = 0.0, 1.0
    for start, end, limit in zip(a, b, (width, height)):
        delta = end - start
        if delta == 0:
            if not 0 <= start < limit:
                return None
            continue
        first, last = sorted((-start / delta, (limit - 1 - start) / delta))
        low, high = max(low, first), min(high, last)
    if high <= low:
        return None
    length = math.dist(a, b)
    if not length:
        return None
    inset = min(EDGE_PX / length, (high - low) / 3)
    low += inset if low > 0 else 0
    high -= inset if high < 1 else 0
    return tuple(tuple(x + t * (y - x) for x, y in zip(a, b)) for t in (low, high))


def _letter_position(points, normal, size, occupied):
    x, y = (sum(axis) / len(points) for axis in zip(*points))
    pad = LETTER_PX / 2
    # 同じ線を共有して端がそろう時は、線に直交する方向へずらす。
    steps = [0, *(side * step for step in range(1, 2 * len(LABELS) + 1) for side in (1, -1))]
    for step in steps:
        cx, cy = (
            max(pad, min(limit - pad, v + step * LETTER_PX * n))
            for limit, v, n in zip(size, (x, y), normal)
        )
        if all(
            cx + pad <= left or right <= cx - pad or cy + pad <= top or bottom <= cy - pad
            for left, top, right, bottom in occupied
        ):
            occupied.append((cx - pad, cy - pad, cx + pad, cy + pad))
            return cx, cy
    raise ValueError("符号と重ならずに候補の記号を置けません")


def marked_image(render, page, box, symbol, overlays):
    if not symbol or not getattr(render, "region", None) or len(overlays) not in range(1, 7):
        raise ValueError("符号の枠・原図・候補の線がそろわない")
    x, y, right, bottom = box
    if not all(math.isclose(v, SIDE_PT) for v in (right - x, bottom - y)):
        raise ValueError("符号の切り出しの大きさが違う")
    image = render.region(page, box, SIDE_PX).convert("RGB")
    if not all(0.9 * SIDE_PX <= side <= 1.1 * SIDE_PX for side in image.size):
        raise ValueError("符号の切り出しの解像度が範囲外です")

    def pixels(p):
        return ((p[0] - x) * image.width / SIDE_PT, (p[1] - y) * image.height / SIDE_PT)

    a, b, c, d = symbol
    if not (x <= a < c <= right and y <= b < d <= bottom):
        raise ValueError("符号が画像に入らない")
    frame = (
        *pixels((a - FRAME_MARGIN_PT, b - FRAME_MARGIN_PT)),
        *pixels((c + FRAME_MARGIN_PT, d + FRAME_MARGIN_PT)),
    )
    # 印が文字を横切る場合にも原字を保つ。
    protected = tuple(
        max(0, math.floor(v)) if i < 2 else min(image.size[i - 2], math.ceil(v) + 1)
        for i, v in enumerate(frame)
    )
    original = image.crop(protected)
    draw = ImageDraw.Draw(image)
    # 他候補の印・記号・文字枠を重ねた後にも、実線上に各候補の印が残るか調べる。
    marks = Image.new("L", image.size)
    mask = ImageDraw.Draw(marks)
    font = ImageFont.load_default(size=LETTER_PX)
    letters = []
    for i, layer in enumerate(overlays):
        if len(layer["線_紙pt"]) != 2 or layer["色"] != COLOURS[i]:
            raise ValueError("線の対の印がそろわない")
        tips = [[], []]
        for line in layer["線_紙pt"]:
            a, b = sorted(map(pixels, line))
            ends = _clip(a, b, *image.size)
            if not ends:
                continue
            first, last = ends
            length = math.dist(first, last)
            ux, uy = ((last[j] - first[j]) / length for j in (0, 1))
            # 短い共有線でも全候補が同じ中央位置に飽和しないよう、各端の半分を等分する。
            slot = min(MARK_PX + WIDTH_PX, length / (2 * len(overlays)))
            ink = min(MARK_PX, length / 3, slot * 0.8)
            offset = i * slot
            for j, (end, sign) in enumerate(((first, 1), (last, -1))):
                start = (end[0] + sign * ux * offset, end[1] + sign * uy * offset)
                stop = (start[0] + sign * ux * ink, start[1] + sign * uy * ink)
                draw.line((start, stop), fill=RGB[i], width=WIDTH_PX)
                mask.line((start, stop), fill=i + 1, width=WIDTH_PX)
                tips[j].append(
                    (end[0] - sign * ux * LETTER_PX / 2, end[1] - sign * uy * LETTER_PX / 2)
                )
        if not tips[0]:
            raise ValueError("候補の印が画像に入らない")
        letters.extend((i, points, (-uy, ux)) for points in tips)
    occupied = [protected]
    for i, points, normal in letters:
        centre = _letter_position(points, normal, image.size, occupied)
        draw.text(
            centre,
            LABELS[i],
            font=font,
            anchor="mm",
            fill=RGB[i],
            stroke_width=3,
            stroke_fill="white",
        )
        mask.text(centre, LABELS[i], font=font, anchor="mm", fill=0, stroke_width=3, stroke_fill=0)
    mask.rectangle(protected, fill=0)
    if any(n == 0 for n in marks.histogram()[1 : len(overlays) + 1]):
        raise ValueError("候補の印がほかの候補か文字枠に隠れています")
    image.paste(original, protected[:2])
    draw.rectangle(frame, outline=(255, 0, 200), width=FRAME_PX)
    return image


def answer_problem(answer):
    if not answer["根拠"].strip():
        return "判断の根拠が空です"
    if answer["答え"] not in OTHER and answer["答え"] not in answer["梁である候補"]:
        return "選んだ対が梁である候補に入っていない"
    return None
