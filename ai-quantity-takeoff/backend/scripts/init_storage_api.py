#!/usr/bin/env python3
import os
import sys
from supabase import create_client, Client

def init_storage_api():
    print("🚀 Initializing Supabase Storage (API Mode)...")
    
    url = os.environ.get("SUPABASE_URL")
    # Try Service Role Key first, then fallback (though Anon usually fails)
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY")
    
    if not url or not key:
        print("❌ Missing URL or KEY in environment.")
        return 1
        
    print(f"Connecting to {url}...")
    
    try:
        supabase: Client = create_client(url, key)
        
        # Check buckets
        print("Listing buckets...")
        buckets = supabase.storage.list_buckets()
        bucket_names = [b.name for b in buckets]
        print(f"Existing buckets: {bucket_names}")
        
        target_bucket = "drawings"
        
        if target_bucket in bucket_names:
             print(f"✓ Bucket '{target_bucket}' already exists.")
        else:
            print(f"Creating bucket '{target_bucket}'...")
            # api: create_bucket(id: str, options: BucketOptions = None)
            # public: bool
            supabase.storage.create_bucket(target_bucket, options={"public": True})
            print(f"✓ Bucket '{target_bucket}' created.")
            
        return 0
        
    except Exception as e:
        print(f"\n❌ Storage API initialization failed: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(init_storage_api())
