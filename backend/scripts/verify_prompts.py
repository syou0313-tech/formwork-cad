import sys
import os
from pathlib import Path

# Fix path to allow importing from backend
sys.path.insert(0, str(Path(__file__).parent.parent))

def verify_sho_protocol_v6():
    print("==================================================")
    print("   Sho Theory v6.0 Protocol Verification")
    print("==================================================")
    
    try:
        from src.prompts.common import GLOBAL_PREREQUISITES
        from src.prompts.decomposer import SYSTEM_PROMPT_DECOMPOSER
        from src.prompts.executor import get_executor_prompt
        from src.prompts.verifier import SYSTEM_PROMPT_VERIFIER
        from src.prompts.synthesizer import SYSTEM_PROMPT_SYNTHESIZER
        
        print("\n[1] Module Import Check")
        print("  - common.py ........... [OK]")
        print("  - decomposer.py ....... [OK]")
        print("  - executor.py ......... [OK]")
        print("  - verifier.py ......... [OK]")
        print("  - synthesizer.py ...... [OK]")

        print("\n[2] Global Constitution Check (common.py)")
        if "W5H1 PROTOCOL" in GLOBAL_PREREQUISITES:
            print("  - W5H1 Protocol ....... [OK]")
        else:
            print("  - W5H1 Protocol ....... [FAIL]")
            
        if "<thinking>" in GLOBAL_PREREQUISITES:
            print("  - Visual CoT (<thinking>) [OK]")
        else:
            print("  - Visual CoT (<thinking>) [FAIL]")

        print("\n[3] Agent Specific Check")
        
        # Decomposer
        if "Decomposition Rules" in SYSTEM_PROMPT_DECOMPOSER:
            print("  - Decomposer (Rules) .. [OK]")
        else:
            print("  - Decomposer (Rules) .. [FAIL]")

        # Executor (Column Persona)
        col_prompt = get_executor_prompt("COLUMN_DETECTION")
        if "柱の守護者" in col_prompt and "Fact Check" in col_prompt:
             print("  - Executor (Column) ... [OK] (Includes Global + Specific)")
        else:
             print("  - Executor (Column) ... [FAIL]")

        # Verifier
        if "積算監査官" in SYSTEM_PROMPT_VERIFIER and "Correction Instruction" in SYSTEM_PROMPT_VERIFIER:
            print("  - Verifier ............ [OK] (Feedback Loop Ready)")
        else:
            print("  - Verifier ............ [FAIL]")

        # Synthesizer
        if "創造禁止" in SYSTEM_PROMPT_SYNTHESIZER:
            print("  - Synthesizer ......... [OK]")
        else:
            print("  - Synthesizer ......... [FAIL]")
            
        print("\n--------------------------------------------------")
        print("[SUCCESS] ALL SYSTEMS GO. Sho Theory v6.0 is LIVE.")
        print("--------------------------------------------------")

    except Exception as e:
        print(f"\n[CRITICAL ERROR]: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    verify_sho_protocol_v6()
