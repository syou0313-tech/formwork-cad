"""
マスターデータ管理API
構造要素（柱、梁、壁、スラブ）のマスターデータCRUD操作
"""

from fastapi import APIRouter, HTTPException, Depends
from app.api.deps import get_db
from typing import List, Optional
from pydantic import BaseModel

router = APIRouter()

# ============================================================
# Pydantic Models
# ============================================================

class ColumnTypeBase(BaseModel):
    name: str
    width_mm: int
    depth_mm: int
    reinforcement: Optional[str] = None
    unit_price: float = 0.0
    description: Optional[str] = None

class ColumnTypeCreate(ColumnTypeBase):
    pass

class ColumnTypeUpdate(BaseModel):
    name: Optional[str] = None
    width_mm: Optional[int] = None
    depth_mm: Optional[int] = None
    reinforcement: Optional[str] = None
    unit_price: Optional[float] = None
    description: Optional[str] = None

class ColumnType(ColumnTypeBase):
    id: str
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True

# 梁、壁、スラブも同様のモデル（簡略化のため省略）

# ============================================================
# Column Types API
# ============================================================

@router.get("/column-types", response_model=List[ColumnType])
async def get_column_types(db = Depends(get_db)):
    """柱マスター一覧取得"""
    try:
        db.execute("""
            SELECT id, name, width_mm, depth_mm, reinforcement, unit_price, description,
                   created_at, updated_at
            FROM column_types
            ORDER BY name
        """)
        
        results = db.fetchall()
        return [
            {
                "id": str(r['id']),
                "name": r['name'],
                "width_mm": r['width_mm'],
                "depth_mm": r['depth_mm'],
                "reinforcement": r['reinforcement'],
                "unit_price": r['unit_price'],
                "description": r['description'],
                "created_at": r['created_at'].isoformat() if r['created_at'] else None,
                "updated_at": r['updated_at'].isoformat() if r['updated_at'] else None
            }
            for r in results
        ]
    except Exception as e:
        print(f"❌ Error fetching column types: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/column-types", response_model=ColumnType)
