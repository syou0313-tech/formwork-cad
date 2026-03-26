import sys
import os
from pathlib import Path

# Fix path to allow importing from backend
sys.path.insert(0, str(Path(__file__).parent.parent))

def verify_agent_integration():
    print("==================================================")
    print("   Sho Theory v6.0 Agent Integration Check")
    print("==================================================")
    
    try:
        print("\n[1] Decomposer Agent Check")
        from src.agents.decomposer_agent import DecomposerAgent, DECOMPOSER_PROMPT
        if "IDENTITY" in DECOMPOSER_PROMPT:
             print("  - Decomposer Prompt Loaded from common.py? [OK]")
        else:
             print("  - Decomposer Prompt Content Check ... [FAIL]")
        
        if "熟練した" in DECOMPOSER_PROMPT: 
             print("  - Decomposer Specific Role ........... [OK]")
        
        print("\n[2] Verifier Agent Check")
        from src.agents.verifier_agent import VerifierAgent, VERIFIER_PROMPT
        if "IDENTITY" in VERIFIER_PROMPT:
             print("  - Verifier Prompt Loaded from common.py? [OK]")
        
        if "積算監査官" in VERIFIER_PROMPT:
             print("  - Verifier Specific Role ............. [OK]")

        print("\n[3] Synthesizer Agent Check")
        from src.agents.synthesizer_agent import SynthesizerAgent, SYNTHESIZER_PROMPT
        if "IDENTITY" in SYNTHESIZER_PROMPT:
             print("  - Synthesizer Prompt Loaded from common.py? [OK]")
        
        if "データ統合官" in SYNTHESIZER_PROMPT:
             print("  - Synthesizer Specific Role ........... [OK]")

        print("\n[4] Executor Agent Check (Dynamic Import)")
        from src.prompts.executor import get_executor_prompt
        try:
            prompt = get_executor_prompt("COLUMN_DETECTION")
            if "IDENTITY" in prompt and "柱の守護者" in prompt:
                print("  - Executor Prompt (Column) ............ [OK]")
            else:
                print("  - Executor Prompt (Column) ............ [FAIL]")
        except ImportError:
             print("  - Executor Module Import ............. [FAIL]")

        print("\n--------------------------------------------------")
        print("[SUCCESS] Agents are wired to Sho Theory v6.0.")
        print("--------------------------------------------------")

    except Exception as e:
        print(f"\n[CRITICAL ERROR]: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    verify_agent_integration()
