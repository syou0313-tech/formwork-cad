from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from app.api.deps import get_db
from pydantic import BaseModel
from typing import List, Optional
import pandas as pd
import io
import json

router = APIRouter()

# --- Schemas ---
class AnnotationData(BaseModel):
    id: str
    label: str
    type: str
    points: Optional[List[float]] = None
    left: Optional[float] = 0
    top: Optional[float] = 0
    width: Optional[float] = 0
    height: Optional[float] = 0
    scaleX: Optional[float] = 1
    scaleY: Optional[float] = 1
    confidence: Optional[float] = 0.0

class ExportRequest(BaseModel):
    project_name: str = "Preview Project"
    annotations: List[AnnotationData]

# --- Helper ---
def _generate_excel_bytes(data: List[dict]) -> io.BytesIO:
    if not data:
        df = pd.DataFrame(columns=["Project", "Label", "Type", "Area (px^2)", "Confidence"])
    else:
        df = pd.DataFrame(data)
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Estimation')
    output.seek(0)
    return output

# --- Endpoints ---

@router.post("/preview")
async def export_preview(request: ExportRequest):
    """Generate Excel from provided JSON data (no DB required)."""
    data = []
    for ann in request.annotations:
        # Calculate approximate area
        area = 0
        if ann.type == 'rectangle' or ann.type == 'rect':
            w = (ann.width or 0) * (ann.scaleX or 1)
            h = (ann.height or 0) * (ann.scaleY or 1)
            area = w * h
        elif ann.type == 'polygon' and ann.points:
            area = 0
        
        data.append({
            "Project": request.project_name,
            "Label": ann.label,
            "Type": ann.type,
            "Area (px^2)": round(area, 2),
            "Confidence": f"{ann.confidence * 100:.1f}%" if ann.confidence else "N/A"
        })

    excel_file = _generate_excel_bytes(data)
    
    headers = {
        'Content-Disposition': f'attachment; filename="estimation_preview.xlsx"'
    }
    return StreamingResponse(
        excel_file, 
        headers=headers, 
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

@router.get("/export/{project_id}")
async def export_project_estimation(project_id: str, db = Depends(get_db)):
    """Export project estimation to Excel."""
    from sqlalchemy import text
    
    # Fetch project (AsyncSession対応)
    project_query = text("SELECT * FROM projects WHERE id = :project_id")
    project_result = await db.execute(project_query, {"project_id": project_id})
    project = project_result.fetchone()
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Fetch drawings and annotations (AsyncSession対応)
    query = text("""
        SELECT d.filename as drawing_name, a.data, a.type
        FROM drawings d
        LEFT JOIN annotations a ON a.drawing_id = d.id
        WHERE d.project_id = :project_id AND a.type != 'thumbnail'
        ORDER BY d.created_at, a.created_at
    """)
    annotations_result = await db.execute(query, {"project_id": project_id})
    annotations = annotations_result.fetchall()
    
    data = []
    for ann in annotations:
        try:
            ann_data = ann['data']
            if isinstance(ann_data, str):
                ann_data = json.loads(ann_data)
            
            label = ann_data.get("label", "No Label")
            obj_type = ann_data.get("type", "Unknown")
            
            # Basic area calc
            width = ann_data.get("width", 0) * ann_data.get("scaleX", 1)
            height = ann_data.get("height", 0) * ann_data.get("scaleY", 1)
            area = width * height
            
            data.append({
                "Project": project['name'],
                "Drawing": ann['drawing_name'],
                "Label": label,
                "Type": obj_type,
                "Area (px^2)": area,
                "Confidence": "N/A"
            })
        except Exception as e:
            print(f"Error parsing annotation: {e}")
            continue
            
    excel_file = _generate_excel_bytes(data)
    
    headers = {
        'Content-Disposition': f'attachment; filename="estimation_{project_id}.xlsx"'
    }
    return StreamingResponse(
        excel_file, 
        headers=headers, 
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

from app.services.pdf_generator import generate_quotation_pdf

@router.get("/quotations/{project_id}/pdf")
async def export_quotation_pdf(project_id: str, db = Depends(get_db)):
    """Generate Official PDF Quotation."""
    from sqlalchemy import text
    
    # 1. Fetch Project Details (AsyncSession対応)
    project_query = text("SELECT * FROM projects WHERE id = :project_id")
    project_result = await db.execute(project_query, {"project_id": project_id})
    project = project_result.fetchone()
    
    project_name = "見積案件"
    if project:
        project_name = project['name']

    # 2. Sample items for PDF verification
    items = [
        {'name': 'コンクリート (24-18-20)', 'unit': 'm3', 'quantity': 150.5, 'price': 18500, 'amount': 2784250},
        {'name': '型枠 (普通合板)', 'unit': 'm2', 'quantity': 450.0, 'price': 4200, 'amount': 1890000},
        {'name': '鉄筋 (SD295)', 'unit': 't', 'quantity': 25.0, 'price': 120000, 'amount': 3000000},
        {'name': 'ポンプ圧送費', 'unit': '式', 'quantity': 1, 'price': 150000, 'amount': 150000},
        {'name': '諸経費', 'unit': '式', 'quantity': 1, 'price': 350000, 'amount': 350000},
    ]

    pdf_bytes = generate_quotation_pdf(project_name, items)
    
    headers = {
        'Content-Disposition': f'attachment; filename="quotation_{project_id}.pdf"'
    }
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        headers=headers,
        media_type='application/pdf'
    )


@router.get("/jacic/{project_id}")
async def export_jacic(project_id: str, db = Depends(get_db)):
    """
    JACIC BCS.CSV形式でエクスポート
    
    日本の建設業界で標準的に使用されるJACIC形式で積算データを出力し、
    既存の積算ソフト（Gaia、Cost-Navi、Tetra等）との連携を実現します。
    
    Args:
        project_id: プロジェクトID
    
    Returns:
        JACIC BCS.CSV形式のファイル（Shift-JISエンコード）
    """
    from app.services.jacic_exporter import JACICExporter
    from app.db.models import EstimationItem
    from uuid import UUID
    from sqlalchemy import text
    
    # プロジェクトの積算項目を取得（AsyncSession + text()対応）
    query = text("""
        SELECT 
            id, code, name, unit, quantity, unit_price,
            material_cost, labor_cost, expense_cost,
            is_compound, source_id, is_locked
        FROM estimation_items
        WHERE project_id = :project_id
        ORDER BY code, name
    """)
    
    result = await db.execute(query, {"project_id": project_id})
    rows = result.fetchall()
    
    if not rows:
        raise HTTPException(status_code=404, detail="No estimation items found for this project")
    
    # EstimationItemオブジェクトに変換
    items = []
    for row in rows:
        item = EstimationItem(
            id=row.id,
            project_id=UUID(project_id),
            code=row.code,
            name=row.name,
            unit=row.unit,
            quantity=row.quantity,
            unit_price=row.unit_price,
            material_cost=row.material_cost or 0.0,
            labor_cost=row.labor_cost or 0.0,
            expense_cost=row.expense_cost or 0.0,
            is_compound=row.is_compound,
            source_id=row.source_id,
            is_locked=row.is_locked,
            parent_id=None,
            created_at=None,
            updated_at=None
        )
        items.append(item)
    
    # JACICエクスポーター使用
    exporter = JACICExporter()
    csv_bytes = exporter.export_to_jacic_bcs(items)
    
    # レスポンス
    headers = {
        'Content-Disposition': f'attachment; filename="jacic_{project_id}.csv"',
        'Content-Type': 'text/csv; charset=shift-jis'
    }
    
    return StreamingResponse(
        io.BytesIO(csv_bytes),
        headers=headers,
        media_type='text/csv'
    )
