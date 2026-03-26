import asyncio
import sys
import os
import io
from PIL import Image

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.agents.visual_analyst import visual_analyst

async def main():
    print("=== Testing Visual Spatial Analyst ===")
    
    # Create a dummy white image
    img = Image.new('RGB', (100, 100), color='white')
    
    # Analyze
    result = await visual_analyst.analyze_drawing(
        image_data=img, 
        context="TEST MODE: Expecting Mock Response"
    )
    
    print("Result Type:", type(result))
    print("Result Content:", result)

    # In Mock Mode, it should return the mock string or fail JSON parsing if the mock string isn't JSON.
    # We need to ensure GeminService Mock returns JSON or VisualAnalyst handles it.
    # Current Mock string is just text, so VisualAnalyst will return {"error": ..., "raw_output": ...}
    # This is expected behavior for now until we update the Mock Service to return valid JSON.

if __name__ == "__main__":
    asyncio.run(main())
