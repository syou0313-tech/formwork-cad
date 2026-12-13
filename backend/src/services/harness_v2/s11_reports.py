"""同じ数量記録から出す社内向けと提出用の明細・表紙・手拾いの付録。"""

from __future__ import annotations

from base64 import b64decode
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from itertools import groupby
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Image as PdfImage
from reportlab.platypus import (
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)

from ..export_service import ExportService
from . import manual_quantity
from .s11_calculation import UNITS, missing_proof_fields, proof_crop, quantity

DETAIL_COLUMNS = ("name", "type", "floor_name", "formwork_area", "concrete_volume")
AMOUNT_COLUMNS = dict(zip(UNITS, DETAIL_COLUMNS[-2:]))
PDF_LABELS = ("名称", "型", "階", "面積 (m²)", "体積 (m³)")
PDF_TABLE_ROWS = 256
PDF_REFERENCE_LINES = 24
PDF_GROUP_MIN = 10
PDF_PROVISIONAL_MIN = 1000
PDF_LONG_FIELD = 8192
EXCEL_TEXT_LIMIT = 32767
KNOWN_TYPES = (
    "独立基礎",
    "布基礎",
    "べた基礎",
    "基礎",
    "基礎梁",
    "基礎柱",
    "基礎の上の台",
    "柱",
    "大梁",
    "小梁",
    "梁",
    "床板",
    "床",
    "壁",
    "階段",
)


def category(value):
    return value.get("区分") or (value["種類"] if value.get("種類") in KNOWN_TYPES else "その他")


def amount_totals(details):
    """部材単位で丸め済みの値を十進で合算する。量が一件も無ければ空欄を保つ。"""
    totals = {}
    for unit, column in AMOUNT_COLUMNS.items():
        values = [Decimal(str(row[column])) for row in details if quantity(row.get(column))]
        totals[unit] = float(sum(values)) if values else None
    return totals


def hand_pick_proofs(records):
    complete, missing = [], {}
    for row in records:
        if row["状態"] != "手拾い":
            continue
        fields = missing_proof_fields(row)
        if fields:
            missing[row["番号"]] = fields
        else:
            complete.append(
                {key: deepcopy(row[key]) for key in ("番号", "対象", "手拾いの証明", "頼った値")}
            )
    return {"一覧": complete, "不足": missing}


def _detail(row):
    value = row["値"]
    kind = value.get("種類")
    return {
        "name": value["符号"],
        "type": kind if kind in KNOWN_TYPES else "その他",
        "floor_name": value.get("階識別子") or "",
        **{column: value[unit] for unit, column in AMOUNT_COLUMNS.items()},
    }


def format_reports(quantities, records):
    """数量行と、表紙・手拾いを数える元の記録を渡す。証明不足なら帳票を組み立てない。"""
    by_number = {row["番号"]: row for row in records}
    # 数量側で保留になった部材も覆う。元の記録と数量で同じ仮や手拾いを二度数えない。
    counts = dict(by_number)
    for row in quantities:
        number = row["値"]["部材の記録"]
        original = counts.get(number)
        if original is None or original["状態"] == "確定":
            counts[number] = row
    proof = hand_pick_proofs(counts.values())
    if proof["不足"]:
        raise ValueError(f"手拾いの証明に不足がある: {proof['不足']}")
    provisional = [row for row in counts.values() if row["状態"] == "仮"]
    unknown = sum(row["状態"] == "不明" for row in counts.values())
    with_quantity = {row["値"]["部材の記録"] for row in quantities}
    unresolved_amounts = sum(any(row["値"][unit] is None for unit in UNITS) for row in quantities)
    unresolved_amounts += sum(row["番号"] not in with_quantity for row in proof["一覧"])
    manual_count = len(proof["一覧"])
    banner = ""
    if provisional:
        banner = f"確定していない（仮 {len(provisional)} 件）"
    elif unknown or unresolved_amounts:
        banner = "確定していない（未確認・未計算あり）"
    cover = {
        "仮": len(provisional),
        "手拾い": manual_count,
        "不明": unknown,
        "未計算の部材": unresolved_amounts,
        "頁上の印": banner,
    }
    details = [_detail(row) for row in quantities]
    internal = [
        {
            **detail,
            "状態": row["状態"],
            "図番": row["根拠の位置"].get("図番") or row["根拠の位置"].get("頁"),
            "根拠の記録": row["番号"],
            "区分": category(row["値"]),
            "部材の種類": row["値"].get("種類"),
        }
        for row, detail in zip(quantities, details)
    ]
    others = [row for row in internal if row["type"] == "その他"]
    totals = amount_totals(details)
    if others:
        subtotal = amount_totals(others)
        total = {"name": "その他", "type": "その他", "floor_name": "",
                 **{column: subtotal[unit] for unit, column in AMOUNT_COLUMNS.items()}}
        details = [row for row in details if row["type"] != "その他"] + [total]
        internal = [row for row in internal if row["type"] != "その他"] + [{
            **total, "状態": "", "図番": None, "根拠の記録": None, "区分": "その他",
        }]
    common = {"表紙": cover, "合計": totals, "手拾い": proof["一覧"]}
    return {
        "社内向け": {
            **deepcopy(common),
            "明細": internal,
            "その他の内訳": others,
            "仮": [
                {
                    key: deepcopy(row[key])
                    for key in ("番号", "対象", "理由", "根拠の位置", "頼った値")
                }
                for row in provisional
            ],
        },
        "提出用": {**common, "明細": details},
    }


