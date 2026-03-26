"""
材料マスタ管理API
"""
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from typing import List

from src.db.database import get_db
from src.db.models import Material
from src.services import material_service, seed_data
from src.schemas.material import MaterialCreate, MaterialUpdate, MaterialResponse
from src.schemas.pagination import PaginationParams, PaginatedResponse, create_paginated_response


router = APIRouter()

@router.post("/seed", status_code=status.HTTP_201_CREATED)
def seed_materials(db: Session = Depends(get_db)):
    """包括的な型枠材料マスタデータを投入"""
    seed_data.seed_complete_formwork_materials(db)
    return {"message": "Master data seeded successfully"}


from fastapi import UploadFile, File
import csv
import io

@router.post("/import", status_code=status.HTTP_200_OK)
async def import_materials(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    CSVファイルから材料マスタを一括インポート
    フォーマット: name,category,unit,unit_price
    """
    if not file.filename.lower().endswith('.csv'):
        raise HTTPException(400, "Only CSV files allowed")

    content = await file.read()
    try:
        # Detect encoding (Shift-JIS or UTF-8 common in Japan)
        text = content.decode('utf-8')
    except UnicodeDecodeError:
        try:
            text = content.decode('shift_jis')
        except:
            raise HTTPException(400, "Encoding error. Use UTF-8 or Shift-JIS")

    reader = csv.DictReader(io.StringIO(text))
    
    # Validation of headers
    required = {'name', 'category', 'unit', 'unit_price'}
    if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
         raise HTTPException(400, f"Missing columns. Required: {required}")

    count = 0
    for row in reader:
        # Upsert Logic
        try:
            price = float(row.get('unit_price', 0))
            name = row.get('name')
            category = row.get('category')
            unit = row.get('unit')
            
            if not name: continue

            # Check existing
            existing = db.query(Material).filter(Material.name == name).first()
            if existing:
                existing.unit_price = price
                existing.category = category
                existing.unit = unit
                existing.is_active = True
            else:
                new_mat = Material(
                    name=name,
                    category=category,
                    unit=unit,
                    unit_price=price,
                    is_active=True
                )
                db.add(new_mat)
            count += 1
        except Exception as e:
            print(f"Skipping row {row}: {e}")
            continue

    db.commit()
    return {"message": f"Successfully imported {count} materials"}


@router.post("/", response_model=MaterialResponse, status_code=status.HTTP_201_CREATED)
def create_material(
    material_in: MaterialCreate,
    db: Session = Depends(get_db)
):
    """材料マスタを作成"""
    return material_service.create_material(db, material_in)


@router.get("/", response_model=List[MaterialResponse])
def get_materials(
    active_only: bool = Query(True, description="有効なもののみ取得"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):
    """材料マスタ一覧を取得"""
    return material_service.get_materials(db, active_only, skip, limit)


@router.get("/{material_id}", response_model=MaterialResponse)
def get_material(
    material_id: int,
    db: Session = Depends(get_db)
):
    """材料マスタ詳細を取得"""
    material = material_service.get_material(db, material_id)
    if not material:
        raise HTTPException(status_code=404, detail="Material not found")
    return material


@router.put("/{material_id}", response_model=MaterialResponse)
def update_material(
    material_id: int,
    material_in: MaterialUpdate,
    db: Session = Depends(get_db)
):
    """材料マスタを更新"""
    material = material_service.update_material(db, material_id, material_in)
    if not material:
        raise HTTPException(status_code=404, detail="Material not found")
    return material


@router.delete("/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_material(
    material_id: int,
    db: Session = Depends(get_db)
):
    """材料マスタを無効化（論理削除）"""
    success = material_service.deactivate_material(db, material_id)
    if not success:
        raise HTTPException(status_code=404, detail="Material not found")
    return None
