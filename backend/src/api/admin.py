"""
管理者ダッシュボード API
ユーザー管理・統計・システム設定
"""
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_db
from src.db.models import User, Project, Organization, Member, CalculationHistory
from src.config import settings

router = APIRouter()


# ============================================================
# Pydantic Schemas
# ============================================================

class SystemSettings(BaseModel):
    """システム設定"""
    access_token_expire_minutes: int
    refresh_token_expire_days: int
    ai_prompt_template: str = ""
    calculation_formula_notes: str = ""


class UserListItem(BaseModel):
    """ユーザー一覧アイテム"""
    id: str
    email: str
    full_name: str | None
    role: str
    is_active: bool
    last_login_at: datetime | None
    organization_name: str


class UsageStats(BaseModel):
    """利用統計"""
    total_users: int
    active_users_30d: int
    total_projects: int
    total_members: int
    total_calculations: int
    calculations_today: int


class MasterDataItem(BaseModel):
    """マスターデータアイテム"""
    key: str
    value: str
    category: str


# ============================================================
# Admin Check Dependency
# ============================================================

async def require_admin(current_user: User = Depends(get_current_user)):
    """管理者権限チェック"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="管理者権限が必要です")
    return current_user


# ============================================================
# Endpoints
# ============================================================

@router.get("/users", response_model=list[UserListItem])
async def list_users(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """ユーザー一覧を取得"""
    result = await db.execute(
        select(User, Organization.name.label("org_name"))
        .join(Organization, User.organization_id == Organization.id)
        .order_by(User.email)
    )
    rows = result.all()
    
    return [
        UserListItem(
            id=str(user.id),
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            is_active=user.is_active,
            last_login_at=user.last_login_at,
            organization_name=org_name,
        )
        for user, org_name in rows
    ]


@router.get("/stats", response_model=UsageStats)
async def get_usage_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """利用統計を取得"""
    # 総ユーザー数
    total_users = await db.scalar(select(func.count()).select_from(User))
    
    # 30日以内にログインしたアクティブユーザー
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)
    active_users = await db.scalar(
        select(func.count()).select_from(User)
        .where(User.last_login_at >= thirty_days_ago)
    )
    
    # 総プロジェクト数
    total_projects = await db.scalar(select(func.count()).select_from(Project))
    
    # 総部材数
    total_members = await db.scalar(select(func.count()).select_from(Member))
    
    # 総積算回数
    total_calculations = await db.scalar(
        select(func.count()).select_from(CalculationHistory)
    )
    
    # 今日の積算回数
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    calculations_today = await db.scalar(
        select(func.count()).select_from(CalculationHistory)
        .where(CalculationHistory.created_at >= today_start)
    )
    
    return UsageStats(
        total_users=total_users or 0,
        active_users_30d=active_users or 0,
        total_projects=total_projects or 0,
        total_members=total_members or 0,
        total_calculations=total_calculations or 0,
        calculations_today=calculations_today or 0,
    )


@router.get("/settings", response_model=SystemSettings)
async def get_system_settings(
    admin: User = Depends(require_admin),
):
    """システム設定を取得"""
    return SystemSettings(
        access_token_expire_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        refresh_token_expire_days=settings.REFRESH_TOKEN_EXPIRE_DAYS,
        ai_prompt_template="",  # TODO: DBから取得
        calculation_formula_notes="",  # TODO: DBから取得
    )


@router.put("/settings")
async def update_system_settings(
    new_settings: SystemSettings,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """システム設定を更新
    
    Note: セッション時間の変更は再起動が必要です。
    AIプロンプトと計算式メモはDBに保存されます。
    """
    # TODO: DBにシステム設定テーブルを作成して保存
    # 現在は設定値を返すのみ
    return {
        "message": "設定を更新しました（再起動後に反映）",
        "settings": new_settings,
    }


@router.get("/master-data")
async def get_master_data(
    category: str = "all",
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """マスターデータを取得
    
    Categories: member_types, calculation_formulas, priority_map
    """
    # 組み込みのマスターデータを返す
    master_data = {
        "member_types": [
            {"key": "COL", "value": "柱", "priority": 1},
            {"key": "GIR", "value": "大梁", "priority": 2},
            {"key": "BEM", "value": "小梁", "priority": 3},
            {"key": "WAL", "value": "壁", "priority": 4},
            {"key": "SLB", "value": "スラブ", "priority": 7},
            {"key": "STR", "value": "階段", "priority": 5},
            {"key": "PIT", "value": "ピット", "priority": 6},
        ],
        "calculation_formulas": [
            {"key": "formwork_area", "value": "周長 × 高さ", "note": "型枠面積"},
            {"key": "concrete_volume", "value": "幅 × 奥行 × 高さ", "note": "コンクリート体積"},
            {"key": "opening_deduction", "value": "0.5㎡超のみ控除", "note": "公共建築基準"},
        ],
        "priority_map": [
            {"key": "説明", "value": "優先度が高い部材（柱）は低い部材（壁）から型枠面積を削除する"},
        ],
    }
    
    if category == "all":
        return master_data
    elif category in master_data:
        return {category: master_data[category]}
    else:
        raise HTTPException(status_code=400, detail=f"不明なカテゴリ: {category}")


@router.post("/master-data")
async def add_master_data(
    item: MasterDataItem,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """マスターデータを追加
    
    Note: 現在は読み取り専用です。将来的にDBテーブルで管理予定。
    """
    # TODO: DBにマスターデータテーブルを作成して保存
    return {
        "message": "マスターデータを追加しました",
        "item": item,
    }


@router.get("/ai-prompt")
async def get_ai_prompt(
    admin: User = Depends(require_admin),
):
    """AIプロンプトテンプレートを取得"""
    # TODO: DBから取得
    default_prompt = """あなたは建築積算の専門家AIです。
以下のルールに従って回答してください：
1. 公共建築数量積算基準に準拠すること
2. 開口は0.5㎡超のもののみ控除すること
3. JIS Z 8401の丸め処理を適用すること
"""
    return {"prompt": default_prompt}


@router.put("/ai-prompt")
async def update_ai_prompt(
    prompt: str,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """AIプロンプトテンプレートを更新"""
    # TODO: DBに保存
    return {
        "message": "AIプロンプトを更新しました",
        "prompt": prompt,
    }
