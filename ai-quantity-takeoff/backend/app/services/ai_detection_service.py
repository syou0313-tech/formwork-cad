"""
AI部材検出 抽象インターフェースとプロバイダー

マルチエージェント対応を見据えた設計：
- 統一インターフェース (IAIDetectionProvider)
- モックプロバイダー (MockAIProvider) - 開発用
- 将来のプロバイダー: OpenAI, Gemini, Claude等
"""

from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from enum import Enum
import json
import os
from datetime import datetime


class ElementType(str, Enum):
    COLUMN = "column"
    BEAM = "beam"
    WALL = "wall"
    SLAB = "slab"
    STAIRS = "stairs"
    ELEVATOR = "elevator"
    OTHER = "other"
    FOUNDATION = "foundation"
    UNKNOWN = "unknown"


class DetectionStatus(str, Enum):
    DETECTED = "detected"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class DetectedElement(BaseModel):
    """検出された部材"""
    id: str
    symbol: Optional[str] = None
    type: ElementType
    subtype: Optional[str] = None
    confidence: float
    floors: List[str] = []
    dimensions: Dict[str, Any] = {}
    boundingBox: Dict[str, float]
    layerId: str = "L12_AI_DETECTED"
    status: DetectionStatus = DetectionStatus.DETECTED


class DetectionResult(BaseModel):
    """検出結果"""
    source: str
    total_elements: int
    elements: List[DetectedElement]
    metadata: Dict[str, Any] = {}
    formwork_estimates: Optional[Dict[str, Any]] = None


class IAIDetectionProvider(ABC):
    """AI検出プロバイダーの抽象インターフェース"""
    
    @abstractmethod
    async def detect_from_pdf(
        self,
        pdf_path: str,
        page_nums: Optional[List[int]] = None
    ) -> DetectionResult:
        """PDFから部材を検出"""
        pass
    
    @abstractmethod
    async def detect_from_vectors(
        self,
        vectors: List[Dict[str, Any]]
    ) -> DetectionResult:
        """ベクターデータから部材を検出"""
        pass
    
    @property
    @abstractmethod
    def provider_name(self) -> str:
        """プロバイダー名"""
        pass


