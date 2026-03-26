from src.db.database import engine
from sqlalchemy import inspect

inspector = inspect(engine)
tables = inspector.get_table_names()
print(f"Existing tables: {tables}")

if "formwork_compositions" in tables:
    print("SUCCESS: formwork_compositions table exists.")
else:
    print("FAILURE: formwork_compositions table DOES NOT exist.")
    
# Trigger creation if missing
if "formwork_compositions" not in tables:
    print("Attempting to create missing tables...")
    from src.db.models import Base
    # Import all models to ensure they are registered
    import src.db.models 
    Base.metadata.create_all(bind=engine)
    print("create_all executed.")
