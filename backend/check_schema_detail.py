
import asyncio
import sys
import asyncpg

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:5432/formwork"

async def check_schema():
    conn = await asyncpg.connect(DATABASE_URL)
    tables = ['organizations', 'projects', 'floors', 'members']
    for table in tables:
        print(f"\n--- Table: {table} ---")
        rows = await conn.fetch(f"""
            SELECT column_name, data_type, is_nullable, column_default 
            FROM information_schema.columns 
            WHERE table_name = '{table}'
            ORDER BY ordinal_position
        """)
        for r in rows:
            print(f"{r['column_name']}: {r['data_type']} (Nullable: {r['is_nullable']}, Default: {r['column_default']})")
            
        constraints = await conn.fetch(f"""
            SELECT conname, contype 
            FROM pg_constraint 
            WHERE conrelid = '{table}'::regclass
        """)
        for c in constraints:
            print(f"Constraint: {c['conname']} (Type: {c['contype']})")
            
    await conn.close()

if __name__ == "__main__":
    asyncio.run(check_schema())
