from fastapi import APIRouter, HTTPException, Depends
from typing import List, Optional
from uuid import UUID
from app.api.deps import get_db
from app.models.erp import (
    CostItem, CostItemCreate,
    CostPrice, CostPriceCreate,
    DaikaComposition, DaikaCompositionCreate
)
import uuid as uuid_lib
import json

router = APIRouter()

# --- Cost Items ---

@router.get("/items", response_model=List[CostItem])
async def list_cost_items(
    category: Optional[str] = None,
    db = Depends(get_db)
):
    """List all cost items, optionally filtered by category."""
    if category:
        db.execute(
            "SELECT * FROM cost_items WHERE category = %s ORDER BY code",
            (category,)
        )
    else:
        db.execute("SELECT * FROM cost_items ORDER BY code")
    
    return db.fetchall()

@router.post("/items", response_model=CostItem)
async def create_cost_item(item: CostItemCreate, db = Depends(get_db)):
    """Create a new cost item."""
    # Check duplicate code
    db.execute("SELECT id FROM cost_items WHERE code = %s", (item.code,))
    existing = db.fetchone()
    
    if existing:
        raise HTTPException(status_code=400, detail=f"Item with code {item.code} already exists")
    
    item_id = str(uuid_lib.uuid4())
    query = """
        INSERT INTO cost_items (id, code, name, unit, category, description)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING *
    """
    
    db.execute(query, (
        item_id,
        item.code,
        item.name,
        item.unit,
        item.category,
        item.description
    ))
    
    result = db.fetchone()
    if not result:
        raise HTTPException(status_code=500, detail="Failed to create item")
    
    return result

# --- Cost Prices ---

@router.get("/items/{item_id}/prices", response_model=List[CostPrice])
async def list_item_prices(item_id: UUID, db = Depends(get_db)):
    """List all prices for a specific cost item."""
    db.execute(
        "SELECT * FROM cost_prices WHERE item_id = %s ORDER BY valid_from DESC",
        (str(item_id),)
    )
    return db.fetchall()

@router.post("/prices", response_model=CostPrice)
async def add_price(price: CostPriceCreate, db = Depends(get_db)):
    """Add a new price for a cost item."""
    price_id = str(uuid_lib.uuid4())
    
    query = """
        INSERT INTO cost_prices (id, item_id, price, currency, valid_from, valid_to, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING *
    """
    
    db.execute(query, (
        price_id,
        str(price.item_id),
        price.price,
        price.currency,
        price.valid_from,
        price.valid_to,
        price.source
    ))
    
    result = db.fetchone()
    return result

# --- Daika Compositions ---

@router.get("/daika/{parent_id}", response_model=List[DaikaComposition])
async def get_daika_structure(parent_id: UUID, db = Depends(get_db)):
    """Get daika composition structure for a parent item."""
    query = """
        SELECT 
            dc.*,
            json_build_object(
                'id', ci.id,
                'code', ci.code,
                'name', ci.name,
                'unit', ci.unit,
                'category', ci.category,
                'description', ci.description,
                'created_at', ci.created_at,
                'updated_at', ci.updated_at
            ) as child_item
        FROM daika_compositions dc
        LEFT JOIN cost_items ci ON ci.id = dc.child_item_id
        WHERE dc.parent_item_id = %s
    """
    
    db.execute(query, (str(parent_id),))
    results = db.fetchall()
    
    # Parse child_item JSON
    for row in results:
        if row.get('child_item'):
            row['child_item'] = json.loads(row['child_item']) if isinstance(row['child_item'], str) else row['child_item']
    
    return results

@router.post("/daika", response_model=DaikaComposition)
async def add_daika_component(comp: DaikaCompositionCreate, db = Depends(get_db)):
    """Add a new daika composition component."""
    comp_id = str(uuid_lib.uuid4())
    
    query = """
        INSERT INTO daika_compositions (id, parent_item_id, child_item_id, quantity, formula, note)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING *
    """
    
    db.execute(query, (
        comp_id,
        str(comp.parent_item_id),
        str(comp.child_item_id),
        comp.quantity,
        comp.formula,
        comp.note
    ))
    
    result = db.fetchone()
    return result
