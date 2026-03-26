#!/usr/bin/env python3
"""
構造図ベクターを分析し、部材を識別してモックデータを生成する
"""
import json
import os
from typing import List, Dict, Any
import math

def load_vectors(json_path: str) -> List[Dict]:
    """ベクターJSONを読み込む"""
    with open(json_path, 'r', encoding='utf-8') as f:
        return json.load(f)

def calculate_bounding_box(points: List[List[float]]) -> Dict:
    """ポイント配列から境界ボックスを計算"""
    if not points:
        return {"x": 0, "y": 0, "width": 0, "height": 0}
    
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    
    return {
        "x": min_x,
        "y": min_y,
        "width": max_x - min_x,
        "height": max_y - min_y
    }

def is_rectangle(points: List[List[float]], tolerance: float = 10) -> bool:
    """ポイント配列が矩形かどうかを判定"""
    if len(points) < 4 or len(points) > 5:
        return False
    
    # 最初と最後が近い（閉じている）ことを確認
    if len(points) == 5:
        first = points[0]
        last = points[4]
        if math.sqrt((first[0] - last[0])**2 + (first[1] - last[1])**2) > tolerance:
            return False
        points = points[:4]
    
    # 各辺が水平または垂直かチェック
    for i in range(4):
        p1 = points[i]
        p2 = points[(i + 1) % 4]
        dx = abs(p1[0] - p2[0])
        dy = abs(p1[1] - p2[1])
        if dx > tolerance and dy > tolerance:
            return False
    
    return True

def classify_element(bbox: Dict, points: List[List[float]]) -> str:
    """境界ボックスから部材タイプを推定"""
    width = bbox["width"]
    height = bbox["height"]
    
    # サイズに基づく分類（PDF座標系、1単位≒1ポイント≒0.35mm）
    max_dim = max(width, height)
    min_dim = min(width, height)
    aspect_ratio = max_dim / max(min_dim, 1)
    
    # 柱：正方形に近い小さな矩形（500mm以下 ≒ 1400ポイント以下）
    if is_rectangle(points) and max_dim < 1400 and aspect_ratio < 2:
        return "column"
    
    # 壁：細長い矩形
    if is_rectangle(points) and aspect_ratio > 5:
        return "wall"
    
    # 梁：直線（2点）または細長いポリライン
    if len(points) == 2 and max_dim > 500:
        return "beam"
    
    # スラブ：大きな閉じた多角形
    area = width * height
    if area > 10000 and len(points) > 4:
        return "slab"
    
    return "unknown"

def detect_elements_from_vectors(vectors: List[Dict]) -> List[Dict]:
    """ベクターから部材を検出"""
    elements = []
    id_counter = 0
    
    # 矩形パターンを探す
    rectangles = []
    
    for v in vectors:
        points = v.get("points", [])
        if not points:
            continue
        
        bbox = calculate_bounding_box(points)
        
        # 小さすぎるものはスキップ
        if bbox["width"] < 10 and bbox["height"] < 10:
            continue
        
        element_type = classify_element(bbox, points)
        
        if element_type != "unknown":
            id_counter += 1
            elements.append({
                "id": f"mock_{id_counter}",
                "type": element_type,
                "confidence": 0.85 if element_type in ["column", "wall"] else 0.7,
                "boundingBox": bbox,
                "sourceVectorIds": [v.get("id", f"v_{id_counter}")],
                "page": v.get("page", 0),
                "layerId": "L12_AI_DETECTED",
                "status": "detected",
                "dimensions": {
                    "width_mm": round(bbox["width"] * 0.35),  # ポイントをmmに概算変換
                    "height_mm": round(bbox["height"] * 0.35)
                }
            })
    
    return elements

def merge_nearby_elements(elements: List[Dict], threshold: float = 20) -> List[Dict]:
    """近接する同一タイプの要素をマージ"""
    # 簡易実装：同じ位置の重複を除去
    seen = set()
    merged = []
    
    for el in elements:
        key = (
            el["type"],
            round(el["boundingBox"]["x"] / threshold),
            round(el["boundingBox"]["y"] / threshold)
        )
        if key not in seen:
            seen.add(key)
            merged.append(el)
    
    return merged

def main():
    # ベクター読み込み
    input_path = "/app/data/mock_detections/shinei_structure_vectors.json"
    
    if not os.path.exists(input_path):
        print(f"Error: {input_path} not found")
        return
    
    print(f"Loading vectors from: {input_path}")
    vectors = load_vectors(input_path)
    print(f"Loaded {len(vectors)} vectors")
    
    # 部材検出
    print("\nDetecting elements...")
    elements = detect_elements_from_vectors(vectors)
    print(f"Detected {len(elements)} elements")
    
    # 重複除去
    elements = merge_nearby_elements(elements)
    print(f"After merging: {len(elements)} elements")
    
    # 統計
    type_counts = {}
    for el in elements:
        t = el["type"]
        type_counts[t] = type_counts.get(t, 0) + 1
    
    print("\nElement types:")
    for t, count in sorted(type_counts.items(), key=lambda x: -x[1]):
        print(f"  {t}: {count}")
    
    # サンプル出力
    print("\nFirst 5 elements:")
    for i, el in enumerate(elements[:5]):
        print(f"  {i}: {el['type']} at ({el['boundingBox']['x']:.0f}, {el['boundingBox']['y']:.0f})")
        print(f"      size: {el['dimensions']['width_mm']}mm x {el['dimensions']['height_mm']}mm")
    
    # 保存
    output_path = "/app/data/mock_detections/shinei_structure_elements.json"
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump({
            "source": "新栄1丁目構造図",
            "total_vectors": len(vectors),
            "total_elements": len(elements),
            "type_summary": type_counts,
            "elements": elements
        }, f, ensure_ascii=False, indent=2)
    
    print(f"\nElements saved to: {output_path}")
    print(f"File size: {os.path.getsize(output_path)} bytes")

if __name__ == "__main__":
    main()
