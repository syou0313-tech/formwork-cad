"""
Excel帳票生成ユーティリティ
OpenPyXLを使用した日本語対応の帳票生成
"""

from openpyxl import Workbook
from openpyxl.styles import Border, Side, Font, Alignment, PatternFill
from typing import Optional, Dict, Any, List


def style_merged_cells(
    worksheet,
    start_row: int,
    start_col: int,
    end_row: int,
    end_col: int,
    border_style: Optional[Border] = None
) -> None:
    """
    結合セルの罫線バグ対策関数
    
    OpenPyXLでは結合セルに罫線を設定する際、左上のセルにのみスタイルを
    適用すると、他のセル（B1, C1など）の罫線情報が欠落する問題がある。
    この関数は結合範囲の全てのセルに適切な罫線を個別に適用する。
    
    Args:
        worksheet: 対象ワークシート
        start_row: 結合範囲の開始行（1-indexed）
        start_col: 結合範囲の開始列（1-indexed）
        end_row: 結合範囲の終了行（1-indexed）
        end_col: 結合範囲の終了列（1-indexed）
        border_style: 罫線スタイル（Noneの場合はデフォルトの細線）
    """
    if border_style is None:
        # デフォルトの罫線スタイル（細線）
        thin_border = Side(style='thin', color='000000')
        border_style = Border(
            left=thin_border,
            right=thin_border,
            top=thin_border,
            bottom=thin_border
        )
    
    # 結合範囲の全てのセルを走査
    for row in range(start_row, end_row + 1):
        for col in range(start_col, end_col + 1):
            cell = worksheet.cell(row=row, column=col)
            
            # セルの位置に応じて罫線を設定
            left_border = border_style.left if col == start_col else None
            right_border = border_style.right if col == end_col else None
            top_border = border_style.top if row == start_row else None
            bottom_border = border_style.bottom if row == end_row else None
            
            cell.border = Border(
                left=left_border or Side(style=None),
                right=right_border or Side(style=None),
                top=top_border or Side(style=None),
                bottom=bottom_border or Side(style=None)
            )


