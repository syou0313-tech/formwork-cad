
import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from src.agents.synthesizer_agent import SynthesizerAgent
from src.agents.state import AgentState
from src.services.vision_service import VisionService
from src.services.gemini_service import GeminiService
from src.services.image_service import ImageService
from pdf2image.exceptions import PDFSyntaxError

@pytest.mark.asyncio
async def test_synthesizer_prefers_precise_grids():
    """
    検証: SynthesizerAgentは、Stateに'precise_grid_system'がある場合、
    raw_extractions(VLM)のグリッドよりも、precise_grid_system(OpenCV)を優先して採用すべき。
    """
    agent = SynthesizerAgent()
    
    # 状態の準備
    vlm_grid = {
        "type": "GRID",
        "grid_axis": "X",
        "grid_label": "X1_VLM",
        "grid_coord": 1005, # 少しズレている
        "confidence": 0.8
    }
    
    precise_grids = {
        "scale": 35.0,
        "x_lines": [
            {"label": "X1_PRECISE", "coordinate": 1000, "axis": "X"}
        ],
        "y_lines": []
    }
    
    state: AgentState = {
        "image_path": "dummy.jpg",
        "project_id": "test_proj",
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
    
    # 実行 (Sync)
    result = agent.run(state)
    final_json = result["final_output_json"]
    
    # 検証
    # X軸のグリッドは 'X1_PRECISE' (1000) であるべき
    assert "grids" in final_json
    x_grids = final_json["grids"].get("X", [])
    assert len(x_grids) == 1
    assert x_grids[0]["label"] == "X1_PRECISE"
    assert x_grids[0]["coordinate"] == 1000
    assert x_grids[0]["id"].startswith("grid_x_1000")

@pytest.mark.asyncio
async def test_synthesizer_fallback_to_vlm_grids():
    """
    検証: precise_grid_systemがない場合は、これまで通りVLMの結果を採用する。
    """
    agent = SynthesizerAgent()
    
    vlm_grid = {
        "type": "GRID",
        "grid_axis": "X",
        "grid_label": "X1_VLM",
        "grid_coord": 1005,
        "confidence": 0.8
    }
    
    state: AgentState = {
        "image_path": "dummy.jpg",
        "project_id": "test_proj",
        "raw_extractions": [vlm_grid],
        "precise_grid_system": {}, # Empty
        "verified_members": [],
        "execution_plan": [],
        "current_step_index": 0,
        "validation_flags": [],
        "error_log": [],
        "final_output_json": {},
        "retry_count": 0,
        "is_complete": False
    }
    
    # Sync
    result = agent.run(state)
    final_json = result["final_output_json"]
    
    x_grids = final_json["grids"].get("X", [])
    assert len(x_grids) == 1
    assert x_grids[0]["label"] == "X1_VLM"
    assert x_grids[0]["coordinate"] == 1005


@pytest.mark.asyncio
async def test_vision_service_passes_schema():
    """
    検証: VisionService.scan_roi は GeminiService.analyze_with_prompt を呼ぶとき、
    response_schema を正しく渡しているか。
    """
    vision = VisionService()
    vision.gemini.enabled = True # Mock property
    
    # Mock Gemini Service
    vision.gemini.analyze_with_prompt = AsyncMock(return_value={
        "success": True, 
        "members": [],
        "scale_info": {"scale_val": 100, "unit": "mm"}, # Schema Response simulation
        "drawing_metadata": {"title": "Test", "floor": "2F"}
    })
    
    import numpy as np
    dummy_img = np.zeros((100, 100, 3), dtype=np.uint8)
    
    results = await vision._analyze_tile(dummy_img, 0, 0, simulate=False)
    
    # 1. analyze_with_prompt が呼ばれ、そのkwargsに response_schema があるか
    call_args = vision.gemini.analyze_with_prompt.call_args
    assert call_args is not None
    kwargs = call_args.kwargs
    assert "response_schema" in kwargs
    assert kwargs["response_schema"]["type"] == "OBJECT"
    assert "members" in kwargs["response_schema"]["properties"]
    
    # 2. 結果に METADATA が含まれているか（スケール情報などの抽出）
    metadata_items = [r for r in results if r["type"] == "METADATA"]
    assert len(metadata_items) == 1
    assert metadata_items[0]["scale_info"]["scale_val"] == 100


def test_image_service_error_handling():
    """
    検証: convert_pdf_to_images が異常系で適切な例外を投げるか
    """
    with patch("src.services.image_service.convert_from_path") as mock_convert:
        # Mocking PDFSyntaxError
        mock_convert.side_effect = PDFSyntaxError("Test Syntax Error")
        
        with pytest.raises(Exception) as excinfo:
            ImageService.convert_pdf_to_images("dummy.pdf")
        
        assert "The file is not a valid PDF" in str(excinfo.value)

    with patch("src.services.image_service.convert_from_path") as mock_convert:
        # Generic Exception
        mock_convert.side_effect = Exception("Unknown Boom")
        
        with pytest.raises(Exception) as excinfo:
            ImageService.convert_pdf_to_images("dummy.pdf")
            
        assert "Unknown error during PDF conversion" in str(excinfo.value)
