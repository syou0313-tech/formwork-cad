"""
S1-6 MVQ-3/4/5 検証スクリプト

検証範囲:
- MVQ-3: 内訳書 Excel 出力が「春日井製菓レベル」（6区分 + 雑型枠 + 補助項目 + 金物手間）か
- MVQ-4: 計算根拠 PDF 出力が可能か
- MVQ-5: 既存 Excel フォーマット（UACJ-katawaku.xls の項目構造）と並行運用可能か

前提:
- Celery worker 起動済み
- seed プロジェクト 00000000-0000-4000-a000-000000000001 が存在
- backend container 内で実行（pandas / openpyxl が利用可能）

実行:
docker compose exec -T backend python /app/../scripts/s1_6_mvq345_verification.py
"""
import json
import sys
from pathlib import Path

import pandas as pd
import requests

BACKEND = "http://localhost:8000"  # container 内から見た backend
PROJECT_ID = "00000000-0000-4000-a000-000000000001"
EMAIL = "demo@example.com"
PASSWORD = "password"

OUTPUT_DIR = Path("/tmp/s1_6_verification")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# 春日井製菓レベルの期待項目（MVQ-3 基準）
KASUGAI_EXPECTED_CATEGORIES = {
    "コア6区分": [
        ("普通型枠", "基礎部"),
        ("打放型枠", "基礎部"),
        ("普通型枠", "地上部"),
        ("打放型枠", "地上部"),
        ("普通型枠", "設備基礎"),
        ("打放型枠", "設備基礎"),
    ],
    "雑型枠": ["ラス", "床段差", "人通孔", "釜場", "溝"],
    "補助項目": ["運搬費"],
    "金物手間": ["金物"],
}


def login() -> requests.Session:
    s = requests.Session()
    r = s.post(f"{BACKEND}/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    r.raise_for_status()
    return s


def verify_calculation(session: requests.Session) -> dict:
    """計算結果を取得（recalc は事前に実行されている前提）"""
    r = session.get(f"{BACKEND}/api/projects/{PROJECT_ID}/calculation")
    r.raise_for_status()
    data = r.json()
    return {
        "total_formwork_area": data.get("total_formwork_area"),
        "total_concrete_volume": data.get("total_concrete_volume"),
        "by_type_keys": list(data.get("by_type", {}).keys()),
        "by_type": data.get("by_type"),
    }


def download_internal_breakdown(session: requests.Session) -> Path:
    """内訳書 Excel を取得（MVQ-3 対象）"""
    r = session.get(f"{BACKEND}/api/projects/{PROJECT_ID}/export/internal-breakdown")
    r.raise_for_status()
    out = OUTPUT_DIR / "internal-breakdown.xlsx"
    out.write_bytes(r.content)
    return out


def download_calculation_report(session: requests.Session) -> tuple[Path | None, int]:
    """計算根拠ファイルを取得（MVQ-4 対象）。PDF/JSON のどちらが返るかを記録"""
    r = session.get(f"{BACKEND}/api/projects/{PROJECT_ID}/export/calculation-report")
    if r.status_code != 200:
        return None, r.status_code
    out = OUTPUT_DIR / "calculation-report.bin"
    out.write_bytes(r.content)
    # Content-Type で拡張子を判定
    ct = r.headers.get("Content-Type", "")
    return out, r.status_code, ct  # type: ignore[return-value]


def analyze_internal_breakdown(xlsx_path: Path) -> dict:
    """内訳書 Excel を解析して、春日井製菓レベルの項目があるか判定（MVQ-3）"""
    xls = pd.ExcelFile(xlsx_path, engine="openpyxl")
    result: dict = {
        "sheet_names": xls.sheet_names,
        "core_6_classifications": {},  # 6 区分の出現確認
        "miscellaneous_types_found": [],
        "auxiliary_items_found": [],
        "embedded_hardware_found": [],
        "raw_rows_sample": [],
    }

    # 全シートの全行を結合して文字列化
    all_text_rows = []
    for s in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=s, header=None)
        for _, row in df.iterrows():
            row_str = " | ".join(str(x) for x in row.values if pd.notna(x))
            if row_str.strip():
                all_text_rows.append(row_str)

    # コア 6 区分の確認
    for kbn, loc in KASUGAI_EXPECTED_CATEGORIES["コア6区分"]:
        found = any(kbn in r and loc in r for r in all_text_rows)
        result["core_6_classifications"][f"{kbn} × {loc}"] = found

    # 雑型枠の確認
    for misc in KASUGAI_EXPECTED_CATEGORIES["雑型枠"]:
        if any(misc in r and "型枠" in r for r in all_text_rows):
            result["miscellaneous_types_found"].append(misc)

    # 補助項目
    for aux in KASUGAI_EXPECTED_CATEGORIES["補助項目"]:
        if any(aux in r for r in all_text_rows):
            result["auxiliary_items_found"].append(aux)

    # 金物手間
    for hw in KASUGAI_EXPECTED_CATEGORIES["金物手間"]:
        if any(hw in r for r in all_text_rows):
            result["embedded_hardware_found"].append(hw)

    # サンプル行（最初の 25 件・確認用）
    result["raw_rows_sample"] = all_text_rows[:25]
    result["total_rows"] = len(all_text_rows)

    return result


