import sys
import psycopg2

GREEN = "\033[92m"
RED = "\033[91m"
RESET = "\033[0m"

DB_HOST = "formwork-db"
DB_NAME = "formwork"
DB_USER = "postgres" 
DB_PASS = "postgres" 

def get_connection():
    try:
        return psycopg2.connect(host=DB_HOST, database=DB_NAME, user=DB_USER, password=DB_PASS)
    except:
        return psycopg2.connect(host=DB_HOST, database=DB_NAME, user="user", password="password")

def run():
    print("=== Minimal SFCGAL Test ===")
    try:
        conn = get_connection()
        conn.autocommit = True
        cur = conn.cursor()
        
        # Force SFCGAL backend
        try:
            cur.execute("SET postgis.backend = sfcgal;")
            print("Set postgis.backend = sfcgal")
        except Exception as e:
            print(f"Could not set backend: {e}")

        # 1. Check Extension
        cur.execute("SELECT extname FROM pg_extension WHERE extname = 'postgis_sfcgal'")
        if cur.fetchone():
            print(f"{GREEN}postgis_sfcgal is INSTALLED.{RESET}")
        else:
            print(f"{RED}postgis_sfcgal is NOT installed.{RESET}")
            try:
                cur.execute("CREATE EXTENSION postgis_sfcgal")
                print("Created extension.")
            except Exception as e:
                print(f"Failed to create extension: {e}")

        # 2. Check ST_MakeSolid
        try:
            cur.execute("SELECT ST_AsText(ST_MakeSolid(ST_MakeBox3D(ST_Point(0,0,0), ST_Point(1,1,1))))")
            print(f"{GREEN}ST_MakeSolid works.{RESET}")
        except Exception as e:
            print(f"{RED}ST_MakeSolid FAILED: {e}{RESET}")

        # 3. Check ST_Volume
        try:
            cur.execute("SELECT ST_Volume(ST_MakeSolid(ST_MakeBox3D(ST_Point(0,0,0), ST_Point(1,1,1))))")
            vol = cur.fetchone()[0]
            print(f"{GREEN}ST_Volume works. Vol: {vol}{RESET}")
        except Exception as e:
            print(f"{RED}ST_Volume FAILED: {e}{RESET}")
            
    except Exception as e:
        print(f"Connection failed: {e}")
    finally:
        print("=== Done ===")

if __name__ == "__main__":
    run()
