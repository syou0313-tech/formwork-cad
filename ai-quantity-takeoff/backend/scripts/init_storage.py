#!/usr/bin/env python3
import os
import sys
import psycopg2
from init_supabase_schema import get_db_connection_string

def init_storage():
    print("🚀 Initializing Supabase Storage...")
    
    try:
        conn_string = get_db_connection_string()
        conn = psycopg2.connect(conn_string)
        conn.autocommit = True
        cursor = conn.cursor()
        
        # 1. Create 'drawings' bucket
        print("Creating 'drawings' bucket...")
        cursor.execute("""
            INSERT INTO storage.buckets (id, name, public)
            VALUES ('drawings', 'drawings', true)
            ON CONFLICT (id) DO NOTHING;
        """)
        print("✓ Bucket 'drawings' ensured.")
        
        # 2. Create Policy (Allow all for demo - refine for production)
        # Note: In Supabase Storage, policies are on storage.objects
        # This is a broad policy for development.
        print("Setting up storage policies...")
        
        # Policy: Public Read
        # We need to act on the storage schema
        cursor.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_policies 
                    WHERE schemaname = 'storage' AND tablename = 'objects' AND policyname = 'Public Access'
                ) THEN
                    CREATE POLICY "Public Access" ON storage.objects FOR SELECT USING (bucket_id = 'drawings');
                END IF;
            END
            $$;
        """)
        
        # Policy: Authenticated Upload
        cursor.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_policies 
                    WHERE schemaname = 'storage' AND tablename = 'objects' AND policyname = 'Authenticated Upload'
                ) THEN
                    CREATE POLICY "Authenticated Upload" ON storage.objects FOR INSERT 
                    TO authenticated 
                    WITH CHECK (bucket_id = 'drawings');
                END IF;
            END
            $$;
        """)
        
        print("✓ Storage policies applied.")
        
        cursor.close()
        conn.close()
        print("\n✅ Storage initialization complete.")
        return 0
        
    except Exception as e:
        print(f"\n❌ Storage initialization failed: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(init_storage())
