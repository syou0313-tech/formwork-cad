from src.db.database import SessionLocal
from src.db.models import FormworkType, FormworkComposition

db = SessionLocal()
try:
    print("Attempting to query FormworkTypes...")
    types = db.query(FormworkType).all()
    print(f"Successfully loaded {len(types)} types.")
    for t in types:
        print(f"Type: {t.name}, Code: {t.code}")
        # Build pydantic model manually to check if it crashes on access
        # but FormworkTypeResponse doesn't access 'compositions'
        # Let's try to access compositions just in case
        try:
            comps = t.compositions
            print(f"  - Compositions count: {len(comps)}")
        except Exception as relation_e:
            print(f"  - FAILED to access compositions: {relation_e}")

    # Check Compositions
    print("\nAttempting to query FormworkCompositions...")
    comps = db.query(FormworkComposition).all()
    print(f"Successfully loaded {len(comps)} compositions.")

except Exception as e:
    print(f"CRITICAL FAILURE: {e}")
finally:
    db.close()
