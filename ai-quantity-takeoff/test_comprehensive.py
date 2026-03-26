#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
総合テストスクリプト - 完全なE2Eフローをテスト
Gemini APIクォータ超過を回避するため、モックデータを使用
"""

import requests
import json
import time
import sys
import io

# Windows環境でのUnicode出力を強制
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

API_BASE = "http://localhost:8085"

def test_project_creation():
    """プロジェクト作成APIをテスト"""
    print("\n=== テスト1: プロジェクト作成 ===")
    
    payload = {
        "name": "総合テストプロジェクト",
        "description": "Supabase依存削除後の総合テスト"
    }
    
    response = requests.post(f"{API_BASE}/api/projects/", json=payload)
    print(f"ステータスコード: {response.status_code}")
    
    if response.status_code == 200:
        project = response.json()
        print(f"✅ プロジェクト作成成功: {project['id']}")
        print(f"   名前: {project['name']}")
        return project['id']
    else:
        print(f"❌ プロジェクト作成失敗: {response.text}")
        return None

def test_project_list():
    """プロジェクト一覧APIをテスト"""
    print("\n=== テスト2: プロジェクト一覧取得 ===")
    
    response = requests.get(f"{API_BASE}/api/projects/")
    print(f"ステータスコード: {response.status_code}")
    
    if response.status_code == 200:
        projects = response.json()
        print(f"✅ プロジェクト一覧取得成功: {len(projects)}件")
        for p in projects:
            print(f"   - {p['name']} (ID: {p['id']})")
        return True
    else:
        print(f"❌ プロジェクト一覧取得失敗: {response.text}")
        return False

def test_cad_data_save(project_id):
    """CADデータ保存APIをテスト"""
    print("\n=== テスト3: CADデータ保存 ===")
    
    # モックCADデータ（Fabric.js形式）
    cad_data = {
        "version": "5.3.0",
        "objects": [
            {
                "type": "rect",
                "left": 100,
                "top": 100,
                "width": 200,
                "height": 150,
                "fill": "rgba(200, 200, 200, 0.5)",
                "stroke": "black",
                "strokeWidth": 2
            },
            {
                "type": "text",
                "text": "テストルーム",
                "left": 200,
                "top": 175,
                "fontSize": 14,
                "fill": "black"
            }
        ]
    }
    
    payload = {
        "data": cad_data,
        "thumbnail": None
    }
    
    response = requests.post(
        f"{API_BASE}/api/projects/{project_id}/cad-data",
        json=payload
    )
    print(f"ステータスコード: {response.status_code}")
    
    if response.status_code == 200:
        result = response.json()
        print(f"✅ CADデータ保存成功")
        print(f"   メッセージ: {result.get('message', 'N/A')}")
        return True
    else:
        print(f"❌ CADデータ保存失敗: {response.text}")
        return False

def test_cad_data_load(project_id):
    """CADデータ読み込みAPIをテスト"""
    print("\n=== テスト4: CADデータ読み込み ===")
    
    response = requests.get(f"{API_BASE}/api/projects/{project_id}/cad-data")
    print(f"ステータスコード: {response.status_code}")
    
    if response.status_code == 200:
        result = response.json()
        if result.get('data'):
            print(f"✅ CADデータ読み込み成功")
            print(f"   オブジェクト数: {len(result['data'].get('objects', []))}")
            return True
        else:
            print(f"⚠️  CADデータが空です")
            return False
    else:
        print(f"❌ CADデータ読み込み失敗: {response.text}")
        return False

def test_estimation_create(project_id):
    """積算項目作成APIをテスト"""
    print("\n=== テスト5: 積算項目作成 ===")
    
    import uuid
    items = [
        {
            "id": str(uuid.uuid4()),
            "project_id": project_id,
            "name": "スラブ型枠",
            "unit": "m2",
            "quantity": 100.5,
            "unit_price": 5000,
            "is_compound": False
        },
        {
            "id": str(uuid.uuid4()),
            "project_id": project_id,
            "name": "壁型枠",
            "unit": "m2",
            "quantity": 50.0,
            "unit_price": 6000,
            "is_compound": False
        }
    ]
    
    response = requests.post(
        f"{API_BASE}/api/estimation/batch",
        json=items
    )
    print(f"ステータスコード: {response.status_code}")
    
    if response.status_code == 200:
        result = response.json()
        print(f"✅ 積算項目作成成功: {len(items)}件")
        return True
    else:
        print(f"❌ 積算項目作成失敗: {response.text}")
        return False

def test_estimation_list(project_id):
    """積算項目一覧APIをテスト"""
    print("\n=== テスト6: 積算項目一覧取得 ===")
    
    response = requests.get(f"{API_BASE}/api/estimation/", params={"project_id": project_id})
    print(f"ステータスコード: {response.status_code}")
    
    if response.status_code == 200:
        items = response.json()
        print(f"✅ 積算項目一覧取得成功: {len(items)}件")
        for item in items:
            print(f"   - {item['name']}: {item['quantity']} {item['unit']}")
        return True
    else:
        print(f"❌ 積算項目一覧取得失敗: {response.text}")
        return False

def test_pdf_analysis_mock():
    """PDF分析APIをテスト（モックモード）"""
    print("\n=== テスト7: PDF分析（モック） ===")
    
    # 既存のPDFファイルを使用
    pdf_path = "backend/uploads/blueprint_design.pdf"
    
    try:
        with open(pdf_path, 'rb') as f:
            files = {'file': ('test_blueprint.pdf', f, 'application/pdf')}
            response = requests.post(f"{API_BASE}/api/analyze", files=files)
        
        print(f"ステータスコード: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            print(f"✅ PDF分析成功")
            
            # 結果の検証
            visual_data = result.get('visual_data', {})
            metadata = visual_data.get('metadata', {})
            
            print(f"   モックモード: {metadata.get('mock', False)}")
            print(f"   検出された部屋数: {len(visual_data.get('rooms', []))}")
            print(f"   スケール: {visual_data.get('scale_info', {}).get('raw_text', 'N/A')}")
            
            # モックデータの検証
            if metadata.get('mock'):
                print(f"   ✅ モックデータが正しく返されました")
            
            return True
        else:
            print(f"❌ PDF分析失敗: {response.text}")
            return False
    
    except FileNotFoundError:
        print(f"⚠️  テスト用PDFファイルが見つかりません: {pdf_path}")
        print(f"   このテストをスキップします")
        return True  # ファイルがない場合はスキップ扱い
    except Exception as e:
        print(f"❌ 例外発生: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """総合テストのメイン処理"""
    print("=" * 60)
    print("総合テスト開始 - Supabase依存削除後の完全なE2Eフロー")
    print("=" * 60)
    
    results = []
    
    # テスト1: プロジェクト作成
    project_id = test_project_creation()
    results.append(("プロジェクト作成", project_id is not None))
    
    if not project_id:
        print("\n❌ プロジェクト作成に失敗したため、テストを中断します")
        return
    
    # テスト2: プロジェクト一覧
    results.append(("プロジェクト一覧取得", test_project_list()))
    
    # テスト3: CADデータ保存
    results.append(("CADデータ保存", test_cad_data_save(project_id)))
    
    # テスト4: CADデータ読み込み
    results.append(("CADデータ読み込み", test_cad_data_load(project_id)))
    
    # テスト5: 積算項目作成
    results.append(("積算項目作成", test_estimation_create(project_id)))
    
    # テスト6: 積算項目一覧
    results.append(("積算項目一覧取得", test_estimation_list(project_id)))
    
    # テスト7: PDF分析（モック）
    results.append(("PDF分析（モック）", test_pdf_analysis_mock()))
    
    # 結果サマリー
    print("\n" + "=" * 60)
    print("テスト結果サマリー")
    print("=" * 60)
    
    for test_name, result in results:
        status = "✅ 成功" if result else "❌ 失敗"
        print(f"{test_name}: {status}")
    
    success_count = sum(1 for _, result in results if result)
    total_count = len(results)
    
    print(f"\n成功率: {success_count}/{total_count} ({success_count/total_count*100:.1f}%)")
    
    if success_count == total_count:
        print("\n🎉 全てのテストが成功しました！")
        print(f"作成されたプロジェクトID: {project_id}")
    else:
        print("\n⚠️  一部のテストが失敗しました")

if __name__ == "__main__":
    main()
