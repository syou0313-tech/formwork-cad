"""
施工条件マスターAPI
"""
from fastapi import APIRouter, HTTPException
from typing import Dict, List

router = APIRouter()

# 施工条件マスターデータ
CONSTRUCTION_CONDITIONS = {
    "working_hours": [
        {"id": 1, "value": "日中のみ (8:00-17:00)", "code": "day_only"},
        {"id": 2, "value": "夜間可 (8:00-22:00)", "code": "night_ok"},
        {"id": 3, "value": "24時間", "code": "24h"}
    ],
    "lifting_equipment": [
        {"id": 1, "value": "タワークレーン", "code": "tower_crane"},
        {"id": 2, "value": "移動式クレーン", "code": "mobile_crane"},
        {"id": 3, "value": "人力揚重", "code": "manual"}
    ],
    "site_constraints": [
        {"id": 1, "value": "制限なし", "code": "none"},
        {"id": 2, "value": "騒音制限あり", "code": "noise"},
        {"id": 3, "value": "振動制限あり", "code": "vibration"},
        {"id": 4, "value": "両方制限あり", "code": "both"}
    ]
}

@router.get("/")
async def get_construction_condition_masters() -> Dict:
    """施工条件マスター取得"""
    return CONSTRUCTION_CONDITIONS

@router.get("/working-hours")
async def get_working_hours() -> List[Dict]:
    """作業可能時間マスター取得"""
    return CONSTRUCTION_CONDITIONS["working_hours"]

@router.get("/lifting-equipment")
async def get_lifting_equipment() -> List[Dict]:
    """揚重設備マスター取得"""
    return CONSTRUCTION_CONDITIONS["lifting_equipment"]

@router.get("/site-constraints")
async def get_site_constraints() -> List[Dict]:
    """近隣条件マスター取得"""
    return CONSTRUCTION_CONDITIONS["site_constraints"]
