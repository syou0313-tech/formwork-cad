"""実際に出した帳票（内訳書・汎用の Excel・根拠書 PDF）の「値の根拠」を、製品のコードを使わずに読んで確かめる。

独立の数え方（evidence_coverage.py）と突き合わせる: 弱い部材の id・組ごとの部材の数と㎡・「根拠の一覧」の行の数と値の組・
面積の合計・根拠書の部材ごとの行の数。出力にかかった秒も残す。Excel は zip と XML だけで読む（ホストの python3 で動く）。
試験: test_report_evidence.py。答えの棚（shelf.py）が流すたびに使う（2026-11-24・根拠の計画の段 2）。
"""
from collections import Counter
from decimal import Decimal
import io
import re
import subprocess
import time
import xml.etree.ElementTree as ET
import zipfile

from evidence_coverage import FIELDS, GROUP, STRENGTH

SHEETS = ("根拠の弱い数量", "人の答えと既定の値", "根拠の一覧")
GROUP_JA = {"stated": "記載", "answer": "答え", "partial": "途中まで", "default": "既定", "weak": "弱い"}
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def sheets(content):
    """Excel の中身（シートの名前 → 行の一覧。行は 列の番号 → 値）"""
    with zipfile.ZipFile(io.BytesIO(content)) as book:
        shared = []
        if "xl/sharedStrings.xml" in book.namelist():
            shared = ["".join(t.text or "" for t in item.iter(_NS + "t"))
                      for item in ET.fromstring(book.read("xl/sharedStrings.xml")).findall(_NS + "si")]
        targets = {rel.get("Id"): rel.get("Target").lstrip("/")
                   for rel in ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))}
        out = {}
        for sheet in ET.fromstring(book.read("xl/workbook.xml")).iter(_NS + "sheet"):
            path = targets[sheet.get(_REL)]
            rows = []
            for row in ET.fromstring(book.read(path if path.startswith("xl/") else "xl/" + path)).iter(_NS + "row"):
                found = {}
                for cell in row.findall(_NS + "c"):
                    value, kind = cell.find(_NS + "v"), cell.get("t")
                    inline = cell.find(_NS + "is")
                    if cell.find(_NS + "f") is not None:
                        found["formula"] = True
                    if inline is not None:
                        item = "".join(t.text or "" for t in inline.iter(_NS + "t"))
                    elif value is None or value.text is None:
                        continue
                    else:
                        item = shared[int(value.text)] if kind == "s" else (value.text if kind in ("str", "b", "e")
                                                                            else Decimal(value.text))
                    found[_column(cell.get("r"))] = item
                rows.append(found)
            out[sheet.get("name")] = rows
        return out


def _column(reference):
    number = 0
    for letter in re.match(r"[A-Z]+", reference).group():
        number = number * 26 + ord(letter) - 64
    return number


def check_excel(content, found, mine, areas):
    """Excel の根拠の別紙と独立の数え方の違い（空なら一致）。found は evidence_coverage.measure、mine は同じく summary"""
    book = sheets(content)
    missing = [name for name in SHEETS if name not in book]
    if missing:
        return [f"別紙が無い: {'・'.join(missing)}"], {}
    differs = []
    formulas = sum(bool(row.get("formula")) for name in (*SHEETS, "控除の相手") for row in book.get(name, []))
    if formulas:
        differs.append(f"根拠の別紙に式の入った行が {formulas}")
    weak = book["根拠の弱い数量"]
    for group, label in GROUP_JA.items():
        row = next((item for item in weak if item.get(1) == label), {})
        if row.get(2) != mine[group]["members"] or abs(Decimal(row.get(3, -1)) - Decimal(mine[group]["area_m2"])) > Decimal("0.05"):
            differs.append(f"{label}: 帳票 {row.get(2)} 部材 {row.get(3)}㎡・独立 {mine[group]['members']} 部材 {mine[group]['area_m2']}㎡")
    start = next((i for i, item in enumerate(weak) if item.get(1) == "階"), len(weak))
    listed = {item.get(8) for item in weak[start + 1:]}
    expected = {mid for mid, row in found.items() if row["group"] == "weak"}
    if listed != expected:
        differs.append(f"弱い部材の一覧の違い {len(listed ^ expected)} 部材")
    rows = book["根拠の一覧"][1:]
    values = Counter((mid, GROUP_JA[GROUP[STRENGTH[row[field]]]]) for mid, row in found.items() for field in FIELDS if field in row)
    if Counter((row.get(20), row.get(8)) for row in rows) != values:
        differs.append(f"根拠の一覧の値ごとの組が違う（帳票 {len(rows)} 行・独立 {sum(values.values())} 値）")
    total = sum((row[4] for row in rows if isinstance(row.get(4), Decimal)), Decimal(0))
    expected_total = sum((Decimal(str(areas[mid])) for mid in found if areas.get(mid) is not None), Decimal(0))
    if abs(total - expected_total) > Decimal("0.05"):
        differs.append(f"根拠の一覧の面積 {total}・独立 {expected_total}")
    split = Counter((row.get(20), row.get(8)) for row in book["人の答えと既定の値"][1:])
    if split != Counter({key: n for key, n in values.items() if key[1] in ("答え", "既定")}):
        differs.append("人の答えと既定の値の行が、独立の数え方と違う")
    return differs, dict(weak_rows=len(listed), list_rows=len(rows), split_rows=sum(split.values()),
                         contact_rows=len(book["控除の相手"]) - 1 if "控除の相手" in book else None)


def check_pdf(content, members):
    printed = subprocess.run(["pdftotext", "-", "-"], input=content, capture_output=True, check=True, timeout=300).stdout.decode()
    count = len(re.findall(r"値の根拠: (?:記載|答え|途中まで|既定|弱い)", printed))
    return ([] if count == members else [f"根拠書の部材の根拠の行 {count}・部材 {members}"]), dict(pdf_members=count)


def measure(get, pid, found, mine, areas):
    """get(path) → (状態, 中身)。3 つの帳票を出し、違いと秒と件数を返す"""
    out, differs = {}, []
    for name, path in (("breakdown", "internal-breakdown"), ("excel", "excel"), ("pdf", "audit-report")):
        started = time.monotonic()
        status, content = get(f"/api/projects/{pid}/export/{path}")
        out[f"{name}_seconds"] = round(time.monotonic() - started, 1)
        out[f"{name}_bytes"] = len(content)
        if status != 200:
            differs.append(f"{path}: 状態 {status}")
            continue
        wrong, counts = check_pdf(content, len(found)) if name == "pdf" else check_excel(content, found, mine, areas)
        differs += [f"{path}: {item}" for item in wrong]
        out.update({f"{name}_{key}" if name != "pdf" else key: value for key, value in counts.items()})
    return dict(out, differs=differs)
