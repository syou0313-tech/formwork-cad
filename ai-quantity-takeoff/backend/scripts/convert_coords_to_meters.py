#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
モックデータの座標をピクセル単位からメートル単位に変換
"""
import json
import sys

def convert_coordinates_to_meters(json_path: str):
    """JSONファイルの座標をメートル単位に変換"""
    
    # JSONファイルを読み込み
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    # pixels_per_meterを取得
    px_per_m = data['drawing_spec']['pixels_per_meter']
    print(f"pixels_per_meter: {px_per_m}")
    
    # 各要素の座標を変換
    for elem in data['elements']:
        # geometryの座標を変換
        if 'geometry' in elem and 'coordinates' in elem['geometry']:
            new_coords = []
            for ring in elem['geometry']['coordinates']:
                new_ring = [[c[0] / px_per_m, c[1] / px_per_m] for c in ring]
                new_coords.append(new_ring)
            elem['geometry']['coordinates'] = new_coords
        
        # boundingBoxを変換
        if 'boundingBox' in elem:
            bbox = elem['boundingBox']
            elem['boundingBox'] = {
                'x': bbox['x'] / px_per_m,
                'y': bbox['y'] / px_per_m,
                'width': bbox['width'] / px_per_m,
                'height': bbox['height'] / px_per_m
            }
    
    # JSONファイルに書き込み
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    print(f"OK: Converted {len(data['elements'])} elements to meters")
    return len(data['elements'])

if __name__ == '__main__':
    json_path = 'backend/data/mock_detections/shinei_structure_elements.json'
    count = convert_coordinates_to_meters(json_path)
    print(f"Total: {count} elements converted")