def create_quotation_template(
    project_name: str,
    company_name: str = "株式会社サンプル建設"
) -> Workbook:
    """
    見積書テンプレートを作成
    
    Args:
        project_name: プロジェクト名
        company_name: 会社名
    
    Returns:
        Workbookオブジェクト
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "見積書"
    
    # ヘッダー部分
    ws.merge_cells('A1:F1')
    ws['A1'] = "見積書"
    ws['A1'].font = Font(name='游ゴシック', size=18, bold=True)
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 30
    
    # 結合セルに罫線を適用（バグ対策）
    style_merged_cells(ws, 1, 1, 1, 6)
    
    # プロジェクト情報
    ws['A3'] = "件名:"
    ws.merge_cells('B3:F3')
    ws['B3'] = project_name
    ws['B3'].font = Font(name='游ゴシック', size=12)
    style_merged_cells(ws, 3, 2, 3, 6)
    
    ws['A4'] = "発注者:"
    ws.merge_cells('B4:F4')
    ws['B4'] = company_name
    ws['B4'].font = Font(name='游ゴシック', size=11)
    style_merged_cells(ws, 4, 2, 4, 6)
    
    # 明細ヘッダー
    headers = ["No.", "項目名", "数量", "単位", "単価", "金額"]
    header_row = 6
    
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx)
        cell.value = header
        cell.font = Font(name='游ゴシック', size=11, bold=True)
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.fill = PatternFill(start_color='D9D9D9', end_color='D9D9D9', fill_type='solid')
        
        # ヘッダー行に罫線を適用
        thin_border = Side(style='thin', color='000000')
        cell.border = Border(
            left=thin_border,
            right=thin_border,
            top=thin_border,
            bottom=thin_border
        )
    
    # 列幅を設定
    ws.column_dimensions['A'].width = 6
    ws.column_dimensions['B'].width = 30
    ws.column_dimensions['C'].width = 10
    ws.column_dimensions['D'].width = 8
    ws.column_dimensions['E'].width = 12
    ws.column_dimensions['F'].width = 15
    
    return wb


def add_quotation_items(
    worksheet,
    items: List[Dict[str, Any]],
    start_row: int = 7
) -> int:
    """
    見積明細を追加
    
    Args:
        worksheet: 対象ワークシート
        items: 明細データのリスト
        start_row: 明細の開始行
    
    Returns:
        最終行番号
    """
    thin_border = Side(style='thin', color='000000')
    border = Border(
        left=thin_border,
        right=thin_border,
        top=thin_border,
        bottom=thin_border
    )
    
    current_row = start_row
    
    for idx, item in enumerate(items, start=1):
        # No.
        cell = worksheet.cell(row=current_row, column=1)
        cell.value = idx
        cell.alignment = Alignment(horizontal='center')
        cell.border = border
        cell.font = Font(name='游ゴシック', size=10)
        
        # 項目名
        cell = worksheet.cell(row=current_row, column=2)
        cell.value = item.get('name', '')
        cell.alignment = Alignment(horizontal='left')
        cell.border = border
        cell.font = Font(name='游ゴシック', size=10)
        
        # 数量
        cell = worksheet.cell(row=current_row, column=3)
        cell.value = item.get('quantity', 0)
        cell.alignment = Alignment(horizontal='right')
        cell.border = border
        cell.font = Font(name='游ゴシック', size=10)
        cell.number_format = '#,##0.00'
        
        # 単位
        cell = worksheet.cell(row=current_row, column=4)
        cell.value = item.get('unit', '')
        cell.alignment = Alignment(horizontal='center')
        cell.border = border
        cell.font = Font(name='游ゴシック', size=10)
        
        # 単価
        cell = worksheet.cell(row=current_row, column=5)
        cell.value = item.get('unit_price', 0)
        cell.alignment = Alignment(horizontal='right')
        cell.border = border
        cell.font = Font(name='游ゴシック', size=10)
        cell.number_format = '¥#,##0'
        
        # 金額
        cell = worksheet.cell(row=current_row, column=6)
        cell.value = item.get('amount', 0)
        cell.alignment = Alignment(horizontal='right')
        cell.border = border
        cell.font = Font(name='游ゴシック', size=10)
        cell.number_format = '¥#,##0'
        
        current_row += 1
    
    return current_row


def add_quotation_summary(
    worksheet,
    total_amount: float,
    tax_rate: float = 0.10,
    start_row: int = None
) -> None:
    """
    見積合計を追加
    
    Args:
        worksheet: 対象ワークシート
        total_amount: 合計金額（税抜）
        tax_rate: 消費税率（デフォルト10%）
        start_row: 合計行の開始位置
    """
    if start_row is None:
        start_row = worksheet.max_row + 2
    
    thin_border = Side(style='thin', color='000000')
    border = Border(
        left=thin_border,
        right=thin_border,
        top=thin_border,
        bottom=thin_border
    )
    
    # 小計
    worksheet.merge_cells(f'A{start_row}:E{start_row}')
    cell = worksheet.cell(row=start_row, column=1)
    cell.value = "小計"
    cell.alignment = Alignment(horizontal='right')
    cell.font = Font(name='游ゴシック', size=11, bold=True)
    style_merged_cells(worksheet, start_row, 1, start_row, 5, border)
    
    cell = worksheet.cell(row=start_row, column=6)
    cell.value = total_amount
    cell.alignment = Alignment(horizontal='right')
    cell.border = border
    cell.font = Font(name='游ゴシック', size=11, bold=True)
    cell.number_format = '¥#,##0'
    
    # 消費税
    tax_amount = total_amount * tax_rate
    worksheet.merge_cells(f'A{start_row + 1}:E{start_row + 1}')
    cell = worksheet.cell(row=start_row + 1, column=1)
    cell.value = f"消費税（{int(tax_rate * 100)}%）"
    cell.alignment = Alignment(horizontal='right')
    cell.font = Font(name='游ゴシック', size=11)
    style_merged_cells(worksheet, start_row + 1, 1, start_row + 1, 5, border)
    
    cell = worksheet.cell(row=start_row + 1, column=6)
    cell.value = tax_amount
    cell.alignment = Alignment(horizontal='right')
    cell.border = border
    cell.font = Font(name='游ゴシック', size=11)
    cell.number_format = '¥#,##0'
    
    # 合計
    total_with_tax = total_amount + tax_amount
    worksheet.merge_cells(f'A{start_row + 2}:E{start_row + 2}')
    cell = worksheet.cell(row=start_row + 2, column=1)
    cell.value = "合計"
    cell.alignment = Alignment(horizontal='right')
    cell.font = Font(name='游ゴシック', size=12, bold=True)
    cell.fill = PatternFill(start_color='FFFF00', end_color='FFFF00', fill_type='solid')
    style_merged_cells(worksheet, start_row + 2, 1, start_row + 2, 5, border)
    
    cell = worksheet.cell(row=start_row + 2, column=6)
    cell.value = total_with_tax
    cell.alignment = Alignment(horizontal='right')
    cell.border = border
    cell.font = Font(name='游ゴシック', size=12, bold=True)
    cell.fill = PatternFill(start_color='FFFF00', end_color='FFFF00', fill_type='solid')
    cell.number_format = '¥#,##0'
