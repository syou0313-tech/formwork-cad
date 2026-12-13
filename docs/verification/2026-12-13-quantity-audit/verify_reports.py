"""隔離試験の独立した柱2本専用。製品の計算処理・データベースは使わない。"""
import argparse
import ast
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
import logging
from pathlib import Path
import re
import sys
from typing import NamedTuple
from uuid import UUID

from openpyxl import load_workbook
from pypdf import PdfReader


# 幅、奥行、高さ（m）。独立柱の側面だけを数える。接続、開口、割増しはない。
DIMENSIONS = {
    "C1": (Decimal("0.750"), Decimal("0.600"), Decimal("3.000")),
    "C2": (Decimal("0.600"), Decimal("0.600"), Decimal("3.000")),
}
AREA = {name: (w + d) * 2 * h for name, (w, d, h) in DIMENSIONS.items()}
VOLUME = {name: w * d * h for name, (w, d, h) in DIMENSIONS.items()}
TOTAL_AREA = sum(AREA.values())
TOTAL_VOLUME = sum(VOLUME.values())
NOTICE = "未計算 0件／未確認 0件／図面照合: 未確認 0頁・処理失敗 0頁・対象外確認 0頁"
RULES = (
    "構造の種類: ラーメン構造（既定・基準どおり）",
    "同じ種類の部材が交わる所: 東西方向の部材を先に計る（既定・基準どおり）",
    "基礎梁と柱の取り合い: 柱を通す（基礎梁は柱の面から面まで）（既定・基準どおり）",
    "別の階に登録した部材との重なり・接続: 判定する（既定・基準どおり）",
    "最下階の柱と基礎柱: 最下階の柱は基礎梁上面から・基礎柱も数える（既定・基準どおり）",
    "土間が接する基礎梁の側面: 引く（土間は基礎梁と同時か先に打つ・接続部）（既定・基準どおり）",
    "小口: 公共建築数量積算基準による。床板は底面のみ、梁・壁は接続していない端のみ計上",
)
N = r"([0-9]+(?:\.[0-9]+)?)"


class Member(NamedTuple):
    id: UUID
    fingerprint: str
    floor: str
    volume: Decimal


class Mismatch(Exception):
    """入力に含まれる個人情報や識別子を診断メッセージに出さない。"""


def require(condition, message):
    if not condition:
        raise Mismatch(message)


def number(value, where):
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise Mismatch(where + "　数値を確認できません") from None
    require(result.is_finite(), where + "　有限の数値が必要です")
    return result


def identifier(value, label):
    try:
        result = UUID(str(value))
    except ValueError:
        raise Mismatch(label + "　識別子の形式") from None
    require(result.int != 0, label + "　空の識別子")
    return result


def rows(table, where):
    require(len(table) >= 2, where + "　明細不足")
    header = table[0]
    require(all(header) and len(set(header)) == len(header), where + "　空または重複した列名")
    require(all(len(row) == len(header) for row in table[1:]), where + "　列数")
    return [dict(zip(header, row)) for row in table[1:]]


def details(table, where):
    items = rows(table, where)
    require(len(items) == 2 and {r["name"] for r in items} == set(DIMENSIONS), where + "　部材の過不足・重複")
    result = {}
    for item in items:
        name = item["name"]
        label = where + "　" + name
        w, d, _ = DIMENSIONS[name]
        require(item["floor_name"] == "1F" and item["type"] == "COL", label + "　階と種類")
        require(item["帳票状態"] == "承認済み" and item["注意"] == NOTICE, label + "　承認と注意")
        require(item["積算の扱い"] == " ／ ".join(RULES), label + "　積算の扱い")
        require(item["calculation_status"] == "calculated" and item["計算状態・理由"] == "計算済み"
                and item["area_source"] == "geometry_b", label + "　計算状態と採用方法")
        require(all(item[k] == "[]" for k in ("missing_fields", "calculation_errors", "provisional_reasons")),
                label + "　不足・計算失敗・仮の理由")
        # 現行の出力はPythonの辞書表記。式や関数は実行しない。
        raw = item["input_status"]
        require(isinstance(raw, str) and len(raw) <= 32767, label + "　入力確認欄")
        status = ast.literal_eval(raw)
        require(status["is_confirmed"] is True and status["quantity_blocking"] is False
                and status["value_blocking"] is False and status["evidence_review"]["pending_count"] == 0
                and not status["missing_fields"] and not status["issues"], label + "　入力の未確認")
        for field, expected in (("width", w), ("depth", d), ("formwork_area", AREA[name]), ("concrete_volume", VOLUME[name])):
            require(number(item[field], label) == expected, label + "　" + field)
        require(bool(status["input_fingerprint"]), label + "　入力の照合値")
        result[name] = Member(identifier(item["id"], label), status["input_fingerprint"],
                              item["floor_name"], number(item["concrete_volume"], label))
    require(len({v.id for v in result.values()}) == 2, where + "　同じ部材識別子の重複")
    for field, total in (("formwork_area", TOTAL_AREA), ("concrete_volume", TOTAL_VOLUME)):
        require(sum(number(row[field], where) for row in items) == total, where + "　明細合計")
    return result


