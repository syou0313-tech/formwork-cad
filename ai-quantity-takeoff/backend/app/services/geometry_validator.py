"""
幾何学的矛盾検出サービス

PostGISを使用して構造的な矛盾を検出し、
AIの認識結果を検証する。

Neuro-Symbolic AI積算システムの核心部分。
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from typing import List
from app.schemas.validation_schemas import Contradiction

class GeometryValidator:
    """幾何学的矛盾検出サービス"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def detect_contradictions(
        self, 
        project_id: str
    ) -> List[Contradiction]:
        """
        全ての幾何学的矛盾を検出
        """
        print(f"🔍 [VALIDATION] プロジェクト {project_id} の検証開始")
        
        contradictions = []
        
        # 0. 不正ジオメトリ検出（最優先）
        invalid_geoms = await self._detect_invalid_geometries(project_id)
        contradictions.extend(invalid_geoms)
        print(f"   不正ジオメトリ: {len(invalid_geoms)}件")

        # 1. 浮遊壁検出
        floating_walls = await self._detect_floating_walls(project_id)
        contradictions.extend(floating_walls)
        print(f"   浮遊壁: {len(floating_walls)}件")
        
        # 2. 浮遊梁検出
        floating_beams = await self._detect_floating_beams(project_id)
        contradictions.extend(floating_beams)
        print(f"   浮遊梁: {len(floating_beams)}件")
        
        # 3. 重複部材検出
        overlapping = await self._detect_overlapping_members(project_id)
        contradictions.extend(overlapping)
        print(f"   重複部材: {len(overlapping)}件")
        
        # 4. 面積異常検出
        anomalies = await self._detect_area_anomalies(project_id)
        contradictions.extend(anomalies)
        print(f"   面積異常: {len(anomalies)}件")
        
        print(f"🎯 [VALIDATION] 合計 {len(contradictions)}件の矛盾を検出")
        
        return contradictions

    async def _detect_invalid_geometries(
        self,
        project_id: str
    ) -> List[Contradiction]:
        """
        不正なジオメトリ（自己交差など）を検出
        """
        invalid_list = []
        
        # 全テーブルをチェック
        tables = ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs']
        # type_map はContradictionのtype生成に使う（将来的な拡張用）
        
        for table in tables:
            query = text(f"""
                SELECT id, ST_AsText(geometry) as geom_text, ST_IsValidReason(geometry) as reason
                FROM {table}
                WHERE project_id = :project_id
                  AND NOT ST_IsValid(geometry)
            """)
            
            result = await self.db.execute(query, {"project_id": project_id})
            rows = result.fetchall()
            
            for row in rows:
                invalid_list.append(
                    Contradiction(
                        type=f"invalid_geometry_{table}",
                        element_id=str(row.id),
                        message=f"不正なジオメトリです: {row.reason}",
                        severity="high",
                        geometry=row.geom_text,
                        suggestion="ジオメトリを修正してください（ST_MakeValid等の適用）。"
                    )
                )
        
        return invalid_list
    
    async def _detect_floating_walls(
        self, 
        project_id: str
    ) -> List[Contradiction]:
        """
        浮遊壁を検出（柱と接続していない壁）
        """
        query = text("""
            SELECT w.id, ST_AsText(w.geometry) as geom_text
            FROM spatial_walls w
            WHERE w.project_id = :project_id
              AND NOT EXISTS (
                  SELECT 1 FROM spatial_columns c
                  WHERE c.project_id = :project_id
                    AND (
                        ST_Touches(w.geometry, c.geometry)
                        OR ST_Intersects(w.geometry, c.geometry)
                    )
              )
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        floating_walls = result.fetchall()
        
        return [
            Contradiction(
                type="floating_wall",
                element_id=str(wall.id),
                message="壁が柱と接続していません。構造的に不正です。",
                severity="high",
                geometry=wall.geom_text,
                suggestion="壁の端点に柱を追加するか、壁を削除してください。"
            )
            for wall in floating_walls
        ]
    
    async def _detect_floating_beams(
        self, 
        project_id: str
    ) -> List[Contradiction]:
        """
        浮遊梁を検出（柱と接続していない梁）
        """
        query = text("""
            SELECT b.id, ST_AsText(b.geometry) as geom_text
            FROM spatial_beams b
            WHERE b.project_id = :project_id
              AND NOT EXISTS (
                  SELECT 1 FROM spatial_columns c
                  WHERE c.project_id = :project_id
                    AND ST_Intersects(b.geometry, c.geometry)
              )
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        floating_beams = result.fetchall()
        
        return [
            Contradiction(
                type="floating_beam",
                element_id=str(beam.id),
                message="梁が柱と接続していません。構造的に不正です。",
                severity="high",
                geometry=beam.geom_text,
                suggestion="梁の両端に柱を追加するか、梁を削除してください。"
            )
            for beam in floating_beams
        ]
    
    async def _detect_overlapping_members(
        self, 
        project_id: str
    ) -> List[Contradiction]:
        """
        重複部材を検出
        """
        # 壁の重複検出
        query = text("""
            SELECT w1.id, ST_AsText(w1.geometry) as geom_text
            FROM spatial_walls w1
            JOIN spatial_walls w2 ON w1.project_id = w2.project_id
            WHERE w1.project_id = :project_id
              AND w1.id < w2.id
              AND ST_Equals(w1.geometry, w2.geometry)
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        overlapping = result.fetchall()
        
        return [
            Contradiction(
                type="overlapping_members",
                element_id=str(member.id),
                message="同じ位置に複数の部材が存在します。重複認識の可能性があります。",
                severity="medium",
                geometry=member.geom_text,
                suggestion="重複している部材を削除してください。"
            )
            for member in overlapping
        ]
    
    async def _detect_area_anomalies(
        self, 
        project_id: str
    ) -> List[Contradiction]:
        """
        面積異常を検出
        """
        # 異常に大きい壁
        query = text("""
            SELECT w.id, ST_AsText(w.geometry) as geom_text, 
                   ST_Area(w.geometry) as area
            FROM spatial_walls w
            WHERE w.project_id = :project_id
              AND ST_Area(w.geometry) > 100
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        large_walls = result.fetchall()
        
        anomalies = []
        for wall in large_walls:
            anomalies.append(
                Contradiction(
                    type="area_anomaly",
                    element_id=str(wall.id),
                    message=f"壁の面積が異常に大きいです（{wall.area:.2f}㎡）。",
                    severity="medium",
                    geometry=wall.geom_text,
                    suggestion="部材の範囲を確認し、必要に応じて分割してください。"
                )
            )
        
        # 異常に小さい壁
        query = text("""
            SELECT w.id, ST_AsText(w.geometry) as geom_text, 
                   ST_Area(w.geometry) as area
            FROM spatial_walls w
            WHERE w.project_id = :project_id
              AND ST_Area(w.geometry) < 0.1
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        small_walls = result.fetchall()
        
        for wall in small_walls:
            anomalies.append(
                Contradiction(
                    type="area_anomaly",
                    element_id=str(wall.id),
                    message=f"壁の面積が異常に小さいです（{wall.area:.2f}㎡）。",
                    severity="low",
                    geometry=wall.geom_text,
                    suggestion="誤認識の可能性があります。部材を削除するか、範囲を修正してください。"
                )
            )
        
        return anomalies

    async def _detect_invalid_geometries(
        self,
        project_id: str
    ) -> List[Contradiction]:
        """
        不正なジオメトリ（自己交差など）を検出
        """
        invalid_list = []
        
        # 全テーブルをチェック
        tables = ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs']
        
        for table in tables:
            query = text(f"""
                SELECT id, ST_AsText(geometry) as geom_text, ST_IsValidReason(geometry) as reason
                FROM {table}
                WHERE project_id = :project_id
                  AND NOT ST_IsValid(geometry)
            """)
            
            result = await self.db.execute(query, {"project_id": project_id})
            rows = result.fetchall()
            
            for row in rows:
                invalid_list.append(
                    Contradiction(
                        type="invalid_geometry",
                        element_id=f"{table}:{row.id}",
                        message=f"不正なジオメトリです: {row.reason}",
                        severity="high",
                        geometry=row.geom_text,
                        suggestion="ジオメトリを修正してください（ST_MakeValid等の適用）。"
                    )
                )
        
        return invalid_list