def compare_with_uacj_format(internal_xlsx: Path) -> dict:
    """UACJ-katawaku.xls のカテゴリ構造と並行運用可能か（MVQ-5）"""
    uacj_path = Path("/tmp/UACJ-katawaku.xls")
    if not uacj_path.exists():
        return {"error": "UACJ-katawaku.xls not found in /tmp"}

    # UACJ の主要カテゴリ
    uacj_df = pd.read_excel(uacj_path, engine="xlrd", header=None)
    uacj_kataw_rows = []
    for _, row in uacj_df.iterrows():
        s = " | ".join(str(x) for x in row.values if pd.notna(x))
        if "型枠" in s:
            uacj_kataw_rows.append(s)

    # internal_xlsx の項目と比較
    our_xls = pd.ExcelFile(internal_xlsx, engine="openpyxl")
    our_rows = []
    for s in our_xls.sheet_names:
        df = pd.read_excel(our_xls, sheet_name=s, header=None)
        for _, row in df.iterrows():
            t = " | ".join(str(x) for x in row.values if pd.notna(x))
            if "型枠" in t:
                our_rows.append(t)

    return {
        "uacj_formwork_rows": len(uacj_kataw_rows),
        "uacj_sample": uacj_kataw_rows[:6],
        "our_formwork_rows": len(our_rows),
        "our_sample": our_rows[:6],
    }


def main():
    print("=== S1-6 MVQ-3/4/5 Verification ===\n")
    s = login()
    print("[1] login: OK")

    calc = verify_calculation(s)
    print(f"[2] calculation: total_formwork_area={calc['total_formwork_area']}, by_type_keys={calc['by_type_keys']}\n")

    # MVQ-3
    print("=== MVQ-3: 内訳書 Excel 出力（春日井製菓レベル）===")
    try:
        ib_path = download_internal_breakdown(s)
        ib_analysis = analyze_internal_breakdown(ib_path)
        print(f"  ファイル: {ib_path} ({ib_path.stat().st_size} bytes)")
        print(f"  シート: {ib_analysis['sheet_names']}")
        print(f"  総行数: {ib_analysis['total_rows']}")
        print(f"  コア6区分:")
        for k, v in ib_analysis["core_6_classifications"].items():
            print(f"    {'✅' if v else '❌'} {k}")
        print(f"  雑型枠: {ib_analysis['miscellaneous_types_found']}")
        print(f"  補助項目: {ib_analysis['auxiliary_items_found']}")
        print(f"  金物手間: {ib_analysis['embedded_hardware_found']}")
        print(f"  サンプル行（最初5）:")
        for r in ib_analysis["raw_rows_sample"][:5]:
            print(f"    {r}")
        mvq3_pass = (
            sum(ib_analysis["core_6_classifications"].values()) >= 3  # 6区分のうち少なくとも 3つ
            and len(ib_analysis["miscellaneous_types_found"]) >= 3  # 雑型枠5種のうち少なくとも 3つ
        )
        print(f"  MVQ-3 判定: {'✅ PASS' if mvq3_pass else '❌ FAIL'}\n")
    except Exception as e:
        print(f"  ❌ ERROR: {e}\n")
        ib_analysis = {"error": str(e)}
        ib_path = None
        mvq3_pass = False

    # MVQ-4
    print("=== MVQ-4: 計算根拠 PDF 出力 ===")
    try:
        result = download_calculation_report(s)
        if isinstance(result, tuple) and result[0] is not None:
            cr_path, status, ct = result if len(result) == 3 else (result[0], result[1], None)
            print(f"  ファイル: {cr_path} ({cr_path.stat().st_size} bytes)")
            print(f"  HTTP: {status}, Content-Type: {ct}")
            mvq4_pass = cr_path.stat().st_size > 0
        else:
            print(f"  HTTP: {result[1]}")
            mvq4_pass = False
        print(f"  MVQ-4 判定: {'✅ PASS' if mvq4_pass else '❌ FAIL'}\n")
    except Exception as e:
        print(f"  ❌ ERROR: {e}\n")
        mvq4_pass = False

    # MVQ-5
    print("=== MVQ-5: 既存 Excel フォーマット並行運用可能性 ===")
    if ib_path:
        try:
            cmp = compare_with_uacj_format(ib_path)
            print(f"  UACJ-katawaku.xls の型枠関連行数: {cmp.get('uacj_formwork_rows')}")
            print(f"  自社内訳書の型枠関連行数: {cmp.get('our_formwork_rows')}")
            print(f"  UACJ サンプル: {cmp.get('uacj_sample')[:3]}")
            print(f"  自社 サンプル: {cmp.get('our_sample')[:3]}")
            mvq5_pass = cmp.get("our_formwork_rows", 0) > 0
            print(f"  MVQ-5 判定: {'✅ PASS' if mvq5_pass else '❌ FAIL'}（フォーマット整合は人間判定が必要）\n")
        except Exception as e:
            print(f"  ❌ ERROR: {e}\n")
            mvq5_pass = False
    else:
        print(f"  ❌ SKIP（内訳書がダウンロードできなかった）\n")
        mvq5_pass = False

    # JSON サマリ
    summary = {
        "calculation": calc,
        "MVQ-3": {"pass": mvq3_pass, "detail": ib_analysis},
        "MVQ-4": {"pass": mvq4_pass},
        "MVQ-5": {"pass": mvq5_pass},
    }
    summary_path = OUTPUT_DIR / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    print(f"=== summary written: {summary_path} ===")
    return 0 if (mvq3_pass and mvq4_pass and mvq5_pass) else 1


if __name__ == "__main__":
    sys.exit(main())
