#!/usr/bin/env python3
"""
Disable Storage RLS using direct PostgreSQL connection
"""
import os
import sys

def disable_storage_rls_pg():
    print("🔧 Disabling Storage RLS (PostgreSQL)...")
    
    try:
        import psycopg2
    except ImportError:
        print("Installing psycopg2-binary...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "psycopg2-binary"])
        import psycopg2
    
    # Get connection string
    url = os.environ.get("SUPABASE_URL")
    password = os.environ.get("SUPABASE_DB_PASSWORD")
    
    if not url or not password:
        print("❌ Missing SUPABASE_URL or SUPABASE_DB_PASSWORD")
        return 1
    
    # Extract project ID
    import re
    match = re.search(r'https://([^.]+)\.supabase\.co', url)
    if not match:
        print("❌ Invalid SUPABASE_URL format")
        return 1
    
    project_id = match.group(1)
    conn_string = f"postgresql://postgres:{password}@db.{project_id}.supabase.co:6543/postgres"
    
    print(f"Connecting to {project_id}...")
    
    try:
        conn = psycopg2.connect(conn_string, connect_timeout=10)
        conn.autocommit = True
        cursor = conn.cursor()
        
        print("Disabling RLS on storage.objects...")
        cursor.execute("ALTER TABLE storage.objects DISABLE ROW LEVEL SECURITY;")
        print("✓ storage.objects RLS disabled")
        
        print("Disabling RLS on storage.buckets...")
        cursor.execute("ALTER TABLE storage.buckets DISABLE ROW LEVEL SECURITY;")
        print("✓ storage.buckets RLS disabled")
        
        cursor.close()
        conn.close()
        
        print("\n✅ Storage RLS fully disabled")
        return 0
        
    except Exception as e:
        print(f"\n❌ Failed: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(disable_storage_rls_pg())
