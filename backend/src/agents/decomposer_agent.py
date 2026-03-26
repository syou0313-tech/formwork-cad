# 翔理論 v6.0: Decomposer Agent
# タスク分解・計画策定エージェント

import logging
from typing import Any, Dict, List

import cv2

from .state import AgentState, ExecutionPlanItem

# 既存ツール
try:
    from .grid_scout import GridScout, GridSystem
except ImportError:
    # パス解決用
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from agents.grid_scout import GridScout

logger = logging.getLogger(__name__)

# Sho Theory v6.0: Prompt Injection
try:
    from ..prompts.decomposer import SYSTEM_PROMPT_DECOMPOSER as DECOMPOSER_PROMPT
except ImportError:
    DECOMPOSER_PROMPT = """
    ### Role: 構造積算プランナー (Fallback)
    (Prompt loading failed. Check backend/src/prompts/decomposer.py)
    """

class DecomposerAgent:
    """
    分解・計画エージェント (Decomposer) -- Bible Implementation
    """

    def __init__(self):
        self.grid_scout = GridScout()

    def run(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Decomposer: Starting Phased Task Decomposition")
        image_path = state["image_path"]

        # 1. Image Load & Grid Detection
        from ..utils.image_utils import safe_imread
        image = safe_imread(image_path, cv2.IMREAD_GRAYSCALE)
        if image is None: return {"error_log": ["Image load failed"], "is_complete": True}

        grid_system = self.grid_scout.build_grid_system(image)
        
        plan: List[ExecutionPlanItem] = []
        step_id = 1

        # Phase 0: Global Context
        plan.append({
            "step_id": 0, "phase": 0, 
            "task_type": "GRID_DETECTION", "target_area": None,
            "context_files": [image_path],
            "instruction": "Phase 0: Detect Grid Axes."
        })
        plan.append({
            "step_id": 0.5, "phase": 0, 
            "task_type": "LEGEND_DETECTION", "target_area": None,
            "context_files": [image_path],
            "instruction": "Phase 0: Decode Legends."
        })

        # Phase 1: Grounding (Columns at Intersections)
        for intersection in grid_system.intersections:
            roi_bbox = {
                "x": int(intersection.x_coord), "y": int(intersection.y_coord),
                "w": 200, "h": 200
            }
            plan.append({
                "step_id": step_id, "phase": 1,
                "task_type": "COLUMN_DETECTION",
                "target_area": roi_bbox,
                "context_files": [image_path],
                "instruction": f"Phase 1 (Anchoring): Find Column [EX-200] at {intersection.x_label}-{intersection.y_label}."
            })
            step_id += 1

        # Phase 3: Connections (Beams/Walls between grids)
        for i in range(len(grid_system.x_lines) - 1):
             for j in range(len(grid_system.y_lines)):
                x1 = grid_system.x_lines[i].coordinate
                x2 = grid_system.x_lines[i+1].coordinate
                y = grid_system.y_lines[j].coordinate
                
                roi_bbox = {
                    "cx": int((x1 + x2) / 2), "cy": int(y),
                    "w": int(abs(x2 - x1)), "h": 200
                }
                
                plan.append({
                    "step_id": step_id, "phase": 3,
                    "task_type": "BEAM_WALL_DETECTION",
                    "target_area": roi_bbox,
                    "context_files": [image_path],
                "instruction": f"Phase 3 (Framing): Trace Beam/Wall [EX-202] between {grid_system.x_lines[i].label} and {grid_system.x_lines[i+1].label}."
                })
                step_id += 1

        logger.info(f"Decomposer: 合計 {len(plan)} 個のタスクを生成しました")

        # 状態の更新
        return {
            "execution_plan": plan,
            "current_step_index": 0,
            "raw_extractions": [],
            "verified_members": [],
            "validation_flags": [],
            "retry_count": 0,
            "error_log": [],
            # 翔理論 Phase 8: OpenCVで計算した精密グリッドを保存
            "precise_grid_system": {
                "x_lines": [
                    {
                        "label": l.label, 
                        "coordinate": l.coordinate,
                        "axis": "X"
                    } for l in grid_system.x_lines
                ],
                "y_lines": [
                    {
                        "label": l.label, 
                        "coordinate": l.coordinate,
                        "axis": "Y"
                    } for l in grid_system.y_lines
                ],
                "scale": grid_system.scale_mm_per_pixel
            }
        }
