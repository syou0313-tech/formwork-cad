"""
翔理論 - データベース低速化要因徹底調査スクリプト
"""
import asyncio
import sys
import os
import time

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

LOG_FILE = "scripts/investigation_result.txt"

def log(msg):
    print(msg)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")

async def investigate():
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write("")
    
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    log("=" * 70)
    log("翔理論 - DB低速化要因調査レポート")
    log("=" * 70)
    
    async with async_session() as db:
        # 1. Active Locks & Blocking
        log("\n【1. ロックとブロッキング競合の調査】")
        locks_sql = text("""
            SELECT 
                pid, 
                usename, 
                state, 
                wait_event_type, 
                wait_event, 
                query_start, 
                query 
            FROM pg_stat_activity 
            WHERE pid != pg_backend_pid() 
              AND (state = 'active' OR state = 'idle in transaction')
            ORDER BY query_start;
        """)
        res = await db.execute(locks_sql)
        rows = res.fetchall()
        if not rows:
            log("  現在アクティブな他セッション: なし")
        else:
            for r in rows:
                log(f"  PID: {r.pid} | User: {r.usename} | State: {r.state}")
                log(f"    Wait: {r.wait_event_type}/{r.wait_event}")
                log(f"    Query: {str(r.query)[:100]}...")

        # 2. Table Size & Indices
        log("\n【2. テーブル統計とインデックス調査 (members)】")
        # Count
        count_res = await db.execute(text("SELECT count(*) FROM members"))
        count = count_res.scalar()
        log(f"  総レコード数: {count} 件")
        
        # Indices
        idx_sql = text("""
            SELECT indexname, indexdef 
            FROM pg_indexes 
            WHERE tablename = 'members';
        """)
        res = await db.execute(idx_sql)
        log("  定義済みインデックス:")
        for r in res.fetchall():
            log(f"    - {r.indexname}")
            
        # 3. Triggers
        log("\n【3. トリガーの調査 (members)】")
        trig_sql = text("""
            SELECT tgname, proname 
            FROM pg_trigger t
            JOIN pg_proc p ON t.tgfoid = p.oid
            WHERE tgrelid = 'members'::regclass
              AND NOT tgisinternal;
        """)
        res = await db.execute(trig_sql)
        rows = res.fetchall()
        if not rows:
            log("  ユーザー定義トリガー: なし")
        else:
            for r in rows:
                log(f"    ! DETECTED ! -> Trigger: {r.tgname} (Func: {r.proname})")

        # 4. Long Transaction Check
        log("\n【4. 長時間トランザクションの有無】")
        long_tx_sql = text("""
            SELECT pid, now() - xact_start as duration, query 
            FROM pg_stat_activity 
            WHERE state IN ('idle in transaction', 'active') 
            ORDER BY duration DESC 
            LIMIT 5;
        """)
        res = await db.execute(long_tx_sql)
        for r in res.fetchall():
            log(f"  {r.duration} | PID: {r.pid} | {str(r.query)[:50]}...")

        # 5. Toast / Geometry Verify (Sample)
        log("\n【5. ジオメトリサイズのサンプリング (Top 5)】")
        size_sql = text("""
            SELECT id, pg_column_size(solid_geometry) as size_bytes 
            FROM members 
            WHERE solid_geometry IS NOT NULL 
            ORDER BY size_bytes DESC 
            LIMIT 5;
        """)
        res = await db.execute(size_sql)
        for r in res.fetchall():
            log(f"  ID: {r.id} | Size: {r.size_bytes / 1024:.2f} KB")

    log("\n調査完了。")

if __name__ == "__main__":
    asyncio.run(investigate())
