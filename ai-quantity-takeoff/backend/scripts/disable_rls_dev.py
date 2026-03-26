#!/usr/bin/env python3
"""
Disable RLS for Development
Directly connects to PostgreSQL to disable RLS on projects table.
"""
import os
import sys

def disable_rls():
    print("🔧 Disabling RLS for development...")
    
    try:
        import psycopg2
    except ImportError:
        print("Installing psycopg2-binary...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "psycopg2-binary"])
        import psycopg2
    
    # Import connection string builder
    sys.path.insert(0, os.path.dirname(__file__))
    from init_supabase_schema import get_db_connection_string
    
    try:
        conn_string = get_db_connection_string()
        conn = psycopg2.connect(conn_string)
        conn.autocommit = True
        cursor = conn.cursor()
        
        print("Disabling RLS on projects table...")
        cursor.execute("ALTER TABLE projects DISABLE ROW LEVEL SECURITY;")
        print("✓ RLS disabled on projects")
        
        print("Disabling RLS on drawings table...")
        cursor.execute("ALTER TABLE drawings DISABLE ROW LEVEL SECURITY;")
        print("✓ RLS disabled on drawings")
        
        print("Disabling RLS on annotations table...")
        cursor.execute("ALTER TABLE annotations DISABLE ROW LEVEL SECURITY;")
        print("✓ RLS disabled on annotations")
        
        print("Disabling RLS on estimation_items table...")
        cursor.execute("ALTER TABLE estimation_items DISABLE ROW LEVEL SECURITY;")
        print("✓ RLS disabled on estimation_items")
        
        cursor.close()
        conn.close()
        
        print("\n✅ RLS disabled successfully for development!")
        print("⚠️  Remember to enable RLS with proper policies for production")
        return 0
        
    except Exception as e:
        print(f"\n❌ Failed: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(disable_rls())
