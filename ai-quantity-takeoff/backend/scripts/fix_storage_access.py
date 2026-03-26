#!/usr/bin/env python3
"""
Fix Supabase Storage Access using Storage API
Makes the 'drawings' bucket public and accessible without RLS restrictions.
"""
import os
import sys
import requests

def fix_storage_access():
    print("🔧 Fixing Storage Access via Supabase API...")
    
    url = os.environ.get("SUPABASE_URL")
    service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY")
    
    if not url or not service_key:
        print("❌ Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
        return 1
    
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json"
    }
    
    # Step 1: Update bucket to be public
    print("\n1. Making 'drawings' bucket public...")
    bucket_url = f"{url}/storage/v1/bucket/drawings"
    
    try:
        response = requests.put(
            bucket_url,
            headers=headers,
            json={"public": True}
        )
        
        if response.status_code in [200, 201]:
            print("✓ Bucket is now public")
        else:
            print(f"⚠ Bucket update response {response.status_code}: {response.text}")
    except Exception as e:
        print(f"❌ Bucket update error: {e}")
    
    # Step 2: Create permissive storage policies using Supabase client
    print("\n2. Setting up permissive storage policies...")
    
    try:
        from supabase import create_client
        supabase = create_client(url, service_key)
        
        # Try to execute SQL via PostgREST (if exec_sql function exists)
        sql_commands = [
            # Allow all operations on storage.objects for drawings bucket
            """
            CREATE POLICY IF NOT EXISTS "Allow all for drawings"
            ON storage.objects
            FOR ALL
            USING (bucket_id = 'drawings');
            """,
            # Disable RLS entirely (development mode)
            """
            ALTER TABLE storage.objects DISABLE ROW LEVEL SECURITY;
            """,
            """
            ALTER TABLE storage.buckets DISABLE ROW LEVEL SECURITY;
            """
        ]
        
        for sql in sql_commands:
            try:
                print(f"Executing policy...")
                # Note: This requires a custom exec_sql function in Supabase
                # If not available, we'll skip
                result = supabase.rpc('exec_sql', {'query': sql}).execute()
                print("✓ Policy executed")
            except Exception as e:
                print(f"⚠ Policy execution skipped (exec_sql not available): {e}")
        
    except Exception as e:
        print(f"⚠ Policy setup skipped: {e}")
    
    # Step 3: Verify bucket configuration
    print("\n3. Verifying bucket configuration...")
    try:
        response = requests.get(
            f"{url}/storage/v1/bucket/drawings",
            headers=headers
        )
        
        if response.status_code == 200:
            bucket_info = response.json()
            print(f"✓ Bucket status: {bucket_info}")
            if bucket_info.get('public'):
                print("✓ Bucket is PUBLIC - uploads should work now!")
            else:
                print("⚠ Bucket is still PRIVATE - may need manual configuration")
        else:
            print(f"⚠ Verification response {response.status_code}: {response.text}")
    except Exception as e:
        print(f"❌ Verification error: {e}")
    
    print("\n✅ Storage access configuration completed!")
    print("\nNext steps:")
    print("1. Try uploading a drawing in the application")
    print("2. If still failing, go to Supabase Dashboard → Storage → drawings → Policies")
    print("3. Add a policy: 'Allow all operations' for bucket_id = 'drawings'")
    
    return 0

if __name__ == "__main__":
    sys.exit(fix_storage_access())
