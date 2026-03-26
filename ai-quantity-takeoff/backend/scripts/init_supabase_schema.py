#!/usr/bin/env python3
"""
Supabase Schema Initialization Script
Reads schema.sql and executes it against Supabase PostgreSQL database.

This script uses psycopg2 to connect directly to Supabase's PostgreSQL instance.
"""
import os
import sys
import re
from dotenv import load_dotenv

# Find .env file (Traverse up)
current_dir = os.path.dirname(os.path.abspath(__file__))
correct_env_path = os.path.normpath(os.path.join(current_dir, "..", "..", ".env"))

if os.path.exists(correct_env_path):
    print(f"Loading .env from: {correct_env_path}")
    load_dotenv(correct_env_path)
else:
    print(f"Warning: .env file not found at {correct_env_path}")
    # Fallback traversal
    env_path = None
    for i in range(5):
        candidate = os.path.join(current_dir, ".env")
        if os.path.exists(candidate):
            env_path = candidate
            break
        current_dir = os.path.dirname(current_dir)
    if env_path:
        load_dotenv(env_path)


def get_db_connection_string():
    """
    Extract PostgreSQL connection string from SUPABASE_URL.
    
    Supabase URL format: https://xxxxx.supabase.co
    PostgreSQL connection: postgresql://postgres:[PASSWORD]@db.xxxxx.supabase.co:5432/postgres
    
    Note: You need to get the database password from Supabase Dashboard → Settings → Database
    """
    supabase_url = os.getenv("SUPABASE_URL")
    db_password = os.getenv("SUPABASE_DB_PASSWORD")  # New env var needed
    
    if not supabase_url:
        raise ValueError("SUPABASE_URL not found in environment variables")
    
    if not db_password:
        print("\n⚠️  WARNING: SUPABASE_DB_PASSWORD not set!")
        print("To use this script, you need to add your database password to .env:")
        print("1. Go to Supabase Dashboard → Settings → Database")
        print("2. Copy the 'Database Password' (or reset it)")
        print("3. Add to .env: SUPABASE_DB_PASSWORD=your_password_here\n")
        raise ValueError("SUPABASE_DB_PASSWORD not found in environment variables")
    
    # Extract project ID from URL
    # Format: https://xxxxx.supabase.co
    match = re.search(r'https://([^.]+)\.supabase\.co', supabase_url)
    if not match:
        raise ValueError(f"Invalid SUPABASE_URL format: {supabase_url}")
    
    project_id = match.group(1)
    
    # Build PostgreSQL connection string
    conn_string = f"postgresql://postgres:{db_password}@db.{project_id}.supabase.co:5432/postgres"
    
    return conn_string


def read_schema_file():
    """Read schema.sql file"""
    schema_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "app",
        "db",
        "schema.sql"
    )
    
    if not os.path.exists(schema_path):
        raise FileNotFoundError(f"Schema file not found: {schema_path}")
    
    with open(schema_path, 'r', encoding='utf-8') as f:
        return f.read()


def execute_schema_sql(conn_string, sql_content):
    """
    Execute SQL schema against PostgreSQL database.
    """
    try:
        import psycopg2
    except ImportError:
        print("\n❌ psycopg2 not installed!")
        print("Installing psycopg2-binary...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "psycopg2-binary"])
        import psycopg2
    
    print("=" * 60)
    print("SUPABASE SCHEMA INITIALIZATION")
    print("=" * 60)
    
    # Connect to database
    print("\n🔌 Connecting to Supabase PostgreSQL...")
    # Force IPv4 to avoid Docker IPv6 issues
    conn = psycopg2.connect(conn_string, connect_timeout=10)
    conn.autocommit = False  # Use transactions
    cursor = conn.cursor()
    
    print("✓ Connected successfully\n")
    
    # Split SQL into statements
    statements = []
    current_statement = []
    
    for line in sql_content.split('\n'):
        # Skip empty lines
        if not line.strip():
            continue
        
        # Handle comments
        stripped = line.strip()
        if stripped.startswith('--'):
            # Keep comments for context but don't execute
            continue
        
        current_statement.append(line)
        
        # Check if statement ends with semicolon
        if stripped.endswith(';'):
            stmt = '\n'.join(current_statement)
            if stmt.strip():
                statements.append(stmt)
            current_statement = []
    
    print(f"Found {len(statements)} SQL statements to execute.\n")
    
    # Execute each statement
    success_count = 0
    error_count = 0
    
    try:
        for idx, statement in enumerate(statements, 1):
            # Extract statement type for logging
            stmt_type = "UNKNOWN"
            if 'CREATE TABLE' in statement.upper():
                stmt_type = "CREATE TABLE"
                table_name = extract_table_name(statement)
            elif 'CREATE INDEX' in statement.upper():
                stmt_type = "CREATE INDEX"
                table_name = extract_index_name(statement)
            elif 'ALTER TABLE' in statement.upper():
                stmt_type = "ALTER TABLE"
                table_name = "RLS"
            else:
                table_name = ""
            
            print(f"[{idx}/{len(statements)}] {stmt_type} {table_name}...")
            
            try:
                cursor.execute(statement)
                success_count += 1
                print(f"  ✓ Success")
            except psycopg2.Error as e:
                # Check if error is "already exists" - this is OK
                if 'already exists' in str(e).lower():
                    print(f"  ⚠ Already exists (skipped)")
                    success_count += 1
                else:
                    print(f"  ✗ Error: {e}")
                    error_count += 1
                    # Don't raise, continue with other statements
        
        # Commit transaction
        conn.commit()
        print("\n✓ Transaction committed successfully")
        
    except Exception as e:
        conn.rollback()
        print(f"\n✗ Transaction rolled back due to error: {e}")
        raise
    finally:
        cursor.close()
        conn.close()
    
    print("\n" + "=" * 60)
    print(f"SUMMARY: {success_count} succeeded, {error_count} failed")
    print("=" * 60)
    
    return success_count, error_count


def extract_table_name(sql_statement):
    """Extract table name from CREATE TABLE statement"""
    match = re.search(r'CREATE TABLE\s+(?:IF NOT EXISTS\s+)?(\w+)', sql_statement, re.IGNORECASE)
    if match:
        return match.group(1)
    return "unknown"


def extract_index_name(sql_statement):
    """Extract index name from CREATE INDEX statement"""
    match = re.search(r'CREATE INDEX\s+(?:IF NOT EXISTS\s+)?(\w+)', sql_statement, re.IGNORECASE)
    if match:
        return match.group(1)
    return "unknown"


def main():
    """Main execution"""
    print("\n🚀 Starting Supabase Schema Initialization...\n")
    
    try:
        # Get database connection string
        print("🔑 Reading database credentials...")
        conn_string = get_db_connection_string()
        print("✓ Credentials loaded\n")
        
        # Read schema file
        print("📖 Reading schema.sql...")
        sql_content = read_schema_file()
        print(f"✓ Loaded {len(sql_content)} characters of SQL\n")
        
        # Execute schema
        success, errors = execute_schema_sql(conn_string, sql_content)
        
        if errors > 0:
            print(f"\n⚠️  {errors} statements failed")
            print("Please review the errors above and fix manually if needed.\n")
            return 1
        else:
            print("\n✅ Schema initialization completed successfully!")
            print("\nNext steps:")
            print("1. Run seed script: docker exec ai_estimator_api python scripts/seed_demo_data.py")
            print("2. Verify data in Supabase Dashboard → Table Editor\n")
            return 0
            
    except Exception as e:
        print(f"\n❌ Fatal Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
