
import psycopg2
import json

DB_PARAMS = {
    "dbname": "formwork_db",
    "user": "postgres",
    "password": "password", # Assuming default
    "host": "ai_estimator_db", # Service name in docker-compose
    "port": 5432
}

def analyze():
    try:
        conn = psycopg2.connect(**DB_PARAMS)
        cur = conn.cursor()
        
        print("--- Columns ---")
        cur.execute("SELECT id, ST_AsGeoJSON(geometry) FROM spatial_columns LIMIT 5")
        for row in cur.fetchall():
            geo = json.loads(row[1])
            coords = geo['coordinates'][0]
            # Calculate centroid
            xs = [p[0] for p in coords[:-1]]
            ys = [p[1] for p in coords[:-1]]
            cx = sum(xs) / len(xs)
            cy = sum(ys) / len(ys)
            print(f"ID: {row[0]}, Centroid: ({cx:.4f}, {cy:.4f})")

        print("\n--- Beams ---")
        cur.execute("SELECT id, ST_AsGeoJSON(geometry) FROM spatial_beams LIMIT 5")
        for row in cur.fetchall():
            geo = json.loads(row[1])
            coords = geo['coordinates'][0]
            xs = [p[0] for p in coords[:-1]]
            ys = [p[1] for p in coords[:-1]]
            cx = sum(xs) / len(xs)
            cy = sum(ys) / len(ys)
            print(f"ID: {row[0]}, Centroid: ({cx:.4f}, {cy:.4f})")

        print("\n--- Walls ---")
        cur.execute("SELECT id, ST_AsGeoJSON(geometry) FROM spatial_walls LIMIT 5")
        for row in cur.fetchall():
            geo = json.loads(row[1])
            coords = geo['coordinates'][0]
            print(f"ID: {row[0]}, Sample Vertex: ({coords[0][0]:.4f}, {coords[0][1]:.4f})")

    except Exception as e:
        print("Error:", e)
    finally:
        if conn: conn.close()

if __name__ == "__main__":
    analyze()
