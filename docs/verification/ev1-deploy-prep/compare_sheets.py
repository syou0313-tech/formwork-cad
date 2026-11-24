"""予行が残した帳票（Excel）の実ファイルを、前の版と新しい版で別紙ごとに全セル比べる（2026-11-24 第 117 回）。

予行の判定「帳票の数量が変わらない」は、小数が 1 つでも増えると不合格にする。別紙を足す版では、意図した追加も不合格になる。
ここでは「前からある別紙は全セル同じ・並びも同じ」と「増えた別紙は EXPECTED だけ」を確かめる。予行の判定は書き換えない。
使い方: docker run --rm --pull never --network none --read-only --tmpfs /tmp -v ~/backups/formwork-cad/ev1-deploy-prep:/d:ro \
  -i --entrypoint python formwork-cad-backend:constraints-check-20261110 - < compare_sheets.py > compare-result.json
"""
import json
from pathlib import Path

from openpyxl import load_workbook

EXPECTED = ["根拠の弱い数量", "人の答えと既定の値", "根拠の一覧", "控除の相手"]
files = {}
for path in sorted(Path("/d/exports-old").glob("*.xlsx")):
    old, new = load_workbook(path), load_workbook(Path("/d/exports-new") / path.name)
    different = 0
    for name in old.sheetnames:
        if name not in new.sheetnames:
            different += 1
            continue
        a, b = old[name], new[name]
        for row in range(1, max(a.max_row, b.max_row) + 1):
            for column in range(1, max(a.max_column, b.max_column) + 1):
                different += a.cell(row, column).value != b.cell(row, column).value
    files[path.name] = {"old_sheets": len(old.sheetnames), "order_kept": new.sheetnames[:len(old.sheetnames)] == old.sheetnames,
                        "added_sheets_are_expected": new.sheetnames[len(old.sheetnames):] == EXPECTED,
                        "different_cells_in_old_sheets": different}
print(json.dumps({"files": len(files), "passed": bool(files) and all(
    f["order_kept"] and f["added_sheets_are_expected"] and not f["different_cells_in_old_sheets"] for f in files.values()),
    "detail": files}, ensure_ascii=False, indent=1))
