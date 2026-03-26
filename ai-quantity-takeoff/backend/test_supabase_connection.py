import os
from supabase import create_client, Client
from dotenv import load_dotenv

def test_connection():
    # Load env
    load_dotenv(dotenv_path='.env')
    
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")
    
    print(f"Testing connection to: {url}")
    
    try:
        supabase: Client = create_client(url, key)
        
        # Try to select from 'projects' table (even if empty, it should not error on auth)
        response = supabase.table('projects').select("*").limit(1).execute()
        
        print("✅ Connection Successful!")
        print(f"Data received: {response.data}")
        
    except Exception as e:
        print("❌ Connection Failed")
        print(e)
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_connection()
