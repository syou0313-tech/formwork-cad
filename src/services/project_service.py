"""
プロジェクト管理サービス

プロジェクト（工事案件）に関するビジネスロジックを実装
"""
from sqlalchemy.orm import Session
from fastapi import HTTPException, status
from typing import List
from src.db.models import Project
from src.schemas.project import ProjectCreate, ProjectUpdate


def get_projects(
    db: Session,
    skip: int = 0,
    limit: int = 100
) -> List[Project]:
    """
    プロジェクト一覧を取得
    
    Args:
        db: データベースセッション
        skip: スキップする件数（ページネーション用）
        limit: 取得する最大件数
        
    Returns:
        プロジェクトのリスト
    """
    return db.query(Project).offset(skip).limit(limit).all()


def get_project_by_id(db: Session, project_id: int) -> Project:
    """
    IDを指定してプロジェクトを取得
    
    Args:
        db: データベースセッション
        project_id: プロジェクトID
        
    Returns:
        プロジェクト
        
    Raises:
        HTTPException: プロジェクトが見つからない場合（404）
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with id {project_id} not found"
        )
    return project


def create_project(db: Session, project_data: ProjectCreate) -> Project:
    """
    新規プロジェクトを作成
    
    Args:
        db: データベースセッション
        project_data: プロジェクト作成データ
        
    Returns:
        作成されたプロジェクト
    """
    # Pydanticモデルから辞書に変換
    project_dict = project_data.model_dump()
    
    # SQLAlchemyモデルのインスタンスを作成
    db_project = Project(**project_dict)
    
    # データベースに追加
    db.add(db_project)
    db.commit()
    db.refresh(db_project)
    
    return db_project


def update_project(
    db: Session,
    project_id: int,
    project_data: ProjectUpdate
) -> Project:
    """
    プロジェクト情報を更新
    
    Args:
        db: データベースセッション
        project_id: プロジェクトID
        project_data: 更新データ
        
    Returns:
        更新されたプロジェクト
        
    Raises:
        HTTPException: プロジェクトが見つからない場合（404）
    """
    # 既存のプロジェクトを取得
    db_project = get_project_by_id(db, project_id)
    
    # 更新データを辞書に変換（Noneでない値のみ）
    update_data = project_data.model_dump(exclude_unset=True)
    
    # プロジェクトの属性を更新
    for key, value in update_data.items():
        setattr(db_project, key, value)
    
    # データベースに保存
    db.commit()
    db.refresh(db_project)
    
    return db_project


def delete_project(db: Session, project_id: int) -> None:
    """
    プロジェクトを削除
    
    Args:
        db: データベースセッション
        project_id: プロジェクトID
        
    Raises:
        HTTPException: プロジェクトが見つからない場合（404）
    """
    # 既存のプロジェクトを取得
    db_project = get_project_by_id(db, project_id)
    
    # データベースから削除
    db.delete(db_project)
    db.commit()


def get_project_count(db: Session) -> int:
    """
    プロジェクトの総数を取得
    
    Args:
        db: データベースセッション
        
    Returns:
        プロジェクトの総数
    """
    return db.query(Project).count()
