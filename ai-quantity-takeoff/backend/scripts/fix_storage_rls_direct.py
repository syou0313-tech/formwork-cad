#!/usr/bin/env python3
"""
Disable RLS for Supabase Storage using Direct PostgreSQL Connection
"""
import os
import sys

def disable_storage_rls():
    print("🔧 Disabling Storage RLS (Direct PostgreSQL)...")
    
    try:
        import psycopg2
    except ImportError:
        print("Installing psycopg2-binary...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "psycopg2-binary"])
        import psycopg2
    
    # Build connection string from environment
    url = os.environ.get("SUPABASE_URL", "")
    password = os.environ.get("SUPABASE_DB_PASSWORD", "")
    
    if not url or not password:
        print("❌ Missing SUPABASE_URL or SUPABASE_DB_PASSWORD")
        return 1
    
    # Extract project reference from URL (e.g., dmxgeecoojfatzuqhkts)
    project_ref = url.replace("https://", "").replace(".supabase.co", "")
    
    # Build PostgreSQL connection string
    conn_string = f"postgresql://postgres.{project_ref}:{password}@aws-0-ap-northeast-1.pooler.supabase.com:6543/postgres"
    
    try:
        print(f"Connecting to: {project_ref}...")
        conn = psycopg2.connect(conn_string)
        conn.autocommit = True
        cursor = conn.cursor()
        
        print("Disabling RLS on storage.objects...")
        cursor.execute("ALTER TABLE storage.objects DISABLE ROW LEVEL SECURITY;")
        print("✓ RLS disabled on storage.objects")
        
        print("Disabling RLS on storage.buckets...")
        cursor.execute("ALTER TABLE storage.buckets DISABLE ROW LEVEL SECURITY;")
        print("✓ RLS disabled on storage.buckets")
        
        cursor.close()
        conn.close()
        
        print("\n✅ Storage RLS disabled successfully!")
        print("⚠️  This is for development only. Enable RLS for production.")
        return 0
        
    except Exception as e:
        print(f"\n❌ Failed: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(disable_storage_rls())
