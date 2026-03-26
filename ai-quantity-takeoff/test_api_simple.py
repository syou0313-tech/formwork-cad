#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""簡易APIテスト - エラー詳細を確認"""

import requests
import json

API_BASE = "http://localhost:8085"

def test_project_creation():
    """プロジェクト作成APIをテスト"""
    print("=== プロジェクト作成テスト ===")
    
    payload = {
        "name": "テストプロジェクト",
        "description": "デバッグ用テスト"
    }
    
    try:
        response = requests.post(f"{API_BASE}/api/projects/", json=payload)
        print(f"ステータスコード: {response.status_code}")
        print(f"レスポンス: {response.text}")
        
        if response.status_code == 200:
            project = response.json()
            print(f"✅ 成功: {project}")
            return project['id']
        else:
            print(f"❌ 失敗")
            return None
    except Exception as e:
        print(f"❌ 例外発生: {e}")
        import traceback
        traceback.print_exc()
        return None

if __name__ == "__main__":
    test_project_creation()
