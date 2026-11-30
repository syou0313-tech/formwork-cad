"""伏図の塗りの四角（寸法の書き込みが無い RC の台）を頁の画像から計る（板 T-D2 の (1)・判断表 ER-DRW-08 の「鉄骨の柱の下の台は外さない」の続き）。

取込への組み込み（鉄骨の柱の交点で台を基礎柱として足し、上端・下端を取り付く基礎梁の天端・下端にする）は次の回。

基礎伏図は、RC の柱・台の断面を「黒い縁と灰色の塗りの四角」で描く。鉄骨の柱（SC1 など）の下の RC の台は、符号も寸法も
書かれずに四角だけで描かれることがある（岐阜薬科大学の 37 頁・XA3a 通り。台の大きさは柱の符号の表にも無い）。
符号の表で鉄骨になった柱は型枠の対象外として部材にしないので、その下の台まで消え、台に取り付く基礎梁が台の芯まで
長く数えられていた（内法でなくなる）。

ここでは、通り芯の交点の画素から外へ、塗りの画素の続く所を縦横に走らせ、黒い縁で止まる四角の大きさを計る（純な関数・
画像の外は読まない）。寸法の書き込みが無いので、計った値は「仮」（図から計った値・確かめ待ち）として使う。
縁に当たらず白に出る（塗りでない）・大きさが RC の台として小さ過ぎる／大き過ぎる・中の塗りが少ない時は None（台にしない）。
閾値は画素の濃さと実寸だけで、図面ごとの値ではない。
"""

from __future__ import annotations

from statistics import median
from typing import Any

# 画素の濃さ（0 黒〜255 白）。縁と線は DARK_MAX 以下、塗りは DARK_MAX〜FILL_MAX、紙は FILL_MAX より上
DARK_MAX = 110
FILL_MAX = 235
# RC の台・柱として採る大きさ（実寸 m）。0.3m より小さい四角は鉄骨の柱の絵や記号、2.0m より大きい塗りは床や壁の塗り
MIN_SIDE_M = 0.3
MAX_SIDE_M = 2.0
# 四角の内側のうち塗りの画素の割合の下限（中の通り芯の線・鉄骨の柱の絵の線を許す）
MIN_FILL_RATIO = 0.6
# 交点の中心から走らせる線の、通り芯からのずらし（画素）。通り芯の線そのものの上を走らせない
SCAN_OFFSETS_PX = (-3, -2, 2, 3)


def _gray(image: Any):
    return image if getattr(image, "mode", None) == "L" else image.convert("L")


def _run(pixel, length: int) -> float | None:
    """pixel(k) を k=1.. で読み、塗りが続いて黒い縁に当たった所（縁の線の芯・画素）を返す。白に出たら None。

    最初の数画素の黒（中の通り芯の線）は飛ばす。縁は塗りを 1 画素以上通った後の黒"""
    k, seen_fill = 1, False
    while k <= length:
        value = pixel(k)
        if value is None:
            return None
        if value > FILL_MAX:
            return None             # 紙に出た（塗りの四角ではない）
        if value > DARK_MAX:
            seen_fill = True
        elif seen_fill:
            first = k
            while k + 1 <= length:
                after = pixel(k + 1)
                if after is None or after > DARK_MAX:
                    break
                k += 1
            return (first + k) / 2  # 縁の線の芯
        k += 1
    return None


def measure_fill(image: Any, center_px: tuple[float, float], mm_per_pixel: float,
                 min_side_m: float = MIN_SIDE_M, max_side_m: float = MAX_SIDE_M) -> dict[str, Any] | None:
    """通り芯の交点 center_px（画素）にある塗りの四角を計る。

    返り値: width_m（画像の横＝X の向き）・depth_m（縦＝Y の向き）・center_px（四角の中心の画素）・fill_ratio・
    edges_px（縁の芯までの画素 左・右・上・下）。塗りの四角でなければ None。"""
    if not mm_per_pixel or mm_per_pixel <= 0:
        return None
    gray = _gray(image)
    width, height = gray.size
    cx, cy = int(round(center_px[0])), int(round(center_px[1]))
    if not (0 <= cx < width and 0 <= cy < height):
        return None
    limit = int(max_side_m * 1000 / mm_per_pixel) + 2

    def at(x: int, y: int) -> int | None:
        return gray.getpixel((x, y)) if 0 <= x < width and 0 <= y < height else None

    edges: dict[str, float] = {}
    for name, dx, dy in (("left", -1, 0), ("right", 1, 0), ("up", 0, -1), ("down", 0, 1)):
        found = []
        for offset in SCAN_OFFSETS_PX:
            ox, oy = (0, offset) if dy == 0 else (offset, 0)
            hit = _run(lambda k: at(cx + ox + dx * k, cy + oy + dy * k), limit)
            if hit is not None:
                found.append(hit)
        if len(found) < len(SCAN_OFFSETS_PX) - 1:
            return None             # 縁に当たらない走りが多い（四角でない・欠けた塗り）
        edges[name] = median(found)
    width_px = edges["left"] + edges["right"]
    depth_px = edges["up"] + edges["down"]
    width_m, depth_m = width_px * mm_per_pixel / 1000, depth_px * mm_per_pixel / 1000
    if not (min_side_m <= width_m <= max_side_m and min_side_m <= depth_m <= max_side_m):
        return None
    x0, x1 = int(cx - edges["left"]) + 1, int(cx + edges["right"])
    y0, y1 = int(cy - edges["up"]) + 1, int(cy + edges["down"])
    inner = [at(x, y) for x in range(x0 + 1, x1) for y in range(y0 + 1, y1)]
    inner = [value for value in inner if value is not None]
    if not inner:
        return None
    ratio = sum(DARK_MAX < value <= FILL_MAX for value in inner) / len(inner)
    if ratio < MIN_FILL_RATIO:
        return None
    return {
        "width_m": round(width_m, 2), "depth_m": round(depth_m, 2),
        "center_px": (cx + (edges["right"] - edges["left"]) / 2, cy + (edges["down"] - edges["up"]) / 2),
        "fill_ratio": round(ratio, 2),
        "edges_px": [round(edges[name], 1) for name in ("left", "right", "up", "down")],
    }
