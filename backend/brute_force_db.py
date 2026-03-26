
import asyncio
import asyncpg
import sys

# Candidates
passwords = ["postgres", "password", "admin", "root", "123456", "mysql", "formwork", ""]
db_name = "formwork"
user = "postgres"
host = "localhost"
port = 5432

async def check(pwd):
    print(f"Trying password: '{pwd}' ... ", end="")
    try:
        conn = await asyncpg.connect(user=user, password=pwd, database=db_name, host=host, port=port)
        print("SUCCESS! 🎉")
        await conn.close()
        return True
    except Exception as e:
        print(f"Failed ({str(e).splitlines()[0]})")
        return False

async def main():
    print(f"Brute forcing DB: {db_name} @ {host}:{port} user={user}")
    for p in passwords:
        if await check(p):
            print(f"\nFOUND PASSWORD: '{p}'")
            return
    print("\nALL FAILED.")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
