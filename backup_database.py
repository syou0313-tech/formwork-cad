"""
データベースの完全バックアップを作成
"""
import shutil
import os
from datetime import datetime

# バックアップファイル名
timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
source_db = 'data/formwork_estimation.db'
backup_db = f'data/formwork_estimation_backup_{timestamp}.db'

# バックアップ実行
if os.path.exists(source_db):
    shutil.copy2(source_db, backup_db)
    print(f"✓ バックアップ作成成功: {backup_db}")
    
    # ファイルサイズ確認
    size = os.path.getsize(backup_db)
    print(f"  ファイルサイズ: {size:,} bytes ({size/1024:.2f} KB)")
else:
    print(f"✗ エラー: {source_db} が見つかりません")
