# 翔理論 v6.0: Verifier Agent
# 検証・批評エージェント

import logging
from typing import Any, Dict

import cv2
import numpy as np

from .state import AgentState, ValidationFlag

# 既存ツール
try:
    from ..services.confidence_scorer import CompositeConfidenceMetric, ConfidenceTier
    from .grid_scout import GridScout

except ImportError:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from agents.grid_scout import GridScout
    from services.confidence_scorer import CompositeConfidenceMetric, ConfidenceTier

logger = logging.getLogger(__name__)

# Sho Theory v6.0: Prompt Injection
try:
    from ..prompts.verifier import SYSTEM_PROMPT_VERIFIER as VERIFIER_PROMPT
except ImportError:
    VERIFIER_PROMPT = """
    ### Role: 積算監査官 (Fallback)
    (Prompt loading failed. Check backend/src/prompts/verifier.py)
    """

# New Tools
try:
    from ..services.ocr_service import OCRService
except ImportError:
    pass # Handle logic cleanly

class VerifierAgent:
    """
    検証・批評エージェント (Verifier) -- Bible Implementation
    
    Roles:
    1. CCM Evaluation (Confidence)
    2. Logic Gates (Deterministic Rules)
    """

    def __init__(self, scale_mm_per_pixel: float = 35.0):
        self.scale = scale_mm_per_pixel
        self.ccm_scorer = CompositeConfidenceMetric()
        self.grid_scout = GridScout()
        self.ocr_service = OCRService()

    async def run(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Verifier: Starting Logic Gate Verification...")
        
        image_path = state["image_path"]
        raw_items = state["raw_extractions"]
        
        # Context Rebuild
        from ..utils.image_utils import safe_imread
        image = safe_imread(image_path, cv2.IMREAD_GRAYSCALE)
        grid_system = self.grid_scout.build_grid_system(image)

        verified_list = []
        val_flags = []
        rejected_items = []  # 翔理論 v6.0 Gap B: リトライ対象
        correction_instructions = {}  # item_id → 修正指示

        # --- GATE 0: PRE-FILTERING (Garbage Collection) ---
        from ..services.spatial_calculation_service_v2 import (
            MIN_CROSS_SECTION_AREA_MM2, MIN_DIMENSION_MM,
            ASPECT_RATIO_COLUMN_MAX, ASPECT_RATIO_WALL_MIN
        )

        candidates = []
        for item in raw_items:
            # 1. Size Filter
            w, d = item.get("size_mm", (0, 0))
            if w * d < MIN_CROSS_SECTION_AREA_MM2:
                continue
            if w < MIN_DIMENSION_MM or d < MIN_DIMENSION_MM:
                continue

            # 2. Auto Classification (Aspect Ratio)
            conf = item.get("confidence", 0.5)
            if item.get("type") == "OTH" and 0.25 <= conf < 0.8:
                ratio = max(w, d) / min(w, d) if min(w, d) > 0 else 1
                if ratio <= ASPECT_RATIO_COLUMN_MAX:
                    item["type"] = "COL"
                elif ratio >= ASPECT_RATIO_WALL_MIN:
                    item["type"] = "WAL"

            candidates.append(item)

        # --- GATE 0.5: MASTER DATA OVERRIDE (Transformation) ---
        from ..services.master_data_service import MasterDataService
        project_id = state.get("project_id", "GLOBAL")
        
        for item in candidates:
            # 1. Master Data Lookup
            # AIが読んだ表(LegendAgent)の情報を優先適用する
            defaults = MasterDataService.get_defaults(
                item.get("name"), 
                item.get("type"), 
                scope=str(project_id)
            )
            
            # マスタに定義があれば、AIの見た目サイズを上書き(補正)する
            if defaults:
                # 幅・奥行きの補正
                def_w = defaults.get("width")
                def_d = defaults.get("depth")
                curr_w, curr_d = item.get("size_mm", (0,0))
                
                # マスタ値が有効(>0)なら適用
                new_w = def_w * 1000 if def_w and def_w > 0 else curr_w
                new_d = def_d * 1000 if def_d and def_d > 0 else curr_d
                
                if new_w != curr_w or new_d != curr_d:
                    item["size_mm"] = (new_w, new_d)
                    item["is_master_overridden"] = True
                    logger.info(f"Verifier: Overrode {item['name']} size to {new_w}x{new_d} from Master.")

        # --- GATE 1: GEOMETRIC INTEGRITY (Kachi-Make) ---
        for item in candidates:
            # CCM Scoring (Base Confidence)
            member_data = await self._prepare_ccm_data(item, grid_system, image_path)
            ccm_res = self.ccm_scorer.evaluate_member(member_data)

            # Threshold Check
            if ccm_res.ccm < 0.25:
                val_flags.append(ValidationFlag(
                    target_id=item["id"], issue_type="LOW_CONFIDENCE",
                    message=f"CCM {ccm_res.ccm:.2f} < 0.25", severity="INFO"
                ))
                # 翔理論 v6.0 Gap B: Reject として記録し、修正指示を生成
                rejected_items.append(item)
                correction_instructions[item["id"]] = (
                    f"信頼度が低い ({ccm_res.ccm:.2f})。"
                    f"グリッド交点との位置関係を再確認し、"
                    f"「確実に見える部材」のみを報告せよ。"
                )
                continue  # REJECT

            # --- GATE 2: QUANTITY STANDARDS (0.5m2 Rule) ---
            if item["type"] == "OPENING":
                w, h = item.get("size_mm", (0, 0))
                area_m2 = (w * h) / 1_000_000
                if area_m2 <= 0.5:
                    item["is_deductible"] = False
                    item["attributes"] = item.get("attributes", {})
                    item["attributes"]["deduction_rule"] = "IGNORE_SMALL"
                else:
                    item["is_deductible"] = True
                    item["attributes"] = item.get("attributes", {})
                    item["attributes"]["deduction_rule"] = "DEDUCT_STANDARD"

            # Accepted!
            item["ccm_score"] = ccm_res.ccm
            item["verification_tier"] = ConfidenceTier.REVIEW_REQUIRED.value
            if ccm_res.ccm >= 0.8:
                item["verification_tier"] = ConfidenceTier.AUTO_ACCEPT.value

            verified_list.append(item)

        # --- GATE 3: CONSISTENCY (Plan vs Schedule) ---
        # To be implemented when Schedule Parsing is available.

        logger.info(
            f"Verifier: Gate Logic Complete. "
            f"Verified {len(verified_list)}, Rejected {len(rejected_items)} items."
        )
        return {
            "verified_members": verified_list,
            "validation_flags": val_flags,
            "rejected_items": rejected_items,
            "correction_instructions": correction_instructions
        }

    async def _prepare_ccm_data(self, item, grid_system, image_path):
        """Helper to map item data to CCM input format."""
        center = item.get("center", (0,0))
        dist = float('inf')
        nearest = None
        for node in grid_system.intersections:
            d = np.sqrt((center[0]-node.x_coord)**2 + (center[1]-node.y_coord)**2) * self.scale
            if d < dist: dist, nearest = d, node
            
        # OCR Check
        # Crop area from item bbox
        bbox = item.get("bbox") # [x, y, w, h] (normalized?) No, logic says VisionService normalizes.
        # But wait, VisionService returns normalized usually? 
        # `executor_agent.py` L220: `w_mm = bbox[2] * self.scale` imply bbox is in Pixels? 
        # Actually `VisionService` usually returns normalized. 
        # Let's assume bbox is [x_px, y_px, w_px, h_px] if converted?
        # Re-reading executor: `w_mm = bbox[2] * self.scale`. If scale is "mm/px" (e.g. 35), then bbox is pixels.
        
        ocr_text = ""
        has_label = False
        if bbox and len(bbox) == 4:
            # bbox is [x, y, w, h] in Pixels
            try:
                # Convert to int
                ibbox = [int(b) for b in bbox]
                ocr_text = await self.ocr_service.read_text(image_path, tuple(ibbox))
                item_name = item.get("name", "").upper()
                if ocr_text and item_name in ocr_text:
                    has_label = True
                
                # Update item with ground truth text
                if ocr_text:
                    item["ocr_text"] = ocr_text
                    
            except Exception as e:
                logger.warning(f"OCR step failed for {item.get('id')}: {e}")

        return {
            "shape_confidence": item.get("confidence", 0.5),
            "is_filled": item.get("is_filled", False),
            "has_label": has_label, # OCR Result
            "label_match": has_label,
            "ocr_text": ocr_text,
            "is_on_grid": (dist < 500),
            "grid_distance_mm": dist,
            "size_mm": item.get("size_mm", (500,500))
        }
