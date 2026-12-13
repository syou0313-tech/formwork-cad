"""合成した基礎伏図専用。部材別の採用値・未確定表示を実ファイルで照合する。"""
from collections import Counter
import csv
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
import sys
from uuid import UUID

from openpyxl import load_workbook
from pypdf import PdfReader


def check(condition, message):
    if not condition:
        raise ValueError(message)


def table(rows):
    header = next(rows)
    check(len(set(header)) == len(header), "見出しの重複")
    entries = {}
    for values in rows:
        row = dict(zip(header, values, strict=True))
        mid = UUID(row["id"])
        check(mid not in entries, "同じ部材が複数行")
        check(row["帳票状態"] == "未確定／計算済み小計", "明細の確定状態")
        check(row["calculation_status"] == "calculated" and row["area_source"] == "geometry_b", "採用元")
        entries[mid] = (row["name"], row["type"], row["floor_name"],
                        Decimal(str(row["formwork_area"])), Decimal(str(row["concrete_volume"])))
    return entries


def verify(stem):
    with stem.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
        entries = table(csv.reader(stream, strict=True))
    check(len(entries) == 9, "明細は基礎4個、基礎梁4本、壁1枚")
    area = sum(r[3] for r in entries.values())
    volume = sum(r[4] for r in entries.values())
    check(Counter((r[0], r[1], r[2]) for r in entries.values()) == Counter({
        ("FG1", "FGB", "1階"): 4, ("F1", "FND", "1階"): 4, ("腰壁", "HRW", "1階"): 1,
    }), "試験図の階・符号・種類別の部材数")
    book = load_workbook(stem.with_suffix(".xlsx"), read_only=True, data_only=False)
    try:
        check(table(iter(book["Details"].values)) == entries, "ExcelとCSVで部材別の採用値が異なります")
        summary = list(book["Summary"].values)
        for key, expected in (("Total Formwork Area（計算済み小計）", area),
                              ("Total Concrete Volume（計算済み小計）", volume)):
            values = [Decimal(str(row[1])) for row in summary if row[0] == key]
            check(values == [expected], "Excelの小計")
        check([r[1] for r in summary if r[0] == "帳票状態"] == ["未確定／計算済み小計"], "Excelの確定状態")
    finally:
        book.close()

    pdf = PdfReader(stem.with_suffix(".pdf"))
    text = re.sub(r"\s+", "", "".join(p.extract_text() for p in pdf.pages))
    check("帳票状態:未確定／計算済み小計" in text, "PDFの確定状態")
    check("接続していない端のみ計上" in text, "小口の条件が異なります")
    found = {}
    for name, kind, a, floor, mid, v in re.findall(
        r"(FG1|F1|腰壁)\((FGB|FND|HRW)\)[—−-]([\d.]+)m²出所:幾何B[^:]*階:([^:]+?)部材ID:([0-9a-f-]{36})採用体積:([\d.]+)m³", text
    ):
        identifier = UUID(mid)
        check(identifier not in found, "PDFに同じ部材が複数行")
        found[identifier] = (name, kind, floor, Decimal(a), Decimal(v))
    check(found == entries and text.count("部材ID:") == 9, "PDFとCSVで部材別の採用値が異なります")
    for label, expected in (("型枠面積計算済み小計（採用値）", area), ("コンクリート体積計算済み小計", volume)):
        check([Decimal(v) for v in re.findall(re.escape(label) + r":([\d.]+)m", text)] == [expected], "PDFの小計")

    # 入力時の参考は長辺2面。試験用の壁の両端に接続はなく、開口もない。
    length, height, thickness = Decimal("10"), Decimal("0.300"), Decimal("0.120")
    sides = 2 * length * height
    ends = 2 * thickness * height
    adopted = (sides + ends).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    walls = [r for r in entries.values() if r[1] == "HRW"]
    check(walls == [("腰壁", "HRW", "1階", adopted, length * height * thickness)], "小口を含む腰壁1枚の採用値")
    check("4面・対象部材との接触なし" in text.split("腰壁(HRW)")[-1].split("値の根拠")[0], "腰壁の面数と接触条件")
    check((area, volume) == (Decimal("59.23"), Decimal("13.152")), "試験用案件の小計から変化")
    print(f"明細{len(entries)}部材と未確定小計が3形式で一致。小計 {area}㎡・{volume}m³")
    print(f"腰壁1枚の独立検算　両側面 {sides}㎡ ＋ 両端 {ends}㎡ → 採用 {adopted}㎡・{walls[0][4]:.3f}m³")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
