"""
マルチエージェントオーケストレーター

4つのエージェントを統合し、図面からの完全自動積算パイプラインを実行する。

【処理フロー】
1. Agent 1: 図面種別判定
2. Agent 2: 部材検出
3. Agent 3: 寸法抽出
4. Agent 4: 開口読み取り
5. DBに保存 → Agent 5: 積算計算 → Agent 6: ダブルチェック
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel
import asyncio
from datetime import datetime

from .drawing_classification import DrawingClassificationAgent, DrawingClassificationResult, DrawingType
from .member_detection import MemberDetectionAgent, MemberDetectionResult, DetectedMember
from .dimension_extraction import DimensionExtractionAgent, DimensionExtractionResult
from .opening_detection import OpeningDetectionAgent, OpeningDetectionResult


class ProcessingStage(BaseModel):
    """処理ステージ"""
    stage_name: str
    status: str  # pending, running, completed, failed
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class ProcessingResult(BaseModel):
    """全体処理結果"""
    project_id: str
    drawing_id: str
    
    # 各ステージの結果
    classification: Optional[DrawingClassificationResult] = None
    members: Optional[MemberDetectionResult] = None
    dimensions: List[DimensionExtractionResult] = []
    openings: List[OpeningDetectionResult] = []
    
    # メタデータ
    stages: List[ProcessingStage] = []
    is_stub_mode: bool = True
    processed_at: str
    total_processing_time_ms: int


class MultiAgentOrchestrator:
    """
    マルチエージェントオーケストレーター
    
    【役割】
    4つのAIエージェントを順次/並列実行し、
    図面からの完全自動データ抽出を行う。
    
    【スタブモード】
    API未契約時はスタブ応答を返す。
    実際のデータベース保存は行わない。
    """
    
    def __init__(self, api_key: Optional[str] = None):
        """
        Args:
            api_key: Gemini API Key（未設定時はスタブモード）
        """
        self.api_key = api_key
        self.is_stub_mode = api_key is None
        
        # エージェント初期化
        self.drawing_classifier = DrawingClassificationAgent(api_key)
        self.member_detector = MemberDetectionAgent(api_key)
        self.dimension_extractor = DimensionExtractionAgent(api_key)
        self.opening_detector = OpeningDetectionAgent(api_key)
    
    async def process_drawing(
        self,
        project_id: str,
        drawing_id: str,
        image: bytes
    ) -> ProcessingResult:
        """
        図面を処理する（完全パイプライン）
        
        Args:
            project_id: プロジェクトID
            drawing_id: 図面ID
            image: 画像バイナリデータ
            
        Returns:
            ProcessingResult: 処理結果
        """
        start_time = datetime.now()
        stages: List[ProcessingStage] = []
        
        # ===== Stage 1: 図面種別判定 =====
        stage1 = ProcessingStage(
            stage_name="図面種別判定",
            status="running",
            started_at=datetime.now().isoformat()
        )
        stages.append(stage1)
        
        try:
            classification = await self.drawing_classifier.classify(image)
            stage1.status = "completed"
            stage1.completed_at = datetime.now().isoformat()
            stage1.result = {"drawing_type": classification.drawing_type.value}
        except Exception as e:
            stage1.status = "failed"
            stage1.error = str(e)
            classification = None
        
        # 構造図以外はスキップ
        if classification and classification.drawing_type != DrawingType.STRUCTURAL:
            return ProcessingResult(
                project_id=project_id,
                drawing_id=drawing_id,
                classification=classification,
                stages=stages,
                is_stub_mode=self.is_stub_mode,
                processed_at=datetime.now().isoformat(),
                total_processing_time_ms=int((datetime.now() - start_time).total_seconds() * 1000)
            )
        
        # ===== Stage 2: 部材検出 =====
        stage2 = ProcessingStage(
            stage_name="部材検出",
            status="running",
            started_at=datetime.now().isoformat()
        )
        stages.append(stage2)
        
        try:
            members = await self.member_detector.detect_all(image)
            stage2.status = "completed"
            stage2.completed_at = datetime.now().isoformat()
            stage2.result = {"total_count": members.total_count}
        except Exception as e:
            stage2.status = "failed"
            stage2.error = str(e)
            members = None
        
        # ===== Stage 3: 寸法抽出（並列実行） =====
        stage3 = ProcessingStage(
            stage_name="寸法抽出",
            status="running",
            started_at=datetime.now().isoformat()
        )
        stages.append(stage3)
        
        dimensions: List[DimensionExtractionResult] = []
        if members:
            try:
                # 全部材に対して並列で寸法抽出
                all_members = members.columns + members.beams + members.girders + members.walls + members.slabs
                
                dim_tasks = [
                    self.dimension_extractor.extract_dimensions(
                        image=image,
                        member_symbol=m.symbol,
                        member_type=m.member_type.value
                    )
                    for m in all_members
                ]
                
                dimensions = await asyncio.gather(*dim_tasks)
                stage3.status = "completed"
                stage3.completed_at = datetime.now().isoformat()
                stage3.result = {"extracted_count": len(dimensions)}
            except Exception as e:
                stage3.status = "failed"
                stage3.error = str(e)
        
        # ===== Stage 4: 開口読み取り =====
        stage4 = ProcessingStage(
            stage_name="開口読み取り",
            status="running",
            started_at=datetime.now().isoformat()
        )
        stages.append(stage4)
        
        openings: List[OpeningDetectionResult] = []
        if members:
            try:
                # 壁に対して開口検出
                opening_tasks = [
                    self.opening_detector.detect_openings(
                        image=image,
                        wall_symbol=w.symbol
                    )
                    for w in members.walls
                ]
                
                openings = await asyncio.gather(*opening_tasks)
                stage4.status = "completed"
                stage4.completed_at = datetime.now().isoformat()
                stage4.result = {
                    "walls_processed": len(openings),
                    "total_openings": sum(o.total_count for o in openings)
                }
            except Exception as e:
                stage4.status = "failed"
                stage4.error = str(e)
        
        # 処理時間計算
        end_time = datetime.now()
        processing_time_ms = int((end_time - start_time).total_seconds() * 1000)
        
        return ProcessingResult(
            project_id=project_id,
            drawing_id=drawing_id,
            classification=classification,
            members=members,
            dimensions=list(dimensions),
            openings=list(openings),
            stages=stages,
            is_stub_mode=self.is_stub_mode,
            processed_at=end_time.isoformat(),
            total_processing_time_ms=processing_time_ms
        )
    
    async def process_pdf(
        self,
        project_id: str,
        pdf_bytes: bytes
    ) -> List[ProcessingResult]:
        """
        PDFファイルを処理する
        
        Args:
            project_id: プロジェクトID
            pdf_bytes: PDFバイナリデータ
            
        Returns:
            List[ProcessingResult]: ページごとの処理結果
        """
        # TODO: PDF to Image変換を実装
        # from pdf2image import convert_from_bytes
        # images = convert_from_bytes(pdf_bytes)
        
        # スタブ: 1ページ分のみ処理
        dummy_image = b"dummy_image_data"
        result = await self.process_drawing(
            project_id=project_id,
            drawing_id="page_1",
            image=dummy_image
        )
        
        return [result]
