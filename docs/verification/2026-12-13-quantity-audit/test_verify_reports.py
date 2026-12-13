"""合成した表と抽出テキストだけを使う。ファイルや実案件の値は不要。"""
from copy import deepcopy
import unittest
from uuid import UUID

from verify_reports import Mismatch, NOTICE, RULES, pdf_check, verify_tables


def tables():
    data = [["id", "name", "type", "floor_name", "width", "depth", "formwork_area", "concrete_volume",
             "帳票状態", "注意", "積算の扱い", "calculation_status", "計算状態・理由", "area_source",
             "missing_fields", "calculation_errors", "provisional_reasons", "input_status"]]
    source = [["階", "種類", "符号", "部材ID", "値", "値の大きさ（m）", "部材の面積（㎡・最初の行だけ）"]]
    for i, (name, width, area, volume) in enumerate([("C1", .75, 8.10, 1.35), ("C2", .60, 7.20, 1.08)], 1):
        uid = str(UUID(int=i))
        status = dict(is_confirmed=True, quantity_blocking=False, value_blocking=False, missing_fields=[],
                      issues=[], evidence_review=dict(pending_count=0), input_fingerprint=name)
        data.append([uid, name, "COL", "1F", width, .60, area, volume, "承認済み", NOTICE, " ／ ".join(RULES),
                     "calculated", "計算済み", "geometry_b", "[]", "[]", "[]", str(status)])
        for field, value in [("縦", width), ("横", .6), ("高さ・厚さ", 3), ("天端の高さ", 3)]:
            source.append(["1F", "COL", name, uid, field, value, area if field == "縦" else None])
    summary = [["Item", "Value", "Unit"], ["Total Formwork Area", 15.30, "m2"],
               ["Total Concrete Volume", 2.43, "m3"], ["帳票状態", "承認済み", None], ["注意", NOTICE, None]]
    summary.extend(["積算の扱い", value, None] for value in RULES)
    return data, deepcopy(data), summary, source


def report():
    text = f"""型枠工事 計算根拠報告書
数量の基準: 設計図（構造寸法）ベース
積算の扱い:
{chr(10).join(RULES)}
承認情報
承認者: 合成試験
承認日時: 2026-01-01T10:00:00
安全率係数: 1.0
参照スナップショットID: {UUID(int=3)}
帳票状態: 承認済み／{NOTICE}
集計結果
型枠面積合計（採用値）: 15.3 m²
コンクリート体積合計: 2.43 m³
部材数: 2 件
明細（部材別採用値）の合計: 15.3 m²（表紙合計と一致）
幾何B（3D幾何接触×積算基準補正）: 15.3 m² (2件)
区分別 15.3 ＋ 特殊型枠 0.0 ＝ 15.3 m²（表紙合計と一致）
部材別 計算根拠（数量＝採用値）
"""
    for name, width, area, volume in [("C1", "0.750", "8.1", "1.350"), ("C2", "0.600", "7.2", "1.080")]:
        text += f"""{name} (COL) — {area} m²
出所: 幾何B（3D幾何接触×積算基準補正）
階: 1F　部材ID: {UUID(int=int(name[1:]))}　採用体積: {volume} m³
型枠面積 {area} m² ＝ 面合計 {area} − 接続部控除 0.0 ＋ 小開口戻し 0.
0（4面・対象部材との接触なし）
値の根拠: 弱い
縦 {width}m・横 0.600m・高さ・厚さ 3.000m
天端の高さ 階の床から+3.000m
参考（積算式A・不採用）: 有効 {area} m²
柱型枠 = 周長({width}+0.600)×2 × 高さ3.000 = {area} m²
コンクリート = 実輪郭体積{volume} − 部材重複0.000 − 基準上の
開口0.000 = {volume} m³
"""
    return text + "見張り（合成）\n［疑い］未回答"


