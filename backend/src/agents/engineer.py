import logging
import json
from typing import Dict, Any, List
from src.services.ai_service import gemini_service
from src.prompts.engineer_prompt import SYSTEM_PROMPT_ENGINEER
from src.core.exec_env import code_sandbox

logger = logging.getLogger(__name__)

class ComputationalEngineer:
    """
    Agent responsible for generating and executing Python code 
    to calculate quantities based on geometric data and rules.
    """

    def __init__(self):
        self.system_prompt = SYSTEM_PROMPT_ENGINEER

    async def compute_quantities(self, geometry_data: Dict[str, Any], rules: Dict[str, Any]) -> Dict[str, Any]:
        """
        Coordinates the Generate -> Execute loop.
        """
        
        # 1. Generate Code using LLM
        prompt = self._construct_prompt(geometry_data, rules)
        
        try:
            generated_script = await gemini_service.generate_content(
                prompt=prompt
                # json_schema=False # We want Python code (text), not JSON output directly from prompt
            )
            
            # Clean up potential markdown
            script = self._clean_code(generated_script)
            
            # 2. Execute Code in Sandbox
            # We pass ONLY necessary data to context to avoid polluting globals
            execution_context = {
                "input_geometry": geometry_data,
                "calc_rules": rules
            }
            
            result = code_sandbox.execute_code(script, context=execution_context)
            
            # Fallback: If result is None, attempt to parse stdout as JSON
            # This is robust against 'exec' not capturing the last expression or missing explicit return
            if result.get("result") is None and result.get("stdout"):
                try:
                    logger.info("Engineer: Return value is None, attempting to parse stdout...")
                    output_str = result["stdout"].strip()
                    # Use the entire stdout assuming it's the JSON result (or ends with it)
                    # For simple scripts, it often IS the result.
                    result["result"] = json.loads(output_str)
                    logger.info("Engineer: Successfully recovered result from stdout.")
                except json.JSONDecodeError:
                     logger.warning("Engineer: Failed to parse stdout as JSON fallback.")

            return {
                "generated_script": script,
                "execution_result": result
            }

        except Exception as e:
            logger.error(f"Computation Failed: {e}")
            raise

    def _construct_prompt(self, geometry: Dict, rules: Dict) -> str:
        prompt = f"{self.system_prompt}\n\n"
        prompt += f"### Input Geometry (JSON)\n{json.dumps(geometry, ensure_ascii=False)}\n\n"
        prompt += f"### Calculation Rules (Context)\n{json.dumps(rules, ensure_ascii=False)}\n\n"
        prompt += "Provide the Python script now."
        return prompt

    def _clean_code(self, text: str) -> str:
        text = text.strip()
        if text.startswith("```python"):
            text = text[9:]
        elif text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        return text.strip()

engineer = ComputationalEngineer()
