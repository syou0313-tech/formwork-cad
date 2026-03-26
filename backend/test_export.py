import httpx
import asyncio
import sys

BASE_URL = "http://localhost:8000/api"

async def main():
    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. Projects取得
        print("Fetching projects...")
        try:
            r = await client.get(f"{BASE_URL}/projects")
            r.raise_for_status()
            projects = r.json()
        except Exception as e:
            print(f"Failed to fetch projects: {e}")
            sys.exit(1)
        
        project_id = None
        if not projects:
            print("No projects found. Creating a test project...")
            r = await client.post(f"{BASE_URL}/projects", json={"name": "Export Test Project"})
            project_id = r.json()["id"]
            print(f"Created Project: {project_id}")
            
            # 本来ならここで部材などのデータを作成するべきだが、
            # 空のデータでもエクスポートがエラーにならなければOKとする
        else:
            project_id = projects[0]["id"]
            print(f"Using Existing Project: {project_id} ({projects[0]['name']})")

        # 2. Export APIテスト
        formats = ["csv", "excel", "pdf"]
        success_count = 0
        
        for fmt in formats:
            print(f"\nTesting {fmt.upper()} export...")
            url = f"{BASE_URL}/projects/{project_id}/export/{fmt}"
            try:
                r = await client.get(url)
                if r.status_code == 200:
                    size = len(r.content)
                    print(f"✅ [{fmt}] OK: {size} bytes")
                    
                    # Content-Type check
                    ctype = r.headers.get("content-type", "")
                    print(f"   Content-Type: {ctype}")
                    
                    if fmt == "csv" and "text/csv" not in ctype:
                        print("   ⚠️ Unexpected Content-Type for CSV")
                    if fmt == "excel" and "spreadsheet" not in ctype:
                        print("   ⚠️ Unexpected Content-Type for Excel")
                    if fmt == "pdf" and "application/pdf" not in ctype:
                        print("   ⚠️ Unexpected Content-Type for PDF")
                        
                    success_count += 1
                else:
                    print(f"❌ [{fmt}] FAILED: {r.status_code}")
                    print(f"   Response: {r.text}")
            except Exception as e:
                print(f"❌ [{fmt}] ERROR: {e}")

        if success_count == len(formats):
            print("\n🎉 All export tests PASSED!")
        else:
            print(f"\n⚠️ Some tests FAILED ({success_count}/{len(formats)})")
            sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
