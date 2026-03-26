from sqlalchemy import create_engine, inspect
from src.core.config import settings

def verify_schema():
    # Database URL from settings
    db_url = settings.database_url
    print(f"Connecting to: {db_url}")
    
    engine = create_engine(db_url)
    inspector = inspect(engine)
    
    columns = inspector.get_columns('materials')
    existing_columns = [c['name'] for c in columns]
    
    print(f"Existing columns in 'materials': {existing_columns}")
    
    required = ['reuse_count', 'loss_rate', 'standard_productivity']
    missing = [c for c in required if c not in existing_columns]
    
    if missing:
        print(f"Missing columns: {missing}")
        # Add columns manually
        import sqlite3
        conn = sqlite3.connect('./data/formwork_estimation.db')
        cursor = conn.cursor()
        
        try:
            if 'reuse_count' not in existing_columns:
                print("Adding reuse_count...")
                cursor.execute("ALTER TABLE materials ADD COLUMN reuse_count INTEGER DEFAULT 1 NOT NULL")
            if 'loss_rate' not in existing_columns:
                print("Adding loss_rate...")
                cursor.execute("ALTER TABLE materials ADD COLUMN loss_rate NUMERIC(5, 2)")
            if 'standard_productivity' not in existing_columns:
                print("Adding standard_productivity...")
                cursor.execute("ALTER TABLE materials ADD COLUMN standard_productivity NUMERIC(10, 4)")
                
            conn.commit()
            print("Columns added successfully.")
        except Exception as e:
            print(f"Error adding columns: {e}")
        finally:
            conn.close()
    else:
        print("All required columns exist.")

if __name__ == "__main__":
    verify_schema()
