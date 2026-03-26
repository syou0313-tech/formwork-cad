
import os
import google.generativeai as genai
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

def test_gemini_connection():
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        print("❌ Error: GOOGLE_API_KEY not found in environment variables.")
        return

    print(f"API Key found: {api_key[:10]}...{api_key[-5:]}")

    try:
        genai.configure(api_key=api_key)
        # using flash-latest which should be more stable for free tier
        model = genai.GenerativeModel('gemini-flash-latest')
        
        print("Sending request to Gemini Flash Latest...")
        response = model.generate_content("Hello! Just checking strictly if the API connection is working. Reply with 'OK'.")
        
        print(f"Response received: {response.text}")
        print("Google Gemini API is correctly configured!")
        
    except Exception as e:
        print(f"Connection Failed: {e}")
        try:
             print("Listing available models...")
             for m in genai.list_models():
                 if 'generateContent' in m.supported_generation_methods:
                     print(f" - {m.name}")
        except Exception as e2:
             print(f"Could not list models: {e2}")

if __name__ == "__main__":
    test_gemini_connection()