def excel_summary(table):
    label = "Excel　集計"
    items = rows(table, label)
    require(tuple(row["Value"] for row in items if row["Item"] == "積算の扱い") == RULES, label + "　積算の扱い")
    for key, expected, unit in (("Total Formwork Area", TOTAL_AREA, "m2"), ("Total Concrete Volume", TOTAL_VOLUME, "m3"),
                                ("帳票状態", "承認済み", None), ("注意", NOTICE, None)):
        matches = [row for row in items if row["Item"] == key]
        require(len(matches) == 1, label + "　項目の過不足")
        value = matches[0]["Value"]
        if unit:
            require(matches[0]["Unit"] == unit, label + "　単位")
            value = number(value, label)
        require(value == expected, label + "　" + key)


def evidence(table, members):
    label = "Excel　根拠の一覧"
    items = rows(table, label)
    require(len(items) == 8, label + "　件数")
    for name, (w, d, h) in DIMENSIONS.items():
        lines = [row for row in items if row["符号"] == name]
        expected = {"縦": w, "横": d, "高さ・厚さ": h, "天端の高さ": h}
        require(len(lines) == 4 and {row["値"] for row in lines} == set(expected), label + "　値の過不足")
        for i, row in enumerate(lines):
            require(row["階"] == "1F" and row["種類"] == "COL" and identifier(row["部材ID"], label) == members[name].id,
                    label + "　部材の対応")
            require(number(row["値の大きさ（m）"], label) == expected[row["値"]], label + "　寸法・高さ")
            area = row["部材の面積（㎡・最初の行だけ）"]
            require((number(area, label) == AREA[name]) if i == 0 else area is None, label + "　部材の面積")


def compact(text):
    # PDF内では数値や「対象外確認」の途中でも改行される。
    return re.sub(r"\s+", "", text)


def once(text, pattern, label):
    matches = re.findall(pattern, text)
    require(len(matches) == 1, "PDF　" + label + "　記載の過不足")
    return matches[0]


def amounts(text, pattern, expected, label):
    values = once(text, pattern, label)
    if isinstance(values, str):
        values = (values,)
    require(tuple(number(v, label) for v in values) == expected, "PDF　" + label)