class Tables(unittest.TestCase):
    def test_order_independent(self):
        data, excel, summary, source = tables()
        excel[1:] = reversed(excel[1:])
        verify_tables(data, excel, summary, source)

    def test_same_total_wrong_members_in_both_tables(self):
        for index in (6, 7):
            data, excel, summary, source = tables()
            for table in (data, excel):
                table[1][index], table[2][index] = table[2][index], table[1][index]
            with self.subTest(index=index), self.assertRaises(Mismatch):
                verify_tables(data, excel, summary, source)

    def test_id_swap_and_duplicates(self):
        for duplicate in (True, False):
            data, excel, summary, source = tables()
            excel[1][0] = data[2][0]
            if not duplicate:
                excel[2][0] = data[1][0]
            with self.subTest(duplicate=duplicate), self.assertRaises(Mismatch):
                verify_tables(data, excel, summary, source)

    def test_missing_and_extra(self):
        for index in (0, 1, 2, 3):
            for extra in (True, False):
                docs = tables()
                if extra:
                    docs[index].append(docs[index][1])
                else:
                    docs[index].pop()
                with self.subTest(table=index, extra=extra), self.assertRaises(Mismatch):
                    verify_tables(*docs)

    def test_status_conditions_evidence_and_precision(self):
        for sheet, row, field, bad in [
            (0, 1, "floor_name", "2F"), (1, 1, "type", "GIR"), (1, 1, "帳票状態", "未承認"),
            (0, 2, "calculation_status", "provisional"), (1, 2, "積算の扱い", "工区が異なる"),
            (1, 1, "formwork_area", "NaN"), (0, 2, "concrete_volume", "1.0801"),
            (1, 1, "width", .6), (1, 2, "注意", "未確認 1件"), (0, 1, "area_source", "locked"),
            (2, 1, "Value", 15.29), (2, 2, "Unit", "m2"), (2, 3, "Value", "未承認"),
            (3, 1, "部材ID", str(UUID(int=2))), (3, 3, "値の大きさ（m）", 2.99),
            (3, 2, "部材の面積（㎡・最初の行だけ）", 8.1),
        ]:
            docs = tables()
            docs[sheet][row][docs[sheet][0].index(field)] = bad
            with self.subTest(sheet=sheet, field=field), self.assertRaises(Mismatch):
                verify_tables(*docs)


class Report(unittest.TestCase):
    def setUp(self):
        self.members = verify_tables(*tables())

    def test_missing_old_format_duplicate_and_misplaced_record(self):
        first = f"階: 1F　部材ID: {UUID(int=1)}　採用体積: 1.350 m³"
        for changed in ("", first + "\n" + first, "別欄\n" + first, first.replace("1F", "2F"),
                        first.replace(str(UUID(int=1)), str(UUID(int=2))), first.replace("m³", "m²")):
            with self.subTest(changed=changed), self.assertRaises(Mismatch):
                pdf_check(report().replace(first, changed), self.members)

    def test_three_reports_swapped_pdf_ids_only(self):
        text = report().replace(str(UUID(int=1)), "入替").replace(str(UUID(int=2)), str(UUID(int=1)))
        with self.assertRaisesRegex(Mismatch, "部材の対応"):
            pdf_check(text.replace("入替", str(UUID(int=2))), self.members)

    def test_swapped_adopted_volumes_but_correct_reference_formulas(self):
        text = report().replace("採用体積: 1.350", "入替").replace("採用体積: 1.080", "採用体積: 1.350")
        with self.assertRaisesRegex(Mismatch, "採用体積"):
            pdf_check(text.replace("入替", "採用体積: 1.080"), self.members)

    def test_swapped_reference_volumes_but_correct_adopted_values(self):
        with self.assertRaisesRegex(Mismatch, "参考式の体積"):
            pdf_check(report().replace("実輪郭体積1.350", "実輪郭体積1.080"), self.members)

    def test_changed_shared_identifier_requires_new_pdf(self):
        data, excel, summary, source = tables()
        data[1][0] = excel[1][0] = str(UUID(int=8))
        for row in source[1:5]:
            row[3] = data[1][0]
        members = verify_tables(data, excel, summary, source)
        with self.assertRaisesRegex(Mismatch, "部材の対応"):
            pdf_check(report(), members)
        pdf_check(report().replace(str(UUID(int=1)), data[1][0]), members)

    def test_approval_and_weak_evidence_are_independent(self):
        self.assertEqual(pdf_check(report(), self.members), (2, 1, 1))

    def test_correct_totals_do_not_justify_swapped_areas_and_volumes(self):
        for first, second in [("— 8.1", "— 7.2"), ("1.350", "1.080"), ("C1", "C2")]:
            text = report().replace(first, "他").replace(second, first).replace("他", second)
            with self.subTest(first=first), self.assertRaises(Mismatch):
                pdf_check(text, self.members)

    def test_pdf_contract(self):
        for original, bad in [
            ("承認済み", "未承認"), ("設計図", "施工図"), ("安全率係数: 1.0", "安全率係数: 1.1"),
            ("東西方向", "南北方向"), ("小開口戻し 0.", "小開口戻し 1."),
            ("型枠面積合計（採用値）: 15.3", "型枠面積合計（採用値）: 15.2"), ("2.43 m³", "0 m³"),
            ("参考（積算式A・不採用）", "採用値"), ("高さ・厚さ 3.000m", "高さ・厚さ 2.000m"),
            ("承認者: 合成試験", "承認者: (不明)"), ("2026-01-01", "2026-02-30"),
            ("C2 (COL)", "C1 (COL)"), ("承認者: 合成試験", "承認者: "), ("部材数: 2", "部材数: 3"),
        ]:
            self.assertIn(original, report())
            with self.subTest(original=original), self.assertRaises(Mismatch):
                pdf_check(report().replace(original, bad), self.members)


if __name__ == "__main__":
    unittest.main()
