"""
官公庁フォーマット出力サービス

国土交通省指定様式に準拠したExcel帳票を生成

出力対象:
- 数量集計表（総括）
- 符号別数量表（詳細）
- 部位別集計表

翔理論準拠:
- JIS Z 8401 準拠の数値丸め
- 採用数量と未完了状態を共通の読取経路から出力
"""
import io
import logging
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Dict, List
from uuid import UUID

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import calculation_rule_notes, quantity_basis_label
from src.services.quantity_read_service import QuantityReadService, attach_watch
from src.services.export_notice import (
    append_quantity_review_sheet, append_watch_sheet, append_work_zone_sheet, provisional_floor_lines, report_notice, row_candidate_cells,
    row_is_excluded, row_is_provisional, row_range_note, row_review_note,
)
from src.services.spatial_calculation_service_v2 import jis_round

logger = logging.getLogger(__name__)


async def _basis_line(db: AsyncSession, project_id: UUID) -> str:
    """帳票ヘッダに刷る「数量の基準」行（2026-08-10 P0）。

    組（元請）へ出す数字は設計図（構造寸法）ベース・職人へは施工図ベースという
    業務構造（檀社長 2026-08-10）を帳票側に明示し、出し先の取り違えを防ぐ
    """
    basis = (await db.execute(
        text("SELECT quantity_basis FROM projects WHERE id = :pid"),
        {"pid": project_id})).scalar()
    return f"数量の基準: {quantity_basis_label(basis)}"

