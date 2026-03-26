from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from app.api.deps import get_db
from app.db.models import EstimationItem, EstimationItemCreate, EstimationItemUpdate
from app.schemas import RecalculationRequest, TakeoffResult, DrawingType
import uuid as uuid_lib
import json

router = APIRouter()

@router.get("/", response_model=List[EstimationItem])
async def get_estimation_items(
    project_id: UUID,
    db = Depends(get_db)
):
    """
    Get all estimation items for a specific project.
    Returns a flat list. The frontend is responsible for reconstructing the hierarchy using parent_id.
    """
    db.execute(
        "SELECT * FROM estimation_items WHERE project_id = %s ORDER BY created_at",
        (str(project_id),)
    )
    results = db.fetchall()
    return results

@router.post("/", response_model=EstimationItem)
async def create_estimation_item(
    item: EstimationItemCreate,
    db = Depends(get_db)
):
    """Create a new estimation item."""
    data = item.dict(exclude_unset=True)
    
    # Generate ID if not provided
    item_id = str(data.get('id', uuid_lib.uuid4()))
    
    # Convert JSON fields
    shape_data = json.dumps(data.get('shape_data')) if data.get('shape_data') else None
    
    query = """
        INSERT INTO estimation_items (
            id, project_id, parent_id, code, name, unit, quantity, 
            unit_price, material_cost, labor_cost, expense_cost, 
            is_compound, source_id, is_locked, shape_type, shape_data
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        ) RETURNING *
    """
    
    db.execute(query, (
        item_id,
        str(data['project_id']),
        str(data.get('parent_id')) if data.get('parent_id') else None,
        data.get('code'),
        data['name'],
        data['unit'],
        data.get('quantity', 0.0),
        data.get('unit_price', 0.0),
        data.get('material_cost', 0.0),
        data.get('labor_cost', 0.0),
        data.get('expense_cost', 0.0),
        data.get('is_compound', False),
        str(data.get('source_id')) if data.get('source_id') else None,
        data.get('is_locked', False),
        data.get('shape_type'),
        shape_data
    ))
    
    result = db.fetchone()
    if not result:
        raise HTTPException(status_code=500, detail="Failed to create estimation item")
    
    return result

@router.post("/batch", response_model=List[EstimationItem])
async def batch_create_estimation_items(
    items: List[EstimationItemCreate],
    db = Depends(get_db)
):
    """
    Batch create estimation items.
    Accepts a flat list of items. Frontend should set parent_id and IDs correctly.
    """
    if not items:
        return []
    
    results = []
    for item in items:
        data = item.dict(exclude_unset=True)
        item_id = str(data.get('id', uuid_lib.uuid4()))
        shape_data = json.dumps(data.get('shape_data')) if data.get('shape_data') else None
        
        query = """
            INSERT INTO estimation_items (
                id, project_id, parent_id, code, name, unit, quantity, 
                unit_price, material_cost, labor_cost, expense_cost, 
                is_compound, source_id, is_locked, shape_type, shape_data
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) RETURNING *
        """
        
        db.execute(query, (
            item_id,
            str(data['project_id']),
            str(data.get('parent_id')) if data.get('parent_id') else None,
            data.get('code'),
            data['name'],
            data['unit'],
            data.get('quantity', 0.0),
            data.get('unit_price', 0.0),
            data.get('material_cost', 0.0),
            data.get('labor_cost', 0.0),
            data.get('expense_cost', 0.0),
            data.get('is_compound', False),
            str(data.get('source_id')) if data.get('source_id') else None,
            data.get('is_locked', False),
            data.get('shape_type'),
            shape_data
        ))
        
        result = db.fetchone()
        if result:
            results.append(result)
    
    return results

@router.patch("/{item_id}", response_model=EstimationItem)
async def update_estimation_item(
    item_id: UUID, 
    item: EstimationItemUpdate,
    db = Depends(get_db)
):
    """Update an estimation item."""
    data = item.dict(exclude_unset=True)
    
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    
    # Build dynamic UPDATE query
    set_clauses = []
    params = []
    
    for key, value in data.items():
        if key == 'parent_id' or key == 'source_id':
            set_clauses.append(f"{key} = %s")
            params.append(str(value) if value else None)
        elif key == 'shape_data':
            set_clauses.append(f"{key} = %s")
            params.append(json.dumps(value) if value else None)
        else:
            set_clauses.append(f"{key} = %s")
            params.append(value)
    
    params.append(str(item_id))
    
    query = f"""
        UPDATE estimation_items 
        SET {', '.join(set_clauses)}
        WHERE id = %s
        RETURNING *
    """
    
    db.execute(query, tuple(params))
    result = db.fetchone()
    
    if not result:
        raise HTTPException(status_code=404, detail="Item not found")
    
    return result

