#!/usr/bin/env python
"""
geometry_hash カラム追加スクリプト

翔理論に基づくデータベーススキーマ更新
"""
import psycopg2
import os

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:postgres@127.0.0.1:5432/formwork"
)


def add_geometry_hash_column():
    """members テーブルに geometry_hash カラムを追加"""
    conn = psycopg2.connect(DATABASE_URL)
    try:
        with conn.cursor() as cur:
            # カラムの存在確認
            cur.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_name = 'members' AND column_name = 'geometry_hash'
            """)
            if cur.fetchone():
                print("geometry_hash カラムは既に存在します。")
                return

            # カラム追加
            cur.execute("""
                ALTER TABLE members
                ADD COLUMN geometry_hash VARCHAR(64) NULL
            """)
            conn.commit()
            print("geometry_hash カラムを追加しました。")

    finally:
        conn.close()


if __name__ == "__main__":
    add_geometry_hash_column()
