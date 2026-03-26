"""
ファイル管理API

プロジェクトへのファイル添付、ダウンロード、削除機能を提供
"""
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from typing import List
from src.db.database import get_db
from src.services import pdf_service, project_service
from src.schemas.project_file import ProjectFileResponse


router = APIRouter()


@router.post("/projects/{project_id}/files", response_model=ProjectFileResponse, status_code=status.HTTP_201_CREATED)
async def upload_project_file(
    project_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    プロジェクトにPDFファイルをアップロード
    
    Args:
        project_id: プロジェクトID
        file: アップロードファイル（PDFのみ）
        db: データベースセッション
        
    Returns:
        作成されたファイル情報
    """
    # プロジェクトの存在確認
    project_service.get_project_by_id(db, project_id)
    
    # ファイルタイプチェック
    allowed_exts = ['.pdf', '.json']
    if not any(file.filename.lower().endswith(ext) for ext in allowed_exts):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF or JSON files are allowed"
        )
    
    # ファイル保存
    file_info = pdf_service.save_uploaded_file(file, project_id)
    
    # PDFテキスト抽出
    extracted_text = pdf_service.extract_text_from_pdf(file_info['file_path'])
    
    # データベースに登録
    db_file = pdf_service.create_project_file(
        db, project_id, file_info, extracted_text
    )
    
    return db_file


@router.get("/projects/{project_id}/files", response_model=List[ProjectFileResponse])
def get_project_files(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    プロジェクトの添付ファイル一覧を取得
    
    Args:
        project_id: プロジェクトID
        db: データベースセッション
        
    Returns:
        ファイル一覧
    """
    # プロジェクトの存在確認
    project_service.get_project_by_id(db, project_id)
    
    return pdf_service.get_project_files(db, project_id)


@router.get("/files/{file_id}", response_model=ProjectFileResponse)
def get_file(
    file_id: int,
    db: Session = Depends(get_db)
):
    """
    ファイル詳細を取得
    
    Args:
        file_id: ファイルID
        db: データベースセッション
        
    Returns:
        ファイル詳細
    """
    db_file = pdf_service.get_file_by_id(db, file_id)
    if not db_file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found"
        )
    return db_file


@router.get("/files/{file_id}/download")
def download_file(
    file_id: int,
    db: Session = Depends(get_db)
):
    """
    ファイルをダウンロード
    
    Args:
        file_id: ファイルID
        db: データベースセッション
        
    Returns:
        ファイルレスポンス
    """
    db_file = pdf_service.get_file_by_id(db, file_id)
    if not db_file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found"
        )
        
    return FileResponse(
        path=db_file.file_path,
        filename=db_file.original_filename,
        media_type=db_file.file_type
    )
