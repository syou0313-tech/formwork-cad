"""操作試験用の基礎伏図を作る。引数の新規ファイル1件にだけ書き込む。"""
import io
from pathlib import Path
import sys

from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

FONT = 'HeiseiMin-W3'


def synthetic_pdf():
    # 伏図では同一の立上り。3 か所で切断しても 3 枚の壁にはならない。
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(1000, 700), invariant=1)
    c.setTitle('Synthetic foundation plan')
    ink, teal = HexColor('#153048'), HexColor('#007D77')
    light, solid = HexColor('#D9E6EC'), HexColor('#A6E4DA')

    def label(x, y, text, size=14, color=ink, font=FONT):
        c.setFont(font, size)
        c.setFillColor(color)
        c.drawString(x, y, text)

    def block(x, y, w, h, color=light):
        c.setFillColor(color)
        c.rect(x, y, w, h, fill=1)

    c.setStrokeColor(ink)
    c.setLineWidth(1.2)
    c.rect(24, 24, 952, 652)
    c.line(24, 616, 976, 616)
    c.line(24, 84, 976, 84)
    c.line(622, 84, 622, 616)
    label(46, 638, '基礎伏図　立上り詳細', 22)
    label(682, 640, '操作試験用　架空の図面', 15, teal)
    label(900, 640, 'S-01', 15, ink, 'Helvetica-Bold')
    # 通りの間隔は X 方向 10 m・Y 方向 8 m。地中梁の幅 400 mm。
    for x in (110, 530):
        block(x - 8.4, 175, 16.8, 336)
    for y in (175, 511):
        block(110, y - 8.4, 420, 16.8)
        for x in (110, 530):
            block(x-33.6, y-33.6, 67.2, 67.2)
            label(x-9, y-5, 'F1', 13, ink, 'Helvetica')
    for x, y in ((295, 529), (295, 192), (130, 345), (484, 345)):
        label(x, y, 'FG1', 14, ink, 'Helvetica-Bold')
    block(110, 172.48, 420, 5.04, solid)
    c.setStrokeColor(teal)
    for x, mark in zip((188, 320, 452), 'ABC'):
        c.setDash(6, 3)
        c.line(x, 137, x, 226)
        c.setDash()
        for y in (123, 240):
            c.circle(x, y, 14)
            label(x-5, y-5, mark, 14, teal, 'Helvetica-Bold')
    label(210, 308, '立上り　長さ 10,000', 18, teal)
    c.line(320, 299, 372, 176)
    c.setStrokeColor(ink)
    c.line(110, 565, 530, 565)
    for x in (110, 530):
        c.line(x, 555, x, 575)
    label(292, 576, '10,000', 16, ink, 'Helvetica')
    c.line(60, 175, 60, 511)
    for y in (175, 511):
        c.line(51, y, 69, y)
    c.saveState()
    c.translate(51, 323)
    c.rotate(90)
    label(0, 0, '8,000', 16, ink, 'Helvetica')
    c.restoreState()
    for y in (439, 262):
        c.line(622, y, 976, y)
    for mark, y in zip('ABC', (524, 347, 170)):
        label(648, y+10, f'{mark}-{mark}断面図', 18)
        block(801, y-62, 48, 72)
        block(817.8, y+10, 14.4, 36, solid)
        c.line(773, y+10, 875, y+10)
        # 梁高さ 600、立上り高さ 300、厚さ 120。梁と立上りを同一縮尺で描く。
        # 梁上面を y+10 とし、下端を y-62 にそろえる。
        label(802, y-39, 'FG1', 12, ink, 'Helvetica')
        label(886, y+32, 'H 300', 14, teal, 'Helvetica-Bold')
        label(886, y+8, 't 120', 14, teal, 'Helvetica-Bold')
        label(886, y-33, '600', 14, ink, 'Helvetica')
    label(45, 48, 'FG1　400 × 600　　　 F1　1,600 × 1,600 × 450', 14)
    label(636, 48, '単位　mm　　　縮尺　図示なし', 14)
    c.showPage()
    c.save()
    return buf.getvalue()


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).suffix.lower() != ".pdf":
        raise SystemExit("使い方　python make_wall_sheet.py 基礎伏図.pdf")
    data = synthetic_pdf()
    with Path(sys.argv[1]).open("xb") as stream:
        stream.write(data)
