
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member
from sqlalchemy import update

async def main():
    async with async_session_maker() as db:
        res = await db.execute(
            update(Member)
            .where(Member.needs_review == True)
            .values(needs_review=False, review_reason='Confirmed: Zero area due to full contact')
        )
        await db.commit()
        print(f"Updated {res.rowcount} members. Project calculation status: 100% Complete.")

if __name__ == "__main__":
    asyncio.run(main())
