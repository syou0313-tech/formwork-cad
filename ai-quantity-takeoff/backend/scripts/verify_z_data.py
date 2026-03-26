
import psycopg2
import os
from typing import Dict, Any

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/formwork_db")

def verify_db():
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor()
    
    # 通常の空間テーブル (floorカラム使用)
    standard_tables = ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs', 'spatial_foundations']
    # 階段は start_floor を使用
    stair_table = 'spatial_stairs'
    
    print("--- データベース検証 ---")
    for t in standard_tables:
        try:
            cur.execute(f"SELECT count(*) FROM {t}")
            count = cur.fetchone()[0]
            print(f"テーブル {t}: {count} 件")
            
            if count > 0:
                cur.execute(f"SELECT floor_level_mm, z_offset_mm, height_mm, floor FROM {t} LIMIT 1")
                row = cur.fetchone()
                print(f"  Z軸データ (FL, Offset, Height, Floor): {row}")
        except Exception as e:
            print(f"テーブル {t}: エラー - {e}")
            conn.rollback()
    
    # 階段テーブル（start_floor使用）
    try:
        cur.execute(f"SELECT count(*) FROM {stair_table}")
        count = cur.fetchone()[0]
        print(f"テーブル {stair_table}: {count} 件")
        
        if count > 0:
            cur.execute(f"SELECT floor_level_mm, z_offset_mm, height_mm, start_floor FROM {stair_table} LIMIT 1")
            row = cur.fetchone()
            print(f"  Z軸データ (FL, Offset, Height, StartFloor): {row}")
    except Exception as e:
        print(f"テーブル {stair_table}: エラー - {e}")
        conn.rollback()
            
    # 階層マスター
    cur.execute("SELECT floor_name, floor_level_mm FROM floor_master ORDER BY order_index")
    floors = cur.fetchall()
    print(f"Floor Master: {floors}")
    
    conn.close()

if __name__ == "__main__":
    verify_db()
