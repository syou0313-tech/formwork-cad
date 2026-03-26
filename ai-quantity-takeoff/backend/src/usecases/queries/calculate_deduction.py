from uuid import UUID
from typing import List, Dict, Any
from src.domain.geometry.interface import IGemoryRepository

class CalculateDeductionUseCase:
    def __init__(self, repository: IGemoryRepository):
        self.repository = repository

    async def execute(self, project_id: UUID, floor: str, target_type: str) -> List[Dict[str, Any]]:
        # 将来的なバリデーションやキャッシュ制御はここに入る
        return await self.repository.get_deducted_geometry(project_id, floor, target_type)
