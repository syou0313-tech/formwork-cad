"""
JACICエクスポーター検証テスト
"""

import sys
import os

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

def test_jacic_exporter():
    """JACICエクスポーターのテスト"""
    print("=" * 60)
    print("テスト: JACICエクスポーター")
    print("=" * 60)
    
    try:
        from app.services.jacic_exporter import JACICExporter
        from app.db.models import EstimationItem
        from uuid import uuid4
        from datetime import datetime
        
        # テストデータ作成
        now = datetime.now()
        items = [
            EstimationItem(
                id=uuid4(),
                project_id=uuid4(),
                code="03-01-01",
                name="壁型枠（打放し）",
                unit="m2",
                quantity=100.5,
                unit_price=5000.0,
                material_cost=2000.0,
                labor_cost=2500.0,
                expense_cost=500.0,
                is_compound=False,
                source_id=None,
                is_locked=False,
                parent_id=None,
                created_at=now,
                updated_at=now
            ),
            EstimationItem(
                id=uuid4(),
                project_id=uuid4(),
                code="03-02-02",
                name="スラブ型枠（普通合板）",
                unit="m2",
                quantity=250.0,
                unit_price=4500.0,
                material_cost=1800.0,
                labor_cost=2200.0,
                expense_cost=500.0,
                is_compound=False,
                source_id=None,
                is_locked=False,
                parent_id=None,
                created_at=now,
                updated_at=now
            ),
        ]
        
        # エクスポート実行
        exporter = JACICExporter()
        csv_bytes = exporter.export_to_jacic_bcs(items)
        
        # 結果確認
        assert csv_bytes is not None
        assert len(csv_bytes) > 0
        
        # Shift-JISデコード
        csv_text = csv_bytes.decode('shift-jis')
        
        # ヘッダー確認
        assert "工種コード" in csv_text
        assert "種別コード" in csv_text
        assert "細別コード" in csv_text
        assert "名称" in csv_text
        assert "単位" in csv_text
        assert "数量" in csv_text
        assert "単価" in csv_text
        assert "金額" in csv_text
        
        # データ確認
        assert "壁型枠" in csv_text
        assert "スラブ型枠" in csv_text
        assert "100.50" in csv_text
        assert "250.00" in csv_text
        
        # コードマッピング確認
        assert "03" in csv_text  # 型枠工事
        assert "01" in csv_text  # 壁型枠
        assert "02" in csv_text  # スラブ型枠
        
        print("✅ JACICエクスポート: 正常動作")
        print(f"   出力サイズ: {len(csv_bytes)}バイト")
        print(f"   項目数: {len(items)}件")
        
        # CSV内容をプレビュー
        lines = csv_text.split('\n')
        print(f"\n   CSVプレビュー（最初の3行）:")
        for i, line in enumerate(lines[:3]):
            print(f"   {i+1}: {line[:80]}...")
        
        return True
        
    except Exception as e:
        print(f"❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """全テストを実行"""
    print("\n🧪 JACICエクスポーター 検証テスト開始\n")
    
    success = test_jacic_exporter()
    
    print("\n" + "=" * 60)
    print("テスト結果")
    print("=" * 60)
    
    if success:
        print("🎉 全てのテストが成功しました！")
        return 0
    else:
        print("⚠️  テストが失敗しました")
        return 1

if __name__ == "__main__":
    exit(main())
