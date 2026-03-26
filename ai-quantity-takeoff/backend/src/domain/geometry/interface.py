from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional
from uuid import UUID

class IGemoryRepository(ABC):
    """
    幾何データアクセスのためのインターフェース (Port)
    """
    
    @abstractmethod
    async def get_deducted_geometry(self, project_id: UUID, floor: str, target_type: str) -> List[Dict[str, Any]]:
        """
        指定されたフロアとターゲットタイプ（例: slab）に対して、
        障害物（柱・壁など）を減算した「正味の形状 (Net Geometry)」を取得する。
        
        Args:
            project_id: プロジェクトID
            floor: 対象フロア (例: "2F")
            target_type: ターゲット部材のタイプ ("slab", "wall" 等)
            
        Returns:
            GeoJSON Feature List (geometry, properties including net_area)
        """
        pass
