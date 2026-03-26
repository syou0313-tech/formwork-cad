"""
Agent 3: 寸法抽出エージェント

各部材の正確な寸法を読み取る。

【スタブ実装】
現在はモック応答を返す。Gemini Vision API契約後に実装予定。
"""

from typing import Optional, Dict
from pydantic import BaseModel


class Dimensions(BaseModel):
    """部材寸法"""
    width_mm: Optional[float] = None   # 幅
    depth_mm: Optional[float] = None   # 奥行（柱）または成（梁）
    height_mm: Optional[float] = None  # 高さ
    length_mm: Optional[float] = None  # 長さ（梁）
    thickness_mm: Optional[float] = None  # 厚さ（壁・スラブ）


class DimensionExtractionResult(BaseModel):
    """寸法抽出結果"""
    member_symbol: str
    member_type: str
    dimensions: Dimensions
    source: str  # 寸法表、直接表記など
    confidence: float
    ocr_text: Optional[str] = None  # OCRで読み取ったテキスト


# プロンプトテンプレート
DIMENSION_EXTRACTION_PROMPT = """
あなたはプロの型枠積算士です。
部材「{member_symbol}」の寸法を正確に読み取ってください。

【寸法の読み取り方】
1. まず寸法表を探す（図面下部または右側）
2. 次に部材直接の寸法表記を確認
3. 単位を確認（mm, cm, m）

【部材別の読み取り項目】
- 柱: 幅×奥行×高さ (mm)
- 梁: 幅×成×長さ (mm)
- 壁: 厚さ×高さ (mm)
- スラブ: 厚さ (mm)

【階高の読み取り】
- 1F〜2Fまでの高さ = 1F柱の高さ
- 2F〜3Fまでの高さ = 2F柱の高さ

【出力形式】JSON
{{
    "member_symbol": "{member_symbol}",
    "member_type": "{member_type}",
    "dimensions": {{
        "width_mm": 600,
        "depth_mm": 600,
        "height_mm": 3350
    }},
    "source": "寸法表「C1: 600×600」",
    "confidence": 0.98,
    "ocr_text": "600×600"
}}
"""


class DimensionExtractionAgent:
    """
    寸法抽出エージェント
    
    【役割】
    検出された部材の正確な寸法を図面から読み取る。
    寸法表と直接表記の両方を参照して精度を高める。
    """
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key
        self.is_stub_mode = api_key is None
        
        # 新栄1丁目構造図の実際の寸法データ（スタブ用）
        self._known_dimensions = {
            "C1": Dimensions(width_mm=600, depth_mm=600, height_mm=3350),
            "C2": Dimensions(width_mm=500, depth_mm=500, height_mm=3350),
            "G1": Dimensions(width_mm=400, depth_mm=800, length_mm=7000),
            "G2": Dimensions(width_mm=350, depth_mm=700, length_mm=5000),
            "B1": Dimensions(width_mm=300, depth_mm=550, length_mm=3500),
            "W1": Dimensions(thickness_mm=180, height_mm=3000),
            "S1": Dimensions(thickness_mm=150),
        }
    
    async def extract_dimensions(
        self,
        image: bytes,
        member_symbol: str,
        member_type: str
    ) -> DimensionExtractionResult:
        """
        部材の寸法を抽出する
        
        Args:
            image: 画像バイナリ
            member_symbol: 部材符号（C1, G1等）
            member_type: 部材種別
            
        Returns:
            DimensionExtractionResult: 抽出結果
        """
        if self.is_stub_mode:
            return self._stub_response(member_symbol, member_type)
        
        # TODO: Gemini Vision API実装
        return self._stub_response(member_symbol, member_type)
    
    def _stub_response(self, member_symbol: str, member_type: str) -> DimensionExtractionResult:
        """スタブ応答（実際の新栄1丁目データを使用）"""
        # 既知の寸法を使用、なければデフォルト
        base_symbol = member_symbol.split("_")[0]  # C1_1F → C1
        dims = self._known_dimensions.get(base_symbol, Dimensions(
            width_mm=600, depth_mm=600, height_mm=3000
        ))
        
        return DimensionExtractionResult(
            member_symbol=member_symbol,
            member_type=member_type,
            dimensions=dims,
            source=f"[STUB] 新栄1丁目構造図の実データ",
            confidence=0.95,
            ocr_text=f"{dims.width_mm}×{dims.depth_mm}" if dims.width_mm else None
        )