def _cover_lines(model):
    cover = model["表紙"]
    lines = [f"仮 {cover['仮']} 件・手拾い {cover['手拾い']} 件"]
    if cover["不明"] or cover["未計算の部材"]:
        lines.append(f"不明 {cover['不明']} 件・未計算の部材 {cover['未計算の部材']} 件")
    return lines


def _proof_values(row):
    proof = row["手拾いの証明"]
    place = proof["場所"]
    crop = proof_crop(place)
    grid = place["通り"]
    at = (
        " / ".join(
            "–".join(grid[axis]) if isinstance(grid[axis], list) else grid[axis]
            for axis in ("X", "Y")
        )
        if isinstance(grid, dict)
        else grid
    )
    image = crop.get("画像の参照") or "切り出し画像"
    ways = " → ".join(
        f"{way['道']} {way.get('理由') or way.get('足りない物')}" if isinstance(way, dict) else way
        for way in proof["試した道"]
    )
    reply = proof["問いと答え"]
    answer = reply
    if isinstance(reply, dict):
        answer = (
            f"聞いていない（{reply['理由']}）"
            if reply["答え"] == "聞いていない"
            else f"{reply.get('問いの番号') or reply.get('番号')} {reply['答え']}"
        )
    return [
        row["番号"],
        f"{place['図番']} / {at} / {image}",
        proof["手"],
        ways,
        answer,
        "、".join(row["頼った値"]),
    ]


def _proof_image(row):
    entry = proof_crop(row["手拾いの証明"]["場所"]).get("画像_png")
    if not manual_quantity.png_crop(entry):
        return None
    return BytesIO(b64decode(entry, validate=True) if isinstance(entry, str) else entry)


def _appendices(model):
    if model["手拾い"]:
        yield (
            "手拾い",
            ["番号", "場所", "手", "試した道", "問いと答え", "根拠の記録"],
            [_proof_values(row) for row in model["手拾い"]],
        )
    if model.get("仮"):
        yield (
            "仮",
            ["番号", "対象", "図番", "理由", "根拠の記録"],
            [
                [
                    row["番号"],
                    row["対象"],
                    row["根拠の位置"].get("頁"),
                    row["理由"],
                    "、".join(row["頼った値"]),
                ]
                for row in model["仮"]
            ],
        )


def write_appendix(sheet, columns, rows):
    """Excel のセル上限で末尾が消える前に、原文を連番の別シートに分ける。"""
    sheet.append(columns)
    extra = None
    next_row = 2
    for index, row in enumerate(rows, 2):
        values = list(row)
        for col, value in enumerate(row):
            if not isinstance(value, str) or len(value) <= EXCEL_TEXT_LIMIT:
                continue
            if extra is None:
                extra = sheet.parent.create_sheet(f"{sheet.title}の長文")
                extra.append(["元の行", "元の列", "順番", "原文（順番に連結）"])
                extra.column_dimensions["B"].width = 25
                extra.column_dimensions["D"].width = 100
                extra.print_title_rows = "1:1"
                extra.oddHeader.center.text = sheet.oddHeader.center.text
            first = next_row
            for part, offset in enumerate(range(0, len(value), EXCEL_TEXT_LIMIT), 1):
                extra.append([index, columns[col], part, value[offset:offset + EXCEL_TEXT_LIMIT]])
                extra.cell(next_row, 4).data_type = "s"
                next_row += 1
            values[col] = f"全文は「{extra.title}」{first}～{next_row - 1}行"
        sheet.append(values)
        for col in range(1, len(values) + 1):
            cell = sheet.cell(index, col)
            if cell.data_type == "f":
                cell.data_type = "s"


