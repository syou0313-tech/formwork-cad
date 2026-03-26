from fastapi import APIRouter
from src.services.master_data_service import MasterDataService

router = APIRouter()

@router.get("/master-data")
def get_master_data():
    """マスターデータを取得"""
    return MasterDataService.get_all_definitions()
