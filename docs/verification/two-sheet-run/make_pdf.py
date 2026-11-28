"""初回の通しの合成基礎伏図を先頭に置き、合成の土間伏図を 1 頁足す。"""
import io
import runpy
import sys

from pypdf import PdfWriter
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

# 初回の道具は PDF を標準出力の buffer へ書く。
class PdfOutput:
    buffer = io.BytesIO()


stdout = sys.stdout
try:
    sys.stdout = PdfOutput()
    runpy.run_path("/first-run/make_pdf.py")
finally:
    sys.stdout = stdout

pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
page = io.BytesIO()
sheet = canvas.Canvas(page, pagesize=landscape(A3))
width, height = landscape(A3)
sheet.setFont("HeiseiKakuGo-W5", 16)
sheet.drawString(0.68 * width, 0.05 * height, "図名　土間伏図")
sheet.rect(0.32 * width, 0.40 * height, 0.36 * width, 0.28 * height)
sheet.drawString(0.35 * width, 0.49 * height, "S1  土間  4000×3000  厚150  天端 GL-100")
sheet.drawString(0.35 * width, 0.34 * height, "地盤上に打設。基礎梁の後に打つ。")
sheet.save()

document = PdfWriter()
document.append(PdfOutput.buffer)
document.append(page)
combined = io.BytesIO()
document.write(combined)
stdout.buffer.write(combined.getvalue())
