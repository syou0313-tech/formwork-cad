import logging
import json
from typing import Dict, Any, Optional

from .state import AgentState
from ..services.gemini_service import GeminiService
from ..services.master_data_service import MasterDataService
from ..prompts.legend import SYSTEM_PROMPT_LEGEND

logger = logging.getLogger(__name__)

class LegendAgent:
    """
    凡例・部材表読み取りエージェント
    
    役割:
    1. 図面中の「部材リスト（柱表・梁表）」を探す
    2. 部材ごとの定数（サイズ）を抽出する
    3. MasterDataServiceに正解データを登録する
    """

    def __init__(self):
        self.gemini = GeminiService()

    async def run(self, state: AgentState) -> Dict[str, Any]:
        logger.info("LegendAgent: Scanning for Member Schedule...")
        
        image_path = state.get("image_path")
        if not image_path:
            logger.error("No image path provided.")
            return {}

        project_id = state.get("project_id", "GLOBAL")

        # 1. Geminiに凡例読み取りを依頼
        try:
            # Async call
            response_text = await self.gemini.call_vision_model_direct(
                image_path=image_path,
                prompt=SYSTEM_PROMPT_LEGEND
            )
            
            # 2. JSONパース
            # レスポンスからJSONブロックを探す
            result_json = self._extract_json(response_text)
            
            if not result_json:
                logger.warning("LegendAgent: No valid JSON found in response.")
                return {"legend_data": {}}

            logger.info(f"LegendAgent: Extracted {len(result_json)} definitions.")
            
            # 3. MasterDataServiceに登録 (The Box Filler)
            MasterDataService.update_definitions(result_json, scope=str(project_id))
            
            return {
                "legend_data": result_json,
                "master_data_updated": True
            }

        except Exception as e:
            logger.error(f"LegendAgent Error: {e}")
            return {"error": str(e)}

    def _extract_json(self, text: str) -> Optional[Dict]:
        """Markdown code block or raw json extraction"""
        if not text: return None
        try:
            # Clean generic markdown wrapper
            cleaned = text.strip()
            if "```json" in cleaned:
                cleaned = cleaned.split("```json")[1].split("```")[0]
            elif "```" in cleaned:
                 cleaned = cleaned.split("```")[1].split("```")[0]
            
            return json.loads(cleaned)
        except json.JSONDecodeError:
            return None