def pdf_check(text, members):
    heading = "部材別 計算根拠（数量＝採用値）"
    require(text.count(heading) == 1, "PDF　部材別採用値の見出し")
    first, rest = text.split(heading)
    cover = compact(first)
    require("型枠工事計算根拠報告書" in cover and cover.count("数量の基準:") == 1
            and "数量の基準:設計図（構造寸法）ベース積算の扱い:" in cover, "PDF　設計図の基準")
    require(once(cover, r"積算の扱い:(.*?)承認情報", "積算の扱い") == compact("".join(RULES)), "PDF　積算条件")
    require(once(cover, r"帳票状態:(.*?)集計結果", "承認") == "承認済み／" + compact(NOTICE), "PDF　承認と注意")
    approver = once(first, r"(?m)^承認者:[ \t]*(\S[^\n]*)$", "承認者")
    require(approver.strip() not in {"(不明)", "（不明）", "不明"}, "PDF　承認者")
    approved = once(first, r"(?m)^承認日時:[ \t]*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[^\n]*)$", "承認日時")
    try:
        datetime.fromisoformat(approved.strip())
    except ValueError:
        raise Mismatch("PDF　承認日時") from None
    identifier(once(cover, r"参照スナップショットID:(.*?)帳票状態:", "承認記録"), "PDF　承認記録")
    amounts(cover, "安全率係数:" + N + "参照スナップショット", (1,), "安全率")
    amounts(cover, "型枠面積合計（採用値）:" + N + "m²", (TOTAL_AREA,), "型枠合計")
    amounts(cover, "コンクリート体積合計:" + N + "m³", (TOTAL_VOLUME,), "体積合計")
    amounts(cover, "部材数:" + N + "件", (2,), "部材数")
    amounts(cover, "明細（部材別採用値）の合計:" + N + "m²（表紙合計と一致）", (TOTAL_AREA,), "明細合計")
    amounts(cover, "幾何B（3D幾何接触×積算基準補正）:" + N + r"m²\(" + N + r"件\)", (TOTAL_AREA, 2), "採用値の出所")
    amounts(cover, "区分別" + N + "＋特殊型枠" + N + "＝" + N + "m²（表紙合計と一致）",
            (TOTAL_AREA, 0, TOTAL_AREA), "区分別合計")

    body = rest.split("見張り（", 1)[0]
    parts = re.split(r"(?m)^([^\n]+?)\s*\((\w+)\)\s*—[ \t]*([^\n]+)m²[ \t]*$", body)
    require(len(parts) == 9 and set(parts[1::4]) == set(DIMENSIONS), "PDF　部材の過不足・重複")
    weak = 0
    adopted_volume = Decimal(0)
    for name, kind, area, section in zip(parts[1::4], parts[2::4], parts[3::4], parts[4::4]):
        require(kind == "COL" and number(area, name) == AREA[name], "PDF　" + name + "　採用面積と種類")
        section = compact(section)
        weak += int("値の根拠:弱い" in section)
        require(all(section.count(key) == 1 for key in ("階:", "部材ID:", "採用体積:")),
                "PDF　" + name + "　部材の対応欄の過不足")
        floor, uid, value = once(
            section,
            r"^出所:幾何B（3D幾何接触×積算基準補正）階:([^:]+)部材ID:([0-9a-fA-F-]{36})採用体積:([0-9]+\.[0-9]{3})m³",
            name + "　出所直後の階・部材識別子・採用体積",
        )
        member = members[name]
        require(floor == member.floor and identifier(uid, name) == member.id, "PDF　" + name + "　部材の対応")
        volume = number(value, name)
        require(volume == member.volume == VOLUME[name], "PDF　" + name + "　採用体積")
        adopted_volume += volume
        w, d, h = DIMENSIONS[name]
        amounts(section, "型枠面積" + N + "m²＝面合計" + N + "−接続部控除" + N + "＋小開口戻し" + N + "（4面",
                (AREA[name], AREA[name], 0, 0), name + "　面積の根拠")
        amounts(section, "縦" + N + "m・横" + N + "m", (w, d), name + "　断面")
        amounts(section, "高さ・厚さ" + N + "m", (h,), name + "　高さ")
        amounts(section, r"天端の高さ階の床から\+" + N + "m", (h,), name + "　天端")
        reference = once(section, "参考（積算式A・不採用）:有効" + N + "m²(.*)", name + "　参考式")
        require(number(reference[0], name) == AREA[name], "PDF　" + name + "　参考面積")
        amounts(reference[1], r"柱型枠=周長\(" + N + r"\+" + N + r"\)×2×高さ" + N + "=" + N + "m²",
                (w, d, h, AREA[name]), name + "　参考式の寸法")
        # 参考式の値は部材ごとの採用体積とは別に確かめる。
        amounts(reference[1], "コンクリート=実輪郭体積" + N + "−部材重複" + N + "−基準上の開口" + N + "=" + N + "m³",
                (VOLUME[name], 0, 0, VOLUME[name]), name + "　参考式の体積")
    require(adopted_volume == TOTAL_VOLUME, "PDF　部材別採用体積の合計")
    return weak, text.count("［疑い］"), text.count("未回答")


def verify_tables(csv_table, excel_details, summary, source):
    members = details(csv_table, "CSV")
    excel_summary(summary)
    require(members == details(excel_details, "Excel"), "CSVとExcelの部材識別子・入力の照合値")
    evidence(source, members)
    return members


def verify(csv_path: Path, excel_path: Path, pdf_path: Path):
    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        csv_table = list(csv.reader(file, strict=True))
    book = load_workbook(excel_path, read_only=True, data_only=False)
    try:
        members = verify_tables(csv_table, list(book["Details"].values), list(book["Summary"].values),
                                list(book["根拠の一覧"].values))
    finally:
        book.close()
    with pdf_path.open("rb") as file:
        text = "\n".join(page.extract_text() for page in PdfReader(file).pages)
    return pdf_check(text, members)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("csv", "xlsx", "pdf"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    try:
        weak, watch, pending = verify(args.csv, args.xlsx, args.pdf)
    except Mismatch as error:
        print("照合不一致　" + str(error), file=sys.stderr)
        return 1
    except Exception as error:
        print("帳票の形式・項目・読取りを確認してください。", type(error).__name__, file=sys.stderr)
        return 2
    print("隔離試験の柱2本　承認済み・設計図・安全率1.0・積算条件7項目を照合")
    for name in DIMENSIONS:
        print(f"1F {name}　型枠 {AREA[name]:.2f}㎡　体積 {VOLUME[name]:.3f}m³")
    print(f"合計　型枠 {TOTAL_AREA:.2f}㎡　体積 {TOTAL_VOLUME:.3f}m³")
    print("CSV・Excel・PDFで階、部材識別子、採用面積、採用体積が部材ごとに一致しました。")
    print(f"PDF記載　根拠が弱い部材 {weak}件、疑い {watch}件、未回答の記載 {pending}件。実案件の精度は未判定です。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
