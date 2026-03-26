#!/usr/bin/env python3
"""
OpenAPI仕様書を生成するスクリプト

使用方法:
    python scripts/generate_openapi.py
"""
import sys
import os
import json

# プロジェクトルートをPYTHONPATHに追加
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app.main import app

if __name__ == "__main__":
    # OpenAPIスキーマを取得
    openapi_schema = app.openapi()
    
    # openapi.jsonを出力
    output_path = os.path.join(os.path.dirname(__file__), '..', 'openapi.json')
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(openapi_schema, f, indent=2, ensure_ascii=False)
    
    print(f"✅ OpenAPI schema generated: {output_path}")
    print(f"📊 Paths: {len(openapi_schema.get('paths', {}))}")
    print(f"📦 Schemas: {len(openapi_schema.get('components', {}).get('schemas', {}))}")
