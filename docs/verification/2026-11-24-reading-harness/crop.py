#!/usr/bin/env python3
"""読取のハーネス 段 0: 頁から図を切り出し、AI に渡す画像と、その画像の画素で書いた文字の一覧を作る（AI は使わない）。

  python3 crop.py <case.json> <出力の場所>

case.json（案件ごと・repo に入れない）: {"pdf": 経路, "page": 1, "arms": {名前: {"box_pt": [x0,y0,x1,y1]|null, "rotate": 0|90|270,
"dpi": 数|null}}}。rotate は時計回りの角度。dpi が null なら、API が縮めない最大（長い辺 2,576 画素・4,784 トークン以内）にする。
出力は <名前>.png と <名前>.json（頁の絶対の枠・dpi・画像の大きさ・見込みの画像のトークン・文字の一覧）。
切り出した画像から頁の座標へ戻せるように、枠・dpi・回転を必ず残す。
"""
import html
import json
import math
from pathlib import Path
import re
import subprocess
import sys

MAX_EDGE, MAX_TOKENS, PATCH, DPI_CAP = 2576, 4784, 28, 1200


def image_tokens(w, h):
    return math.ceil(w / PATCH) * math.ceil(h / PATCH)


def fit_dpi(w_pt, h_pt):
    """API が縮めない最大の dpi（1 刻みで下げて探す）"""
    for dpi in range(DPI_CAP, 49, -1):
        w, h = round(w_pt * dpi / 72), round(h_pt * dpi / 72)
        if max(w, h) <= MAX_EDGE and image_tokens(w, h) <= MAX_TOKENS:
            return dpi
    raise ValueError("枠が大きすぎます")


def words(pdf, page):
    """頁の文字（語と枠・pt）"""
    out = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-bbox", str(pdf), "-"],
                         capture_output=True, text=True, check=True).stdout
    size = re.search(r'<page width="([\d.]+)" height="([\d.]+)"', out)
    found = [(html.unescape(m.group(5)), *map(float, m.group(1, 2, 3, 4))) for m in re.finditer(
        r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">(.*?)</word>', out)]
    return float(size.group(1)), float(size.group(2)), found


def to_crop(x, y, box, scale, rotate, w, h):
    """頁の点（pt）→ 切り出した画像の画素（w・h は回す前の画像の大きさ）"""
    px, py = (x - box[0]) * scale, (y - box[1]) * scale
    if rotate == 270:   # 反時計回り 90 度: 右 → 上
        return py, w - px
    if rotate == 90:
        return h - py, px
    return px, py


def main():
    from PIL import Image
    case, out = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    page_w, page_h, found = words(case["pdf"], case["page"])
    for name, arm in case["arms"].items():
        box = arm.get("box_pt") or [0, 0, page_w, page_h]
        dpi = arm.get("dpi") or fit_dpi(box[2] - box[0], box[3] - box[1])
        s, rotate = dpi / 72, arm.get("rotate", 0)
        w, h = round((box[2] - box[0]) * s), round((box[3] - box[1]) * s)
        subprocess.run(["pdftoppm", "-f", str(case["page"]), "-l", str(case["page"]), "-singlefile", "-r", str(dpi), "-png",
                        "-x", str(round(box[0] * s)), "-y", str(round(box[1] * s)), "-W", str(w), "-H", str(h),
                        case["pdf"], str(out / name)], check=True)
        image = Image.open(out / f"{name}.png").convert("L")
        if rotate:
            image = image.rotate(360 - rotate, expand=True)
        image.save(out / f"{name}.png", optimize=True)
        inside = []
        for text, x0, y0, x1, y1 in found:
            if box[0] <= (x0 + x1) / 2 <= box[2] and box[1] <= (y0 + y1) / 2 <= box[3]:
                a = to_crop(x0, y0, box, s, rotate, w, h)
                b = to_crop(x1, y1, box, s, rotate, w, h)
                inside.append({"t": text, "box": [round(min(a[0], b[0])), round(min(a[1], b[1])),
                                                  round(max(a[0], b[0])), round(max(a[1], b[1]))]})
        meta = {"name": name, "box_pt": box, "dpi": dpi, "rotate": rotate, "size": list(image.size),
                "bytes": (out / f"{name}.png").stat().st_size, "tokens_expected": image_tokens(*image.size), "words": inside}
        (out / f"{name}.json").write_text(json.dumps(meta, ensure_ascii=False))
        print(name, image.size, f"{dpi}dpi", "トークンの見込み", meta["tokens_expected"], "文字", len(inside), "バイト", meta["bytes"])


if __name__ == "__main__":
    main()
