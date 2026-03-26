"""
Agent 1: 図面種別判定エージェント

PDFページの種別を判定し、処理ルートを決定する。

【スタブ実装】
現在はモック応答を返す。Gemini Vision API契約後に実装予定。
"""

from typing import Optional, List
from pydantic import BaseModel
from enum import Enum


class DrawingType(str, Enum):
    """図面種別"""
    STRUCTURAL = "structural"      # 構造図
    DESIGN = "design"             # 意匠図
    SECTION = "section"           # 断面図
    SPECIFICATION = "specification"  # 仕様書
    REINFORCEMENT = "reinforcement"  # 配筋図
    UNKNOWN = "unknown"


class DrawingClassificationResult(BaseModel):
    """図面種別判定結果"""
    drawing_type: DrawingType
    sub_type: Optional[str] = None  # floor_plan, elevation, detail
    confidence: float
    detected_elements: List[str]
    reasoning: str


# プロンプトテンプレート（API契約後に使用）
DRAWING_CLASSIFICATION_PROMPT = """
あなたは建築図面の専門家です。
この画像が何の図面か判定してください。

【判定基準】
- 構造図 (structural): 柱・梁符号(C1, G1等)、配筋表記、通り芯
- 意匠図 (design): 仕上げ表記、建具記号
- 断面図 (section): レベル表記、GL表記
- 仕様書 (specification): 文字のみ、表形式
- 配筋図 (reinforcement): 鉄筋径表記(D13, D19等)

【必須出力】JSON形式
{
    "drawing_type": "structural",
    "sub_type": "floor_plan",
    "confidence": 0.95,
    "detected_elements": ["柱符号", "梁符号", "通り芯"],
    "reasoning": "C1-C5、G1-G3の構造符号が確認できるため構造図と判定"
}
"""


class DrawingClassificationAgent:
    """
    図面種別判定エージェント
    
    【役割】
    PDFページを画像として受け取り、図面の種類を判定する。
    判定結果に基づいて後続のエージェント処理を決定する。
    """
    
    def __init__(self, api_key: Optional[str] = None):
        """
        Args:
            api_key: Gemini API Key（未設定時はスタブモード）
        """
        self.api_key = api_key
        self.is_stub_mode = api_key is None
    
    async def classify(self, image: bytes) -> DrawingClassificationResult:
        """
        図面種別を判定する
        
        Args:
            image: 画像バイナリデータ
            
        Returns:
            DrawingClassificationResult: 判定結果
        """
        if self.is_stub_mode:
            return self._stub_response()
        
        # TODO: Gemini Vision API実装
        # result = await self._call_gemini_vision(image, DRAWING_CLASSIFICATION_PROMPT)
        # return DrawingClassificationResult(**result)
        
        return self._stub_response()
    
    def _stub_response(self) -> DrawingClassificationResult:
        """スタブ応答（開発・テスト用）"""
        return DrawingClassificationResult(
            drawing_type=DrawingType.STRUCTURAL,
            sub_type="floor_plan",
            confidence=0.95,
            detected_elements=["柱符号", "梁符号", "通り芯", "寸法表記"],
            reasoning="[STUB] 開発モード: 構造図（伏図）として仮判定"
        )
    
    async def _call_gemini_vision(self, image: bytes, prompt: str) -> dict:
        """
        Gemini Vision API呼び出し
        
        【実装予定】
        import google.generativeai as genai
        genai.configure(api_key=self.api_key)
        model = genai.GenerativeModel('gemini-1.5-pro-vision')
        response = await model.generate_content_async([prompt, image])
        return json.loads(response.text)
        """
        raise NotImplementedError("Gemini Vision API未契約")