def _report_notice(wb, ws, report: dict, basis_cell: str, last_column: str) -> None:
    """原票の行番号を変えず、状態を本体へ刷る。対象外は理由付き別紙で残す。"""
    append_quantity_review_sheet(wb, report)
    append_watch_sheet(wb, report)
    append_work_zone_sheet(wb, report)   # 工区ごとの小計（工区の決めごとがある案件だけ・板 T-K0）
    notice = report_notice(report)
    ws["A1"] = f"{ws['A1'].value} — {notice['label']}"
    row = ws[basis_cell].row
    ws.merge_cells(f"{basis_cell}:{last_column}{row}")
    # 積算の扱い（案件の積算の設定と小口の扱い・2026-11-11）。保存数量の読み出しが案件の設定から作る
    notes = report.get("calculation_rule_notes") or calculation_rule_notes(None)
    ws[basis_cell] = f"{ws[basis_cell].value}\n{notice['label']}：{notice['notice']}\n" + "\n".join(notes)
    ws[basis_cell].alignment = Alignment(wrap_text=True, vertical="center")
    # Long page-review warnings must remain visible in merged cells when printed.
    notice_lines = sum(max(1, (len(line) + 49) // 50) for line in str(ws[basis_cell].value).split("\n"))
    ws.row_dimensions[row].height = max(60, notice_lines * 16)
    excluded = [item for item in report["results"] if row_is_excluded(item)]
    # 仮の数量で小計に入れた部材も、どの部材かを別の頁に出す（確かめ待ち・確定ではない・2026-11-29 板 T-X0 の (2)）
    provisional = [item for item in report["results"] if row_is_provisional(item)]
    for title, state, items in (("計算対象外", "計算対象外（数量未確定）", excluded),
                                ("仮の数量", "仮の数量（小計に含む・確かめ待ち）", provisional)):
        if not items:
            continue
        sheet = wb.create_sheet(title)
        if title == "仮の数量":
            # 今の面積と候補の幅（2026-11-29 第 171 回・判断表 ER-GEN-17）。幅の読めない部材は空欄でなく「読めない」。
            # 末尾に階ごとの 1 行（保留の部材の数・今の面積・候補の幅・幅の読めない部材）
            sheet.append(["符号", "種別", "階", "状態", "今の面積（㎡）", "候補の小さい方（㎡）", "候補の大きい方（㎡）",
                          "理由"])
            for item in items:
                sheet.append([item["member_name"], item["member_type"], item["floor_name"], state,
                              *row_candidate_cells(item), row_review_note(item) + "／" + row_range_note(item)])
            sheet.append([])
            for line in provisional_floor_lines(items):
                sheet.append([line])
            widths = {"A": 24, "B": 24, "C": 24, "D": 24, "E": 14, "F": 14, "G": 14, "H": 80}
        else:
            sheet.append(["符号", "種別", "階", "状態", "理由"])
            for item in items:
                sheet.append([item["member_name"], item["member_type"], item["floor_name"],
                              state, row_review_note(item)])
            widths = {"A": 24, "B": 24, "C": 24, "D": 24, "E": 80}
        for column, width in widths.items():
            sheet.column_dimensions[column].width = width
        for cells in sheet.iter_rows():
            for cell in cells:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _sum_member_quantities(values: list[float], digits: int) -> float:
    """明細と同じ部材単位の丸めを済ませてから集計する。

    承認係数適用後など保存値の桁が多い場合も、API/明細と集計を一致させる。
    保存値のSUMを最後に丸めると、1.375×2が明細1.38×2と食い違う。
    """
    return jis_round(sum(jis_round(value, digits) for value in values), digits)


# スタイル定義
HEADER_FONT = Font(name="游ゴシック", bold=True, size=11)
HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)
CENTER_ALIGN = Alignment(horizontal="center", vertical="center")
RIGHT_ALIGN = Alignment(horizontal="right", vertical="center")


class MLITExportService:
    """
    国土交通省様式出力サービス

    公共建築数量積算基準 準拠
    """

    @staticmethod
    async def export_summary(
        db: AsyncSession,
        project_id: UUID,
    ) -> bytes:
        """
        数量集計表（総括）をExcelで出力

        Args:
            db: データベースセッション
            project_id: プロジェクトID

        Returns:
            bytes: Excelファイルのバイナリ
        """
        wb = Workbook()
        ws = wb.active
        ws.title = "数量集計表（総括）"

        # プロジェクト情報取得
        project_sql = text("SELECT name FROM projects WHERE id = :id")
        project_result = await db.execute(project_sql, {"id": project_id})
        project = project_result.fetchone()
        project_name = project.name if project else "不明"

        # ヘッダー
        ws.merge_cells("A1:G1")
        ws["A1"] = f"数量集計表（総括）"
        ws["A1"].font = Font(name="游ゴシック", bold=True, size=14)
        ws["A1"].alignment = CENTER_ALIGN

        ws["A2"] = f"工事名称: {project_name}"
        ws["A3"] = f"作成日: {datetime.now().strftime('%Y年%m月%d日')}"
        ws["A4"] = await _basis_line(db, project_id)

        report = await attach_watch(db, project_id, await QuantityReadService.read_project_quantities(db, project_id))
        grouped = {}
        for item in report["results"]:
            if row_is_excluded(item):
                continue
            group = grouped.setdefault(item["member_type"], SimpleNamespace(
                type=item["member_type"], count=0, formwork_values=[], concrete_values=[]))
            group.count += 1
            group.formwork_values.append(item["adopted_area"])
            group.concrete_values.append(item["concrete_volume"])
        order = {kind: index for index, kind in enumerate(("COL", "GIR", "BEM", "WAL", "SLB"))}
        rows = sorted(grouped.values(), key=lambda row: (order.get(row.type, 99), row.type))
        _report_notice(wb, ws, report, "A4", "G")

        # テーブルヘッダー
        headers = ["部材種別", "部材数", "型枠面積(m²)", "コンクリート体積(m³)"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=5, column=col, value=header)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER
            cell.alignment = CENTER_ALIGN

        # データ行
        type_names = {
            "COL": "柱",
            "GIR": "大梁",
            "BEM": "小梁",
            "WAL": "壁",
            "SLB": "スラブ",
        }

        total_count = 0
        total_formwork = 0.0
        total_concrete = 0.0

        for row_idx, row in enumerate(rows, 6):
            type_name = type_names.get(row.type, row.type)
            formwork = _sum_member_quantities(row.formwork_values, 2)
            concrete = _sum_member_quantities(row.concrete_values, 3)
            ws.cell(row=row_idx, column=1, value=type_name).border = BORDER
            ws.cell(row=row_idx, column=2, value=row.count).border = BORDER
            ws.cell(row=row_idx, column=3, value=formwork).border = BORDER
            ws.cell(row=row_idx, column=4, value=concrete).border = BORDER

            total_count += row.count
            total_formwork += formwork
            total_concrete += concrete

        # 合計行
        total_row = 6 + len(rows)
        ws.cell(row=total_row, column=1, value=report_notice(report)["quantity_label"]).font = HEADER_FONT
        ws.cell(row=total_row, column=1).border = BORDER
        ws.cell(row=total_row, column=2, value=total_count).border = BORDER
        ws.cell(row=total_row, column=3, value=jis_round(total_formwork, 2)).border = BORDER
        ws.cell(row=total_row, column=4, value=jis_round(total_concrete, 3)).border = BORDER

        # 列幅調整
        ws.column_dimensions["A"].width = 15
        ws.column_dimensions["B"].width = 12
        ws.column_dimensions["C"].width = 18
        ws.column_dimensions["D"].width = 22

        # バイナリ出力
        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()

    @staticmethod
    async def export_detail(
        db: AsyncSession,
        project_id: UUID,
    ) -> bytes:
        """
        符号別数量表（詳細）をExcelで出力

        Args:
            db: データベースセッション
            project_id: プロジェクトID

        Returns:
            bytes: Excelファイルのバイナリ
        """
        wb = Workbook()
        ws = wb.active
        ws.title = "符号別数量表"

        # ヘッダー
        ws.merge_cells("A1:H1")
        ws["A1"] = "符号別数量表（詳細）"
        ws["A1"].font = Font(name="游ゴシック", bold=True, size=14)
        ws["A1"].alignment = CENTER_ALIGN

        ws["A2"] = f"作成日: {datetime.now().strftime('%Y年%m月%d日')}"
        ws["A3"] = await _basis_line(db, project_id)

        report = await attach_watch(db, project_id, await QuantityReadService.read_project_quantities(db, project_id))
        rows = [SimpleNamespace(
            name=item["member_name"], type=item["member_type"], floor_name=item["floor_name"],
            width=item["width"] or 0, depth=item["depth"] or 0, height=item["height"] or 0,
            formwork=item["adopted_area"], concrete=item["concrete_volume"],
            excluded=row_is_excluded(item),
        ) for item in report["results"]]
        _report_notice(wb, ws, report, "A3", "H")

        # テーブルヘッダー
        headers = ["符号", "種別", "階", "幅(m)", "奥行(m)", "高さ(m)", "型枠(m²)", "Con(m³)"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=4, column=col, value=header)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER
            cell.alignment = CENTER_ALIGN

        # データ行
        for row_idx, row in enumerate(rows, 5):
            ws.cell(row=row_idx, column=1, value=row.name).border = BORDER
            ws.cell(row=row_idx, column=2, value=row.type).border = BORDER
            ws.cell(row=row_idx, column=3, value=row.floor_name).border = BORDER
            ws.cell(row=row_idx, column=4, value=jis_round(row.width, 3)).border = BORDER
            ws.cell(row=row_idx, column=5, value=jis_round(row.depth, 3)).border = BORDER
            ws.cell(row=row_idx, column=6, value=jis_round(row.height, 3)).border = BORDER
            ws.cell(row=row_idx, column=7, value="計算対象外" if row.excluded else jis_round(row.formwork, 2)).border = BORDER
            ws.cell(row=row_idx, column=8, value="未計算" if row.excluded else jis_round(row.concrete, 3)).border = BORDER

        # 列幅調整
        for col in range(1, 9):
            ws.column_dimensions[get_column_letter(col)].width = 12

        # バイナリ出力
        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()

    @staticmethod
    async def export_by_floor(
        db: AsyncSession,
        project_id: UUID,
    ) -> bytes:
        """
        階別集計表をExcelで出力

        Args:
            db: データベースセッション
            project_id: プロジェクトID

        Returns:
            bytes: Excelファイルのバイナリ
        """
        wb = Workbook()
        ws = wb.active
        ws.title = "階別集計表"

        # ヘッダー
        ws["A1"] = "階別集計表"
        ws["A2"] = await _basis_line(db, project_id)
        ws["A1"].font = Font(name="游ゴシック", bold=True, size=14)

        report = await attach_watch(db, project_id, await QuantityReadService.read_project_quantities(db, project_id))
        floor_rows = (await db.execute(text("""
            SELECT id, name, elevation FROM floors WHERE project_id = :project_id
            ORDER BY elevation DESC
        """), {"project_id": project_id})).all()
        grouped = {str(floor.id): SimpleNamespace(
            floor_name=floor.name, elevation=floor.elevation, member_count=0,
            formwork_values=[], concrete_values=[],
        ) for floor in floor_rows}
        for item in report["results"]:
            if row_is_excluded(item):
                continue
            group = grouped[item["floor_id"]]
            group.member_count += 1
            group.formwork_values.append(item["adopted_area"])
            group.concrete_values.append(item["concrete_volume"])
        rows = list(grouped.values())
        _report_notice(wb, ws, report, "A2", "E")

        # テーブルヘッダー
        headers = ["階", "GL(m)", "部材数", "型枠面積(m²)", "Con体積(m³)"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=3, column=col, value=header)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER

        # データ行
        for row_idx, row in enumerate(rows, 4):
            ws.cell(row=row_idx, column=1, value=row.floor_name).border = BORDER
            ws.cell(row=row_idx, column=2, value=jis_round(row.elevation, 2)).border = BORDER
            ws.cell(row=row_idx, column=3, value=row.member_count).border = BORDER
            ws.cell(row=row_idx, column=4, value=_sum_member_quantities(row.formwork_values, 2)).border = BORDER
            ws.cell(row=row_idx, column=5, value=_sum_member_quantities(row.concrete_values, 3)).border = BORDER

        # 列幅調整
        for col in range(1, 6):
            ws.column_dimensions[get_column_letter(col)].width = 15

        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()