def print_ranges(rows, key):
    """同じ内容が連続する場合だけまとめ、Excel の元の行範囲をそのまま引けるようにする。"""
    for kind, indices in groupby(range(len(rows)), key):
        start = next(indices)
        stop = start + 1 + sum(1 for _ in indices)
        if kind is not None and stop - start >= PDF_GROUP_MIN:
            yield start, stop
        else:
            for i in range(start, stop):
                yield i, i + 1


def _provisional_summary(rows, records):
    def key(i):
        _, target, page, reason, _ = rows[i]
        if (len(rows) >= PDF_PROVISIONAL_MIN and target
                and page not in (None, "", "不明") and reason):
            return target, page, records[i]["根拠の位置"].get("図番"), reason

    for start, stop in print_ranges(rows, key):
        number, target, page, reason, refs = rows[start]
        if stop - start > 1:
            number = f"仮 {stop - start} 件"
            refs = f"番号・根拠はExcel「仮」{start + 2}〜{stop + 1}行"
        elif len(refs) > PDF_LONG_FIELD:
            refs = f"根拠 {len(records[start]['頼った値'])} 件はExcel「仮」{start + 2}行"
        yield [number, target, page, reason, refs]


def _excel(model):
    cols = (*DETAIL_COLUMNS, *(("状態", "図番") if "仮" in model else ()))
    details = [{key: row[key] for key in cols} for row in model["明細"]]
    banner = model["表紙"]["頁上の印"]
    page_header = banner or model["表紙"].get("開発時の注記")
    totals = model["合計"]
    workbook = load_workbook(
        ExportService.export_excel(
            {
                "details": details,
                "total_formwork_area": totals["㎡"],
                "total_concrete_volume": totals["m³"],
                "report_status": "draft",
            }
        )
    )
    summary = workbook["Summary"]
    if banner:
        summary["A2"] = "Total Formwork Area（計算済み小計）"
        summary["A3"] = "Total Concrete Volume（計算済み小計）"
    summary["B4"] = banner or "確定"
    summary["B5"] = " ／ ".join(_cover_lines(model))
    sheet = workbook["Details"]
    if not details:
        for index, col in enumerate((*cols, "帳票状態", "注意", "積算の扱い", "計算状態・理由"), 1):
            sheet.cell(1, index, col)
        sheet.delete_rows(2)
    else:
        column = len(cols) + 1
        for index in range(2, len(details) + 2):
            sheet.cell(index, column, banner or "確定")
            sheet.cell(index, column + 1, " ／ ".join(_cover_lines(model)))
            status = model["明細"][index - 2].get("状態")
            missing = sum(cell.value is None for cell in sheet[index][3:5])
            if missing:
                sheet.cell(index, column + 3, "未計算" if missing == 2 else "一部未計算")
            elif status == "仮":
                sheet.cell(index, column + 3, "仮")
    for title, columns, rows in _appendices(model):
        sheet = workbook.create_sheet(title)
        if title == "仮":
            write_appendix(sheet, columns, rows)
        else:
            sheet.append(columns)
            for row in rows:
                sheet.append(row)
        if title == "手拾い":
            for index, row in enumerate(model["手拾い"], 2):
                if crop := _proof_image(row):
                    image = ExcelImage(crop)
                    scale = min(1, 170 / image.width, 70 / image.height)
                    image.width, image.height = image.width * scale, image.height * scale
                    sheet.add_image(image, f"G{index}")
                    sheet.cell(1, 7, "切り出し画像")
                    sheet.row_dimensions[index].height = 58
        for cells in sheet.columns:
            sheet.column_dimensions[cells[0].column_letter].width = 28
            for cell in cells:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    for sheet in workbook.worksheets:
        if page_header:
            sheet.oddHeader.center.text = page_header
        sheet.print_title_rows = "1:1"
        for cells in sheet.iter_rows():
            for cell in cells:
                if cell.data_type == "f":
                    cell.data_type = "s"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _pdf_provisional_rows(rows, reference_width, font_size):
    # 参照が多い行を少しずつ継続行に載せ、段落全体の改頁ごとの折り直しを避ける。
    limit = max(1, int((reference_width - 12) / font_size)) * PDF_REFERENCE_LINES
    for *fields, references in rows:
        if len(references) <= limit:
            yield [*fields, references]
            continue
        fragment = ""
        for index, number in enumerate(references.split("、")):
            token = f"、{number}" if index else number
            if fragment and len(fragment) + len(token) > limit:
                yield [*fields, fragment]
                fields = [""] * len(fields)
                fragment = ""
            fragment += token
        yield [*fields, fragment]


