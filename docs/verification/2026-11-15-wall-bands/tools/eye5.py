"""正解の無い頁の帯を、長い順に 5 本まで頁の絵から切り出して並べる（目で確かめる用・読むだけ・非公開の置き場へ）"""
import json, subprocess, sys
from PIL import Image, ImageDraw
pdf, result_path, page, out = sys.argv[1:5]
dpi = 200
s = dpi / 72
subprocess.run(["pdftocairo", "-png", "-r", str(dpi), "-f", page, "-l", page, "-singlefile", pdf, out + "-base"], check=True)
im = Image.open(out + "-base.png").convert("RGB")
result = json.load(open(result_path))["pages"][page]
W, H = result["size_pt"]
bands = sorted(result["bands"], key=lambda b: -b["length_mm"])[:5]
tiles = []
for i, band in enumerate(bands):
    x0, y0, x1, y1 = band["box"][0] * W, band["box"][1] * H, band["box"][2] * W, band["box"][3] * H
    margin = 30
    # 長い帯は両端と真ん中が入るように、長い向きは帯の長さ＋余白、短い向きは余白
    crop = (max(0, int((x0 - margin) * s)), max(0, int((y0 - margin) * s)), int((x1 + margin) * s), int((y1 + margin) * s))
    tile = im.crop(crop).copy()
    d = ImageDraw.Draw(tile)
    d.rectangle([(x0 * s - crop[0]) - 3, (y0 * s - crop[1]) - 3, (x1 * s - crop[0]) + 3, (y1 * s - crop[1]) + 3], outline=(220, 0, 0), width=3)
    tile.thumbnail((900, 360))
    label = f"{i + 1}: {band['line']}{band['offset_mm']:+} 長さ {band['length_mm']} 幅 {band['width_mm']} {band['kind']} {band.get('place')}"
    tiles.append((tile, label))
height = sum(t.height + 24 for t, _ in tiles) + 10
sheet = Image.new("RGB", (max([t.width for t, _ in tiles] + [400]) + 10, height), "white")
y = 5
d = ImageDraw.Draw(sheet)
for tile, label in tiles:
    d.text((5, y), label, fill=(0, 0, 0))
    sheet.paste(tile, (5, y + 18))
    y += tile.height + 24
sheet.save(out + ".png")
print(out + ".png", [label for _t, label in tiles])
