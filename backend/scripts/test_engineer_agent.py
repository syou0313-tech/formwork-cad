import asyncio
import sys
import os
import json

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.agents.engineer import engineer
from src.agents.standards import standards_specialist

async def main():
    print("=== Testing Computational Engineer Agent ===")
    
    # 1. Mock Geometry (from Visual Analyst)
    # Wall 50x50 = 2500 area. Opening 1x1=1 area.
    mock_geometry = {
      "elements": [
        { "type": "WALL", "label": "W1", "bbox_2d": [0.0, 0.0, 50.0, 50.0] },
        { "type": "OPENING", "label": "AW1", "bbox_2d": [1.0, 1.0, 2.0, 2.0] }
      ]
    }
    
    # 2. Mock Rules
    rules = await standards_specialist.retrieve_rules({})
    print(f"Rules: {rules}")
    
    # 3. Compute
    result = await engineer.compute_quantities(mock_geometry, rules)
    
    print("\n--- Generated Script ---")
    print(result['generated_script'][:200] + "...") # Show snippet
    
    print("\n--- Execution Result (Stdout) ---")
    print(result['execution_result']['stdout'])

    print("\n--- Execution Result (Stderr) ---")
    print(result['execution_result']['stderr'])
    
    # Verify result
    # Wall Area = 2500. Opening = 1. Threshold = 0.5.
    # Net Area should be 2499.
    # The sandbox returns the last expression or 'result' variable in 'result' key.
    
    try:
        # Prefer direct object return over stdout parsing
        execution_output = result['execution_result']['result']
        if not execution_output:
             # Fallback to stdout if result is None (though mock script sets result=...)
            execution_output = json.loads(result['execution_result']['stdout'])
            
        area = execution_output.get("formwork_area")
        print(f"Calculated Area: {area}")
        
        if area == 2499.0:
            print("SUCCESS: Calculation matches expected value.")
        else:
            print(f"FAILURE: Expected 2499.0, got {area}")
            
    except Exception as e:
        print(f"Verification Failed: {e}")

if __name__ == "__main__":
    asyncio.run(main())
