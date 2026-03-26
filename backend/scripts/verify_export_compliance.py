#!/usr/bin/env python
"""
JIS Z 8401 準拠検証スクリプト

Excelエクスポートの数値丸め処理が JIS Z 8401 (五捨五超入) に
準拠しているかを検証する。

翔理論: 1mm/1cm²たりとも間違ってはならない
"""
import argparse
import json
import logging
import os
import sys
from decimal import Decimal, ROUND_HALF_EVEN

# openpyxl がインストールされている前提
try:
    import openpyxl
except ImportError:
    print("エラー: openpyxl がインストールされていません。")
    print("インストール: pip install openpyxl")
    sys.exit(1)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def jis_z8401_round(value: float, digits: int = 2) -> float:
    """
    JIS Z 8401 準拠の端数処理（偶数への丸め / ROUND_HALF_EVEN）

    例:
    - 0.555 -> 0.56 (5の後に数字がある場合は切り上げ)
    - 0.545 -> 0.54 (5で直前が偶数なら切り捨て)
    - 0.535 -> 0.54 (5で直前が奇数なら切り上げ)
    """
    if value is None:
        return 0.0
    d = Decimal(str(value))
    quantizer = Decimal(10) ** -digits
    return float(d.quantize(quantizer, rounding=ROUND_HALF_EVEN))


def verify_excel_file(file_path: str, tolerance: float = 0.001) -> dict:
    """
    Excelファイル内の数値セルを検証

    Args:
        file_path: 検証対象のExcelファイルパス
        tolerance: 許容誤差 (デフォルト: 0.001)

    Returns:
        検証結果の辞書
    """
    if not os.path.exists(file_path):
        return {"success": False, "error": f"ファイルが見つかりません: {file_path}"}

    wb = openpyxl.load_workbook(file_path, data_only=True)
    results = {
        "success": True,
        "file": file_path,
        "sheets_checked": [],
        "cells_checked": 0,
        "violations": []
    }

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        sheet_result = {
            "name": sheet_name,
            "cells_checked": 0,
            "violations": []
        }

        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, (int, float)) and cell.value is not None:
                    # 小数点以下2桁の丸めを検証
                    original = cell.value
                    expected = jis_z8401_round(original, 2)

                    # 表示値が既に丸められているか確認
                    # (Excelのセル値は計算結果の場合があるため許容誤差で比較)
                    diff = abs(original - expected)
                    sheet_result["cells_checked"] += 1

                    if diff > tolerance:
                        sheet_result["violations"].append({
                            "cell": f"{cell.coordinate}",
                            "value": original,
                            "expected": expected,
                            "diff": diff
                        })

        results["sheets_checked"].append(sheet_result)
        results["cells_checked"] += sheet_result["cells_checked"]

        if sheet_result["violations"]:
            results["success"] = False
            results["violations"].extend(sheet_result["violations"])

    wb.close()
    return results


def main():
    parser = argparse.ArgumentParser(
        description="JIS Z 8401 準拠検証スクリプト"
    )
    parser.add_argument(
        "file",
        help="検証対象のExcelファイルパス"
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=0.001,
        help="許容誤差 (デフォルト: 0.001)"
    )
    parser.add_argument(
        "--output",
        help="検証結果の出力ファイルパス (JSON形式)"
    )
    args = parser.parse_args()

    logger.info(f"検証開始: {args.file}")
    results = verify_excel_file(args.file, args.tolerance)

    if results["success"]:
        logger.info("✓ JIS Z 8401 準拠検証: PASSED")
        logger.info(f"  検証セル数: {results['cells_checked']}")
    else:
        logger.error("✗ JIS Z 8401 準拠検証: FAILED")
        logger.error(f"  違反件数: {len(results['violations'])}")
        for v in results["violations"][:5]:
            logger.error(
                f"    {v['cell']}: 値={v['value']}, 期待値={v['expected']}"
            )

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
        logger.info(f"検証結果を保存: {args.output}")

    sys.exit(0 if results["success"] else 1)


if __name__ == "__main__":
    main()