async def create_column_type(column_type: ColumnTypeCreate, db = Depends(get_db)):
    """柱マスター新規作成"""
    try:
        db.execute("""
            INSERT INTO column_types (name, width_mm, depth_mm, reinforcement, unit_price, description)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, name, width_mm, depth_mm, reinforcement, unit_price, description,
                      created_at, updated_at
        """, (
            column_type.name,
            column_type.width_mm,
            column_type.depth_mm,
            column_type.reinforcement,
            column_type.unit_price,
            column_type.description
        ))
        
        result = db.fetchone()
        return {
            "id": str(result['id']),
            "name": result['name'],
            "width_mm": result['width_mm'],
            "depth_mm": result['depth_mm'],
            "reinforcement": result['reinforcement'],
            "unit_price": result['unit_price'],
            "description": result['description'],
            "created_at": result['created_at'].isoformat(),
            "updated_at": result['updated_at'].isoformat()
        }
    except Exception as e:
        print(f"❌ Error creating column type: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.put("/column-types/{column_type_id}", response_model=ColumnType)
async def update_column_type(
    column_type_id: str,
    column_type: ColumnTypeUpdate,
    db = Depends(get_db)
):
    """柱マスター更新"""
    try:
        # 更新するフィールドを動的に構築
        update_fields = []
        params = []
        
        if column_type.name is not None:
            update_fields.append("name = %s")
            params.append(column_type.name)
        if column_type.width_mm is not None:
            update_fields.append("width_mm = %s")
            params.append(column_type.width_mm)
        if column_type.depth_mm is not None:
            update_fields.append("depth_mm = %s")
            params.append(column_type.depth_mm)
        if column_type.reinforcement is not None:
            update_fields.append("reinforcement = %s")
            params.append(column_type.reinforcement)
        if column_type.unit_price is not None:
            update_fields.append("unit_price = %s")
            params.append(column_type.unit_price)
        if column_type.description is not None:
            update_fields.append("description = %s")
            params.append(column_type.description)
        
        if not update_fields:
            raise HTTPException(status_code=400, detail="No fields to update")
        
        update_fields.append("updated_at = now()")
        params.append(column_type_id)
        
        query = f"""
            UPDATE column_types
            SET {', '.join(update_fields)}
            WHERE id = %s
            RETURNING id, name, width_mm, depth_mm, reinforcement, unit_price, description,
                      created_at, updated_at
        """
        
        db.execute(query, tuple(params))
        result = db.fetchone()
        
        if not result:
            raise HTTPException(status_code=404, detail="Column type not found")
        
        return {
            "id": str(result['id']),
            "name": result['name'],
            "width_mm": result['width_mm'],
            "depth_mm": result['depth_mm'],
            "reinforcement": result['reinforcement'],
            "unit_price": result['unit_price'],
            "description": result['description'],
            "created_at": result['created_at'].isoformat(),
            "updated_at": result['updated_at'].isoformat()
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error updating column type: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/column-types/{column_type_id}")
async def delete_column_type(column_type_id: str, db = Depends(get_db)):
    """柱マスター削除"""
    try:
        db.execute("""
            DELETE FROM column_types WHERE id = %s
            RETURNING id
        """, (column_type_id,))
        
        result = db.fetchone()
        
        if not result:
            raise HTTPException(status_code=404, detail="Column type not found")
        
        return {"message": "Column type deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error deleting column type: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================
# Beam Types API (同様の実装)
# ============================================================

@router.get("/beam-types")
async def get_beam_types(db = Depends(get_db)):
    """梁マスター一覧取得"""
    try:
        db.execute("""
            SELECT id, name, width_mm, height_mm, reinforcement, unit_price, description,
                   created_at, updated_at
            FROM beam_types
            ORDER BY name
        """)
        
        results = db.fetchall()
        return [
            {
                "id": str(r['id']),
                "name": r['name'],
                "width_mm": r['width_mm'],
                "height_mm": r['height_mm'],
                "reinforcement": r['reinforcement'],
                "unit_price": r['unit_price'],
                "description": r['description'],
                "created_at": r['created_at'].isoformat() if r['created_at'] else None,
                "updated_at": r['updated_at'].isoformat() if r['updated_at'] else None
            }
            for r in results
        ]
    except Exception as e:
        print(f"❌ Error fetching beam types: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================
# Wall Types API
# ============================================================

@router.get("/wall-types")
async def get_wall_types(db = Depends(get_db)):
    """壁マスター一覧取得"""
    try:
        db.execute("""
            SELECT id, name, thickness_mm, reinforcement, unit_price, description,
                   created_at, updated_at
            FROM wall_types
            ORDER BY name
        """)
        
        results = db.fetchall()
        return [
            {
                "id": str(r['id']),
                "name": r['name'],
                "thickness_mm": r['thickness_mm'],
                "reinforcement": r['reinforcement'],
                "unit_price": r['unit_price'],
                "description": r['description'],
                "created_at": r['created_at'].isoformat() if r['created_at'] else None,
                "updated_at": r['updated_at'].isoformat() if r['updated_at'] else None
            }
            for r in results
        ]
    except Exception as e:
        print(f"❌ Error fetching wall types: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================
# Slab Types API
# ============================================================

@router.get("/slab-types")
async def get_slab_types(db = Depends(get_db)):
    """スラブマスター一覧取得"""
    try:
        db.execute("""
            SELECT id, name, thickness_mm, reinforcement, unit_price, description,
                   created_at, updated_at
            FROM slab_types
            ORDER BY name
        """)
        
        results = db.fetchall()
        return [
            {
                "id": str(r['id']),
                "name": r['name'],
                "thickness_mm": r['thickness_mm'],
                "reinforcement": r['reinforcement'],
                "unit_price": r['unit_price'],
                "description": r['description'],
                "created_at": r['created_at'].isoformat() if r['created_at'] else None,
                "updated_at": r['updated_at'].isoformat() if r['updated_at'] else None
            }
            for r in results
        ]
    except Exception as e:
        print(f"❌ Error fetching slab types: {e}")
        raise HTTPException(status_code=500, detail=str(e))
