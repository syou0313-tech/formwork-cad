"""
PDFサービス

PDFファイルの保存、テキスト抽出、データベース登録を行う
"""
import os
import uuid
import shutil
import pdfplumber
from pathlib import Path
from fastapi import UploadFile, HTTPException
from sqlalchemy.orm import Session
from src.db.models import ProjectFile
from src.schemas.project_file import ProjectFileCreate


UPLOAD_DIR = Path("uploads")


def save_uploaded_file(file: UploadFile, project_id: int) -> dict:
    """
    アップロードされたファイルを保存する
    
    Args:
        file: アップロードファイル
        project_id: プロジェクトID
        
    Returns:
        保存されたファイルの情報（パス、サイズなど）
    """
    # プロジェクトごとのディレクトリを作成
    project_dir = UPLOAD_DIR / "projects" / str(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    
    # ユニークなファイル名を生成
    file_ext = Path(file.filename).suffix
    unique_filename = f"{uuid.uuid4()}{file_ext}"
    file_path = project_dir / unique_filename
    
    # ファイルを保存
    try:
        with file_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not save file: {str(e)}")
        
    return {
        "filename": unique_filename,
        "original_filename": file.filename,
        "file_path": str(file_path),
        "file_size": file_path.stat().st_size,
        "file_type": file.content_type or "application/pdf"
    }


def extract_text_from_pdf(file_path: str) -> str:
    """
    PDFファイルからテキストを抽出する
    
    Args:
        file_path: PDFファイルのパス
        
    Returns:
        抽出されたテキスト
    """
    text = ""
    try:
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
    except Exception as e:
        print(f"Error extracting text from PDF: {e}")
        return ""
        
    return text


def create_project_file(
    db: Session, 
    project_id: int, 
    file_info: dict, 
    extracted_text: str = None,
    category: str = "その他"
) -> ProjectFile:
    """
    プロジェクトファイル情報をデータベースに登録
    
    Args:
        db: データベースセッション
        project_id: プロジェクトID
        file_info: ファイル情報
        extracted_text: 抽出されたテキスト
        category: ファイルカテゴリ
        
    Returns:
        作成されたProjectFileモデル
    """
    db_file = ProjectFile(
        project_id=project_id,
        filename=file_info["filename"],
        original_filename=file_info["original_filename"],
        file_path=file_info["file_path"],
        file_type=file_info["file_type"],
        file_size=file_info["file_size"],
        extracted_text=extracted_text,
        category=category
    )
    
    db.add(db_file)
    db.commit()
    db.refresh(db_file)
    
    return db_file


def get_project_files(db: Session, project_id: int):
    """プロジェクトのファイル一覧を取得"""
    return db.query(ProjectFile).filter(ProjectFile.project_id == project_id).all()


def get_file_by_id(db: Session, file_id: int) -> ProjectFile:
    """IDでファイルを取得"""
    return db.query(ProjectFile).filter(ProjectFile.id == file_id).first()


def extract_project_info_from_text(text: str) -> dict:
    """
    PDFテキストからプロジェクト情報を抽出
    
    Args:
        text: PDFから抽出されたテキスト
        
    Returns:
        抽出されたプロジェクト情報の辞書
    """
    import re
    
    info = {}
    
    # プロジェクト名の抽出（「（仮称）〜工事」パターン）
    project_patterns = [
        r'（仮称）[^\n]+?(?:新築|増築|改築|建設|工事)',
        r'工事名[：:]\s*([^\n]+)',
        r'件名[：:]\s*([^\n]+)',
    ]
    
    for pattern in project_patterns:
        match = re.search(pattern, text)
        if match:
            info['name'] = match.group(0) if '（仮称）' in pattern else match.group(1)
            break
    
    # 場所の抽出
    location_patterns = [
        r'所在地[：:]\s*([^\n]+)',
        r'建設地[：:]\s*([^\n]+)',
        r'工事場所[：:]\s*([^\n]+)',
    ]
    
    for pattern in location_patterns:
        match = re.search(pattern, text)
        if match:
            location = match.group(1).strip()
            # 余分な情報を削除
            location = re.sub(r'\s*\(.*?\)', '', location)  # 括弧内を削除
            info['location'] = location
            break
    
    # 顧客名の抽出
    client_patterns = [
        r'建築主[：:]\s*([^\n]+)',
        r'発注者[：:]\s*([^\n]+)',
        r'施主[：:]\s*([^\n]+)',
    ]
    
    for pattern in client_patterns:
        match = re.search(pattern, text)
        if match:
            info['client_name'] = match.group(1).strip()
            break
    
    # 日付の抽出（YYYY年MM月DD日、YYYY/MM/DD、YYYY-MM-DDなど）
    date_patterns = [
        r'(\d{4})年(\d{1,2})月(\d{1,2})日',
        r'(\d{4})/(\d{1,2})/(\d{1,2})',
        r'(\d{4})-(\d{1,2})-(\d{1,2})',
    ]
    
    for pattern in date_patterns:
        matches = re.findall(pattern, text)
        if matches:
            # 最初に見つかった日付を使用
            year, month, day = matches[0]
            info['start_date'] = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
            break
    
    return info
