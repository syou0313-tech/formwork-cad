"""予行が出した帳票（Excel）の実ファイルを、前の版と新しい版で別紙ごとに全セル比べる（2026-11-24 第 117 回・第 119 回に予行へ組み込み）。

別紙を足す版では、意図した追加の小数も「数量の変化」に数えられる（答 C-018）。ここでは「前からある別紙は全セル同じ・並びも同じ」と
「増えた別紙は、反映の前に書いた名前だけ」を確かめる。予行（rehearsal.py）が、段の added-sheets.json のある時だけ呼ぶ。
openpyxl のある入れ物の中で動かす: python compare_sheets.py <前の置き場> <新しい置き場> '["増える別紙", ...]'
"""
import json
import sys
from pathlib import Path


def compare_books(old, new, expected):
    different = missing = 0
    for name in old.sheetnames:
        if name not in new.sheetnames:
            missing += 1
            continue
        a, b = old[name], new[name]
        for row in range(1, max(a.max_row, b.max_row) + 1):
            for column in range(1, max(a.max_column, b.max_column) + 1):
                different += a.cell(row, column).value != b.cell(row, column).value
    return {"old_sheets": len(old.sheetnames), "old_sheets_missing": missing,
            "order_kept": new.sheetnames[:len(old.sheetnames)] == old.sheetnames,
            "added_sheets_are_expected": new.sheetnames[len(old.sheetnames):] == list(expected),
            "different_cells_in_old_sheets": different}


def book_passed(item):
    return bool(item["old_sheets"] and not item["old_sheets_missing"] and item["order_kept"]
                and item["added_sheets_are_expected"] and item["different_cells_in_old_sheets"] == 0)


def compare_folders(old, new, expected):
    from openpyxl import load_workbook
    names = sorted({p.name for p in old.glob("*.xlsx")} | {p.name for p in new.glob("*.xlsx")})
    files = {}
    for name in names:
        if not (old / name).exists() or not (new / name).exists():
            files[name] = {"passed": False, "missing_in": "new" if (old / name).exists() else "old"}
            continue
        item = compare_books(load_workbook(old / name), load_workbook(new / name), expected)
        files[name] = {"passed": book_passed(item), **item}
    return {"expected_added_sheets": list(expected), "files": len(files),
            "passed": bool(files) and all(f["passed"] for f in files.values()), "detail": files}


if __name__ == "__main__":
    print(json.dumps(compare_folders(Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3])), ensure_ascii=False))
