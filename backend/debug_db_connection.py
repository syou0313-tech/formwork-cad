import asyncio
import asyncpg

async def main():
    # Try localhost:5434 with 'postgres' password
    url = "postgresql://postgres:postgres@localhost:5434/formwork"
    print(f"Connecting to {url}...")
    try:
        conn = await asyncpg.connect(url)
        print("Success! (postgres/postgres)")
        await conn.close()
    except Exception as e:
        print(f"Failed (postgres/postgres): {e}")

    # Try localhost:5434 with 'password' password
    url = "postgresql://postgres:password@localhost:5434/formwork"
    print(f"Connecting to {url}...")
    try:
        conn = await asyncpg.connect(url)
        print("Success! (postgres/password)")
        await conn.close()
    except Exception as e:
        print(f"Failed (postgres/password): {e}")

if __name__ == "__main__":
    asyncio.run(main())
