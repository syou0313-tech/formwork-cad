"""
ファイル自動取り込みスクリプト

import_dataディレクトリ内のPDFファイルをスキャンし、
指定されたプロジェクトに自動的に取り込む。
ファイル名に基づいてカテゴリ（意匠図、構造図）を自動判定する。
"""
import os
import glob
import shutil
import uuid
from pathlib import Path
from sqlalchemy.orm import Session
from src.db.database import SessionLocal, engine, Base
from src.services import pdf_service
from src.db.models import ProjectFile

# Dockerコンテナ内のパス
IMPORT_DIR = Path("/app/import_data")
UPLOAD_DIR = Path("/app/uploads")

def get_category_from_filename(filename: str) -> str:
    """ファイル名からカテゴリを判定"""
    if "意匠" in filename:
        return "意匠図"
    elif "構造" in filename:
        return "構造図"
    elif "設備" in filename:
        return "設備図"
    elif "仕様書" in filename:
        return "仕様書"
    else:
        return "その他"

def import_files(project_id: int):
    """ファイルをインポート"""
    db = SessionLocal()
    
    try:
        # データベーススキーマの更新（簡易的なマイグレーション）
        # categoryカラムがない場合に備えて、一度テーブルを再作成する
        # 注意: 既存のデータは消えるが、開発環境なので許容する
        # 本番環境ではAlembicを使用すべき
        try:
            # カラムが存在するか確認するクエリを投げる
            db.execute("SELECT category FROM project_files LIMIT 1")
        except Exception:
            print("Updating database schema...")
            # テーブルを削除して再作成
            ProjectFile.__table__.drop(engine)
            ProjectFile.__table__.create(engine)
            print("Database schema updated.")

        print(f"Scanning {IMPORT_DIR}...")
        pdf_files = list(IMPORT_DIR.glob("*.pdf"))
        
        if not pdf_files:
            print("No PDF files found.")
            return

        print(f"Found {len(pdf_files)} PDF files.")
        
        for file_path in pdf_files:
            filename = file_path.name
            print(f"Processing {filename}...")
            
            # カテゴリ判定
            category = get_category_from_filename(filename)
            print(f"  Category: {category}")
            
            # ファイル情報の構築
            # pdf_service.save_uploaded_file は UploadFile を期待するが、
            # ここではローカルファイルを直接処理するため、ロジックを模倣する
            
            project_dir = UPLOAD_DIR / "projects" / str(project_id)
            project_dir.mkdir(parents=True, exist_ok=True)
            
            unique_filename = f"{uuid.uuid4()}{file_path.suffix}"
            dest_path = project_dir / unique_filename
            
            # ファイルをコピー
            shutil.copy2(file_path, dest_path)
            
            file_info = {
                "filename": unique_filename,
                "original_filename": filename,
                "file_path": str(dest_path),
                "file_size": dest_path.stat().st_size,
                "file_type": "application/pdf"
            }
            
            # テキスト抽出
            print("  Extracting text...")
            extracted_text = pdf_service.extract_text_from_pdf(str(dest_path))
            
            # DB登録
            print("  Saving to database...")
            pdf_service.create_project_file(
                db, 
                project_id, 
                file_info, 
                extracted_text,
                category
            )
            print("  Done.")
            
    except Exception as e:
        print(f"Error: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    # プロジェクトID 1（テスト用プロジェクト）に取り込む
    import_files(1)
