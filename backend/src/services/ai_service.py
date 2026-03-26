import google.generativeai as genai
from google.generativeai.types import HarmCategory, HarmBlockThreshold
import os
import logging
from typing import Optional, List, Any

logger = logging.getLogger(__name__)

class GeminiService:
    """
    Service to interact with Google Gemini API.
    Handles configuration, content generation, and error management.
    """
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")
        self.is_mock = False
        
        if not self.api_key:
            logger.warning("GOOGLE_API_KEY is not set. Switching to MOCK MODE.")
            self.is_mock = True
        else:
            genai.configure(api_key=self.api_key)
            self.model_name = "gemini-1.5-pro"
            self.model = genai.GenerativeModel(self.model_name)
        
        # Safety settings (kept for reference)
        self.safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
        }

    async def generate_content(
        self, 
        prompt: str, 
        images: Optional[List[Any]] = None,
        json_schema: Optional[Any] = None
    ) -> str:
        """
        Generate content from Gemini. Returns mock data if API key is missing.
        """
        if self.is_mock:
            logger.info("MOCK MODE: Returning dummy response.")
            
            logger.info(f"MOCK PROMPT: {prompt[:100]}...")
            
            # Simple heuristic to determine which agent is calling
            if "Python" in prompt:
                # Return Engineer Python Script
                return """```python
import json

# Trivial Mock for Robustness
result = {
    "concrete_volume": 12.5, 
    "formwork_area": 120.0,
    "deducted_area": 5.5,
    "notes": "Mock Calculation Result"
}

print(json.dumps(result))
```"""
            else:
                # Return Visual Analyst JSON (Default)
                return """
                {
                  "meta": { "detected_grid_system": ["X1", "X2", "Y1", "Y2"] },
                  "elements": [
                    { "type": "COLUMN", "label": "C1", "bbox_2d": [0.0, 0.0, 10.0, 10.0] },
                    { "type": "WALL", "label": "W1", "bbox_2d": [0.0, 0.0, 50.0, 50.0] },
                    { "type": "OPENING", "label": "AW1", "bbox_2d": [1.0, 1.0, 2.0, 2.0] }
                  ],
                  "warnings": []
                }
                """

        try:
            inputs = [prompt]
            if images:
                inputs.extend(images)

            generation_config = genai.types.GenerationConfig(
                temperature=0.0,
            )
            
            if json_schema:
                 generation_config.response_mime_type = "application/json"

            logger.info(f"Sending request to Gemini ({self.model_name})...")
            
            response = await self.model.generate_content_async(
                inputs,
                safety_settings=self.safety_settings,
                generation_config=generation_config
            )
            
            return response.text

        except Exception as e:
            logger.error(f"Gemini API Error: {str(e)}")
            raise

# Singleton instance
gemini_service = GeminiService()
