import os
import secrets
import shutil
from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from geoalchemy2 import WKTElement
from pydantic import BaseModel
from shapely.geometry import box
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_db
from src.api.members import MemberCreate, MemberResponse
from src.db.models import Floor, Member, User

from ..config import settings
from ..services.gemini_service import GeminiService
from ..services.image_service import ImageService

import logging
logger = logging.getLogger(__name__)

router = APIRouter()

_ALLOWED_EXTENSIONS = {".pdf"}


@router.post("/upload")
async def upload_and_analyze(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    """
    PDF図面をアップロードしてAI解析を実行する

    Current Logic:
    1. PDFを一時保存
    2. 画像に変換 (Page 1のみ対象とする: プロトタイプのため)
    3. Geminiで部材検知
    4. 結果をJSONで返却
    """
    # 拡張子チェック（パストラバーサル対策も兼ねる）
    original_name = file.filename or ""
    _, ext = os.path.splitext(original_name)
    if ext.lower() not in _ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="PDFファイルのみアップロード可能です")

    # ファイル名をランダム化してパストラバーサルを防ぐ
    safe_filename = secrets.token_hex(16) + ext.lower()

    # ファイル保存先の準備
    upload_dir = os.path.join(settings.UPLOAD_DIR, "temp")
    if not os.path.exists(upload_dir):
        os.makedirs(upload_dir, exist_ok=True)

    file_path = os.path.join(upload_dir, safe_filename)

    try:
        # PDFを保存
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 画像変換
        # output_dir は static 公開されるディレクトリの下にする
        processed_dir = os.path.join(settings.UPLOAD_DIR, "processed")
        image_paths = ImageService.convert_pdf_to_images(file_path, processed_dir)

        if not image_paths:
            raise HTTPException(status_code=400, detail="Failed to convert PDF to images")

        # 今はプロトタイプなので、1ページ目だけ解析する
        target_image = image_paths[0]

        # LangGraph Orchestrator (4-Agent Flow) Execution
        from ..agents.langgraph_orchestrator import LangGraphOrchestrator
        
        # Instantiate Orchestrator (Default scale)
        orchestrator = LangGraphOrchestrator(scale_mm_per_pixel=35.285)
        
        # Build Initial State
        initial_state = {
             "image_path": target_image,
             "execution_plan": [],
             "raw_extractions": [],
             "verified_members": [],
             "validation_flags": [],
             "final_output_json": {},
             "current_step_index": 0
        }
        
        # Run Workflow
        analysis_result = await orchestrator.run_workflow(initial_state)

        # URL生成 (例: /static/processed/filename.jpg)
        # settings.BackEND_HOSTなどは使わず、相対パスで返す
        image_filename = os.path.basename(target_image)
        image_url = f"/static/processed/{image_filename}"

        return {
            "status": "success",
            "filename": original_name,
            "page_count": len(image_paths),
            "analyzed_page": 1,
            "image_url": image_url,
            "ai_analysis": analysis_result
        }

    except Exception as e:
        logger.error(f"Analysis Error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        # 元のPDFは削除してもいいが、デバッグ用に残すか検討。
        # 今回は残すが、定期的な掃除が必要。(Phase 6 scope外)
        pass



# （旧 POST /confirm = 無認証の一括書込エンドポイントは 2026-06-11 監査で死蔵確認のため撤去）

