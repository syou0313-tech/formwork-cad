"""
型枠積算API検証テスト

formwork_from_db_service が height_mm を正しく使用しているかを検証
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.formwork_from_db_service import get_formwork_from_db_service

# テスト用プロジェクトID
DEMO_PROJECT_ID = "550e8400-e29b-41d4-a716-446655440000"

def test_formwork_calculation():
    print("=" * 60)
    print("型枠積算計算テスト (height_mm 使用確認)")
    print("=" * 60)
    
    service = get_formwork_from_db_service()
    result = service.calculate_project_formwork(DEMO_PROJECT_ID)
    
    print(f"\nプロジェクトID: {result.project_id}")
    print(f"計算日時: {result.calculated_at}")
    
    print("\n--- 集計結果 ---")
    print(f"柱: {result.columns}")
    print(f"梁: {result.beams}")
    print(f"壁: {result.walls}")
    print(f"スラブ: {result.slabs}")
    print(f"階段: {result.stairs}")
    
    print(f"\n総型枠面積: {result.total_formwork_sqm} m2")
    print(f"控除面積: {result.total_deduction_sqm} m2")
    print(f"純面積: {result.net_formwork_sqm} m2")
    
    print("\n--- 詳細データ (最初の5件) ---")
    for d in result.details[:5]:
        print(f"  [{d.member_type}] {d.member_name or 'N/A'} | Floor: {d.floor} | height_mm: {d.height_mm} | 型枠: {d.net_formwork_sqm} m2")
    
    # 検証: height_mm が使用されていることを確認
    print("\n--- 検証 ---")
    columns_with_height = [d for d in result.details if d.member_type == "column" and d.height_mm]
    if columns_with_height:
        sample = columns_with_height[0]
        expected_area = 2 * ((sample.width_mm or 0) + (sample.depth_mm or 0)) / 1000 * (sample.height_mm or 3000) / 1000
        print(f"[CHECK] 柱サンプル: {sample.member_name}")
        print(f"  寸法: {sample.width_mm}mm x {sample.depth_mm}mm, 高さ: {sample.height_mm}mm")
        print(f"  期待型枠面積: {expected_area:.4f} m2")
        print(f"  実際の型枠面積: {sample.net_formwork_sqm:.4f} m2")
        
        if abs(expected_area - sample.net_formwork_sqm) < 0.01:
            print("  [OK] height_mm が正しく使用されています")
        else:
            print("  [WARN] 計算結果に差異あり")
    else:
        print("[INFO] height_mmを持つ柱データがありません")
    
    print("\n" + "=" * 60)
    print("テスト完了")
    print("=" * 60)

if __name__ == "__main__":
    test_formwork_calculation()
