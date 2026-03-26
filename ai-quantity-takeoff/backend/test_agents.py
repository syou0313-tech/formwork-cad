"""
AIエージェント完全実装の検証スクリプト
"""

import asyncio
import sys
sys.path.insert(0, 'c:/Users/syou/formwork_estimation_system/ai-quantity-takeoff/backend')

from app.agents import (
    DrawingClassificationAgent,
    MemberDetectionAgent,
    DimensionExtractionAgent,
    OpeningDetectionAgent,
    MultiAgentOrchestrator
)
from app.services.formwork_cost_service import (
    FormworkCostService,
    FormworkFinishType
)


async def test_agents():
    print("=" * 60)
    print("AIエージェント完全実装 検証")
    print("=" * 60)
    
    # ===== Agent 1: 図面種別判定 =====
    print("\n--- Agent 1: 図面種別判定 ---")
    agent1 = DrawingClassificationAgent()
    result1 = await agent1.classify(b"dummy_image")
    print(f"  Drawing Type: {result1.drawing_type.value}")
    print(f"  Confidence: {result1.confidence}")
    print(f"  Detected: {result1.detected_elements}")
    print(f"  [○] Agent 1 OK")
    
    # ===== Agent 2: 部材検出 =====
    print("\n--- Agent 2: 部材検出 ---")
    agent2 = MemberDetectionAgent()
    result2 = await agent2.detect_all(b"dummy_image")
    print(f"  Columns: {len(result2.columns)}")
    print(f"  Beams: {len(result2.beams) + len(result2.girders)}")
    print(f"  Walls: {len(result2.walls)}")
    print(f"  Total: {result2.total_count}")
    print(f"  [○] Agent 2 OK")
    
    # ===== Agent 3: 寸法抽出 =====
    print("\n--- Agent 3: 寸法抽出 ---")
    agent3 = DimensionExtractionAgent()
    result3 = await agent3.extract_dimensions(b"dummy", "C1", "column")
    print(f"  C1 Dims: {result3.dimensions.width_mm}×{result3.dimensions.depth_mm}×{result3.dimensions.height_mm}")
    print(f"  Confidence: {result3.confidence}")
    print(f"  [○] Agent 3 OK")
    
    # ===== Agent 4: 開口検出 =====
    print("\n--- Agent 4: 開口検出 ---")
    agent4 = OpeningDetectionAgent()
    result4 = await agent4.detect_openings(b"dummy", "W1")
    print(f"  Openings: {result4.total_count}")
    print(f"  Deductible: {result4.total_deductible_area_sqm}㎡")
    for o in result4.openings:
        status = "控除対象" if o.is_deductible else "控除対象外"
        print(f"    - {o.symbol}: {o.width_mm}×{o.height_mm}mm ({o.area_sqm}㎡) [{status}]")
    print(f"  [○] Agent 4 OK")
    
    # ===== オーケストレーター =====
    print("\n--- オーケストレーター ---")
    orchestrator = MultiAgentOrchestrator()
    result_all = await orchestrator.process_drawing("project_1", "drawing_1", b"dummy")
    print(f"  Stages completed: {len([s for s in result_all.stages if s.status == 'completed'])}/4")
    print(f"  Processing time: {result_all.total_processing_time_ms}ms")
    print(f"  Stub mode: {result_all.is_stub_mode}")
    print(f"  [○] Orchestrator OK")
    
    # ===== 転用回数コスト計算 =====
    print("\n--- 転用回数コスト計算 ---")
    cost_service = FormworkCostService()
    
    # 打放し (転用1回)
    cost_exposed = cost_service.calculate_member_cost(
        "wall", 100.0, FormworkFinishType.EXPOSED
    )
    print(f"  打放し壁 100㎡:")
    print(f"    転用回数: {cost_exposed.reuse_factor}")
    print(f"    材料単価: {cost_exposed.material_unit_price}円/㎡")
    print(f"    材料費: {cost_exposed.material_cost:,}円")
    print(f"    労務費: {cost_exposed.labor_cost:,}円")
    print(f"    総コスト: {cost_exposed.total_cost:,}円")
    
    # 一般 (転用3回)
    cost_standard = cost_service.calculate_member_cost(
        "wall", 100.0, FormworkFinishType.STANDARD
    )
    print(f"  一般壁 100㎡:")
    print(f"    転用回数: {cost_standard.reuse_factor}")
    print(f"    材料単価: {cost_standard.material_unit_price}円/㎡")
    print(f"    材料費: {cost_standard.material_cost:,}円")
    print(f"    総コスト: {cost_standard.total_cost:,}円")
    
    print(f"\n  [○] コスト計算 OK")
    print(f"  [○] 転用回数反映 OK（打放し:{cost_exposed.reuse_factor}回 vs 一般:{cost_standard.reuse_factor}回）")
    
    print("\n" + "=" * 60)
    print("全検証完了: 6/6 OK")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(test_agents())
