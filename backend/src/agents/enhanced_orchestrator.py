# 翔理論: EnhancedOrchestrator - マルチエージェント協調
# ディープリサーチレポートに基づく See-Think-Confirm ループの実装

import asyncio
import cv2
import numpy as np
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
import logging
import json

# 相対インポート
try:
    from ..services.image_preprocessor import ImagePreprocessor
    from ..services.confidence_scorer import CompositeConfidenceMetric, CCMResult, ConfidenceTier
    from .grid_scout import GridScout, GridSystem
    from .shape_hunter import ShapeHunter, DetectedShape
    from .struct_mind import StructMind, InferredMember
except ImportError:
    # 直接実行時
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from services.image_preprocessor import ImagePreprocessor
    from services.confidence_scorer import CompositeConfidenceMetric, CCMResult, ConfidenceTier
    from agents.grid_scout import GridScout, GridSystem
    from agents.shape_hunter import ShapeHunter, DetectedShape
    from agents.struct_mind import StructMind, InferredMember

logger = logging.getLogger(__name__)


@dataclass
class DetectionResult:
    """検出結果"""
    member_type: str
    label: str
    center: Tuple[float, float]
    bounding_box: Tuple[int, int, int, int]
    width_mm: float
    depth_mm: float
    grid_x: str
    grid_y: str
    ccm: float
    tier: str
    detection_method: str  # "visual", "shape", "inferred"
    confidence: float
    warnings: List[str] = field(default_factory=list)


@dataclass
class AnalysisReport:
    """解析レポート"""
    image_path: str
    grid_system: Optional[GridSystem] = None
    detected_members: List[DetectionResult] = field(default_factory=list)
    inferred_members: List[InferredMember] = field(default_factory=list)
    auto_accept_count: int = 0
    review_required_count: int = 0
    rejected_count: int = 0
    processing_time_ms: float = 0.0
    warnings: List[str] = field(default_factory=list)


