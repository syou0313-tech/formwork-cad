from dataclasses import dataclass
from enum import Enum
from typing import Dict, Any, List

class ConfidenceTier(Enum):
    REJECT = "REJECT"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    AUTO_ACCEPT = "AUTO_ACCEPT"

@dataclass
class CCMResult:
    ccm: float
    reasoning: List[str]

class CompositeConfidenceMetric:
    """
    CCM (Composite Confidence Metric) Scorer
    翔理論 Phase 4.3 に基づく信頼度スコアリング
    """
    def __init__(self):
        # 重み付けパラメータ
        self.w_visual = 0.4
        self.w_ocr = 0.2
        self.w_context = 0.4
    
    def evaluate_member(self, data: Dict[str, Any]) -> CCMResult:
        """
        部材データの信頼度を評価する
        Arguments:
            data -- {
                "shape_confidence": float (0.0-1.0),
                "is_filled": bool,
                "has_label": bool,
                "aspect_ratio": float,
                "is_on_grid": bool,
                "grid_distance_mm": float,
                ...
            }
        """
        reasoning = []
        
        # 1. Visual Score (S_vis)
        s_vis = data.get("shape_confidence", 0.5)
        if data.get("is_filled", False):
            s_vis = min(1.0, s_vis * 1.2)
            reasoning.append("塗りつぶし検知 (+Visual)")
            
        # 2. OCR Score (S_ocr) - 決定論的チェック (Blocking Hallucinations)
        s_ocr = 0.5
        if data.get("has_label", False):
            # OCRでラベルが見つかり、かつ予測と一致/部分一致している
            s_ocr = 1.0
            reasoning.append("OCRラベル一致 (+OCR)")
        elif data.get("ocr_text", ""):
            # OCRで文字は読めたが、予測と一致しない -> 減点
            s_ocr = 0.2
            reasoning.append(f"OCR不一致: {data.get('ocr_text')} (-OCR)")
        else:
            # OCRで読めなかった
            s_ocr = 0.5
            # reasoning.append("No OCR Text")
            
        # 3. Context Score (S_ctx)
        s_ctx = 0.5
        if data.get("is_on_grid", False):
            s_ctx = min(1.0, s_ctx + 0.3)
            reasoning.append("グリッド上 (+Context)")
        
        if data.get("grid_distance_mm", 1000) < 200:
            s_ctx = min(1.0, s_ctx + 0.1)
            reasoning.append("グリッド交点近接 (+Context)")
            
        # CCM = w1*S_vis + w2*S_ocr + w3*S_ctx
        ccm = (self.w_visual * s_vis) + (self.w_ocr * s_ocr) + (self.w_context * s_ctx)
        
        return CCMResult(ccm=ccm, reasoning=reasoning)
