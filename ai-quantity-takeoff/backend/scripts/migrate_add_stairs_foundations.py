"""
階段(Stairs)と基礎(Foundations)テーブルを作成するマイグレーションスクリプト
"""
import psycopg2
import os

DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db')
if 'postgresql+asyncpg' in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace('postgresql+asyncpg', 'postgresql')

def migrate():
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor()
    
    print("[INFO] spatial_stairs テーブルを作成中...")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS spatial_stairs (
            id SERIAL PRIMARY KEY,
            project_id UUID NOT NULL,
            member_master_id INTEGER REFERENCES member_master(id),
            geometry GEOMETRY(POLYGON, 4326) NOT NULL,
            stair_type_name VARCHAR(100),
            width_mm FLOAT NOT NULL,
            riser_mm FLOAT DEFAULT 200,
            tread_mm FLOAT DEFAULT 250,
            number_of_steps INTEGER,
            total_rise_mm FLOAT,
            layer VARCHAR DEFAULT 'L5_STAIR' NOT NULL,
            status VARCHAR DEFAULT 'confirmed' NOT NULL,
            confidence FLOAT,
            edited_by_user BOOLEAN DEFAULT FALSE NOT NULL,
            original_ai_data JSONB,
            gross_volume_m3 FLOAT,
            formwork_area_sqm FLOAT,
            start_floor VARCHAR(50),
            end_floor VARCHAR(50),
            floor_level_mm FLOAT,
            z_offset_mm FLOAT DEFAULT 0,
            height_mm FLOAT,
            grid_x VARCHAR(50),
            grid_y VARCHAR(50),
            member_name VARCHAR(100),
            source_drawing_id UUID,
            source_page INTEGER,
            created_at TIMESTAMP DEFAULT NOW(),
            updated_at TIMESTAMP DEFAULT NOW()
        )
    """)
    
    print("[INFO] spatial_foundations テーブルを作成中...")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS spatial_foundations (
            id SERIAL PRIMARY KEY,
            project_id UUID NOT NULL,
            member_master_id INTEGER REFERENCES member_master(id),
            geometry GEOMETRY(POLYGON, 4326) NOT NULL,
            foundation_type VARCHAR(50) NOT NULL,
            foundation_type_name VARCHAR(100),
            width_mm FLOAT,
            depth_mm FLOAT,
            length_mm FLOAT,
            thickness_mm FLOAT,
            layer VARCHAR DEFAULT 'L0_FOUNDATION' NOT NULL,
            status VARCHAR DEFAULT 'confirmed' NOT NULL,
            confidence FLOAT,
            edited_by_user BOOLEAN DEFAULT FALSE NOT NULL,
            original_ai_data JSONB,
            gross_volume_m3 FLOAT,
            net_volume_m3 FLOAT,
            formwork_area_sqm FLOAT,
            floor VARCHAR(50) DEFAULT 'GL',
            floor_level_mm FLOAT,
            z_offset_mm FLOAT DEFAULT 0,
            height_mm FLOAT,
            start_grid_x VARCHAR(50),
            start_grid_y VARCHAR(50),
            end_grid_x VARCHAR(50),
            end_grid_y VARCHAR(50),
            member_name VARCHAR(100),
            source_drawing_id UUID,
            source_page INTEGER,
            created_at TIMESTAMP DEFAULT NOW(),
            updated_at TIMESTAMP DEFAULT NOW()
        )
    """)
    
    # インデックス作成
    cur.execute("CREATE INDEX IF NOT EXISTS idx_spatial_stairs_project ON spatial_stairs(project_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_spatial_stairs_layer ON spatial_stairs(layer)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_spatial_foundations_project ON spatial_foundations(project_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_spatial_foundations_layer ON spatial_foundations(layer)")
    
    conn.commit()
    cur.close()
    conn.close()
    
    print("[OK] spatial_stairs と spatial_foundations テーブルを作成しました")

if __name__ == "__main__":
    migrate()
