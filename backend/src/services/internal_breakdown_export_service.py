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
from src.utils.jis_round import jis_round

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

        # 単価マスタ（フェーズ1-5）: 登録済み単価を単価列（F）に自動記入する。
        # 未登録の行は従来どおり空欄＝手入力。出力後のExcel手修正も引き続き可能。
        # db=None は単体テスト（計算モック）の契約＝マスタなしの従来動作にフォールバック
        price_map: dict = {}
        if db is not None:
            from sqlalchemy import text as _sql_text
            from src.services.unit_price_service import UnitPriceService
            _org_row = (await db.execute(
                _sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": str(project_id)},
            )).first()
            if _org_row:
                price_map = await UnitPriceService.get_price_map(db, _org_row[0])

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
        subtotal_rows = []  # 各セクション小計行を追跡（総合計で参照）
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
            _core_price = price_map.get(
                f"CORE:{item.get('formwork_type')}:{item.get('location_type')}")
            ws.cell(row=row, column=6, value=_core_price).alignment = RIGHT_ALIGN  # マスタ→未登録は手入力
            ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
            ws.cell(row=row, column=8, value="").alignment = LEFT_ALIGN

            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER

            row += 1

        end_data_row = row - 1

        # コア型枠小計行
        if start_data_row <= end_data_row:
            ws.cell(row=row, column=2, value="型枠工事 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            ws.cell(row=row, column=4, value=f"=SUM(D{start_data_row}:D{end_data_row})").alignment = RIGHT_ALIGN
            ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
            ws.cell(row=row, column=7, value=f"=SUM(G{start_data_row}:G{end_data_row})").alignment = RIGHT_ALIGN
            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            row += 1

        # === S1-C: 大区分: 特殊型枠 ===
        special_formwork = summary.get("special_formwork", []) or []
        if special_formwork:
            row += 1  # 空行
            section_cell = ws.cell(row=row, column=2, value="特殊型枠")
            section_cell.font = SECTION_FONT
            section_cell.alignment = LEFT_ALIGN
            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = SECTION_FILL
            row += 1

            sp_start = row
            for item in special_formwork:
                ws.cell(row=row, column=2, value=item.get("label", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4, value=item.get("formwork_area", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
                ws.cell(row=row, column=6,
                        value=price_map.get(f"SPECIAL:{item.get('type')}")).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                for col_idx in range(1, 9):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1
            sp_end = row - 1

            # 特殊型枠小計
            ws.cell(row=row, column=2, value="特殊型枠 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            if sp_start <= sp_end:
                ws.cell(row=row, column=4, value=f"=SUM(D{sp_start}:D{sp_end})").alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
                ws.cell(row=row, column=7, value=f"=SUM(G{sp_start}:G{sp_end})").alignment = RIGHT_ALIGN
            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            row += 1

        # === S1-D: 大区分: 補助項目 ===
        auxiliary_items = summary.get("auxiliary_items", []) or []
        if auxiliary_items:
            row += 1  # 空行
            section_cell = ws.cell(row=row, column=2, value="補助項目")
            section_cell.font = SECTION_FONT
            section_cell.alignment = LEFT_ALIGN
            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = SECTION_FILL
            row += 1

            aux_start = row
            for item in auxiliary_items:
                ws.cell(row=row, column=2, value=item.get("name", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=3, value=item.get("basis", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4, value=item.get("quantity", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value=item.get("unit", "m²")).alignment = CENTER_ALIGN
                ws.cell(row=row, column=6,
                        value=price_map.get(f"AUX:{item.get('name')}")).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                for col_idx in range(1, 9):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1
            aux_end = row - 1

            ws.cell(row=row, column=2, value="補助項目 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            if aux_start <= aux_end:
                ws.cell(row=row, column=7, value=f"=SUM(G{aux_start}:G{aux_end})").alignment = RIGHT_ALIGN
            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            row += 1

        # === S1-E: 大区分: 打込み金物手間 ===
        embedded_hardware = summary.get("embedded_hardware", []) or []
        hardware_with_qty = [h for h in embedded_hardware if h.get("quantity", 0) > 0]
        if hardware_with_qty:
            row += 1  # 空行
            section_cell = ws.cell(row=row, column=2, value="打込み金物手間")
            section_cell.font = SECTION_FONT
            section_cell.alignment = LEFT_ALIGN
            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = SECTION_FILL
            row += 1

            hw_start = row
            for item in hardware_with_qty:
                ws.cell(row=row, column=2, value=item.get("type", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4, value=item.get("quantity", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="箇所").alignment = CENTER_ALIGN
                ws.cell(row=row, column=6,
                        value=price_map.get(f"HW:{item.get('type')}")).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                for col_idx in range(1, 9):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1
            hw_end = row - 1

            ws.cell(row=row, column=2, value="金物手間 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            if hw_start <= hw_end:
                ws.cell(row=row, column=7, value=f"=SUM(G{hw_start}:G{hw_end})").alignment = RIGHT_ALIGN
            for col_idx in range(1, 9):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            row += 1

        # === 総合計行（全セクション小計の合算）===
        row += 1  # 空行
        total_cell = ws.cell(row=row, column=2, value="合計")
        total_cell.font = Font(name="游ゴシック", bold=True, size=12)
        total_cell.alignment = LEFT_ALIGN
        if subtotal_rows:
            # 数量（D列）: 型枠系小計のみ合算（補助項目・金物手間は単位が異なるため除外）
            area_refs = [f"D{r}" for r in subtotal_rows[:2]]  # コア型枠 + 特殊型枠
            if area_refs:
                ws.cell(row=row, column=4, value=f"={'+'.join(area_refs)}").alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
            # 金額（G列）: 全セクション小計を合算
            amount_refs = [f"G{r}" for r in subtotal_rows]
            ws.cell(row=row, column=7, value=f"={'+'.join(amount_refs)}").alignment = RIGHT_ALIGN
        for col_idx in range(1, 9):
            ws.cell(row=row, column=col_idx).border = BORDER
            ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
        grand_total_row = row
        row += 1

        # === 法定福利費（2026-07-29 フェーズ4-3）===
        # 建設業の見積書は法定福利費の明示が国交省指導の標準。率は会社ごとに異なるため
        # F列（率）に手入力すると金額が自動計算される（未入力なら0円のまま）
        ws.cell(row=row, column=2, value="法定福利費").alignment = LEFT_ALIGN
        ws.cell(row=row, column=3, value="率をF列へ手入力（例: 0.16）").alignment = LEFT_ALIGN
        ws.cell(row=row, column=4, value=1).alignment = RIGHT_ALIGN
        ws.cell(row=row, column=5, value="式").alignment = CENTER_ALIGN
        ws.cell(row=row, column=6, value=None).alignment = RIGHT_ALIGN
        ws.cell(row=row, column=7,
                value=f"=IFERROR(G{grand_total_row}*F{row},0)").alignment = RIGHT_ALIGN
        for col_idx in range(1, 9):
            ws.cell(row=row, column=col_idx).border = BORDER
        welfare_row = row
        row += 1

        ws.cell(row=row, column=2, value="合計（法定福利費込み）").font = Font(name="游ゴシック", bold=True, size=12)
        ws.cell(row=row, column=2).alignment = LEFT_ALIGN
        ws.cell(row=row, column=7,
                value=f"=G{grand_total_row}+G{welfare_row}").alignment = RIGHT_ALIGN
        for col_idx in range(1, 9):
            ws.cell(row=row, column=col_idx).border = BORDER
            ws.cell(row=row, column=col_idx).fill = TOTAL_FILL

        # BytesIO へ保存
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return output.getvalue()

    @staticmethod
    async def rows(db: AsyncSession, project_id: UUID) -> dict:
        """内訳書と同じ行構成を JSON で返す（2026-07-30 フェーズ3-3 視覚トレーサビリティ）

        Excel と同じ EstimationService.calculate_project を唯一の出所にすることで、
        画面プレビューと出力Excelが恒久的に一致する（別集計を書くと必ず乖離する）。
        各行の member_ids により「内訳書の行 → 図面上のどの部材の積み上げか」を
        逆引きでき、職人が数量を目で検算できる状態を作る。

        member_ids が空の行は「部材の積み上げでない行」（補助項目・金物手間）で、
        traceable=False で明示する。数量の出所を曖昧にしない。
        """
        calc_result = await EstimationService.calculate_project(db, project_id)
        summary = calc_result.get("summary", {}) or {}

        price_map: dict = {}
        if db is not None:
            from sqlalchemy import text as _sql_text
            from src.services.unit_price_service import UnitPriceService
            _org_row = (await db.execute(
                _sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": str(project_id)},
            )).first()
            if _org_row:
                price_map = await UnitPriceService.get_price_map(db, _org_row[0])

        sections: list[dict] = []

        # === コア型枠（by_classification）===
        core_rows = []
        for item in summary.get("by_classification", []) or []:
            label = item.get("label", "")
            parts = label.split(" ", 1) if label else ["", ""]
            core_rows.append({
                "name": parts[0] if parts else "",
                "spec": parts[1] if len(parts) > 1 else "",
                "quantity": item.get("formwork_area", 0),
                "unit": "m²",
                "unit_price": price_map.get(
                    f"CORE:{item.get('formwork_type')}:{item.get('location_type')}"),
                "count": item.get("count", 0),
                "member_ids": item.get("member_ids", []) or [],
                "traceable": True,
            })
        if core_rows:
            sections.append({"key": "core", "title": "型枠工事", "rows": core_rows,
                             "subtotal": jis_round(sum(r["quantity"] for r in core_rows), 2),
                             "subtotal_unit": "m²"})

        # === 特殊型枠 ===
        special_rows = []
        for item in summary.get("special_formwork", []) or []:
            special_rows.append({
                "name": item.get("label", ""),
                "spec": "",
                "quantity": item.get("formwork_area", 0),
                "unit": "m²",
                "unit_price": price_map.get(f"SPECIAL:{item.get('type')}"),
                "count": item.get("count", 0),
                "member_ids": item.get("member_ids", []) or [],
                "traceable": True,
            })
        if special_rows:
            sections.append({"key": "special", "title": "特殊型枠", "rows": special_rows,
                             "subtotal": jis_round(sum(r["quantity"] for r in special_rows), 2),
                             "subtotal_unit": "m²"})

        # === 補助項目（コア型枠面積・延長からの自動算出＝個別部材に紐づかない）===
        aux_rows = []
        for item in summary.get("auxiliary_items", []) or []:
            aux_rows.append({
                "name": item.get("name", ""),
                "spec": item.get("basis", ""),
                "quantity": item.get("quantity", 0),
                "unit": item.get("unit", "m²"),
                "unit_price": price_map.get(f"AUX:{item.get('name')}"),
                "count": None,
                "member_ids": [],
                "traceable": False,
            })
        if aux_rows:
            sections.append({"key": "auxiliary", "title": "補助項目", "rows": aux_rows,
                             "subtotal": None, "subtotal_unit": None})

        # === 打込み金物手間（人間が settings に入力した値）===
        hw_rows = []
        for item in summary.get("embedded_hardware", []) or []:
            if not item.get("quantity", 0) > 0:
                continue
            hw_rows.append({
                "name": item.get("type", ""),
                "spec": "",
                "quantity": item.get("quantity", 0),
                "unit": "箇所",
                "unit_price": price_map.get(f"HW:{item.get('type')}"),
                "count": None,
                "member_ids": [],
                "traceable": False,
            })
        if hw_rows:
            sections.append({"key": "hardware", "title": "打込み金物手間", "rows": hw_rows,
                             "subtotal": None, "subtotal_unit": None})

        return {
            "sections": sections,
            # 総合計は Excel の D 列総合計と同じ定義（コア型枠＋特殊型枠の面積のみ。
            # 補助項目・金物手間は単位が異なるため面積合計に含めない）
            "total_formwork": summary.get("total_formwork", 0),
        }
