import logging
import json
from typing import Dict, Any, List, Optional
from src.services.ai_service import gemini_service
from src.prompts.visual_prompt import SYSTEM_PROMPT_VISUAL_ANALYST

logger = logging.getLogger(__name__)

class VisualSpatialAnalyst:
    """
    Agent responsible for extracting geometric data from architectural drawings.
    Uses Gemini 1.5 Pro Vision capabilities.
    """

    def __init__(self):
        self.system_prompt = SYSTEM_PROMPT_VISUAL_ANALYST

    async def analyze_drawing(self, image_data: Any, context: Optional[str] = None) -> Dict[str, Any]:
        """
        Analyzes a drawing image and returns structured geometric data.
        
        Args:
            image_data: Image bytes or PIL Image object.
            context: Optional context string (e.g., "This is a 2nd floor plan").
            
        Returns:
            Dict containing the JSON response from the AI.
        """
        prompt = f"{self.system_prompt}\n\n"
        
        if context:
            prompt += f"### Additional Context\n{context}\n\n"
            
        prompt += "Analyze the provided image and output the Geometric Manifest JSON."

        try:
            # We assume image_data is compatible with GeminiService (PIL or bytes)
            # In a real scenario, we might need to wrap it in a proprietary InputImage object depending on SDK version
            response_text = await gemini_service.generate_content(
                prompt=prompt,
                images=[image_data],
                json_schema=True # Hint for JSON output
            )
            
            # Extract JSON from response (handle potential markdown backticks)
            cleaned_text = self._clean_json_string(response_text)
            
            try:
                data = json.loads(cleaned_text)
                return data
            except json.JSONDecodeError:
                logger.error(f"Failed to parse JSON from AI response: {response_text}")
                return {
                    "error": "Invalid JSON response",
                    "raw_output": response_text
                }

        except Exception as e:
            logger.error(f"Visual Analysis Failed: {e}")
            raise

    def _clean_json_string(self, text: str) -> str:
        """Removes markdown code blocks if present."""
        text = text.strip()
        if text.startswith("```json"):
            text = text[7:]
        elif text.startswith("```"):
            text = text[3:]
        
        if text.endswith("```"):
            text = text[:-3]
            
        return text.strip()

# Singleton
visual_analyst = VisualSpatialAnalyst()
