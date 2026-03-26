"""
プロジェクト管理API

プロジェクト（工事案件）のCRUD操作を提供するAPIエンドポイント
"""
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from src.db.database import get_db
from src.schemas.project import ProjectCreate, ProjectUpdate, ProjectResponse, ProjectListResponse
from src.services import project_service


# APIルーターの作成
router = APIRouter()


@router.get("/", response_model=ProjectListResponse)
def get_projects(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    """
    プロジェクト一覧を取得
    
    Args:
        skip: スキップする件数（デフォルト: 0）
        limit: 取得する最大件数（デフォルト: 100）
        db: データベースセッション
        
    Returns:
        プロジェクトの一覧と総数
    """
    projects = project_service.get_projects(db, skip=skip, limit=limit)
    total = project_service.get_project_count(db)
    
    return ProjectListResponse(
        projects=projects,
        total=total
    )


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    プロジェクト詳細を取得
    
    Args:
        project_id: プロジェクトID
        db: データベースセッション
        
    Returns:
        プロジェクト詳細
        
    Raises:
        HTTPException: プロジェクトが見つからない場合（404）
    """
    return project_service.get_project_by_id(db, project_id)


@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    project: ProjectCreate,
    db: Session = Depends(get_db)
):
    """
    新規プロジェクトを作成
    
    Args:
        project: プロジェクト作成データ
        db: データベースセッション
        
    Returns:
        作成されたプロジェクト
    """
    return project_service.create_project(db, project)


@router.put("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: int,
    project: ProjectUpdate,
    db: Session = Depends(get_db)
):
    """
    プロジェクト情報を更新
    
    Args:
        project_id: プロジェクトID
        project: 更新データ
        db: データベースセッション
        
    Returns:
        更新されたプロジェクト
        
    Raises:
        HTTPException: プロジェクトが見つからない場合（404）
    """
    return project_service.update_project(db, project_id, project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    プロジェクトを削除
    
    Args:
        project_id: プロジェクトID
        db: データベースセッション
        
    Raises:
        HTTPException: プロジェクトが見つからない場合（404）
    """
    project_service.delete_project(db, project_id)
    return None
