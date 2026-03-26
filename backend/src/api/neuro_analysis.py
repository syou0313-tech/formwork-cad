from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
import logging
from src.agents.orchestrator import orchestrator

logger = logging.getLogger(__name__)

router = APIRouter()

class AnalysisRequest(BaseModel):
    project_id: str = Field(..., description="Project ID")
    instructions: Optional[str] = Field("Analyze all visible elements.", description="Instructions for the AI")
    # In a real scenario, we would accept file upload or base64 image here.
    # For mock/prototype, we'll use an internal dummy image.

class AnalysisResponse(BaseModel):
    task_id: str
    status: str
    message: str
    result: Optional[Dict[str, Any]] = None

@router.post("/calculate", response_model=AnalysisResponse)
async def trigger_analysis(request: AnalysisRequest):
    """
    Trigger the Neuro-Symbolic Calculation Pipeline.
    """
    try:
        logger.info(f"API: Received analysis request for {request.project_id}")
        
        from ..services.gemini_service import GeminiService, DEFAULT_SYSTEM_PROMPT, DEFAULT_USER_PROMPT
        from ..config import settings
        import os
        import glob
        
        # 1. 画像検索 (プロトタイプ: upload/processed/ 内の最新ファイルを使用)
        processed_dir = os.path.join(settings.UPLOAD_DIR, "processed")
        list_of_files = glob.glob(f"{processed_dir}/*.png") + glob.glob(f"{processed_dir}/*.jpg")
        
        gemini = GeminiService()
        result_data = None
        mode = "mock"
        
        if not list_of_files or not gemini.enabled:
            # 画像がない or APIキーなし -> Mock
            result_data = [
                {"type": "COL", "name": "C1 (Mock)", "box": [0.1, 0.1, 0.08, 0.08]},
                {"type": "GIR", "name": "G1 (Mock)", "box": [0.2, 0.2, 0.3, 0.05]}
            ]
            message = "Returned mock data (No image or API Key)."
        else:
             # 最新画像を使用
            latest_file = max(list_of_files, key=os.path.getctime)
            mode = "gemini"
            
            with open(latest_file, "rb") as f:
                image_data = f.read()
                
            user_prompt = DEFAULT_USER_PROMPT
            if request.instructions:
                user_prompt += f"\n\n【追加指示】\n{request.instructions}"
                
            gemini_res = await gemini.analyze_with_prompt(
                image_data=image_data,
                system_prompt=DEFAULT_SYSTEM_PROMPT,
                user_prompt=user_prompt
            )
            
            if gemini_res.get("success"):
                result_data = gemini_res
                message = f"Analysis success using {os.path.basename(latest_file)}"
            else:
                # Gemini Error -> Fallback to error info
                message = f"Gemini Error: {gemini_res.get('error')}"
                result_data = {"error": gemini_res.get("error")}
                mode = "error"

        return AnalysisResponse(
            task_id="task-id-placeholder",
            status="COMPLETED" if mode != "error" else "FAILED",
            message=message,
            result={
                "base_data": result_data,
                "mode": mode
            }
        )

    except Exception as e:
        logger.error(f"API Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
