"""
プロジェクト関連のPydanticスキーマ

リクエスト/レスポンスのバリデーションとシリアライゼーション
"""
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional
from datetime import date, datetime


class ProjectBase(BaseModel):
    """プロジェクトの基本スキーマ"""
    name: str = Field(..., min_length=1, max_length=200, description="プロジェクト名")
    client_name: Optional[str] = Field(None, max_length=200, description="発注者名")
    location: Optional[str] = Field(None, max_length=300, description="工事場所")
    start_date: Optional[date] = Field(None, description="工期開始日")
    end_date: Optional[date] = Field(None, description="工期終了日")
    manager: Optional[str] = Field(None, max_length=100, description="担当者名")
    description: Optional[str] = Field(None, description="備考")


class ProjectCreate(ProjectBase):
    """プロジェクト作成リクエストスキーマ"""
    pass


class ProjectUpdate(BaseModel):
    """プロジェクト更新リクエストスキーマ"""
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    client_name: Optional[str] = Field(None, max_length=200)
    location: Optional[str] = Field(None, max_length=300)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    manager: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = None


class ProjectResponse(ProjectBase):
    """プロジェクトレスポンススキーマ"""
    id: int
    created_at: datetime
    updated_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


class ProjectListResponse(BaseModel):
    """プロジェクト一覧レスポンススキーマ"""
    projects: list[ProjectResponse]
    total: int