@router.delete("/{item_id}")
async def delete_estimation_item(
    item_id: UUID,
    db = Depends(get_db)
):
    """Delete an estimation item."""
    db.execute(
        "DELETE FROM estimation_items WHERE id = %s RETURNING id",
        (str(item_id),)
    )
    result = db.fetchone()
    
    if not result:
        raise HTTPException(status_code=404, detail="Item not found")
    
    return {"status": "success", "deleted_id": str(item_id)}

@router.post("/recalculate")
async def recalculate_estimation(
    request: RecalculationRequest,
    db = Depends(get_db)
):
    """
    再計算API: 幾何学データと設定を受け取り、MLIT適合・型枠コストを再計算して返す。
    「脱Excel」UXの中核機能（AI提案 -> 人間承認フロー用）。
    """
    try:
        from app.services.llm_engine import apply_post_processing
        
        # リクエストからTakeoffResult（幾何学部分のみ）を復元
        # ※ DrawingType等は不明でも計算には影響しないためデフォルト値使用
        result = TakeoffResult(
            scale_info=request.scale_info,
            rooms=request.rooms,
            features=request.features,
            drawing_type=DrawingType.UNKNOWN
        )
        
        # ロジックエンジン適用（設定を注入）
        updated_result = apply_post_processing(
            result,
            mlit_settings=request.mlit_settings,
            formwork_settings=request.formwork_settings
        )
        
        return updated_result
        
    except Exception as e:
        print(f"❌ Recalculation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
@router.post("/sync/{project_id}", response_model=List[EstimationItem])
async def sync_estimation_items(
    project_id: UUID,
    items: List[EstimationItemCreate],
    db = Depends(get_db)
):
    """
    Sync estimation items for a project.
    Replace ALL existing items for the project with the new list.
    Executed within a transaction.
    """
    try:
        # 1. Delete all existing items for this project
        db.execute(
            "DELETE FROM estimation_items WHERE project_id = %s",
            (str(project_id),)
        )
        
        # 2. Insert new items
        results = []
        if items:
            # Prepare batch insert
            # Note: Doing loop insert for simplicity with existing code structure. 
            # Ideally should use executemany or bulk insert.
            for item in items:
                data = item.dict(exclude_unset=True)
                item_id = str(data.get('id', uuid_lib.uuid4()))
                shape_data = json.dumps(data.get('shape_data')) if data.get('shape_data') else None
                
                query = """
                    INSERT INTO estimation_items (
                        id, project_id, parent_id, code, name, unit, quantity, 
                        unit_price, material_cost, labor_cost, expense_cost, 
                        is_compound, source_id, is_locked, shape_type, shape_data
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    ) RETURNING *
                """
                
                db.execute(query, (
                    item_id,
                    str(data['project_id']),
                    str(data.get('parent_id')) if data.get('parent_id') else None,
                    data.get('code'),
                    data['name'],
                    data['unit'],
                    data.get('quantity', 0.0),
                    data.get('unit_price', 0.0),
                    data.get('material_cost', 0.0),
                    data.get('labor_cost', 0.0),
                    data.get('expense_cost', 0.0),
                    data.get('is_compound', False),
                    str(data.get('source_id')) if data.get('source_id') else None,
                    data.get('is_locked', False),
                    data.get('shape_type'),
                    shape_data
                ))
                
                result = db.fetchone()
                if result:
                    results.append(result)
        
        # Commit by default (FastAPI dependency usually handles commit unless error, 
        # but explicit commit might be needed depending on DB wrapper. 
        # Assuming autocommit=False wrapper handled by middleware/dependency)
        # If manual commit is needed: db.commit() 
        
        return results

    except Exception as e:
        # Rollback handled by framework/dependency on exception
        print(f"❌ Sync failed: {e}")
        raise HTTPException(status_code=500, detail=f"Sync failed: {str(e)}")