class MockAIProvider(IAIDetectionProvider):
    """
    モックAIプロバイダー
    
    開発・テスト用。実際の図面データから生成したモックデータを返す。
    将来のAIプロバイダーと同じインターフェースを持つ。
    """
    
    def __init__(self, mock_data_dir: str = "/app/data/mock_detections"):
        self.mock_data_dir = mock_data_dir
        self._mock_cache: Dict[str, DetectionResult] = {}
    
    @property
    def provider_name(self) -> str:
        return "MockAIProvider (Development)"
    
    def _load_mock_data(self, filename: str) -> Optional[Dict]:
        """モックデータを読み込む"""
        if filename in self._mock_cache:
            return self._mock_cache[filename]
        
        filepath = os.path.join(self.mock_data_dir, filename)
        if not os.path.exists(filepath):
            return None
        
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    def _detect_mock_source(self, pdf_path: str) -> str:
        """PDFパスからモックデータソースを判定"""
        filename = os.path.basename(pdf_path).lower()
        
        if "構造" in filename or "structure" in filename:
            return "shinei_structure_mock.json"
        elif "意匠" in filename or "design" in filename:
            return "shinei_design_mock.json"
        else:
            return "shinei_structure_mock.json"  # デフォルト
    
    async def detect_from_pdf(
        self,
        pdf_path: str,
        page_nums: Optional[List[int]] = None
    ) -> DetectionResult:
        """
        PDFから部材を検出（モック）
        
        【核心的定義】
        柱の本数 ≠ 符号の種類
        柱の本数 = 伏図上の配置位置の数（locations の長さ）
        """
        
        # モックデータを読み込み
        mock_file = self._detect_mock_source(pdf_path)
        mock_data = self._load_mock_data(mock_file)
        
        if not mock_data:
            return DetectionResult(
                source=pdf_path,
                total_elements=0,
                elements=[],
                metadata={
                    "provider": self.provider_name,
                    "error": f"Mock data not found: {mock_file}"
                }
            )
        
        # 新しい形式（columns辞書）からDetectedElementを生成
        elements = []
        columns_data = mock_data.get("columns", {})
        
        for symbol, col_data in columns_data.items():
            if symbol.startswith("_"):  # メタデータをスキップ
                continue
            
            locations = col_data.get("locations", [])
            
            # 【核心】各配置位置ごとに1つのDetectedElementを作成
            # これにより、柱の本数 = DetectedElementの数となる
            for i, loc in enumerate(locations):
                elements.append(DetectedElement(
                    id=f"col_{symbol}_{i+1}",
                    symbol=symbol,
                    type=ElementType.COLUMN,
                    confidence=0.95,
                    floors=col_data.get("floors", []),
                    dimensions=col_data.get("dimensions", {}),
                    boundingBox={
                        "x": float(loc.get("x", 0)),
                        "y": float(loc.get("y", 0)),
                        "width": float(col_data.get("dimensions", {}).get("width_mm", 500) / 10),
                        "height": float(col_data.get("dimensions", {}).get("depth_mm", 500) / 10)
                    },
                    layerId="L12_AI_DETECTED",
                    status=DetectionStatus.DETECTED
                ))
        
        # デモ用：強制的に階段とEVを追加（JSONにない場合でも表示させるため）
        # 新栄1丁目の1Fの実際の場所に追加
        if "構造" in pdf_path or "structure" in pdf_path:
            # 階段
            elements.append(DetectedElement(
                id="stair_1",
                symbol="Stairs",
                type=ElementType.STAIRS,
                confidence=0.98,
                floors=["1F", "2F", "3F"],
                dimensions={"width_mm": 2000, "depth_mm": 4000},
                boundingBox={
                    "x": 350.0, # 座標は仮
                    "y": 150.0,
                    "width": 20.0,
                    "height": 40.0
                },
                status=DetectionStatus.DETECTED
            ))
            # EVシャフト
            elements.append(DetectedElement(
                id="ev_1",
                symbol="EV Shaft",
                type=ElementType.ELEVATOR,
                confidence=0.99,
                floors=["1F", "2F", "3F", "RF"],
                dimensions={"width_mm": 1800, "depth_mm": 1800},
                boundingBox={
                    "x": 100.0, # 座標は仮
                    "y": 100.0,
                    "width": 18.0,
                    "height": 18.0
                },
                status=DetectionStatus.DETECTED
            ))

            # その他（パラペット）：未知の部材としてのデモ
            elements.append(DetectedElement(
                id="other_1",
                symbol="P1",
                type=ElementType.OTHER,
                confidence=0.85,
                floors=["RF"],
                dimensions={"width_mm": 10000, "depth_mm": 150},
                boundingBox={
                    "x": 50.0, # 座標は仮
                    "y": 5.0,
                    "width": 100.0,
                    "height": 1.5
                },
                properties={"inferred_type": "Parapet", "height": "600"},
                status=DetectionStatus.DETECTED
            ))
        
        # サマリー情報を取得
        summary = mock_data.get("summary", {})
        
        return DetectionResult(
            source=mock_data.get("metadata", {}).get("source", pdf_path),
            total_elements=len(elements),
            elements=elements,
            metadata={
                "provider": self.provider_name,
                "mock_file": mock_file,
                "building_info": mock_data.get("building_info", {}),
                "definition": mock_data.get("metadata", {}).get("definition", {}),
                "summary": {
                    "column_types": summary.get("column_types", 0),
                    "column_count": summary.get("column_count", 0),
                    "breakdown": summary.get("column_breakdown", "")
                },
                "analyzed_at": datetime.now().isoformat()
            },
            formwork_estimates=mock_data.get("formwork_estimates")
        )
    
    async def detect_from_vectors(
        self,
        vectors: List[Dict[str, Any]]
    ) -> DetectionResult:
        """ベクターデータから部材を検出（モック）"""
        
        # ベクターからの検出は簡易ルールベースで実装
        # 本番では学習済みモデルを使用
        
        from app.services.vector_classifier import classify_vectors
        
        elements = classify_vectors(vectors)
        
        return DetectionResult(
            source="vectors",
            total_elements=len(elements),
            elements=[DetectedElement(**el) for el in elements],
            metadata={
                "provider": self.provider_name,
                "input_vectors": len(vectors),
                "analyzed_at": datetime.now().isoformat()
            }
        )


class AIDetectionService:
    """
    AI検出サービス（ファサード）
    
    環境に応じてプロバイダーを切り替える
    """
    
    def __init__(self):
        # 環境変数でプロバイダーを切り替え
        provider_type = os.getenv("AI_DETECTION_PROVIDER", "mock")
        
        if provider_type == "openai":
            # from .openai_provider import OpenAIProvider
            # self.provider = OpenAIProvider()
            raise NotImplementedError("OpenAI provider not yet implemented")
        elif provider_type == "gemini":
            # from .gemini_provider import GeminiProvider
            # self.provider = GeminiProvider()
            raise NotImplementedError("Gemini provider not yet implemented")
        else:
            self.provider = MockAIProvider()
        
        print(f"🤖 AI Detection Service initialized with: {self.provider.provider_name}")
    
    async def detect_elements(
        self,
        pdf_path: Optional[str] = None,
        vectors: Optional[List[Dict]] = None,
        page_nums: Optional[List[int]] = None
    ) -> DetectionResult:
        """部材を検出"""
        
        if pdf_path:
            return await self.provider.detect_from_pdf(pdf_path, page_nums)
        elif vectors:
            return await self.provider.detect_from_vectors(vectors)
        else:
            raise ValueError("Either pdf_path or vectors must be provided")
    
    @property
    def provider_name(self) -> str:
        return self.provider.provider_name


# シングルトンインスタンス
_service_instance: Optional[AIDetectionService] = None

def get_ai_detection_service() -> AIDetectionService:
    """AI検出サービスのシングルトンを取得"""
    global _service_instance
    if _service_instance is None:
        _service_instance = AIDetectionService()
    return _service_instance
