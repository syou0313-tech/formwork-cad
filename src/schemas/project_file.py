"""
プロジェクトファイルスキーマ

プロジェクト添付ファイル（PDF等）のPydanticモデル
"""
from pydantic import BaseModel
from datetime import datetime
from typing import Optional


class ProjectFileBase(BaseModel):
    filename: str
    original_filename: str
    file_type: str
    file_size: int
    extracted_text: Optional[str] = None
    category: Optional[str] = "その他"


class ProjectFileCreate(ProjectFileBase):
    pass


class ProjectFileResponse(ProjectFileBase):
    id: int
    project_id: int
    created_at: datetime
    
    class Config:
        from_attributes = True
