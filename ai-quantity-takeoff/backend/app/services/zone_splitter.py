"""
打設区画分割サービス

PostGISのST_Split関数を使用して、境界線で部材を物理的に分割し、
区画IDを自動付与する。

Neuro-Symbolic AI積算システムの一部として、
幾何学的真理（PostGIS）を使用した確実な空間分割を実現。
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from shapely.geometry import LineString, Point
from shapely import wkt
from typing import Dict, List
import uuid

class ZoneSplitter:
    """打設区画分割サービス"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.tables = ['project_walls', 'project_columns', 'project_beams', 'project_slabs']
    
    async def split_members_by_boundary(
        self, 
        project_id: str, 
        boundary: Dict
    ) -> Dict:
        """
        境界線で全部材を分割
        
        Args:
            project_id: プロジェクトID
            boundary: 境界線情報 {x1, y1, x2, y2, zone_a, zone_b}
        
        Returns:
            分割結果
        """
        print(f"🔪 [ZONE SPLIT] プロジェクト {project_id} の部材を分割開始")
        
        # 境界線をLineStringに変換
        line = LineString([
            (boundary['x1'], boundary['y1']),
            (boundary['x2'], boundary['y2'])
        ])
        
        stats = {
            "zone_a": boundary['zone_a'],
            "zone_b": boundary['zone_b'],
            "split_counts": {}
        }
        
        # 各部材テーブルを処理
        for table in self.tables:
            count = await self._split_table(table, project_id, line, boundary)
            stats["split_counts"][table] = count
            print(f"   ✅ {table}: {count}件の部材を分割")
        
        print(f"🎯 [ZONE SPLIT] 分割完了")
        
        return {
            "message": "部材の分割が完了しました",
            "stats": stats
        }
    
    async def _split_table(
        self, 
        table: str, 
        project_id: str, 
        line: LineString,
        boundary: Dict
    ) -> int:
        """
        テーブル内の部材を分割
        
        Args:
            table: テーブル名
            project_id: プロジェクトID
            line: 境界線（LineString）
            boundary: 境界線情報
        
        Returns:
            分割した部材の数
        """
        
        # 全ての部材を取得
        query = text(f"""
            SELECT id, geometry, layer, status, 
                   width, depth, height, thickness
            FROM {table}
            WHERE project_id = :project_id
              AND zone_id IS NULL  -- まだ分割されていない部材のみ
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        members = result.fetchall()
        
        split_count = 0
        
        for member in members:
            try:
                # ST_Splitで分割（PostGISの幾何学的真理）
                split_query = text("""
                    SELECT (ST_Dump(
                        ST_Split(
                            :geometry::geometry, 
                            ST_Buffer(:boundary::geometry, 0.01)
                        )
                    )).geom AS split_geom
                """)
                
                split_result = await self.db.execute(split_query, {
                    "geometry": member.geometry,
                    "boundary": line.wkt
                })
                
                split_geoms = split_result.fetchall()
                
                # 分割されなかった場合（境界線と交差しない）
                if len(split_geoms) <= 1:
                    # 境界線のどちら側にあるか判定
                    zone_id = self._determine_zone(member.geometry, line, boundary)
                    
                    # zone_idを更新
                    update_query = text(f"""
                        UPDATE {table}
                        SET zone_id = :zone_id
                        WHERE id = :id
                    """)
                    
                    await self.db.execute(update_query, {
                        "zone_id": zone_id,
                        "id": member.id
                    })
                    continue
                
                # 分割された各ポリゴンに区画IDを付与
                for i, geom_row in enumerate(split_geoms):
                    # 重心を計算して区画を判定
                    zone_id = self._determine_zone_from_geom(
                        geom_row.split_geom, 
                        line, 
                        boundary
                    )
                    
                    # 新しい部材として挿入
                    insert_query = text(f"""
                        INSERT INTO {table} (
                            id, project_id, geometry, zone_id, 
                            layer, status, width, depth, height, thickness
                        ) VALUES (
                            :id, :project_id, :geometry, :zone_id,
                            :layer, :status, :width, :depth, :height, :thickness
                        )
                    """)
                    
                    await self.db.execute(insert_query, {
                        "id": str(uuid.uuid4()),
                        "project_id": project_id,
                        "geometry": geom_row.split_geom,
                        "zone_id": zone_id,
                        "layer": member.layer,
                        "status": member.status,
                        "width": member.width,
                        "depth": member.depth,
                        "height": member.height,
                        "thickness": member.thickness
                    })
                
                # 元の部材を削除
                delete_query = text(f"DELETE FROM {table} WHERE id = :id")
                await self.db.execute(delete_query, {"id": member.id})
                
                split_count += len(split_geoms)
                
            except Exception as e:
                print(f"⚠️  部材 {member.id} の分割エラー: {e}")
                # エラーが発生しても処理を続行
                continue
        
        await self.db.commit()
        
        return split_count
    
    def _determine_zone(
        self, 
        geometry_wkb, 
        line: LineString, 
        boundary: Dict
    ) -> str:
        """
        部材がどちらの区画に属するか判定
        
        Args:
            geometry_wkb: 部材のジオメトリ（WKB形式）
            line: 境界線
            boundary: 境界線情報
        
        Returns:
            区画ID
        """
        try:
            # WKBからShapelyジオメトリに変換
            geom = wkt.loads(str(geometry_wkb))
            
            # 重心を取得
            centroid = geom.centroid
            
            # 境界線からの相対位置を判定
            # 左側ならzone_a、右側ならzone_b
            cross_product = (
                (line.coords[1][0] - line.coords[0][0]) * (centroid.y - line.coords[0][1]) -
                (line.coords[1][1] - line.coords[0][1]) * (centroid.x - line.coords[0][0])
            )
            
            return boundary['zone_a'] if cross_product > 0 else boundary['zone_b']
            
        except Exception as e:
            print(f"⚠️  区画判定エラー: {e}")
            return boundary['zone_a']  # デフォルトはzone_a
    
    def _determine_zone_from_geom(
        self, 
        geometry_wkb, 
        line: LineString, 
        boundary: Dict
    ) -> str:
        """
        分割後のジオメトリから区画を判定
        
        Args:
            geometry_wkb: 分割後のジオメトリ（WKB形式）
            line: 境界線
            boundary: 境界線情報
        
        Returns:
            区画ID
        """
        return self._determine_zone(geometry_wkb, line, boundary)
    
    async def get_zones(self, project_id: str) -> List[str]:
        """
        プロジェクトの全区画IDを取得
        
        Args:
            project_id: プロジェクトID
        
        Returns:
            区画IDのリスト
        """
        query = text("""
            SELECT DISTINCT zone_id
            FROM project_walls
            WHERE project_id = :project_id
              AND zone_id IS NOT NULL
            
            UNION
            
            SELECT DISTINCT zone_id
            FROM project_columns
            WHERE project_id = :project_id
              AND zone_id IS NOT NULL
            
            UNION
            
            SELECT DISTINCT zone_id
            FROM project_beams
            WHERE project_id = :project_id
              AND zone_id IS NOT NULL
            
            UNION
            
            SELECT DISTINCT zone_id
            FROM project_slabs
            WHERE project_id = :project_id
              AND zone_id IS NOT NULL
            
            ORDER BY zone_id
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        zones = result.fetchall()
        
        return [z[0] for z in zones]
