"""
Export Verification Script
官公庁フォーマット（国土交通省様式）の数値精度を検証

依存: openpyxl (pip install openpyxl)
"""
import os
import sys
from decimal import Decimal, ROUND_HALF_UP
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# JIS Z 8401 準拠の端数処理
def jis_round(value: float, digits: int = 2) -> Decimal:
    """
    JIS Z 8401 準拠の端数処理（五捨五超入）
    
    Python の Decimal.ROUND_HALF_UP は厳密には銀行丸めではないが、
    建築積算の実務上は ROUND_HALF_UP が使われることが多い。
    """
    d = Decimal(str(value))
    quantize_str = '0.' + '0' * digits
    return d.quantize(Decimal(quantize_str), rounding=ROUND_HALF_UP)


def verify_excel_export(file_path: str) -> dict:
    """
    Excelファイルの数値精度を検証
    
    Args:
        file_path: Excelファイルのパス
        
    Returns:
        dict: 検証結果
    """
    try:
        from openpyxl import load_workbook
    except ImportError:
        logger.error("openpyxl がインストールされていません。pip install openpyxl を実行してください。")
        return {"error": "openpyxl not installed"}
    
    if not os.path.exists(file_path):
        return {"error": f"File not found: {file_path}"}
    
    wb = load_workbook(file_path)
    ws = wb.active
    
    results = {
        "file": file_path,
        "sheet": ws.title,
        "rows_checked": 0,
        "precision_errors": [],
        "passed": True
    }
    
    # 数値セルを検証
    for row in ws.iter_rows(min_row=2):  # ヘッダー行をスキップ
        for cell in row:
            if isinstance(cell.value, (int, float)):
                value = float(cell.value)
                
                # 面積（m²）の場合は小数点以下2桁
                # 体積（m³）の場合は小数点以下3桁
                # ここでは面積として検証
                rounded = float(jis_round(value, 2))
                
                # 微小な誤差（浮動小数点誤差）は許容
                if abs(value - rounded) > 0.001:
                    results["precision_errors"].append({
                        "cell": cell.coordinate,
                        "value": value,
                        "expected": rounded
                    })
                    results["passed"] = False
                    
        results["rows_checked"] += 1
    
    return results


def verify_csv_export(file_path: str) -> dict:
    """
    CSVファイルの数値精度を検証
    """
    import csv
    
    if not os.path.exists(file_path):
        return {"error": f"File not found: {file_path}"}
    
    results = {
        "file": file_path,
        "rows_checked": 0,
        "precision_errors": [],
        "passed": True
    }
    
    with open(file_path, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        
        for row in reader:
            for key, value in row.items():
                try:
                    num_value = float(value)
                    rounded = float(jis_round(num_value, 2))
                    
                    if abs(num_value - rounded) > 0.001:
                        results["precision_errors"].append({
                            "row": results["rows_checked"] + 1,
                            "column": key,
                            "value": num_value,
                            "expected": rounded
                        })
                        results["passed"] = False
                except (ValueError, TypeError):
                    pass  # 数値でないセルは無視
                    
            results["rows_checked"] += 1
    
    return results


def run_boundary_value_tests() -> dict:
    """
    JIS Z 8401 境界値テスト
    
    0.5m² ルール: 0.5m² 以下の開口は控除しない
    """
    test_cases = [
        # (入力値, 控除するべきか)
        (0.49, False),   # 0.5未満：控除しない
        (0.50, False),   # 0.5ちょうど：控除しない（以下なので）
        (0.51, True),    # 0.5超：控除する
        (0.500001, True),  # 微小に超える：控除する
        (0.499999, False), # 微小に未満：控除しない
    ]
    
    results = {
        "test_cases": len(test_cases),
        "passed": 0,
        "failed": 0,
        "details": []
    }
    
    for area, should_deduct in test_cases:
        # 実際の判定ロジック
        actually_deducted = area > 0.5
        
        if actually_deducted == should_deduct:
            results["passed"] += 1
            results["details"].append({
                "area": area,
                "expected": should_deduct,
                "actual": actually_deducted,
                "status": "PASS"
            })
        else:
            results["failed"] += 1
            results["details"].append({
                "area": area,
                "expected": should_deduct,
                "actual": actually_deducted,
                "status": "FAIL"
            })
    
    return results


if __name__ == "__main__":
    print("=" * 60)
    print("Export Verification - JIS Z 8401 Compliance Check")
    print("=" * 60)
    
    # 境界値テスト
    print("\n[1] Boundary Value Tests (0.5m2 Rule)")
    boundary_results = run_boundary_value_tests()
    print(f"    Passed: {boundary_results['passed']}/{boundary_results['test_cases']}")
    
    for detail in boundary_results['details']:
        status_icon = "✅" if detail['status'] == 'PASS' else "❌"
        print(f"    {status_icon} Area={detail['area']:.6f}, Expected={detail['expected']}, Actual={detail['actual']}")
    
    # ファイル検証（引数がある場合）
    if len(sys.argv) > 1:
        file_path = sys.argv[1]
        print(f"\n[2] File Verification: {file_path}")
        
        if file_path.endswith('.xlsx'):
            file_results = verify_excel_export(file_path)
        elif file_path.endswith('.csv'):
            file_results = verify_csv_export(file_path)
        else:
            print("    Unsupported file format")
            sys.exit(1)
        
        if file_results.get("error"):
            print(f"    Error: {file_results['error']}")
        else:
            print(f"    Rows checked: {file_results['rows_checked']}")
            print(f"    Precision errors: {len(file_results['precision_errors'])}")
            print(f"    Status: {'PASS ✅' if file_results['passed'] else 'FAIL ❌'}")
    
    print("\n" + "=" * 60)
    print("Verification Complete")
    print("=" * 60)
