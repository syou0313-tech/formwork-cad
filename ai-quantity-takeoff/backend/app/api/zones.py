"""
打設区画APIエンドポイント

EXP.J線による空間分割と区画別積算のAPIを提供
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.database import get_db
from app.services.zone_splitter import ZoneSplitter
from app.services.zone_calculator import ZoneCalculator
from typing import List, Dict

router = APIRouter()

class BoundaryLine(BaseModel):
    """境界線モデル"""
    x1: float
    y1: float
    x2: float
    y2: float
    zone_a: str = "A区画"
    zone_b: str = "B区画"

@router.post("/zones/split/{project_id}")
async def split_by_boundary(
    project_id: str,
    boundary: BoundaryLine,
    db: AsyncSession = Depends(get_db)
):
    """
    境界線で部材を分割
    
    Args:
        project_id: プロジェクトID
        boundary: 境界線情報
        
    Returns:
        分割結果
    """
    try:
        splitter = ZoneSplitter(db)
        result = await splitter.split_members_by_boundary(
            project_id, 
            boundary.dict()
        )
        
        return result
        
    except Exception as e:
        print(f"❌ Error splitting zones: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/zones/quantities/{project_id}")
async def get_zone_quantities(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    区画別数量を取得
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        区画別の型枠数量
    """
    try:
        calculator = ZoneCalculator(db)
        result = await calculator.calculate_zone_quantities(project_id)
        
        return result
        
    except Exception as e:
        print(f"❌ Error calculating zone quantities: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/zones/{project_id}")
async def get_zones(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの全区画を取得
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        区画IDのリスト
    """
    try:
        splitter = ZoneSplitter(db)
        zones = await splitter.get_zones(project_id)
        
        return {"zones": zones}
        
    except Exception as e:
        print(f"❌ Error fetching zones: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/zones/{project_id}")
async def clear_zones(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの全区画をクリア
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        クリア結果
    """
    try:
        from sqlalchemy import text
        
        # 全部材のzone_idをNULLに設定
        tables = ['project_walls', 'project_columns', 'project_beams', 'project_slabs']
        
        for table in tables:
            query = text(f"""
                UPDATE {table}
                SET zone_id = NULL
                WHERE project_id = :project_id
            """)
            
            await db.execute(query, {"project_id": project_id})
        
        await db.commit()
        
        return {"message": "区画をクリアしました"}
        
    except Exception as e:
        print(f"❌ Error clearing zones: {e}")
        raise HTTPException(status_code=500, detail=str(e))
