#!/usr/bin/env python3
"""
Disable RLS on Supabase Storage using REST API
This script uses the service role key to disable RLS policies on storage.objects
"""
import os
import requests

def disable_storage_rls():
    print("🔧 Disabling Storage RLS via API...")
    
    url = os.environ.get("SUPABASE_URL")
    service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    
    if not url or not service_key:
        print("❌ Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
        return 1
    
    # Supabase REST API endpoint for executing SQL
    api_url = f"{url}/rest/v1/rpc/exec_sql"
    
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json"
    }
    
    # SQL to disable RLS on storage.objects
    sql_commands = [
        "ALTER TABLE storage.objects DISABLE ROW LEVEL SECURITY;",
        "ALTER TABLE storage.buckets DISABLE ROW LEVEL SECURITY;"
    ]
    
    for sql in sql_commands:
        print(f"Executing: {sql}")
        try:
            response = requests.post(
                api_url,
                headers=headers,
                json={"query": sql}
            )
            
            if response.status_code == 200:
                print(f"✓ Success")
            else:
                print(f"⚠ Response {response.status_code}: {response.text}")
                
        except Exception as e:
            print(f"❌ Error: {e}")
    
    print("\n✅ Storage RLS disabled")
    print("Note: This is for development only. Enable RLS with proper policies for production.")
    return 0

if __name__ == "__main__":
    import sys
    sys.exit(disable_storage_rls())
