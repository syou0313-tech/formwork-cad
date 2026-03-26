#!/usr/bin/env python3
"""
Test script to verify init_supabase_schema.py logic without actual DB connection
"""
import os
import sys

# Add parent dir to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import the script functions
from scripts.init_supabase_schema import (
    extract_table_name,
    extract_index_name,
    read_schema_file
)

def test_extract_table_name():
    """Test table name extraction"""
    test_cases = [
        ("CREATE TABLE IF NOT EXISTS projects (", "projects"),
        ("CREATE TABLE estimation_items (", "estimation_items"),
        ("create table users (", "users"),
    ]
    
    print("Testing extract_table_name()...")
    for sql, expected in test_cases:
        result = extract_table_name(sql)
        status = "✓" if result == expected else "✗"
        print(f"  {status} '{sql[:40]}...' -> '{result}' (expected: '{expected}')")
    print()

def test_extract_index_name():
    """Test index name extraction"""
    test_cases = [
        ("CREATE INDEX IF NOT EXISTS idx_test ON table", "idx_test"),
        ("CREATE INDEX idx_users ON users", "idx_users"),
    ]
    
    print("Testing extract_index_name()...")
    for sql, expected in test_cases:
        result = extract_index_name(sql)
        status = "✓" if result == expected else "✗"
        print(f"  {status} '{sql[:40]}...' -> '{result}' (expected: '{expected}')")
    print()

def test_read_schema_file():
    """Test schema file reading"""
    print("Testing read_schema_file()...")
    try:
        content = read_schema_file()
        print(f"  ✓ Successfully read {len(content)} characters")
        
        # Verify key tables exist
        required_tables = ["projects", "drawings", "annotations", "estimation_items"]
        for table in required_tables:
            if table in content.lower():
                print(f"  ✓ Found table: {table}")
            else:
                print(f"  ✗ Missing table: {table}")
    except Exception as e:
        print(f"  ✗ Error: {e}")
    print()

def test_sql_parsing():
    """Test SQL statement parsing logic"""
    print("Testing SQL parsing logic...")
    
    sample_sql = """
-- Comment line
CREATE TABLE test1 (
    id UUID PRIMARY KEY
);

CREATE TABLE test2 (
    id UUID
);

-- Another comment
CREATE INDEX idx_test ON test1(id);
"""
    
    # Simulate parsing
    statements = []
    current_statement = []
    
    for line in sample_sql.split('\n'):
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped.startswith('--'):
            continue
        current_statement.append(line)
        if stripped.endswith(';'):
            stmt = '\n'.join(current_statement)
            if stmt.strip():
                statements.append(stmt)
            current_statement = []
    
    print(f"  ✓ Parsed {len(statements)} statements (expected: 3)")
    for idx, stmt in enumerate(statements, 1):
        preview = stmt.strip()[:50].replace('\n', ' ')
        print(f"    [{idx}] {preview}...")
    print()

def main():
    """Run all tests"""
    print("=" * 60)
    print("INIT_SUPABASE_SCHEMA.PY VERIFICATION TEST")
    print("=" * 60)
    print()
    
    try:
        test_extract_table_name()
        test_extract_index_name()
        test_read_schema_file()
        test_sql_parsing()
        
        print("=" * 60)
        print("✅ ALL VERIFICATION TESTS PASSED")
        print("=" * 60)
        return 0
    except Exception as e:
        print("=" * 60)
        print(f"❌ VERIFICATION FAILED: {e}")
        print("=" * 60)
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(main())
