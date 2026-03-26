import asyncio
import sys
import os
import json
from PIL import Image

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.agents.orchestrator import orchestrator

async def main():
    print("=== Testing Orchestrator (Full Pipeline) ===")
    
    # Dummy Image
    img = Image.new('RGB', (100, 100), color='white')
    
    # Execute
    try:
        result = await orchestrator.process_estimation_request(
            project_id="test-proj-001",
            drawing_image=img,
            user_instructions="Calculate formwork area for all walls."
        )
        
        print(json.dumps(result, indent=2, ensure_ascii=False))
        
        if result["status"] == "SUCCESS":
            calc = result["calculation_result"]
            
            # Debug: Check if calc is None
            if calc is None:
                print("!!! ERROR: Calculation Result is None !!!")
                exec_res = result.get("execution_result", {}) # Note: Orchestrator might not expose execution_result in final report usually?
                # Wait, Orchestrator implementation:
                # final_report = { ... "calculation_result": ..., "generated_script_snippet": ... }
                # It does NOT return full execution_result.
                
                # I should update Orchestrator to return error details if recalc is None.
                print("Generated Script Snippet:", result.get("generated_script_snippet"))
                
                meta = result.get("execution_metadata", {})
                print("Sandbox STDERR:", meta.get("stderr"))
                print("Sandbox STDOUT:", meta.get("stdout"))
                
                return

            print(f"\nFinal Quantity: {calc.get('formwork_area')} m2")
            if calc.get('formwork_area') == 2499.0:
                print(">>> VERIFICATION PASSED: Pipeline is SOLID.")
            else:
                print(">>> VERIFICATION FAILED: Wrong quantity.")
                
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"Pipeline Crashed: {e}")

if __name__ == "__main__":
    asyncio.run(main())
