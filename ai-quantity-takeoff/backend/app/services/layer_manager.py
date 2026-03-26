"""
Layer Management Service
Manages AI Candidate Layers (L1) and Confirmed Layers (L2)
"""

from typing import List, Dict, Any, Optional, Literal
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, and_, or_

from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab


# Element type to model mapping
ELEMENT_TYPE_MAP = {
    "column": SpatialColumn,
    "beam": SpatialBeam,
    "wall": SpatialWall,
    "slab": SpatialSlab,
}


class LayerManager:
    """Layer Management Service"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def promote_to_confirmed(
        self,
        element_id: int,
        element_type: Literal["column", "beam", "wall", "slab"]
    ) -> Dict[str, Any]:
        """
        Promote AI candidate (L1) to confirmed layer (L2)
        """
        model_class = ELEMENT_TYPE_MAP.get(element_type)
        if not model_class:
            raise ValueError(f"Invalid element_type: {element_type}")
        
        # Get element
        query = select(model_class).where(model_class.id == element_id)
        result = await self.db.execute(query)
        element = result.scalar_one_or_none()
        
        if not element:
            raise ValueError(f"{element_type} with id {element_id} not found")
        
        # Promote L1 -> L2
        if element.layer == "L1_AI":
            element.layer = "L2_CONFIRMED"
            element.status = "confirmed"
            await self.db.commit()
            await self.db.refresh(element)
        
        return self._element_to_dict(element)
    
    async def bulk_promote(
        self,
        element_ids: List[int],
        element_type: Literal["column", "beam", "wall", "slab"]
    ) -> Dict[str, Any]:
        """
        Bulk promote multiple elements from L1 to L2
        """
        model_class = ELEMENT_TYPE_MAP.get(element_type)
        if not model_class:
            raise ValueError(f"Invalid element_type: {element_type}")
        
        # Bulk update
        stmt = (
            update(model_class)
            .where(
                and_(
                    model_class.id.in_(element_ids),
                    model_class.layer == "L1_AI"
                )
            )
            .values(
                layer="L2_CONFIRMED",
                status="confirmed"
            )
        )
        
        result = await self.db.execute(stmt)
        updated_count = result.rowcount
        
        await self.db.commit()
        
        return {
            "updated_count": updated_count,
            "element_type": element_type,
            "element_ids": element_ids
        }
    
    async def get_elements_by_layer(
        self,
        project_id: UUID,
        layer: Literal["L1_AI", "L2_CONFIRMED"],
        element_type: Optional[Literal["column", "beam", "wall", "slab"]] = None
    ) -> Dict[str, List[Dict]]:
        """
        Get elements by layer
        """
        result = {}
        
        # Determine element types to query
        types_to_query = [element_type] if element_type else ELEMENT_TYPE_MAP.keys()
        
        for etype in types_to_query:
            model_class = ELEMENT_TYPE_MAP[etype]
            query = select(model_class).where(
                and_(
                    model_class.project_id == project_id,
                    model_class.layer == layer
                )
            )
            
            executed = await self.db.execute(query)
            elements = executed.scalars().all()
            
            result[etype] = [self._element_to_dict(e) for e in elements]
        
        return result
    
    async def filter_elements(
        self,
        project_id: UUID,
        filters: Dict[str, Any]
    ) -> Dict[str, List[Dict]]:
        """
        Filter elements based on criteria
        """
        element_type = filters.get("element_type")
        layer = filters.get("layer")
        status = filters.get("status")
        min_confidence = filters.get("min_confidence")
        
        result = {}
        
        # Determine element types to query
        types_to_query = [element_type] if element_type else ELEMENT_TYPE_MAP.keys()
        
        for etype in types_to_query:
            model_class = ELEMENT_TYPE_MAP[etype]
            
            # Build query
            query = select(model_class).where(model_class.project_id == project_id)
            
            # Apply filters
            if layer:
                query = query.where(model_class.layer == layer)
            if status:
                query = query.where(model_class.status == status)
            if min_confidence is not None:
                query = query.where(model_class.confidence >= min_confidence)
            
            executed = await self.db.execute(query)
            elements = executed.scalars().all()
            result[etype] = [self._element_to_dict(e) for e in elements]
        
        return result
    
    async def update_element_attributes(
        self,
        element_id: int,
        element_type: Literal["column", "beam", "wall", "slab"],
        updates: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Update element attributes
        """
        model_class = ELEMENT_TYPE_MAP.get(element_type)
        if not model_class:
            raise ValueError(f"Invalid element_type: {element_type}")
        
        query = select(model_class).where(model_class.id == element_id)
        executed = await self.db.execute(query)
        element = executed.scalar_one_or_none()
        
        if not element:
            raise ValueError(f"{element_type} with id {element_id} not found")
        
        # Apply only allowed fields
        allowed_fields = self._get_allowed_update_fields(element_type)
        for key, value in updates.items():
            if key in allowed_fields and hasattr(element, key):
                setattr(element, key, value)
        
        # Set edited flag
        element.edited_by_user = True
        
        await self.db.commit()
        await self.db.refresh(element)
        
        return self._element_to_dict(element)
    
    def _element_to_dict(self, element: Any) -> Dict[str, Any]:
        """Convert element object to dictionary"""
        return {
            "id": element.id,
            "project_id": str(element.project_id),
            "layer": element.layer,
            "status": element.status,
            "confidence": element.confidence,
            "edited_by_user": element.edited_by_user,
            "created_at": element.created_at.isoformat() if element.created_at else None,
            "updated_at": element.updated_at.isoformat() if element.updated_at else None,
        }
    
    def _get_allowed_update_fields(self, element_type: str) -> List[str]:
        """Get allowed update fields per element type"""
        common_fields = ["layer", "status", "confidence"]
        
        type_specific_fields = {
            "column": ["width_mm", "depth_mm", "height_mm", "column_type_name"],
            "beam": ["width_mm", "height_mm", "length_mm", "beam_type_name"],
            "wall": ["thickness_mm", "height_mm", "wall_type_name"],
            "slab": ["thickness_mm", "slab_type_name"],
        }
        
        return common_fields + type_specific_fields.get(element_type, [])
