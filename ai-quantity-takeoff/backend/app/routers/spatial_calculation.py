from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, text
from app.db.database import get_db
from pydantic import BaseModel
from typing import Dict, Any

router = APIRouter()

class DifferenceRequest(BaseModel):
    target: Dict[str, Any]  # GeoJSON (対象)
    tool: Dict[str, Any]    # GeoJSON (引く形)

@router.post("/calculate/difference")
async def calculate_difference(
    req: DifferenceRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    PostGISを使用して2つのGeoJSONジオメトリの差分を計算する。
    Args:
        target: 切り抜かれる対象 (GeoJSON)
        tool: 切り抜く型 (GeoJSON)
    Returns:
        result: 計算結果 (GeoJSON)
    """
    try:
        # GeoJSON -> Geometry変換 -> ST_Difference -> GeoJSON変換
        # ST_GeomFromGeoJSON はSRID指定がないと0になるため、ST_SetSRIDで4326(WGS84)または3857(WebMercator)を指定する必要があるが、
        # ここでは座標系が一致している前提で計算し、結果をそのまま返す。
        # 典型的にはFabric.jsから来る座標はCartesian(平面)なので、幾何計算としてはSRID 0でも問題ない場合が多いが、
        # PostGISの関数によってはSRIDの一致を求める。
        
        # NOTE: ST_Force2D でZ座標を持たないように強制する（Fabric.jsは2D）
        
        query = select(
            func.ST_AsGeoJSON(
                func.ST_Difference(
                    func.ST_Force2D(func.ST_GeomFromGeoJSON(str(req.target))),
                    func.ST_Force2D(func.ST_GeomFromGeoJSON(str(req.tool)))
                )
            )
        )
        
        result = await db.execute(query)
        geojson_str = result.scalar()
        
        if not geojson_str:
            return {"result": None}
            
        import json
        return {"result": json.loads(geojson_str)}

    except Exception as e:
        print(f"Error in spatial calculation: {e}")
        raise HTTPException(status_code=500, detail=str(e))
