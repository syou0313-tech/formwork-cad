# Gemini API Connection Test
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

def test_gemini_connection():
    print("=" * 50)
    print("   Gemini API Connection Test")
    print("=" * 50)
    
    from src.config import settings
    
    print(f"\n1. Checking API Key...")
    if settings.GEMINI_API_KEY:
        key_preview = settings.GEMINI_API_KEY[:10] + "..." + settings.GEMINI_API_KEY[-4:]
        print(f"   - Key found: {key_preview}")
        print("   - [OK] API Key loaded")
    else:
        print("   - [FAIL] GEMINI_API_KEY not found in environment")
        return False
    
    print(f"\n2. Initializing GeminiService...")
    from src.services.gemini_service import GeminiService
    
    service = GeminiService()
    if service.is_ready:
        print("   - [OK] GeminiService initialized (LIVE MODE)")
    else:
        print("   - [WARN] GeminiService in MOCK mode")
        return False
    
    print(f"\n3. Testing simple API call...")
    try:
        import asyncio
        
        async def test_call():
            # 簡単なテストコール（画像なし）
            response = service.flash_model.generate_content(
                "回答は日本語で。1+1は？（数字だけで答えて）"
            )
            return response.text.strip()
        
        result = asyncio.run(test_call())
        print(f"   - Response: '{result}'")
        if "2" in result:
            print("   - [OK] API responding correctly")
        else:
            print("   - [WARN] Unexpected response")
        
    except Exception as e:
        print(f"   - [FAIL] API call failed: {e}")
        return False
    
    print("\n" + "=" * 50)
    print("   [SUCCESS] Gemini API is LIVE and READY")
    print("=" * 50)
    return True

if __name__ == "__main__":
    test_gemini_connection()
