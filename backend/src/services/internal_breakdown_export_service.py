"""社内 Excel 内訳書フォーマット出力サービス（S1-F）

檀社長社内フォーマット対応のため、calculate_project の by_classification を
内訳書 Excel として出力する。

初期スコープ（S1-F）:
  - 1 シート「内訳書」
  - by_classification の 6 区分（普通型枠 × 3 + 打放型枠 × 3）
  - 日本語ラベル + 罫線 + ヘッダー fill
  - 数量・単価・金額の数式（=D×F / SUM）

将来拡張:
  - S1-C: 特殊型枠（溝・釜場・人通孔・床段差・ラス型枠 等）
  - S1-D: 補助項目（運搬費・躯体補修費・打継目地棒 等）
  - S1-E: 打込み金物手間（タラップ・マンホール・点検口）

設計判断（Plan v2 S1-F）:
  - データ駆動（テンプレコピーではない）→ 顧客ごとのフォーマット差異を吸収
  - スタイル定義は mlit_export_service.py の流儀を踏襲
"""

import io
import logging
from datetime import datetime
from uuid import UUID

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.estimation_service import EstimationService

logger = logging.getLogger(__name__)


# スタイル定義（mlit_export_service.py と同じフォント・色味で統一）
TITLE_FONT = Font(name="游ゴシック", bold=True, size=14)
HEADER_FONT = Font(name="游ゴシック", bold=True, size=11)
HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
SECTION_FONT = Font(name="游ゴシック", bold=True, size=11)
SECTION_FILL = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
TOTAL_FILL = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)
CENTER_ALIGN = Alignment(horizontal="center", vertical="center")
LEFT_ALIGN = Alignment(horizontal="left", vertical="center")
RIGHT_ALIGN = Alignment(horizontal="right", vertical="center")

# 列幅（A〜H・春日井製菓 / UACJ 内訳書を参考に標準化）
COL_WIDTHS = {
    "A": 8,    # 記号
    "B": 25,   # 名称
    "C": 15,   # 品質・寸法
    "D": 10,   # 数量
    "E": 6,    # 単位
    "F": 10,   # 単価
    "G": 12,   # 金額
    "H": 20,   # 備考
}


class InternalBreakdownExportService:
    """社内 Excel 内訳書フォーマット出力サービス"""

    @staticmethod
    async def export(
        db: AsyncSession,
        project_id: UUID,
        project_name: str = "",
    ) -> bytes:
        """プロジェクトの型枠工事内訳書を Excel で出力

        Args:
            db: AsyncSession
            project_id: プロジェクト ID
            project_name: プロジェクト名（タイトルに使用・空 OK）

        Returns:
            bytes: Excel ファイルバイナリ（.xlsx）
        """
        # 計算実行（estimation_service.calculate_project の結果を使用）
        calc_result = await EstimationService.calculate_project(db, project_id)
        summary = calc_result.get("summary", {}) or {}
        by_classification = summary.get("by_classification", []) or []

        # Workbook 作成
        wb = Workbook()
        ws = wb.active
        ws.title = "内訳書"

        # 列幅設定
        for col, width in COL_WIDTHS.items():
            ws.column_dimensions[col].width = width

        row = 1

        # === タイトル ===
        title_cell = ws.cell(row=row, column=1, value="型枠工事 内訳書")
        title_cell.font = TITLE_FONT
        title_cell.alignment = CENTER_ALIGN
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
        row += 1

        # === プロジェクト名 + 出力日 ===
        ws.cell(row=row, column=1, value=f"プロジェクト: {project_name or '(未指定)'}").alignment = LEFT_ALIGN
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        ws.cell(row=row, column=6, value=f"出力日: {datetime.now().strftime('%Y-%m-%d')}").alignment = RIGHT_ALIGN
        ws.merge_cells(start_row=row, start_column=6, end_row=row, end_column=8)
        row += 1

        # 空行
        row += 1

        # === ヘッダー行 ===
        headers = ["記号", "名称", "品質・寸法", "数量", "単位", "単価", "金額", "備考"]
        for col_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=row, column=col_idx, value=h)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER
            cell.alignment = CENTER_ALIGN
        row += 1

        # === 大区分: 型枠工事 ===
        section_cell = ws.cell(row=row, column=2, value="型枠工事")
        section_cell.font = SECTION_FONT
        section_cell.alignment = LEFT_ALIGN
        for col_idx in range(1, 9):
            ws.cell(row=row, column=col_idx).border = BORDER
            ws.cell(row=row, column=col_idx).fill = SECTION_FILL
        row += 1

        # === by_classification の各区分行 ===
        start_data_row = row
        for item in by_classification:
            label = item.get("label", "")
            formwork_area = item.get("formwork_area", 0)

            # ラベルを「名称」「品質・寸法」に分解（"普通型枠 基礎部" → "普通型枠", "基礎部"）
            parts = label.split(" ", 1) if label else ["", ""]
            name = parts[0] if parts else ""
            spec = parts[1] if len(parts) > 1 else ""

            ws.cell(row=row, column=1, value="").alignment = CENTER_ALIGN
            ws.cell(row=row, column=2, value=name).alignment = LEFT_ALIGN
            ws.cell(row=row, column=3, value=spec).alignment = LEFT_ALIGN
            ws.cell(row=row, column=4, value=formwork_area).alignment = RIGHT_ALIGN
            ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
            ws.cell(row=row, column=6, value=None).alignment = RIGHT_ALIGN  # 単価は手入力
            ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
            ws.cell(row=row, column=8, value="").alignment = LEFT_ALIGN

            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER

            row += 1

        end_data_row = row - 1

        # === 合計行 ===
        total_cell = ws.cell(row=row, column=2, value="合計")
        total_cell.font = SECTION_FONT
        total_cell.alignment = LEFT_ALIGN
        if start_data_row <= end_data_row:
            ws.cell(row=row, column=4, value=f"=SUM(D{start_data_row}:D{end_data_row})").alignment = RIGHT_ALIGN
            ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
            ws.cell(row=row, column=7, value=f"=SUM(G{start_data_row}:G{end_data_row})").alignment = RIGHT_ALIGN
        for col_idx in range(1, 9):
            ws.cell(row=row, column=col_idx).border = BORDER
            ws.cell(row=row, column=col_idx).fill = TOTAL_FILL

        # BytesIO へ保存
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return output.getvalue()
