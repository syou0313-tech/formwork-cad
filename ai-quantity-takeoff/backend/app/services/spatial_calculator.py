"""
建築的ブール演算による高精度計算ロジック
PostGISの空間演算を使用した優先順位に基づく減算アルゴリズム
"""

from typing import List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from geoalchemy2.functions import ST_Union, ST_Difference, ST_Intersects, ST_SnapToGrid, ST_MakeValid, ST_Multi, ST_Perimeter, ST_Area, ST_Intersection
from geoalchemy2.elements import WKBElement

from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from app.core.constants import (
    GRID_TOLERANCE,
    OPENING_DEDUCTION_THRESHOLD,
    CONNECTION_DEDUCTION_THRESHOLD
)
from app.core.math_utils import is_greater_than, is_greater_than_or_equal


from uuid import UUID

class SpatialCalculator:
    """
    建築的ブール演算エンジン
    優先順位: 柱 > 梁 > 壁 > スラブ
    """
    
    # グリッドスナップの精度は constants.py から取得
    
    def __init__(self, session: AsyncSession):
        self.session = session
    
    async def calculate_net_geometries(self, project_id: str | UUID) -> dict:
        """
        プロジェクト内の全部材の正味ジオメトリを計算
        """
        # UUID型に統一
        if isinstance(project_id, str):
            project_id = UUID(project_id)

        # プロジェクト設定（MLIT基準）を読み込み
        from sqlalchemy import text
        settings_query = text("SELECT settings FROM projects WHERE id = :id")
        result = await self.session.execute(settings_query, {"id": project_id})
        row = result.fetchone()
        
        # デフォルト設定（MLIT基準）
        self.settings = {
            "mlit_enabled": True,
            "opening_deduction_threshold": OPENING_DEDUCTION_THRESHOLD,
            "connection_deduction_threshold": CONNECTION_DEDUCTION_THRESHOLD,
            "opening_small_deduction_threshold": 0.1,
            "hunch_method": "full"
        }
        
        if row and row[0]:
            self.settings.update(row[0])
            
        results = {
            "columns": 0,
            "beams": 0,
            "walls": 0,
            "slabs": 0
        }
        
        # 優先順位に従って計算
        results["columns"] = await self._calculate_columns(project_id)
        results["beams"] = await self._calculate_beams(project_id)
        results["walls"] = await self._calculate_walls(project_id)
        results["slabs"] = await self._calculate_slabs(project_id)
        
        # 計算完了後、統計情報を更新（クエリプランナーの最適化）
        # try:
        #     from app.services.maintenance import DatabaseMaintenanceService
        #     maintenance = DatabaseMaintenanceService(self.session)
        #     vacuum_results = await maintenance.vacuum_analyze_spatial_tables()
        #     results["maintenance"] = vacuum_results
        # except Exception as e:
        #     # メンテナンスエラーは致命的ではないため、ログのみ
        #     print(f"⚠️ Warning: VACUUM ANALYZE failed: {str(e)}")
        #     results["maintenance"] = {"error": str(e)}
        
        return results

    async def _calculate_columns(self, project_id: str) -> int:
        """柱の計算（優先順位1位：減算なし）"""
        stmt = select(SpatialColumn).where(SpatialColumn.project_id == project_id)
        result = await self.session.execute(stmt)
        columns = result.scalars().all()
        
        for col in columns:
            # 柱は最上位なので減算なし
            # 減算結果をMultiPolygonに変換（DBカラム型に合わせる）
            # _apply_topology_fixがST_Multiを適用するため、ここで直接変換は不要
            # ただし、元のgeometryがMultiPolygonでない場合に備えて、明示的に適用
            col.net_geometry = await self._apply_topology_fix(col.geometry)
            await self._calculate_column_quantities(col)
            self.session.add(col)
        
        return len(columns)

    async def _calculate_beams(self, project_id: str) -> int:
        """梁の計算（優先順位2位：柱で減算）"""
        stmt = select(SpatialBeam).where(SpatialBeam.project_id == project_id)
        result = await self.session.execute(stmt)
        beams = result.scalars().all()
        
        # 上位優先順位：柱
        higher_priority = [SpatialColumn]
        
        for beam in beams:
            beam.net_geometry = await self._subtract_higher_priority(
                beam.geometry, project_id, higher_priority
            )
            await self._calculate_beam_quantities(beam)
            self.session.add(beam)
            
        return len(beams)

    async def _calculate_walls(self, project_id: str) -> int:
        """壁の計算（優先順位3位：柱・梁で減算）"""
        stmt = select(SpatialWall).where(SpatialWall.project_id == project_id)
        result = await self.session.execute(stmt)
        walls = result.scalars().all()
        
        # 上位優先順位：柱、梁
        higher_priority = [SpatialColumn, SpatialBeam]
        
        for wall in walls:
            wall.net_geometry = await self._subtract_higher_priority(
                wall.geometry, project_id, higher_priority
            )
            await self._calculate_wall_quantities(wall)
            self.session.add(wall)
            
        return len(walls)

    async def _calculate_slabs(self, project_id: str) -> int:
        """スラブの計算（優先順位4位：柱・梁・壁で減算）"""
        stmt = select(SpatialSlab).where(SpatialSlab.project_id == project_id)
        result = await self.session.execute(stmt)
        slabs = result.scalars().all()
        
        # 上位優先順位：柱、梁、壁
        higher_priority = [SpatialColumn, SpatialBeam, SpatialWall]
        
        for slab in slabs:
            slab.net_geometry = await self._subtract_higher_priority(
                slab.geometry, project_id, higher_priority
            )
            await self._calculate_slab_quantities(slab)
            self.session.add(slab)
            
        return len(slabs)
    
    async def _subtract_higher_priority(
        self,
        target_geometry: WKBElement,
        project_id: str,
        higher_priority_models: List
    ) -> WKBElement:
        """
        一括集合差分アルゴリズム
        
        MLIT基準の閾値に基づく控除判定:
        - 部材接続部: 1.0m²以下は控除しない
        - 開口部: 0.5m²以下は控除しない
        """
        # MLIT基準の閾値を取得
        connection_threshold = float(
            self.settings.get(
                "connection_deduction_threshold", 
                CONNECTION_DEDUCTION_THRESHOLD
            )
        )
        
        # 全ての上位部材をスキャンしてマスクを作成
        mask_geometry = None
        
        for model in higher_priority_models:
            # 交差する部材を検索
            stmt = select(model.geometry).where(
                model.project_id == project_id
            ).where(
                ST_Intersects(model.geometry, target_geometry)
            )
            
            result = await self.session.execute(stmt)
            intersecting_geoms = result.scalars().all()
            
            # 各交差部材について、接続面積を計算し、閾値判定
            valid_geoms = []
            for geom in intersecting_geoms:
                # 接続面積を計算
                intersection_area_stmt = select(
                    ST_Area(ST_Intersection(geom, target_geometry))
                )
                area_result = await self.session.execute(intersection_area_stmt)
                intersection_area = area_result.scalar() or 0.0
                
                # MLIT基準: 1.0m²以下の接続部は控除しない
                if is_greater_than(intersection_area, connection_threshold):
                    valid_geoms.append(geom)
            
            if valid_geoms:
                # ST_Unionで全ての有効な交差部材を結合
                # PostGISのST_Unionは可変長引数に対応していない場合があるため、
                # 複数のジオメトリがある場合は反復的に結合する
                if len(valid_geoms) == 1:
                    final_union_expr = valid_geoms[0]
                else:
                    final_union_expr = valid_geoms[0]
                    for next_geom in valid_geoms[1:]:
                        final_union_expr = ST_Union(final_union_expr, next_geom)
                
                union_stmt = select(final_union_expr)
                union_result = await self.session.execute(union_stmt)
                model_mask = union_result.scalar()
                
                if mask_geometry is None:
                    mask_geometry = model_mask
                else:
                    union_stmt = select(ST_Union(mask_geometry, model_mask))
                    union_result = await self.session.execute(union_stmt)
                    mask_geometry = union_result.scalar()
        
        # マスクが存在する場合は減算、存在しない場合は元のジオメトリを返す
        if mask_geometry is not None:
            diff_stmt = select(ST_Difference(target_geometry, mask_geometry))
            diff_result = await self.session.execute(diff_stmt)
            net_geom = diff_result.scalar()
        else:
            net_geom = target_geometry
        
        # トポロジー整合性処理を適用
        return await self._apply_topology_fix(net_geom)
    
    async def _apply_topology_fix(self, geometry: WKBElement) -> WKBElement:
        """
        トポロジー整合性処理
        
        Args:
            geometry: 対象ジオメトリ
        
        Returns:
            修正後のジオメトリ（MULTIPOLYGON）
        """
        # 1. グリッドスナップ（1mm精度）
        # 2. MakeValid（自己交差などの修正）
        # 3. Multi化（常にMULTIPOLYGONとして扱う）
        stmt = select(
            ST_Multi(
                ST_MakeValid(
                    ST_SnapToGrid(geometry, GRID_TOLERANCE)
                )
            )
        )
        result = await self.session.execute(stmt)
        return result.scalar()
    
    async def _calculate_column_quantities(self, column: SpatialColumn) -> None:
        """
        柱の数量を計算
        """
        # 底面積を計算
        area_stmt = select(ST_Area(column.net_geometry))
        area_result = await self.session.execute(area_stmt)
        base_area_m2 = area_result.scalar() or 0.0
        
        # 体積 = 底面積 × 高さ
        height_m = column.height_mm / 1000.0
        column.gross_volume_m3 = base_area_m2 * height_m
        column.net_volume_m3 = column.gross_volume_m3  # 柱は減算なし
        
        # 型枠面積 = 周囲長 × 高さ
        perimeter_stmt = select(ST_Perimeter(column.net_geometry))
        perimeter_result = await self.session.execute(perimeter_stmt)
        perimeter_m = perimeter_result.scalar() or 0.0
        
        column.formwork_area_sqm = perimeter_m * height_m
    
    async def _calculate_beam_quantities(self, beam: SpatialBeam) -> None:
        """
        梁の数量を計算
        """
        # 底面積を計算
        area_stmt = select(ST_Area(beam.net_geometry))
        area_result = await self.session.execute(area_stmt)
        base_area_m2 = area_result.scalar() or 0.0
        
        # 体積 = 底面積 × 高さ
        height_m = beam.height_mm / 1000.0
        beam.gross_volume_m3 = base_area_m2 * height_m
        beam.net_volume_m3 = base_area_m2 * height_m
        
        # 型枠面積 = 周囲長 × 高さ
        perimeter_stmt = select(ST_Perimeter(beam.net_geometry))
        perimeter_result = await self.session.execute(perimeter_stmt)
        perimeter_m = perimeter_result.scalar() or 0.0
        
        beam.formwork_area_sqm = perimeter_m * height_m
    
    async def _calculate_wall_quantities(self, wall: SpatialWall) -> None:
        """
        壁の数量を計算
        """
        # 総面積を計算
        gross_area_stmt = select(ST_Area(wall.geometry))
        gross_area_result = await self.session.execute(gross_area_stmt)
        wall.gross_area_sqm = gross_area_result.scalar() or 0.0
        
        # 正味面積を計算
        net_area_stmt = select(ST_Area(wall.net_geometry))
        net_area_result = await self.session.execute(net_area_stmt)
        wall.net_area_sqm = net_area_result.scalar() or 0.0
        
        # 控除面積
        wall.deduction_area_sqm = wall.gross_area_sqm - wall.net_area_sqm
        
        # 体積 = 正味面積 × 厚さ
        thickness_m = wall.thickness_mm / 1000.0
        wall.gross_volume_m3 = wall.gross_area_sqm * thickness_m
        wall.net_volume_m3 = wall.net_area_sqm * thickness_m
        
        # 型枠面積 = 周囲長 × 高さ（開口部の小口も含む）
        perimeter_stmt = select(ST_Perimeter(wall.net_geometry))
        perimeter_result = await self.session.execute(perimeter_stmt)
        perimeter_m = perimeter_result.scalar() or 0.0
        
        height_m = wall.height_mm / 1000.0
        wall.formwork_area_sqm = perimeter_m * height_m
    
    async def _calculate_slab_quantities(self, slab: SpatialSlab) -> None:
        """
        スラブの数量を計算
        """
        # 総面積を計算
        gross_area_stmt = select(ST_Area(slab.geometry))
        gross_area_result = await self.session.execute(gross_area_stmt)
        slab.gross_area_sqm = gross_area_result.scalar() or 0.0
        
        # 正味面積を計算
        net_area_stmt = select(ST_Area(slab.net_geometry))
        net_area_result = await self.session.execute(net_area_stmt)
        slab.net_area_sqm = net_area_result.scalar() or 0.0
        
        # 控除面積
        slab.deduction_area_sqm = slab.gross_area_sqm - slab.net_area_sqm
        
        # 体積 = 正味面積 × 厚さ
        thickness_m = slab.thickness_mm / 1000.0
        slab.gross_volume_m3 = slab.gross_area_sqm * thickness_m
        slab.net_volume_m3 = slab.net_area_sqm * thickness_m
        
        
        # スラブの型枠は底面のみ（上面はコンクリート打設後に除去）
        slab.formwork_area_sqm = slab.net_area_sqm