class EnhancedOrchestrator:
    """
    強化版オーケストレーター
    
    See-Think-Confirm ループによるマルチエージェント協調
    
    エージェント構成:
    - GridScout: グリッド検出（知覚）
    - ShapeHunter: 形状検出（知覚）
    - StructMind: 構造推論（推論）
    - CCMScorer: 確信度評価（検証）
    """
    
    def __init__(
        self,
        scale_mm_per_pixel: float = 35.0,
        rescan_threshold: float = 0.3  # 低閾値再スキャン
    ):
        """
        Args:
            scale_mm_per_pixel: スケール
            rescan_threshold: 再スキャンの閾値
        """
        self.scale = scale_mm_per_pixel
        self.rescan_threshold = rescan_threshold
        
        # エージェント初期化
        self.preprocessor = ImagePreprocessor()
        self.grid_scout = GridScout()
        self.shape_hunter = ShapeHunter(scale_mm_per_pixel=scale_mm_per_pixel)
        self.struct_mind = StructMind(scale_mm_per_pixel=scale_mm_per_pixel)
        self.ccm_scorer = CompositeConfidenceMetric()
        
        logger.info("EnhancedOrchestrator 初期化完了")
    
    async def analyze(self, image_path: str) -> AnalysisReport:
        """
        See-Think-Confirm ループで画像を解析
        
        1. See: GridScout + ShapeHunter
        2. Think: StructMind（除外推論）
        3. Confirm: CCM評価 + 低閾値再スキャン
        """
        import time
        start_time = time.time()
        
        report = AnalysisReport(image_path=image_path)
        
        try:
            # 画像読み込み
            image = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
            if image is None:
                raise FileNotFoundError(f"画像が見つかりません: {image_path}")
            
            logger.info(f"解析開始: {image_path}")
            
            # ========== Phase 1: SEE（見る） ==========
            logger.info("Phase 1: SEE（グリッド・形状検出）")
            
            # 画像前処理
            enhanced = self.preprocessor.enhance_for_detection(image)
            
            # グリッド検出
            grid_system = self.grid_scout.build_grid_system(enhanced)
            report.grid_system = grid_system
            
            # 形状検出
            hunt_result = self.shape_hunter.hunt(enhanced)
            classified = hunt_result["classified"]
            
            logger.info(f"  グリッド: X={len(grid_system.x_lines)}, Y={len(grid_system.y_lines)}")
            logger.info(f"  形状検出: 柱候補={len(classified['columns'])}, 壁候補={len(classified['walls'])}")
            
            # ========== Phase 2: THINK（考える） ==========
            logger.info("Phase 2: THINK（構造的推論）")
            
            # 除外推論
            inference_result = self.struct_mind.infer_missing_members(
                grid_system, classified
            )
            inferred_columns = inference_result["inferred_columns"]
            report.inferred_members = inferred_columns
            
            logger.info(f"  推論された欠損柱: {len(inferred_columns)} 本")
            
            # ========== Phase 3: CONFIRM（確認） ==========
            logger.info("Phase 3: CONFIRM（CCM評価・再スキャン）")
            
            # 検出された柱を評価
            for i, shape in enumerate(classified["columns"]):
                result = self._evaluate_and_create_result(
                    shape, grid_system, "COLUMN", f"C?-{i+1}", "shape"
                )
                report.detected_members.append(result)
                self._update_tier_count(report, result.tier)
            
            # 検出された壁を評価
            for i, shape in enumerate(classified["walls"]):
                result = self._evaluate_and_create_result(
                    shape, grid_system, "WALL", f"W?-{i+1}", "shape"
                )
                report.detected_members.append(result)
                self._update_tier_count(report, result.tier)
            
            # 推論された柱を評価
            for inferred in inferred_columns:
                result = self._create_inferred_result(inferred)
                report.detected_members.append(result)
                self._update_tier_count(report, result.tier)
            
            # ========== Phase 4: RESCAN（再スキャン） ==========
            # 推論された柱の位置を低閾値で再スキャン
            if inferred_columns:
                logger.info("Phase 4: RESCAN（低閾値再スキャン）")
                rescanned = await self._rescan_inferred_positions(
                    image, inferred_columns, grid_system
                )
                for res in rescanned:
                    report.detected_members.append(res)
                    self._update_tier_count(report, res.tier)
            
        except Exception as e:
            logger.error(f"解析エラー: {e}")
            report.warnings.append(f"解析エラー: {str(e)}")
        
        report.processing_time_ms = (time.time() - start_time) * 1000
        
        logger.info(f"解析完了: {report.processing_time_ms:.0f}ms")
        logger.info(f"  Auto-Accept: {report.auto_accept_count}")
        logger.info(f"  Review Required: {report.review_required_count}")
        logger.info(f"  Rejected: {report.rejected_count}")
        
        return report
    
    def _evaluate_and_create_result(
        self,
        shape: DetectedShape,
        grid_system: GridSystem,
        member_type: str,
        label: str,
        method: str
    ) -> DetectionResult:
        """
        形状をCCM評価してDetectionResultを作成
        """
        # グリッド情報取得
        nearest_intersection = self._find_nearest_intersection(
            shape.center, grid_system.intersections
        )
        
        grid_x = nearest_intersection.x_label if nearest_intersection else "?"
        grid_y = nearest_intersection.y_label if nearest_intersection else "?"
        is_on_grid = nearest_intersection is not None
        
        grid_distance = 0
        if nearest_intersection:
            grid_distance = np.sqrt(
                (shape.center[0] - nearest_intersection.x_coord) ** 2 +
                (shape.center[1] - nearest_intersection.y_coord) ** 2
            ) * self.scale
        
        # CCM評価用データ
        member_data = {
            "shape_confidence": shape.confidence,
            "is_filled": shape.is_filled,
            "has_label": False,
            "aspect_ratio": shape.aspect_ratio,
            "size_mm": (shape.width_mm, shape.depth_mm),
            "is_on_grid": is_on_grid,
            "grid_distance_mm": grid_distance,
            "num_connected_beams": 0,  # TODO: 梁接続数
            "is_at_intersection": is_on_grid,
            "span_would_exceed": False,
            "is_load_path_required": False
        }
        
        ccm_result = self.ccm_scorer.evaluate_member(member_data)
        
        return DetectionResult(
            member_type=member_type,
            label=label,
            center=shape.center,
            bounding_box=shape.bounding_box,
            width_mm=shape.width_mm,
            depth_mm=shape.depth_mm,
            grid_x=grid_x,
            grid_y=grid_y,
            ccm=ccm_result.ccm,
            tier=ccm_result.tier.value,
            detection_method=method,
            confidence=ccm_result.ccm,
            warnings=[]
        )
    
    def _create_inferred_result(self, inferred: InferredMember) -> DetectionResult:
        """
        推論された部材からDetectionResultを作成
        """
        return DetectionResult(
            member_type=inferred.member_type,
            label=f"C?-{inferred.grid_x}{inferred.grid_y}",
            center=inferred.position,
            bounding_box=(0, 0, 0, 0),
            width_mm=500,  # 推定値
            depth_mm=500,
            grid_x=inferred.grid_x,
            grid_y=inferred.grid_y,
            ccm=inferred.confidence,
            tier=ConfidenceTier.REVIEW_REQUIRED.value,
            detection_method="inferred",
            confidence=inferred.confidence,
            warnings=[inferred.reasoning]
        )
    
    def _find_nearest_intersection(self, point, intersections, max_distance=100):
        """最も近いグリッド交点を探す"""
        min_dist = float('inf')
        nearest = None
        
        for inter in intersections:
            dist = np.sqrt(
                (point[0] - inter.x_coord) ** 2 +
                (point[1] - inter.y_coord) ** 2
            )
            if dist < min_dist and dist < max_distance:
                min_dist = dist
                nearest = inter
        
        return nearest
    
    def _update_tier_count(self, report: AnalysisReport, tier: str):
        """ティア別カウント更新"""
        if tier == "auto_accept":
            report.auto_accept_count += 1
        elif tier == "review":
            report.review_required_count += 1
        else:
            report.rejected_count += 1
    
    async def _rescan_inferred_positions(
        self,
        image: np.ndarray,
        inferred_members: List[InferredMember],
        grid_system: GridSystem
    ) -> List[DetectionResult]:
        """
        推論された位置を低閾値で再スキャン
        """
        results = []
        
        # 低コントラスト版のShapeHunterを使用
        low_threshold_hunter = ShapeHunter(
            min_area=200,  # より小さい面積も検出
            scale_mm_per_pixel=self.scale
        )
        
        for inferred in inferred_members:
            x, y = int(inferred.position[0]), int(inferred.position[1])
            
            # ROI抽出
            roi_size = 100
            x1 = max(0, x - roi_size)
            y1 = max(0, y - roi_size)
            x2 = min(image.shape[1], x + roi_size)
            y2 = min(image.shape[0], y + roi_size)
            
            roi = image[y1:y2, x1:x2]
            
            if roi.size > 0:
                # 再スキャン
                hunt_result = low_threshold_hunter.hunt(roi)
                
                if hunt_result["classified"]["columns"]:
                    # 見つかった！
                    shape = hunt_result["classified"]["columns"][0]
                    
                    # 座標を元画像に変換
                    adjusted_center = (
                        shape.center[0] + x1,
                        shape.center[1] + y1
                    )
                    
                    result = DetectionResult(
                        member_type="COLUMN",
                        label=f"C?-{inferred.grid_x}{inferred.grid_y}-rescan",
                        center=adjusted_center,
                        bounding_box=shape.bounding_box,
                        width_mm=shape.width_mm,
                        depth_mm=shape.depth_mm,
                        grid_x=inferred.grid_x,
                        grid_y=inferred.grid_y,
                        ccm=0.7,  # 再スキャンで発見した場合は0.7
                        tier=ConfidenceTier.REVIEW_REQUIRED.value,
                        detection_method="rescan",
                        confidence=0.7,
                        warnings=["低閾値再スキャンで発見"]
                    )
                    results.append(result)
                    
                    logger.info(f"  再スキャンで発見: {inferred.grid_x}-{inferred.grid_y}")
        
        return results
    
    def to_json(self, report: AnalysisReport) -> str:
        """
        解析レポートをJSON形式で出力
        """
        data = {
            "image_path": report.image_path,
            "processing_time_ms": report.processing_time_ms,
            "summary": {
                "auto_accept": report.auto_accept_count,
                "review_required": report.review_required_count,
                "rejected": report.rejected_count,
                "total": len(report.detected_members)
            },
            "grid": {
                "x_lines": len(report.grid_system.x_lines) if report.grid_system else 0,
                "y_lines": len(report.grid_system.y_lines) if report.grid_system else 0,
                "intersections": len(report.grid_system.intersections) if report.grid_system else 0
            },
            "members": [
                {
                    "type": m.member_type,
                    "label": m.label,
                    "center": m.center,
                    "grid": f"{m.grid_x}-{m.grid_y}",
                    "size_mm": [m.width_mm, m.depth_mm],
                    "ccm": m.ccm,
                    "tier": m.tier,
                    "method": m.detection_method,
                    "warnings": m.warnings
                }
                for m in report.detected_members
            ],
            "warnings": report.warnings
        }
        
        return json.dumps(data, ensure_ascii=False, indent=2)


# テスト用スクリプト
if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python enhanced_orchestrator.py <image_path>")
        sys.exit(1)
    
    logging.basicConfig(level=logging.INFO)
    
    image_path = sys.argv[1]
    print(f"解析中: {image_path}")
    
    orchestrator = EnhancedOrchestrator()
    
    # 非同期実行
    report = asyncio.run(orchestrator.analyze(image_path))
    
    print("\n=== 解析結果 ===")
    print(orchestrator.to_json(report))
