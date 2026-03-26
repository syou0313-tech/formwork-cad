"""
モックデータ拡張スクリプト
1階のデータを複製して2階、3階のデータを生成する
"""

import json
import copy
from pathlib import Path

# ファイルパス
MOCK_DATA_PATH = Path(__file__).parent.parent / "data" / "mock_detections" / "shinei_structure_meters.json"

def expand_mock_data():
    """1階のデータを複製して2階、3階を生成"""
    
    print("=" * 80)
    print("🏗️  モックデータ拡張スクリプト")
    print("=" * 80)
    
    # JSONファイル読み込み
    print(f"\n📄 JSONファイル読み込み: {MOCK_DATA_PATH}")
    with open(MOCK_DATA_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    original_elements = data['elements']
    print(f"✅ 元データ: {len(original_elements)} 個の要素")
    
    # 1階データの確認
    floor_1_elements = [e for e in original_elements if e.get('floor') == '1F']
    print(f"   - 1階: {len(floor_1_elements)} 個")
    
    # 2階データの生成
    print("\n🏗️  2階データ生成中...")
    floor_2_elements = []
    for element in floor_1_elements:
        new_element = copy.deepcopy(element)
        
        # IDを変更（重複回避）
        original_id = new_element['id']
        new_element['id'] = f"{original_id}_2F"
        
        # 階情報を更新
        new_element['floor'] = '2F'
        new_element['floor_level_mm'] = 2800
        new_element['page'] = 2
        
        # 部材名を更新（オプション）
        if 'member_name' in new_element:
            new_element['member_name'] = f"{new_element['member_name']}_2F"
        
        floor_2_elements.append(new_element)
    
    print(f"✅ 2階: {len(floor_2_elements)} 個の要素を生成")
    
    # 3階データの生成
    print("\n🏗️  3階データ生成中...")
    floor_3_elements = []
    for element in floor_1_elements:
        new_element = copy.deepcopy(element)
        
        # IDを変更（重複回避）
        original_id = new_element['id']
        new_element['id'] = f"{original_id}_3F"
        
        # 階情報を更新
        new_element['floor'] = '3F'
        new_element['floor_level_mm'] = 5600
        new_element['page'] = 3
        
        # 部材名を更新（オプション）
        if 'member_name' in new_element:
            new_element['member_name'] = f"{new_element['member_name']}_3F"
        
        floor_3_elements.append(new_element)
    
    print(f"✅ 3階: {len(floor_3_elements)} 個の要素を生成")
    
    # 全要素を統合
    all_elements = original_elements + floor_2_elements + floor_3_elements
    data['elements'] = all_elements
    
    # メタデータを更新
    data['total_elements'] = len(all_elements)
    
    # type_summaryを更新
    type_counts = {}
    for element in all_elements:
        element_type = element['type']
        type_counts[element_type] = type_counts.get(element_type, 0) + 1
    
    data['type_summary'] = type_counts
    
    print("\n📊 更新後のサマリー:")
    print(f"   - 総要素数: {data['total_elements']}")
    for elem_type, count in type_counts.items():
        print(f"   - {elem_type}: {count} 個")
    
    # JSONファイルに書き込み
    print(f"\n💾 JSONファイル保存中: {MOCK_DATA_PATH}")
    with open(MOCK_DATA_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    print("\n" + "=" * 80)
    print("✅ モックデータ拡張完了")
    print("=" * 80)
    
    return {
        'total_elements': len(all_elements),
        'floor_1': len(floor_1_elements),
        'floor_2': len(floor_2_elements),
        'floor_3': len(floor_3_elements),
        'type_summary': type_counts
    }

if __name__ == "__main__":
    result = expand_mock_data()
    print(f"\n📈 結果: {result}")
