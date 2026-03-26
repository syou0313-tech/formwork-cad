
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, text

async def check():
    async with async_session_maker() as db:
        res = await db.execute(text("""
            SELECT m.id, m.name, m.review_reason, f.name as floor_name
            FROM members m 
            JOIN floors f ON m.floor_id = f.id 
            WHERE m.needs_review = TRUE
        """))
        rows = res.all()
        print(f"--- NEEDS REVIEW ({len(rows)}) ---")
        for r in rows:
            print(f"Floor: {r.floor_name} | Name: {r.name:5} | Reason: {r.review_reason} | ID: {r.id}")

if __name__ == "__main__":
    asyncio.run(check())
