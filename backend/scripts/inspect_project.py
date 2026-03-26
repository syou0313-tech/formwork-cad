
import psycopg2
import sys

TARGET_ID = "bb7031a1-4adb-4b64-aa8f-f24f162d596b"

try:
    conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/formwork')
    cur = conn.cursor()
    
    # Check Project
    cur.execute("SELECT id, name, organization_id, created_by FROM projects WHERE id = %s;", (TARGET_ID,))
    project = cur.fetchone()
    
    if project:
        print(f"Project Found: {project}")
        org_id = project[2]
        
        # Find User in Org
        cur.execute("SELECT id, email FROM users WHERE organization_id = %s LIMIT 1;", (org_id,))
        user = cur.fetchone()
        if user:
            print(f"User in Org: {user}")
        else:
            print("No user found in this Org!")
    else:
        print("Project NOT found in DB!")
        
    conn.close()
except Exception as e:
    print(f"DB QUERY FAIL: {e}")
    sys.exit(1)