def _pdf(model):
    font = "HeiseiKakuGo-W5"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    cell_style = ParagraphStyle("明細", fontName=font, fontSize=9, leading=13, wordWrap="CJK")
    heading_style = ParagraphStyle("表題", parent=cell_style, fontSize=15, leading=21)

    def paragraph(value, style=cell_style):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def tables(columns, rows, widths):
        # ページ分割時に残りの全行から表を作り直す範囲を抑える。
        for start in range(0, max(1, len(rows)), PDF_TABLE_ROWS):
            if start:
                yield PageBreak()
            batch = rows[start:start + PDF_TABLE_ROWS]
            contents = [
                [paragraph(value) if not isinstance(value, list) else value for value in row]
                for row in (columns, *batch)
            ]
            table = LongTable(contents, colWidths=widths, repeatRows=1, splitInRow=1)
            table.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
                    ]
                )
            )
            yield table

    buffer = BytesIO()
    layout = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        topMargin=61,
        bottomMargin=40,
        leftMargin=42,
        rightMargin=42,
        title="型枠積算結果レポート",
    )

    def headers(canvas, doc):
        if banner := model["表紙"]["頁上の印"] or model["表紙"].get("開発時の注記"):
            canvas.setFont(font, 10)
            canvas.drawString(doc.leftMargin, A4[1] - 35, banner)

    label = "計算済み小計" if model["表紙"]["頁上の印"] else "合計"
    totals = (
        f"{name}{label}  {model['合計'][unit]} {unit}"
        if model["合計"][unit] is not None
        else f"{name}{label}  未計算"
        for name, unit in zip(("型枠面積", "コンクリート体積"), UNITS)
    )
    flow = [
        paragraph("型枠積算結果レポート", heading_style),
        *(paragraph(line) for line in (*_cover_lines(model), *totals)),
        Spacer(1, 14),
    ]
    internal = "仮" in model
    rows = [
        [row[key] if row[key] is not None else "未計算" for key in DETAIL_COLUMNS]
        + ([row["状態"], row["図番"] or ""] if internal else [])
        for row in model["明細"]
    ]
    columns = [*PDF_LABELS, *(("状態", "図番") if internal else ())]
    widths = (106, 66, 68, 67, 67, 49, 70) if internal else (119, 78, 90, 100, 106)
    flow.extend(tables(columns, rows, widths))
    for title, columns, rows in _appendices(model):
        widths = [493 / len(columns)] * len(columns)
        if title == "仮":
            if len(rows) >= PDF_PROVISIONAL_MIN:
                title = f"仮 {len(rows)} 件（同じ対象・図番・理由の連続行を集約）"
            rows = _provisional_summary(rows, model["仮"])
            rows = list(_pdf_provisional_rows(rows, widths[-1], cell_style.fontSize))
        if title == "手拾い":
            for proof, row in zip(model["手拾い"], rows):
                if crop := _proof_image(proof):
                    row[1] = [
                        paragraph(row[1]),
                        PdfImage(crop, width=66, height=54, kind="proportional"),
                    ]
        flow.extend((PageBreak(), paragraph(title, heading_style)))
        flow.extend(tables(columns, rows, widths))
    layout.build(flow, onFirstPage=headers, onLaterPages=headers)
    return buffer.getvalue()


def render_report(model):
    """合成記録で使える明細の Excel と確認用 PDF。ファイルは呼び出し元で保存する。"""
    return _excel(model), _pdf(model)
