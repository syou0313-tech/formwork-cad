"""report_evidence.py（帳票の根拠の別紙を、製品のコードを使わずに読む）の試験。わざと作った Excel だけで確かめる。
ホストの python3 で: python3 test_report_evidence.py（この置き場で）"""
from decimal import Decimal
import io
import sys
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evidence_coverage as V  # noqa: E402
import report_evidence as R  # noqa: E402

FOUND = {"a": {"width": "none", "level": "default", "group": "weak"}, "b": {"width": "human_reason", "group": "answer"}}
AREAS = {"a": "10.25", "b": None}


def book(weak_ids=("a",), weak_area=Decimal("10.25"), rows=None, split=None, formula=False):
    rows = rows if rows is not None else [("10.25", "弱い", "a"), (None, "既定", "a"), ("未計算", "答え", "b")]
    split = split if split is not None else [("未計算", "答え", "b"), ("10.25", "既定", "a")]
    listing = lambda items: [["見出し"]] + [[None] * 3 + [Decimal(area) if area and area != "未計算" else area] + [None] * 3 + [group]
                                          + [None] * 11 + [mid] for area, group, mid in items]
    groups = [["組"]] + [[label, Decimal(n), area, None] for label, n, area in (
        ("記載", 0, Decimal(0)), ("答え", 1, Decimal(0)), ("途中まで", 0, Decimal(0)), ("既定", 0, Decimal(0)), ("弱い", 1, weak_area))]
    content = {"根拠の弱い数量": groups + [["階"]] + [[None] * 7 + [mid] for mid in weak_ids],
               "人の答えと既定の値": listing(split), "根拠の一覧": listing(rows)}
    out = io.BytesIO()
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {main} xmlns:r="{rel}"><sheets>' + "".join(
            f'<sheet name="{name}" sheetId="{i}" r:id="r{i}"/>' for i, name in enumerate(content)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
            f'<Relationship Id="r{i}" Target="/xl/worksheets/s{i}.xml"/>' for i in range(len(content))) + "</Relationships>")
        for i, lines in enumerate(content.values()):
            xml = []
            for n, line in enumerate(lines, 1):
                cells = [f'<c r="{chr(65 + k)}{n}"><v>{v}</v></c>' if isinstance(v, Decimal)
                         else f'<c r="{chr(65 + k)}{n}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
                         for k, v in enumerate(line) if v is not None]
                if formula and n == 2:
                    cells.append(f'<c r="Z{n}"><f>1+1</f><v>2</v></c>')
                xml.append(f'<row r="{n}">{"".join(cells)}</row>')
            z.writestr(f"xl/worksheets/s{i}.xml", f'<worksheet {main}><sheetData>{"".join(xml)}</sheetData></worksheet>')
    return out.getvalue()


def check(content):
    return R.check_excel(content, FOUND, V.summary(FOUND, AREAS), AREAS)


class ReportEvidence(unittest.TestCase):
    def test_same(self):
        differs, counts = check(book())
        self.assertEqual(differs, [])
        self.assertEqual((counts["weak_rows"], counts["list_rows"], counts["split_rows"]), (1, 3, 2))

    def test_each_difference_is_found(self):
        for name, content in {
                "弱い部材が一覧から落ちる": book(weak_ids=()), "弱い面積が違う": book(weak_area=Decimal("10.00")),
                "値が 1 つ落ちる": book(rows=[("10.25", "弱い", "a"), ("未計算", "答え", "b")]),
                "弱い値を途中までと書く": book(rows=[("10.25", "途中まで", "a"), (None, "既定", "a"), ("未計算", "答え", "b")]),
                "面積が 2 度出る": book(rows=[("10.25", "弱い", "a"), ("10.25", "既定", "a"), ("未計算", "答え", "b")]),
                "未計算を数量にする": book(rows=[("10.25", "弱い", "a"), (None, "既定", "a"), ("50", "答え", "b")]),
                "既定が抜ける": book(split=[("未計算", "答え", "b")]), "式が入る": book(formula=True)}.items():
            with self.subTest(name):
                self.assertEqual(len(check(content)[0]), 1)

    def test_missing_sheet(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>')
            z.writestr("xl/_rels/workbook.xml.rels", "<Relationships/>")
        self.assertIn("別紙が無い", check(out.getvalue())[0][0])

    def test_a_failed_export_is_a_difference(self):
        out = R.measure(lambda path: (500, b""), "p", FOUND, V.summary(FOUND, AREAS), AREAS)
        self.assertEqual(len(out["differs"]), 3)


if __name__ == "__main__":
    unittest.main()
