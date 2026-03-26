from fastapi import APIRouter, HTTPException, Request, Depends
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from io import BytesIO
import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side
from src.schemas.export import ExportRequest
from src.db.database import get_db
from src.db.models import Estimation, Project
from datetime import datetime
import os

router = APIRouter()

# Setup Jinja2
templates = Jinja2Templates(directory="src/templates")

@router.get("/quotations/{estimation_id}", response_class=HTMLResponse)
def get_quotation_html(request: Request, estimation_id: int, db: Session = Depends(get_db)):
    """
    保存済み積算データから見積書プレビューを生成する (Single Source of Truth)
    """
    try:
        # Fetch Estimation with Relations
        estimation = db.query(Estimation).filter(Estimation.id == estimation_id).first()
        if not estimation:
            raise HTTPException(status_code=404, detail="Estimation not found")
        
        # Project Info
        project = estimation.project
        
        # Prepare Template Context
        # Using DB real data
        context = {
            "request": request,
            "project": {
                "name": project.name,
                "client_name": project.client_name or "御中",
                "location": project.location or "",
                "manager": project.manager or ""
            },
            "items": [],
            "subtotal": int(estimation.material_cost + estimation.labor_cost + estimation.overhead_cost), # Simplified subtotal from summary fields
            "tax": int(estimation.tax_amount),
            "total_amount": int(estimation.total_amount),
            "date": datetime.now().strftime('%Y年%m月%d日'), # Issue Date could be stored in DB too
            "estimation_name": estimation.name
        }
        
        # Convert items
        # Grouping or just clean list
        for item in estimation.items:
            context["items"].append({
                "name": item.name,
                "category": item.item_type, # material/labor
                "quantity": float(item.quantity),
                "unit": item.unit,
                "unit_price": int(item.unit_price),
                "amount": int(item.amount),
                "remarks": item.remarks
            })
            
        # Re-calc subtotal strictly from items if needed, but trusting DB summary header for now
        # Actually for display consistency, summing items is safer if header is out of sync?
        # Let's sum items to be sure for the view.
        calc_subtotal = sum(i["amount"] for i in context["items"])
        context["subtotal"] = calc_subtotal
        context["tax"] = int(calc_subtotal * 0.1) # Recalc tax dynamically
        context["total_amount"] = calc_subtotal + context["tax"]

        return templates.TemplateResponse("quotation.html", context)

    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/quotation", response_class=HTMLResponse)
def generate_quotation_html(request: Request, data: ExportRequest):
    """
    (Deprecated) クライアントデータからのプレビュー生成
    保存前の簡易確認用
    """
    try:
        # Calculate totals
        subtotal = sum(item.amount for item in data.items)
        tax = int(subtotal * 0.10)
        total_amount = subtotal + tax
        
        return templates.TemplateResponse("quotation.html", {
            "request": request,
            "project": {
                "name": data.project_title,
                "client_name": "お客様", 
                "location": "未定",
                "manager": "担当者"
            },
            "items": data.items,
            "subtotal": subtotal,
            "tax": tax,
            "total_amount": total_amount,
            "date": datetime.now().strftime('%Y年%m月%d日')
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/excel")
def export_estimation_excel(data: ExportRequest):
    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Estimation"

        # Styles
        title_font = Font(size=14, bold=True)
        header_font = Font(bold=True)
        center_align = Alignment(horizontal="center")
        thin_border = Border(left=Side(style='thin'), 
                             right=Side(style='thin'), 
                             top=Side(style='thin'), 
                             bottom=Side(style='thin'))

        # Title
        ws["A1"] = f"御見積書: {data.project_title}"
        ws["A1"].font = title_font
        ws["A2"] = f"作成日: {datetime.now().strftime('%Y-%m-%d')}"

        # Headers
        headers = ["No", "項目", "種別", "数量", "単位", "単価", "金額", "備考"]
        ws.append([]) # Gap
        ws.append(headers)

        header_row = ws[4]
        for cell in header_row:
            cell.font = header_font
            cell.alignment = center_align
            cell.border = thin_border

        # Data
        total_amount = 0
        for i, item in enumerate(data.items, 1):
            row = [
                i,
                item.name,
                item.category,
                item.quantity,
                item.unit,
                item.unit_price,
                item.amount,
                item.remarks or ""
            ]
            ws.append(row)
            total_amount += item.amount
            
            # Apply borders
            for cell in ws[ws.max_row]:
                cell.border = thin_border

        # Total
        ws.append([])
        ws.append(["", "", "", "", "", "合計金額", total_amount, ""])
        ws[f"G{ws.max_row}"].font = Font(bold=True)
        
        # Adjust Column Widths
        ws.column_dimensions['B'].width = 30
        ws.column_dimensions['G'].width = 15

        # Save to buffer
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        filename = f"estimation_{datetime.now().strftime('%Y%m%d%H%M%S')}.xlsx"
        
        return StreamingResponse(
            output, 
            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
