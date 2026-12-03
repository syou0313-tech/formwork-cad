"""保存した段を通常の入口で流し、社内向けと提出用の帳票の実物を確かめる。"""

from contextlib import closing
from decimal import Decimal, InvalidOperation
import subprocess
from unicodedata import normalize
from zipfile import BadZipFile

from openpyxl import load_workbook

from . import gates, pipeline_s8

EDITIONS = ("社内向け", "提出用")
FORMATS = {"Excel": "xlsx", "PDF": "pdf"}


def _inspect_excel(path, edition, expected_rows):
    with closing(load_workbook(path, read_only=True, data_only=True)) as book:
        if not {"Summary", "Details"}.issubset(book.sheetnames):
            raise ValueError("表紙または明細が不足しています")
        rows = book["Details"].values
        columns = set(next(rows, ()))
        private = {"状態", "図番"}
        if columns & private != (private if edition == "社内向け" else set()):
            raise ValueError("明細の列と帳票の種類が一致しません")
        count = sum(1 for _ in rows)
        if count != expected_rows:
            raise ValueError("明細行数と発行記録が一致しません")
        cover = list(book["Summary"].iter_rows(min_row=2, max_row=4, values_only=True))
        if [row[2] for row in cover[:2]] != ["m2", "m3"] or cover[2][0] != "帳票状態":
            raise ValueError("表紙の数量の単位または帳票状態を確認できません")
        totals = dict(zip(("㎡", "m³"), (row[1] for row in cover[:2])))
        if any(value is not None and type(value) not in (float, int) for value in totals.values()):
            raise ValueError("表紙の数量合計を読み取れません")
        info = {"ファイル": path.name, "明細行数": count, "シート数": len(book.sheetnames)}
        return info, totals, cover[2][1]


def _pages(stream):
    """pdftotext の頁区切りで渡す。メモリに置く本文は一頁分まで。"""
    lines = []
    for line in stream:
        for index, part in enumerate(line.split("\f")):
            if index:
                yield lines
                lines = []
            if part.strip():
                lines.append(normalize("NFKC", "".join(part.split())))
    if lines:
        yield lines


def _cover_totals(lines, partial):
    result = {}
    label = "計算済み小計" if partial else "合計"
    for unit, name in (("㎡", "型枠面積"), ("m³", "コンクリート体積")):
        prefix = name + label
        values = [line.removeprefix(prefix) for line in lines if line.startswith(prefix)]
        if len(values) != 1:
            raise ValueError(f"{name}の表紙の合計を読み取れません")
        value = values[0]
        if value == "未計算":
            result[unit] = None
        else:
            suffix = normalize("NFKC", unit)
            if not value.endswith(suffix):
                raise ValueError(f"{name}の単位が一致しません")
            result[unit] = Decimal(value.removesuffix(suffix))
    return result


def _inspect_pdf(path, status, edition, excel_totals):
    banner = normalize("NFKC", "".join(status.split())) if status != "確定" else ""
    pages = 0
    command = ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8") as proc:
        with proc.stdout as stream:
            for pages, lines in enumerate(_pages(stream), 1):
                if not lines or (banner and lines[0] != banner):
                    raise ValueError(f"{pages} 頁の先頭に帳票の印がありません")
                if pages == 1:
                    totals = _cover_totals(lines, bool(banner))
                    if any(totals[unit] != (None if value is None else Decimal(str(value)))
                           for unit, value in excel_totals.items()):
                        raise ValueError("Excel と PDF の数量合計が一致しません")
                    header = next((line for line in lines if line.startswith("名称型階面積")), "")
                    if not header or header.endswith("状態図番") != (edition == "社内向け"):
                        raise ValueError("表紙の明細の列と帳票の種類が一致しません")
        if proc.wait() or not pages:
            raise ValueError("帳票の頁を読み取れません")
    return {"ファイル": path.name, "頁数": pages, "仮の印を確認した頁数": pages if banner else 0}


def inspect_reports(out, measured):
    """第11段が発行した現行ファイルを開く。履歴の帳票を数えない。"""
    stage = measured["計算と帳票の測定"]
    manifest = stage["帳票のファイル"]
    folder = out / "S11-帳票"
    if not manifest:
        if measured["門"] == gates.GO or stage["帳票の発行行"]:
            raise ValueError("帳票の発行記録が不足しています")
        if any((folder / f"S11-{edition}.{suffix}").exists()
               for edition in EDITIONS for suffix in FORMATS.values()):
            raise ValueError("発行保留の帳票が現行の場所に残っています")
        return {"状態": "発行保留", "帳票": {}}

    if measured["門"] == gates.STOP:
        raise ValueError("停止した門に帳票の発行記録があります")
    if set(manifest) != set(EDITIONS) or any(set(manifest[edition]) != set(FORMATS) for edition in EDITIONS):
        raise ValueError("二種類の帳票の Excel または PDF の発行記録が不足しています")

    checked = {}
    covers = {}
    for edition in EDITIONS:
        checked[edition] = {}
        for kind, suffix in FORMATS.items():
            path = folder / f"S11-{edition}.{suffix}"
            if manifest[edition][kind] != path.name:
                raise ValueError(f"{edition}の{kind}のファイル名が発行記録と一致しません")
            try:
                if kind == "Excel":
                    info, totals, status = _inspect_excel(path, edition, stage["帳票の発行行"])
                    provisional = stage["測定"]["仮"]
                    if provisional and status != f"確定していない（仮 {provisional} 件）":
                        raise ValueError("表紙の仮の件数と段の記録が一致しません")
                    if not isinstance(status, str) or not (
                        status.startswith("確定していない") or (status == "確定" and measured["門"] == gates.GO)
                    ):
                        raise ValueError("表紙の印と段の門が一致しません")
                    covers[edition] = (totals, status)
                else:
                    info = _inspect_pdf(path, status, edition, totals)
                checked[edition][kind] = info
            except (OSError, ValueError, KeyError, InvalidOperation, BadZipFile) as exc:
                raise ValueError(f"{edition}の{kind}を検証できません（{exc}）") from exc
    if covers["社内向け"] != covers["提出用"]:
        raise ValueError("社内向けと提出用で表紙の数量合計または帳票状態が一致しません")
    compared = {unit: "未計算" if value is None else "一致" for unit, value in totals.items()}
    return {"状態": "発行確認", "帳票": checked, "合計の照合": compared}


def measure_stage(stage, pdf, out, *, answers=None, mock="normal", replay=None, **options):
    measured = pipeline_s8.measure_stage(stage, pdf, out, answers=answers, mock=mock, replay=replay, **options)
    if stage == "S11":
        measured["帳票の検証"] = inspect_reports(out, measured)
    return measured
