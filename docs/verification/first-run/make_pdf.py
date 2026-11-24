"""合成の基礎伏図 1 頁（顧客の図面ではない）。backend のイメージの中で動かし、標準出力へ PDF を書く。

通り芯 X1〜X2（7,000）・Y1〜Y2（6,000）、独立基礎 F1×4（1500×1500×600）・F2×1（1000×1000・厚さの記載なし）、基礎梁 FG1×4（400×800）。
図枠の「図名」の右に「基礎伏図」の文字があるので、頁の種類は AI を使わずに決まる。
"""
import io
import sys

from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
width, height = landscape(A3)
blob = io.BytesIO()
pdf = canvas.Canvas(blob, pagesize=(width, height))
text = lambda x, y, value, size=12: (pdf.setFont("HeiseiKakuGo-W5", size), pdf.drawString(width * x, height * (1 - y), value))
xs, ys = (0.28, 0.72), (0.66, 0.26)      # 頁に対する割合（上が 0）
pdf.setLineWidth(0.6)
for x, label in zip(xs, ("X1", "X2")):
    pdf.line(width * x, height * 0.2, width * x, height * 0.86)
    text(x - 0.006, 0.83, label)
for y, label in zip(ys, ("Y1", "Y2")):
    pdf.line(width * 0.16, height * (1 - y), width * 0.84, height * (1 - y))
    text(0.13, y, label)
text(0.48, 0.86, "7,000")
text(0.09, 0.46, "6,000")
for x in xs:
    for y in ys:
        pdf.rect(width * x - 36, height * (1 - y) - 36, 72, 72)
        text(x + 0.035, y - 0.045, "F1")
for y in ys:
    for dy in (-11, 11):
        pdf.line(width * xs[0] + 36, height * (1 - y) + dy, width * xs[1] - 36, height * (1 - y) + dy)
    text(0.49, y - 0.02, "FG1")
for x in xs:
    for dx in (-11, 11):
        pdf.line(width * x + dx, height * (1 - ys[0]) + 36, width * x + dx, height * (1 - ys[1]) - 36)
    text(x + 0.015, 0.46, "FG1")
pdf.rect(width * 0.5 - 24, height * 0.54 - 24, 48, 48)
text(0.53, 0.44, "F2")
text(0.05, 0.92, "F1 1500x1500x600  天端 GL-600    F2 1000x1000  天端 GL-600    FG1 400x800  天端 GL-100")
pdf.rect(width * 0.62, height * 0.02, width * 0.36, height * 0.07)
text(0.64, 0.95, "図名")
text(0.68, 0.95, "基礎伏図")
text(0.86, 0.95, "縮尺")
text(0.90, 0.95, "1/100")
pdf.showPage()
pdf.save()
sys.stdout.buffer.write(blob.getvalue())
