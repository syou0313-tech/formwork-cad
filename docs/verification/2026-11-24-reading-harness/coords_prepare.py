#!/usr/bin/env python3
"""段 0 の 3（位置の答え方）の入力を作る。AI も製品のコードも使わない。

  coords_prepare.py <PDF> <頁> <名前> <出力の場所> [符号の数]
出力: <名前>.full.png（200dpi＝製品の取込と同じ絵）・<名前>.fit.png（API が縮めない最大へ手元で縮めた絵）・
<名前>.json（通り芯の記号の文字の位置〈正解〉・符号の文字の位置の一覧）。位置は PDF の文字の層から（左上 0,0・右下 1,1）。
"""
import json
import math
from pathlib import Path
import re
import subprocess
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "2026-11-11-real-reading"))
from crop import MAX_EDGE, MAX_TOKENS, image_tokens  # noqa: E402
import reading_key  # noqa: E402

pdf, page, name, out = sys.argv[1], int(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
count = int(sys.argv[5]) if len(sys.argv) > 5 else 0
out.mkdir(parents=True, exist_ok=True)
w, h, words = reading_key.page_words(pdf, page)
subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile", "-r", "200", "-png", pdf, str(out / f"{name}.full")], check=True)
full = Image.open(out / f"{name}.full.png")
scale = min(1.0, MAX_EDGE / max(full.size))
while True:
    size = (round(full.width * scale), round(full.height * scale))
    if image_tokens(*size) <= MAX_TOKENS:
        break
    scale -= 0.0005
full.resize(size, Image.Resampling.LANCZOS).save(out / f"{name}.fit.png")
grid, symbols = {}, []
for x0, y0, x1, y1, t in words:
    at = [round((x0 + x1) / 2 / w, 5), round((y0 + y1) / 2 / h, 5)]
    if reading_key.GRID.match(t):
        grid.setdefault(t, []).append(at)
    elif reading_key.SYMBOL.match(t):
        symbols.append({"s": t, "x": at[0], "y": at[1], "r": 1 if len(t) >= 2 and (y1 - y0) > (x1 - x0) * 1.3 else 0})
# 通り芯の線の向き: 同じ頭の文字の記号が横に並べば縦の線（x が位置）、縦に並べば横の線（y が位置）
truth = {}
for head in {re.match(r"[A-Z]+", t)[0] for t in grid}:
    group = {t: v for t, v in grid.items() if re.match(r"[A-Z]+", t)[0] == head}
    spread = [len({round(p[i], 2) for v in group.values() for p in v}) for i in (0, 1)]   # 値の種類の多い向きが、線の並ぶ向き
    for t, places in group.items():
        values = [p[0 if spread[0] > spread[1] else 1] for p in places]
        assert max(values) - min(values) < 0.002, (t, values)   # 両端の記号が同じ位置に並ぶ（折れた引き出しの記号は正解にしない）
        truth[t] = {"axis": "x" if spread[0] > spread[1] else "y", "at": sum(values) / len(values)}
symbols.sort(key=lambda s: (round(s["y"], 2), s["x"]))
picked = symbols if not count else [symbols[i * len(symbols) // count] for i in range(count)]
labels = [{"i": n + 1, **s} for n, s in enumerate(picked)]
(out / f"{name}.json").write_text(json.dumps({"page_pt": [w, h], "full": full.size, "fit": size, "grid": truth,
                                              "symbols_on_page": len(symbols), "labels": labels}, ensure_ascii=False, indent=1))
print(name, "full", full.size, "fit", size, image_tokens(*size), "通り芯", len(truth), "符号", len(labels), "/", len(symbols))
