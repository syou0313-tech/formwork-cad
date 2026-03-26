"""
ページネーション対応スキーマ
"""
from pydantic import BaseModel, Field
from typing import List, Generic, TypeVar, Optional

T = TypeVar('T')


class PaginationParams(BaseModel):
    """ページネーションパラメータ"""
    page: int = Field(default=1, ge=1, description="ページ番号 (1から開始)")
    page_size: int = Field(default=20, ge=1, le=100, description="1ページあたりの件数")
    
    @property
    def offset(self) -> int:
        """オフセット計算"""
        return (self.page - 1) * self.page_size


class PaginatedResponse(BaseModel, Generic[T]):
    """ページネーション対応レスポンス"""
    items: List[T] = Field(..., description="データリスト")
    total: int = Field(..., description="総件数")
    page: int = Field(..., description="現在のページ")
    page_size: int = Field(..., description="1ページあたりの件数")
    total_pages: int = Field(..., description="総ページ数")
    has_next: bool = Field(..., description="次のページがあるか")
    has_prev: bool = Field(..., description="前のページがあるか")
    
    class Config:
        json_schema_extra = {
            "example": {
                "items": [],
                "total": 100,
                "page": 1,
                "page_size": 20,
                "total_pages": 5,
                "has_next": True,
                "has_prev": False
            }
        }


def create_paginated_response(
    items: List[T],
    total: int,
    page: int,
    page_size: int
) -> PaginatedResponse[T]:
    """ページネーションレスポンスを作成"""
    total_pages = (total + page_size - 1) // page_size
    
    return PaginatedResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_prev=page > 1
    )
