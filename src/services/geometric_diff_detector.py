"""
幾何学的差分検出サービス
PostGISを使用して、設計ベクターとAI推論結果の差分を検出
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from typing import Dict, List, Optional
from uuid import UUID
import json


class GeometricDiffDetector:
    """PostGISを用いた幾何学的差分検出"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def detect_differences(
        self, 
        drawing_id: str, 
        tolerance_mm: float = 10.0
    ) -> Dict:
        """
        設計ベクター vs AI推論結果の差分を検出
        
        Args:
            drawing_id: 図面ID
            tolerance_mm: 許容誤差（mm単位）
        
        Returns:
            {
                "missing": [...],  # AI未検出（設計にあるがAIにない）
                "extra": [...],    # AI過検出（AIにあるが設計にない）
                "misaligned": [...], # 形状不一致
                "matched": [...],  # 一致
                "statistics": {...}  # 統計情報
            }
        """
        try:
            # 1. AI未検出（設計にあるがAIにない）を検出
            missing = await self._detect_missing(drawing_id, tolerance_mm)
            
            # 2. AI過検出（AIにあるが設計にない）を検出
            extra = await self._detect_extra(drawing_id, tolerance_mm)
            
            # 3. 形状不一致（位置は近いが形状が異なる）を検出
            misaligned = await self._detect_misaligned(drawing_id, tolerance_mm)
            
            # 4. 一致（許容誤差内で一致）を検出
            matched = await self._detect_matched(drawing_id, tolerance_mm)
            
            # 統計情報
            statistics = {
                "total_design_vectors": len(missing) + len(misaligned) + len(matched),
                "total_ai_predictions": len(extra) + len(misaligned) + len(matched),
                "missing_count": len(missing),
                "extra_count": len(extra),
                "misaligned_count": len(misaligned),
                "matched_count": len(matched),
                "accuracy_rate": (len(matched) / (len(missing) + len(misaligned) + len(matched)) * 100) if (len(missing) + len(misaligned) + len(matched)) > 0 else 0.0
            }
            
            return {
                "missing": missing,
                "extra": extra,
                "misaligned": misaligned,
                "matched": matched,
                "statistics": statistics
            }
        
        except Exception as e:
            print(f"❌ Error detecting differences: {e}")
            raise
    
    async def _detect_missing(
        self, 
        drawing_id: str, 
        tolerance_mm: float
    ) -> List[Dict]:
        """
        AI未検出（設計にあるがAIにない）を検出
        
        PostGIS ST_Difference を使用して、設計ベクターからAI推論結果を差し引く
        """
        query = text("""
            SELECT 
                dv.id,
                dv.layer_name,
                dv.vector_type,
                ST_AsGeoJSON(dv.geom) as geom_json,
                ST_AsGeoJSON(
                    ST_Difference(
                        ST_SnapToGrid(dv.geom, 1),
                        COALESCE(
                            ST_Union(ST_Buffer(ai.geom, :tolerance)),
                            'LINESTRING EMPTY'::geometry
                        )
                    )
                ) as diff_geom_json,
                ST_Length(dv.geom) as original_length,
                ST_Length(
                    ST_Difference(
                        ST_SnapToGrid(dv.geom, 1),
                        COALESCE(
                            ST_Union(ST_Buffer(ai.geom, :tolerance)),
                            'LINESTRING EMPTY'::geometry
                        )
                    )
                ) as diff_length
            FROM design_vectors dv
            LEFT JOIN (
                -- AI推論結果のダミーテーブル（実際のAI推論テーブルに置き換える）
                SELECT ST_GeomFromText('LINESTRING(0 0, 100 100)', 0) as geom
                WHERE FALSE
            ) ai ON ST_DWithin(dv.geom, ai.geom, :tolerance * 2)
            WHERE dv.drawing_id = :drawing_id
            AND ST_Length(
                ST_Difference(
                    ST_SnapToGrid(dv.geom, 1),
                    COALESCE(
                        ST_Union(ST_Buffer(ai.geom, :tolerance)),
                        'LINESTRING EMPTY'::geometry
                    )
                )
            ) > :tolerance
        """)
        
        result = await self.db.execute(query, {
            "drawing_id": drawing_id,
            "tolerance": tolerance_mm
        })
        
        rows = result.fetchall()
        
        missing = []
        for row in rows:
            missing.append({
                "id": str(row.id),
                "layer_name": row.layer_name,
                "vector_type": row.vector_type,
                "geometry": json.loads(row.geom_json) if row.geom_json else None,
                "diff_geometry": json.loads(row.diff_geom_json) if row.diff_geom_json else None,
                "original_length_mm": float(row.original_length) if row.original_length else 0.0,
                "diff_length_mm": float(row.diff_length) if row.diff_length else 0.0
            })
        
        return missing
    
    async def _detect_extra(
        self, 
        drawing_id: str, 
        tolerance_mm: float
    ) -> List[Dict]:
        """
        AI過検出（AIにあるが設計にない）を検出
        
        TODO: AI推論結果テーブルが実装されたら、設計ベクターとの差分を計算
        """
        # 現時点ではAI推論結果テーブルが未実装のため、空リストを返す
        return []
    
    async def _detect_misaligned(
        self, 
        drawing_id: str, 
        tolerance_mm: float
    ) -> List[Dict]:
        """
        形状不一致（位置は近いが形状が異なる）を検出
        
        ハウスドルフ距離を使用して形状の類似度を判定
        """
        query = text("""
            SELECT 
                dv.id,
                dv.layer_name,
                dv.vector_type,
                ST_AsGeoJSON(dv.geom) as geom_json,
                ST_HausdorffDistance(dv.geom, ai.geom) as hausdorff_distance
            FROM design_vectors dv
            INNER JOIN (
                -- AI推論結果のダミーテーブル（実際のAI推論テーブルに置き換える）
                SELECT ST_GeomFromText('LINESTRING(0 0, 100 100)', 0) as geom
                WHERE FALSE
            ) ai ON ST_DWithin(dv.geom, ai.geom, :tolerance * 2)
            WHERE dv.drawing_id = :drawing_id
            AND ST_HausdorffDistance(dv.geom, ai.geom) > :tolerance
            AND ST_HausdorffDistance(dv.geom, ai.geom) <= :tolerance * 3
        """)
        
        result = await self.db.execute(query, {
            "drawing_id": drawing_id,
            "tolerance": tolerance_mm
        })
        
        rows = result.fetchall()
        
        misaligned = []
        for row in rows:
            misaligned.append({
                "id": str(row.id),
                "layer_name": row.layer_name,
                "vector_type": row.vector_type,
                "geometry": json.loads(row.geom_json) if row.geom_json else None,
                "hausdorff_distance_mm": float(row.hausdorff_distance) if row.hausdorff_distance else 0.0
            })
        
        return misaligned
    
    async def _detect_matched(
        self, 
        drawing_id: str, 
        tolerance_mm: float
    ) -> List[Dict]:
        """
        一致（許容誤差内で一致）を検出
        
        ハウスドルフ距離が許容誤差以内のものを一致とみなす
        """
        query = text("""
            SELECT 
                dv.id,
                dv.layer_name,
                dv.vector_type,
                ST_AsGeoJSON(dv.geom) as geom_json,
                ST_HausdorffDistance(dv.geom, ai.geom) as hausdorff_distance
            FROM design_vectors dv
            INNER JOIN (
                -- AI推論結果のダミーテーブル（実際のAI推論テーブルに置き換える）
                SELECT ST_GeomFromText('LINESTRING(0 0, 100 100)', 0) as geom
                WHERE FALSE
            ) ai ON ST_DWithin(dv.geom, ai.geom, :tolerance * 2)
            WHERE dv.drawing_id = :drawing_id
            AND ST_HausdorffDistance(dv.geom, ai.geom) <= :tolerance
        """)
        
        result = await self.db.execute(query, {
            "drawing_id": drawing_id,
            "tolerance": tolerance_mm
        })
        
        rows = result.fetchall()
        
        matched = []
        for row in rows:
            matched.append({
                "id": str(row.id),
                "layer_name": row.layer_name,
                "vector_type": row.vector_type,
                "geometry": json.loads(row.geom_json) if row.geom_json else None,
                "hausdorff_distance_mm": float(row.hausdorff_distance) if row.hausdorff_distance else 0.0
            })
        
        return matched
    
    async def get_statistics(self, drawing_id: str) -> Dict:
        """
        図面の統計情報を取得
        
        Args:
            drawing_id: 図面ID
        
        Returns:
            統計情報
        """
        query = text("""
            SELECT 
                COUNT(*) as total_vectors,
                COUNT(DISTINCT layer_name) as layer_count,
                SUM(ST_Length(geom)) as total_length_mm,
                AVG(ST_Length(geom)) as avg_length_mm,
                MIN(ST_Length(geom)) as min_length_mm,
                MAX(ST_Length(geom)) as max_length_mm
            FROM design_vectors
            WHERE drawing_id = :drawing_id
        """)
        
        result = await self.db.execute(query, {"drawing_id": drawing_id})
        row = result.fetchone()
        
        if not row:
            return {
                "total_vectors": 0,
                "layer_count": 0,
                "total_length_mm": 0.0,
                "avg_length_mm": 0.0,
                "min_length_mm": 0.0,
                "max_length_mm": 0.0
            }
        
        return {
            "total_vectors": int(row.total_vectors) if row.total_vectors else 0,
            "layer_count": int(row.layer_count) if row.layer_count else 0,
            "total_length_mm": float(row.total_length_mm) if row.total_length_mm else 0.0,
            "avg_length_mm": float(row.avg_length_mm) if row.avg_length_mm else 0.0,
            "min_length_mm": float(row.min_length_mm) if row.min_length_mm else 0.0,
            "max_length_mm": float(row.max_length_mm) if row.max_length_mm else 0.0
        }
