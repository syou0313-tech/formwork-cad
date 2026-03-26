import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.core.exec_env import code_sandbox

def test_simple_math():
    print("--- Test 1: Simple Math ---")
    code = "result = 1 + 1"
    res = code_sandbox.execute_code(code)
    print(res)

def test_json_import():
    print("\n--- Test 2: Import JSON ---")
    code = """
import json
data = {"a": 1}
result = json.dumps(data)
"""
    res = code_sandbox.execute_code(code)
    print(res)

def test_shapely_import():
    print("\n--- Test 3: Import Shapely ---")
    code = """
from shapely.geometry import Point
p = Point(0, 0)
result = p.wkt
"""
    res = code_sandbox.execute_code(code)
    print(res)

def test_mock_script():
    print("\n--- Test 4: Mock Script Reproduction ---")
    
    # Context
    ctx = {
        "input_geometry": {
          "elements": [
            { "type": "WALL", "label": "W1", "bbox_2d": [0.0, 0.0, 50.0, 50.0] },
            { "type": "OPENING", "label": "AW1", "bbox_2d": [1.0, 1.0, 2.0, 2.0] }
          ]
        },
        "calc_rules": {
            "opening_deduction_threshold": 0.5
        }
    }
    
    code = """
import json
from shapely.geometry import box, Polygon

def calculate():
    elements = input_geometry.get("elements", [])
    threshold = calc_rules.get("opening_deduction_threshold", 0.5)
    
    total_wall_area = 0.0
    deducted_area = 0.0
    
    walls = [e for e in elements if e["type"] == "WALL"]
    openings = [e for e in elements if e["type"] == "OPENING"]
    
    for w in walls:
        b = w["bbox_2d"]
        w_poly = box(b[0], b[1], b[2], b[3])
        net_poly = w_poly
        
        for op in openings:
            b_op = op["bbox_2d"]
            op_poly = box(b_op[0], b_op[1], b_op[2], b_op[3])
            
            if op_poly.area > threshold:
                net_poly = net_poly.difference(op_poly)
                deducted_area += op_poly.area
                
        total_wall_area += net_poly.area
        
    result = {
        "concrete_volume": 0, 
        "formwork_area": total_wall_area,
        "deducted_area": deducted_area
    }
    
    print(json.dumps(result))
    return result

result = calculate()
"""
    res = code_sandbox.execute_code(code, context=ctx)
    print("Success:", res['success'])
    print("Result:", res['result'])
    if not res['success']:
        print("Stderr:", res['stderr'])

if __name__ == "__main__":
    test_simple_math()
    test_json_import()
    test_shapely_import()
    test_mock_script()
