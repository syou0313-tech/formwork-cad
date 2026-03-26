import asyncio
import sys
import os
from shapely.geometry import Polygon

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.services.ai_service import gemini_service
from src.core.exec_env import code_sandbox

async def test_gemini():
    print("\n=== Testing Gemini Service ===")
    try:
        # Simple prompt
        response = await gemini_service.generate_content("Hello, what is 1+1? Answer briefly.")
        print(f"Gemini Response: {response}")
    except Exception as e:
        print(f"Gemini Error (Expected if no API Key): {e}")

def test_sandbox():
    print("\n=== Testing Code Sandbox ===")
    
    # 1. Basic Math
    code_math = "result = 10 * 10"
    res_math = code_sandbox.execute_code(code_math)
    print(f"Math Result: {res_math['result']} (Expected 100)")
    
    # 2. Geometry (Shapely)
    # Calculate area of a 10x10 square
    code_geo = """
from shapely.geometry import Polygon
poly = Polygon([(0,0), (10,0), (10,10), (0,10)])
result = poly.area
print(f"Polygon Area: {result}")
"""
    res_geo = code_sandbox.execute_code(code_geo)
    print(f"Geometry Stdout: {res_geo['stdout'].strip()}")
    print(f"Geometry Result: {res_geo['result']} (Expected 100.0)")
    
    # 3. Security (File Access)
    print("Testing Security (should fail)...")
    code_sec = "open('test.txt', 'w')"
    res_sec = code_sandbox.execute_code(code_sec)
    if not res_sec['success']:
        print("Security Check Passed: 'open' is blocked.")
    else:
        print("Security Check FAILED!")

async def main():
    await test_gemini()
    test_sandbox()

if __name__ == "__main__":
    asyncio.run(main())
