import sys
import os

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

try:
    from src.prompts.orchestrator_prompt import SYSTEM_PROMPT_ORCHESTRATOR
    from src.prompts.visual_prompt import SYSTEM_PROMPT_VISUAL_ANALYST
    from src.prompts.engineer_prompt import SYSTEM_PROMPT_ENGINEER
    
    print("Prompts loaded successfully.")
    print(f"Orchestrator Prompt Length: {len(SYSTEM_PROMPT_ORCHESTRATOR)}")
    print(f"Visual Prompt Length: {len(SYSTEM_PROMPT_VISUAL_ANALYST)}")
    print(f"Engineer Prompt Length: {len(SYSTEM_PROMPT_ENGINEER)}")

except Exception as e:
    import traceback
    traceback.print_exc()
    print(f"Failed to load prompts: {e}")
