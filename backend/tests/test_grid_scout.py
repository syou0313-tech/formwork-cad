
import logging
import cv2
import numpy as np
import pytest
from pathlib import Path
import sys

# Add backend/src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from agents.grid_scout import GridScout, GridSystem
from services.opencv_service import OpenCVService

def create_mock_grid_image(h=2000, w=2000, spacing=200):
    """LSDが検出可能なはっきりしたグリッド画像を生成する"""
    img = np.full((h, w, 3), 255, dtype=np.uint8) # White background
    
    # Draw Vertical Lines
    for x in range(100, w, spacing):
        cv2.line(img, (x, 0), (x, h), (0, 0, 0), 2) # Black lines
        
    # Draw Horizontal Lines
    for y in range(100, h, spacing):
        cv2.line(img, (0, y), (w, y), (0, 0, 0), 2)
        
    return img

@pytest.mark.asyncio
async def test_grid_scout_real_detection():
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("test_grid")
    
    # 1. Create Mock Image
    spacing = 500
    mock_img = create_mock_grid_image(h=2000, w=2000, spacing=spacing)
    
    # 2. Init Scout
    scout = GridScout()
    
    # 3. Build System
    logger.info("Running detection...")
    grid_system = scout.build_grid_system(mock_img)
    
    # 4. Verify
    logger.info(f"Found {len(grid_system.x_lines)} X-lines, {len(grid_system.y_lines)} Y-lines")
    
    # Assert X Lines
    # Expected: 100, 600, 1100, 1600 (4 lines)
    assert len(grid_system.x_lines) >= 3, "Should detect at least 3 vertical lines"
    
    # Check coordinates logic (approximate)
    coords = [l.coordinate for l in grid_system.x_lines]
    diffs = np.diff(coords)
    avg_diff = np.mean(diffs)
    
    logger.info(f"Average Grid Spacing: {avg_diff} (Expected ~{spacing})")
    assert abs(avg_diff - spacing) < 20, "Grid spacing should match ground truth"

if __name__ == "__main__":
    # Manual Run
    import asyncio
    asyncio.run(test_grid_scout_real_detection())
