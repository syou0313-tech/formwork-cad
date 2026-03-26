from typing import List, Dict, Any
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from src.domain.geometry.interface import IGemoryRepository

class PostgresGeometryGateway(IGemoryRepository):
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_deducted_geometry(self, project_id: UUID, floor: str, target_type: str) -> List[Dict[str, Any]]:
        """
        PostGISを使用して減算（Difference）計算を実行する。
        """
        
        # 1. ターゲットと障害物の定義
        target_table = ""
        obstacle_tables = []
        
        if target_type == "slab":
            target_table = "spatial_slabs"
            obstacle_tables = ["spatial_columns", "spatial_walls"] # スラブから柱と壁を引く
        elif target_type == "wall":
            target_table = "spatial_walls"
            obstacle_tables = ["spatial_columns", "spatial_beams"] # 壁から柱と梁を引く
        else:
            raise ValueError(f"Unsupported target_type: {target_type}")

        # 2. 障害物（Obstacles）のUNIONクエリ構築
        # 全ての障害物を結合して一つの巨大なポリゴン（MultiPolygon）にする
        obstacle_subqueries = []
        for obs_table in obstacle_tables:
            obstacle_subqueries.append(f"""
                SELECT geometry 
                FROM {obs_table} 
                WHERE project_id = :project_id AND floor = :floor
            """)
        
        obstacle_union_query = " UNION ALL ".join(obstacle_subqueries)
        
        # 3. メインクエリ構築 (ST_Difference)
        # COALESCE(ST_Union(...), 'GEOMETRYCOLLECTION EMPTY') Handles case where no obstacles exist
        sql = f"""
        WITH obstacles AS (
            SELECT ST_Union(geometry) as geom
            FROM ({obstacle_union_query}) as obs
        ),
        targets AS (
            SELECT id, member_name, geometry
            FROM {target_table}
            WHERE project_id = :project_id AND floor = :floor
        )
        SELECT 
            t.id,
            t.member_name,
            -- 減算処理: Target - Obstacles
            -- 障害物がない場合は元の形状を返す
            ST_AsGeoJSON(
                CASE 
                    WHEN o.geom IS NULL THEN t.geometry
                    ELSE ST_Difference(t.geometry, o.geom)
                END
            ) as geojson,
            -- 面積計算 (m2)
            ST_Area(
                CASE 
                    WHEN o.geom IS NULL THEN t.geometry
                    ELSE ST_Difference(t.geometry, o.geom)
                END,
                true -- use spheroid for accurate area
            ) as net_area_m2
        FROM targets t
        CROSS JOIN obstacles o;
        """

        result = await self.session.execute(
            text(sql), 
            {"project_id": project_id, "floor": floor}
        )
        
        rows = result.fetchall()
        
        features = []
        for row in rows:
            features.append({
                "type": "Feature",
                "id": str(row.id),
                "geometry": row.geojson, # Already JSON string? Need to check if driver parses it or String
                "properties": {
                    "id": str(row.id),
                    "name": row.member_name,
                    "net_area": row.net_area_m2,
                    "target_type": target_type
                }
            })
            
        return features
