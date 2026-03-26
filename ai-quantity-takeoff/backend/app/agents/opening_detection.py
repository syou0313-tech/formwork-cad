"""
Agent 4: 開口読み取りエージェント

開口部（窓、ドア）の検出と寸法読み取りを行う。

【スタブ実装】
現在はモック応答を返す。Gemini Vision API契約後に実装予定。
"""

from typing import Optional, List
from pydantic import BaseModel
from enum import Enum


class OpeningType(str, Enum):
    """開口種別"""
    WINDOW = "window"
    DOOR = "door"
    INSPECTION = "inspection"  # 点検口
    PENETRATION = "penetration"  # 配管貫通


class DetectedOpening(BaseModel):
    """検出された開口"""
    type: OpeningType
    symbol: str  # AW-1, SD-1等
    width_mm: float
    height_mm: float
    sill_height_mm: Optional[float] = None  # 窓の取付高さ
    is_deductible: bool = True  # MLIT基準で控除対象か
    area_sqm: float  # 開口面積
    confidence: float
    note: Optional[str] = None


class OpeningDetectionResult(BaseModel):
    """開口検出結果"""
    wall_symbol: str
    openings: List[DetectedOpening]
    total_deductible_area_sqm: float  # 控除対象合計（0.5㎡超のみ）
    total_count: int


# プロンプトテンプレート
OPENING_DETECTION_PROMPT = """
あなたはプロの型枠積算士です。
壁「{wall_symbol}」に含まれる開口部を全て検出してください。

【開口部の種類】
- 窓 (AW, FIX, ...): 建具符号を確認
- ドア (SD, WD, ...): 建具符号を確認
- 点検口: 正方形の小さな開口
- 配管貫通: 丸い開口

【読み取る寸法】
- 幅×高さ (mm)
- 窓の取付高さ（fl+〇〇の表記）

【MLIT基準（重要）】
- 開口面積 0.5㎡超 → 型枠から控除対象
- 開口面積 0.5㎡以下 → 控除しない

【出力形式】JSON
{{
    "wall_symbol": "{wall_symbol}",
    "openings": [
        {{
            "type": "window",
            "symbol": "AW-1",
            "width_mm": 1800,
            "height_mm": 1200,
            "sill_height_mm": 900,
            "is_deductible": true,
            "area_sqm": 2.16,
            "confidence": 0.92,
            "note": "腰窓"
        }}
    ],
    "total_deductible_area_sqm": 2.16,
    "total_count": 1
}}
"""


class OpeningDetectionAgent:
    """
    開口検出エージェント
    
    【役割】
    壁図面から開口部（窓、ドア）を検出し、寸法を読み取る。
    MLIT基準に基づき控除対象かどうかを判定する。
    """
    
    # MLIT基準: 開口控除閾値
    MLIT_DEDUCTION_THRESHOLD = 0.5  # ㎡
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key
        self.is_stub_mode = api_key is None
        
        # 新栄1丁目の実際の開口データ（スタブ用）
        self._known_openings = {
            "W1": [
                DetectedOpening(
                    type=OpeningType.WINDOW,
                    symbol="AW-1",
                    width_mm=1800,
                    height_mm=1200,
                    sill_height_mm=900,
                    is_deductible=True,  # 2.16㎡ > 0.5㎡
                    area_sqm=2.16,
                    confidence=0.95,
                    note="腰窓"
                ),
                DetectedOpening(
                    type=OpeningType.DOOR,
                    symbol="SD-1",
                    width_mm=900,
                    height_mm=2100,
                    is_deductible=True,  # 1.89㎡ > 0.5㎡
                    area_sqm=1.89,
                    confidence=0.93,
                    note="片開きドア"
                ),
                DetectedOpening(
                    type=OpeningType.WINDOW,
                    symbol="AW-2",
                    width_mm=600,
                    height_mm=600,
                    is_deductible=False,  # 0.36㎡ < 0.5㎡
                    area_sqm=0.36,
                    confidence=0.90,
                    note="小窓（控除対象外）"
                )
            ]
        }
    
    async def detect_openings(
        self,
        image: bytes,
        wall_symbol: str
    ) -> OpeningDetectionResult:
        """
        壁の開口部を検出する
        
        Args:
            image: 画像バイナリ
            wall_symbol: 壁符号
            
        Returns:
            OpeningDetectionResult: 検出結果
        """
        if self.is_stub_mode:
            return self._stub_response(wall_symbol)
        
        # TODO: Gemini Vision API実装
        return self._stub_response(wall_symbol)
    
    def _stub_response(self, wall_symbol: str) -> OpeningDetectionResult:
        """スタブ応答"""
        base_symbol = wall_symbol.split("_")[0]  # W1_1F → W1
        openings = self._known_openings.get(base_symbol, [])
        
        # MLIT基準で控除対象のみ合計
        deductible_total = sum(
            o.area_sqm for o in openings if o.is_deductible
        )
        
        return OpeningDetectionResult(
            wall_symbol=wall_symbol,
            openings=openings,
            total_deductible_area_sqm=round(deductible_total, 2),
            total_count=len(openings)
        )
    
    def calculate_area(self, width_mm: float, height_mm: float) -> float:
        """開口面積を計算（㎡）"""
        return (width_mm / 1000) * (height_mm / 1000)
    
    def is_deductible(self, area_sqm: float) -> bool:
        """MLIT基準で控除対象かを判定"""
        return area_sqm > self.MLIT_DEDUCTION_THRESHOLD
