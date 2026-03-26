
import asyncio
import sys
import os
from pathlib import Path

# Add backend to sys.path
sys.path.append(str(Path(__file__).parent.parent))

from src.agents.synthesizer_agent import SynthesizerAgent
from src.agents.state import AgentState
from src.services.vision_service import VisionService
from src.services.gemini_service import GeminiService
from src.services.image_service import ImageService
from unittest.mock import AsyncMock, patch
from pdf2image.exceptions import PDFSyntaxError

async def test_synthesizer_prefers_precise_grids():
    print("Testing Synthesizer Prefers Precise Grids...")
    agent = SynthesizerAgent()
    vlm_grid = {
        "type": "GRID",
        "grid_axis": "X",
        "grid_label": "X1_VLM",
        "grid_coord": 1005,
        "confidence": 0.8
    }
    precise_grids = {
        "scale": 35.0,
        "x_lines": [{"label": "X1_PRECISE", "coordinate": 1000, "axis": "X"}],
        "y_lines": []
    }
    state: AgentState = {
        "image_path": "dummy.jpg",
        "project_id": "test_001",
        "raw_extractions": [vlm_grid],
        "precise_grid_system": precise_grids,
        "verified_members": [],
        "execution_plan": [],
        "current_step_index": 0,
        "validation_flags": [],
        "error_log": [],
        "final_output_json": {},
        "retry_count": 0,
        "is_complete": False
    }
    
    # Sync call (Synthesizer is sync)
    result = agent.run(state)
    final_json = result["final_output_json"]
    x_grids = final_json["grids"].get("X", [])
    
    if len(x_grids) == 1 and x_grids[0]["label"] == "X1_PRECISE" and x_grids[0]["coordinate"] == 1000:
        print("PASS: Synthesizer prefers precise grids.")
    else:
        print(f"FAIL: Synthesizer did not prefer precise grids. Result: {x_grids}")

async def test_vision_service_passes_schema():
    print("Testing Vision Service Passes Schema...")
    vision = VisionService()
    # Correctly set enabled flag
    vision.gemini.enabled = True
    vision.gemini.analyze_with_prompt = AsyncMock(return_value={
        "success": True, 
        "members": [],
        "scale_info": {"scale_val": 100, "unit": "mm"},
        "drawing_metadata": {"title": "Test", "floor": "2F"}
    })
    
    import numpy as np
    dummy_img = np.zeros((100, 100, 3), dtype=np.uint8)
    
    # Async call
    results = await vision._analyze_tile(dummy_img, 0, 0, simulate=False)
    
    # Check args
    call_args = vision.gemini.analyze_with_prompt.call_args
    if call_args and "response_schema" in call_args.kwargs:
        print("PASS: response_schema passed to Gemini.")
    else:
        print("FAIL: response_schema NOT passed to Gemini.")

    # Check metadata extraction
    has_metadata = any(r["type"] == "METADATA" for r in results)
    if has_metadata:
        print("PASS: Metadata extracted.")
    else:
        print("FAIL: Metadata NOT extracted.")

def test_image_service_error():
    print("Testing Image Service Error Handling...")
    try:
        with patch("src.services.image_service.convert_from_path") as mock_convert:
            mock_convert.side_effect = PDFSyntaxError("Test Syntax")
            ImageService.convert_pdf_to_images("dummy.pdf")
    except Exception as e:
        if "The file is not a valid PDF" in str(e):
            print("PASS: PDFSyntaxError caught correctly.")
        else:
            print(f"FAIL: Wrong exception message: {e}")
            
async def main():
    try:
        await test_synthesizer_prefers_precise_grids()
        await test_vision_service_passes_schema()
        test_image_service_error()
    except Exception as e:
        print(f"CRITICAL ERROR IN TEST: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
