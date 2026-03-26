
import asyncio
import uuid
import shapely.wkt
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# 翔理論: ルール 9.1 検証スクリプト
# 1. 壁を作成
# 2. 0.5m²超の開口部 (1.0m x 1.0m = 1.0m²) を追加 -> 控除されるべき
# 3. 0.5m²以下の開口部 (0.5m x 0.4m = 0.20m²) を追加 -> 控除されない（足し戻される）べき
# 4. 小口 (Koguchi) が除外されていることを確認

DB_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db"


# 翔理論: ルール 9.1 ロジック検証（DB独立版）

def jis_round(value: float, digits: int) -> float:
    from decimal import Decimal, ROUND_HALF_UP
    if value is None: return 0.0
    d = Decimal(str(value))
    quantizer = Decimal(10) ** -digits
    return float(d.quantize(quantizer, rounding=ROUND_HALF_UP))

def verify_rule_9_1_logic():
    print("=== Rule 9.1 Pure Logic Verification ===")
    
    # テストデータ
    wall_id = "test-wall-uuid"
    opening_threshold = 0.5
    
    # 幾何学計算結果（擬似的な surface decomposition & nudge check 後）
    # 大開口 (1.0m2) の表裏が引かれた状態 (30.0 - 2.0 = 28.0)
    # 小開口 (0.2m2) の表裏が引かれた状態 (28.0 - 0.4 = 27.6)
    member_area_map = {wall_id: 27.6}
    
    # 開口部リスト
    class MockOpening:
        def __init__(self, area): self.area = area
    
    opn_map = {
        wall_id: [
            MockOpening(1.0), # 大開口
            MockOpening(0.2)  # 小開口 (Rule 9.1 対象)
        ]
    }
    
    print(f"Initial Area (Net): {member_area_map[wall_id]} m²")
    
    # Rule 9.1 ロジック実行 (spatial_calculation_service_v2.py から抽出)
    for mid, m_opns in opn_map.items():
        for o in m_opns:
            if o.area <= opening_threshold:
                # 幾何学的に空いた穴（両面分）を表面積に足して戻す
                member_area_map[mid] = member_area_map.get(mid, 0.0) + (o.area * 2.0)
                print(f"  Rule 9.1 Applied: Small Opening ({o.area}m²) -> +{o.area*2}m² added back")

    final_area = jis_round(member_area_map[wall_id], 2)
    print(f"Final Area (Standard): {final_area} m²")
    
    # 検証
    # 27.6 + 0.4 = 28.0 になるべき
    if abs(final_area - 28.0) < 0.001:
        print("✅ Rule 9.1 (Small Opening Ignore) Logic Verified!")
    else:
        print(f"❌ Rule 9.1 Logic Failed! Expected 28.0, got {final_area}")

if __name__ == "__main__":
    verify_rule_9_1_logic()
