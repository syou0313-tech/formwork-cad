"""
Agent 2: 部材検出エージェント

構造部材（柱、梁、壁、スラブ）を検出する。

【スタブ実装】
現在はモック応答を返す。Gemini Vision API契約後に実装予定。
"""

from typing import Optional, List, Dict
from pydantic import BaseModel
from enum import Enum


class MemberType(str, Enum):
    """部材種別"""
    COLUMN = "column"
    BEAM = "beam"
    GIRDER = "girder"
    WALL = "wall"
    SLAB = "slab"
    STAIR = "stair"


class GridPosition(BaseModel):
    """グリッド位置"""
    x: str  # ①, ②, ③, ...
    y: str  # A, B, C, ...


class DetectedMember(BaseModel):
    """検出された部材"""
    symbol: str  # C1, G1, W1, etc.
    member_type: MemberType
    grid_position: GridPosition
    floors: List[str]  # ["1F", "2F", "3F"]
    confidence: float
    reasoning: str


class MemberDetectionResult(BaseModel):
    """部材検出結果"""
    columns: List[DetectedMember] = []
    beams: List[DetectedMember] = []
    girders: List[DetectedMember] = []
    walls: List[DetectedMember] = []
    slabs: List[DetectedMember] = []
    total_count: int
    detection_confidence: float


# プロンプトテンプレート
MEMBER_DETECTION_PROMPT = """
あなたはプロの構造設計士です。
この構造図から全ての構造部材を検出してください。

【検出対象】
1. 柱 (C1, C2, ...): 丸または四角で囲まれた符号
2. 大梁 (G1, G2, ...): 主要な梁
3. 小梁 (B1, B2, ...): 二次的な梁
4. 壁 (W1, ...): 斜線ハッチングされた領域
5. スラブ (S1, ...): 面積を持つ領域

【座標システム】
- X軸: ①, ②, ③, ... (丸数字)
- Y軸: A, B, C, ... (アルファベット)

【出力形式】JSON
{
    "columns": [
        {
            "symbol": "C1",
            "member_type": "column",
            "grid_position": {"x": "①", "y": "A"},
            "floors": ["1F", "2F", "3F"],
            "confidence": 0.92,
            "reasoning": "通り芯①-Aの交点に柱符号C1を確認"
        }
    ],
    "beams": [...],
    "walls": [...],
    "total_count": 50,
    "detection_confidence": 0.90
}
"""


class MemberDetectionAgent:
    """
    部材検出エージェント
    
    【役割】
    構造図から柱・梁・壁・スラブを検出し、座標と階情報を取得する。
    """
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key
        self.is_stub_mode = api_key is None
    
    async def detect_all(self, image: bytes) -> MemberDetectionResult:
        """全部材を検出"""
        if self.is_stub_mode:
            return self._stub_response()
        
        # TODO: Gemini Vision API実装
        return self._stub_response()
    
    async def detect_columns(self, image: bytes) -> List[DetectedMember]:
        """柱のみ検出"""
        result = await self.detect_all(image)
        return result.columns
    
    async def detect_beams(self, image: bytes) -> List[DetectedMember]:
        """梁のみ検出"""
        result = await self.detect_all(image)
        return result.beams + result.girders
    
    async def detect_walls(self, image: bytes) -> List[DetectedMember]:
        """壁のみ検出"""
        result = await self.detect_all(image)
        return result.walls
    
    async def detect_slabs(self, image: bytes) -> List[DetectedMember]:
        """スラブのみ検出"""
        result = await self.detect_all(image)
        return result.slabs
    
    def _stub_response(self) -> MemberDetectionResult:
        """スタブ応答"""
        columns = [
            DetectedMember(
                symbol="C1",
                member_type=MemberType.COLUMN,
                grid_position=GridPosition(x="①", y="A"),
                floors=["1F", "2F", "3F"],
                confidence=0.95,
                reasoning="[STUB] 柱C1を検出"
            ),
            DetectedMember(
                symbol="C2",
                member_type=MemberType.COLUMN,
                grid_position=GridPosition(x="⑤", y="A"),
                floors=["1F", "2F", "3F"],
                confidence=0.93,
                reasoning="[STUB] 柱C2を検出"
            )
        ]
        
        beams = [
            DetectedMember(
                symbol="G1",
                member_type=MemberType.GIRDER,
                grid_position=GridPosition(x="①", y="A"),
                floors=["2F", "3F"],
                confidence=0.90,
                reasoning="[STUB] 大梁G1を検出"
            )
        ]
        
        walls = [
            DetectedMember(
                symbol="W1",
                member_type=MemberType.WALL,
                grid_position=GridPosition(x="①", y="A"),
                floors=["1F", "2F", "3F"],
                confidence=0.88,
                reasoning="[STUB] 壁W1を検出"
            )
        ]
        
        return MemberDetectionResult(
            columns=columns,
            beams=[],
            girders=beams,
            walls=walls,
            slabs=[],
            total_count=len(columns) + len(beams) + len(walls),
            detection_confidence=0.90
        )
