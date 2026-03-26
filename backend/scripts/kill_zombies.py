"""
翔理論 - ゾンビプロセス殲滅スクリプト (Localhost Version)
"""
import asyncio
import sys
import os
import time

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

LOG_FILE = "scripts/kill_zombies_result.txt"

def log(msg):
    print(msg)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")

async def kill_zombies():
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write("")
    
    # Use localhost for local execution
    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
    ).replace("postgresql://", "postgresql+asyncpg://")

    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    log("=" * 70)
    log("翔理論 - ゾンビプロセス殲滅作戦")
    log("=" * 70)
    
    async with async_session() as db:
        # Find zombies
        log("検索中...")
        # 5分以上放置されているトランザクションを対象
        zombie_sql = text("""
            SELECT pid, state, query_start, query
            FROM pg_stat_activity 
            WHERE state IN ('active', 'idle in transaction')
              AND pid != pg_backend_pid()
              AND (now() - query_start) > interval '1 minute';
        """)
        
        try:
            res = await db.execute(zombie_sql)
            zombies = res.fetchall()
        except Exception as e:
            log(f"検索失敗: {e}")
            return
        
        if not zombies:
            log("ゾンビは見つかりませんでした。平和です。")
            return

        for z in zombies:
            log(f"発見: PID {z.pid} (開始: {z.query_start})")
            log(f"  Query: {str(z.query)[:50]}...")
            
            # Kill it
            try:
                kill_sql = text("SELECT pg_terminate_backend(:pid)")
                await db.execute(kill_sql, {"pid": z.pid})
                log("  -> 殲滅完了 (Terminated)")
            except Exception as e:
                log(f"  -> 失敗: {e}")
        
    await db.commit()
    log("\n作戦完了。")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(kill_zombies())
