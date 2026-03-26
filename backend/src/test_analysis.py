import httpx
import asyncio
from reportlab.pdfgen import canvas
import os
import io

BASE_URL = "http://localhost:8000/api"

async def main():
    print("Creating dummy PDF...")
    pdf_buffer = io.BytesIO()
    c = canvas.Canvas(pdf_buffer)
    c.drawString(100, 750, "Test Architectural Plan")
    c.drawString(100, 700, "C1")
    c.rect(90, 690, 40, 40) # Mock column box
    c.save()
    pdf_buffer.seek(0)
    
    print("Uploading PDF to /api/analysis/upload...")
    async with httpx.AsyncClient(timeout=30.0) as client:
        files = {'file': ('test_plan.pdf', pdf_buffer, 'application/pdf')}
        try:
            r = await client.post(f"{BASE_URL}/analysis/upload", files=files)
            if r.status_code == 200:
                print("✅ Upload Success!")
                data = r.json()
                print(f"Status: {data.get('status')}")
                print(f"URL: {data.get('image_url')}")
                print(f"AI Analysis: {len(data.get('ai_analysis', []))} items found")
                print(data['ai_analysis'])
            else:
                print(f"❌ Upload Failed: {r.status_code}")
                print(r.text)
        except Exception as e:
            print(f"❌ Request Error: {e}")

if __name__ == "__main__":
    asyncio.run(main())
