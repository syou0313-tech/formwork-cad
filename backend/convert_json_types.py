"""
既存のJSONのtypeフィールドを、ラベル名から推測して正しい値に変換するスクリプト
翔理論: 実データを保持しつつ、分類を修正
"""
import json
import re
from pathlib import Path

JSON_PATH = Path(__file__).parent / "detected_structure.json"
OUTPUT_PATH = Path(__file__).parent / "detected_structure_v2.json"

# ラベルパターンからAIタイプを推測するルール
LABEL_TO_TYPE = [
    # 柱
    (r'^C\d+', 'COLUMN'),
    (r'^柱', 'COLUMN'),
    # 大梁
    (r'^G\d+', 'GIRDER'),
    (r'^Gx\d+', 'GIRDER'),
    (r'^Gy\d+', 'GIRDER'),
    (r'^大梁', 'GIRDER'),
    # 小梁
    (r'^B\d+', 'BEAM'),
    (r'^b\d+', 'BEAM'),
    (r'^小梁', 'BEAM'),
    # 壁
    (r'^W\d+', 'WALL'),
    (r'^EW\d+', 'WALL'),
    (r'^壁', 'WALL'),
    # スラブ
    (r'^S\d+', 'SLAB'),
    (r'^SL\d+', 'SLAB'),
    (r'^床', 'SLAB'),
    # 基礎
    (r'^F\d+', 'FOUNDATION'),
    (r'^基礎', 'FOUNDATION'),
    # 地中梁
    (r'^FG\d+', 'FOUNDATION_BEAM'),
    (r'^FGx\d+', 'FOUNDATION_BEAM'),
    (r'^FGy\d+', 'FOUNDATION_BEAM'),
    (r'^地中梁', 'FOUNDATION_BEAM'),
    # 階段
    (r'^ST\d+', 'STAIR'),
    (r'^STR\d+', 'STAIR'),
    (r'^階段', 'STAIR'),
    # ピット
    (r'^PIT\d+', 'PIT'),
    (r'^ピット', 'PIT'),
    # 土間
    (r'^DOM\d+', 'DOMA'),
    (r'^土間', 'DOMA'),
    # パラペット
    (r'^PAR\d+', 'PARAPET'),
    (r'^パラペット', 'PARAPET'),
    # 手摺壁
    (r'^HRW\d+', 'HANDRAIL_WALL'),
    (r'^手摺', 'HANDRAIL_WALL'),
    # 庇
    (r'^EVE\d+', 'EAVE'),
    (r'^庇', 'EAVE'),
    # 壁開口
    (r'^AW\d+', 'WALL_OPENING'),  # アルミ窓
    (r'^AD\d+', 'WALL_OPENING'),  # アルミドア
    (r'^SD\d+', 'WALL_OPENING'),  # スチールドア
    # Cross Section (壁の端部/小口) - これはWALLに含める
    (r'^CS\d+', 'WALL'),
]

def infer_type(label: str, current_type: str) -> str:
    """ラベルからtypeを推測する"""
    if not label or label == "?" or label == "Unknown":
        return current_type if current_type else "UNKNOWN"
    
    for pattern, inferred_type in LABEL_TO_TYPE:
        if re.match(pattern, label, re.IGNORECASE):
            return inferred_type
    
    # マッチしなかった場合は元のtypeを維持
    return current_type if current_type else "OTHER_LABELED"

def convert_json():
    with open(JSON_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    stats = {}
    
    for floor_name, floor_data in data.items():
        print(f"\n=== Processing {floor_name} ===")
        
        for section in ['columns', 'walls', 'beams', 'others']:
            for item in floor_data.get(section, []):
                label = item.get('label', '?')
                old_type = item.get('type', 'NONE')
                new_type = infer_type(label, old_type)
                item['type'] = new_type
                
                # 統計
                key = f"{old_type} -> {new_type}"
                stats[key] = stats.get(key, 0) + 1
                
                if old_type != new_type:
                    print(f"  [{section}] {label}: {old_type} -> {new_type}")
    
    # 保存
    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    print(f"\n=== Conversion Complete ===")
    print(f"Output: {OUTPUT_PATH}")
    print("\n=== Stats ===")
    for k, v in sorted(stats.items()):
        print(f"  {k}: {v}")

if __name__ == "__main__":
    convert_json()
