import sys
import os
from uuid import uuid4
from datetime import datetime

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

try:
    from backend.app.db.models import EstimationItem, EstimationItemCreate
    print("Successfully imported models.")
except ImportError as e:
    print(f"ImportError: {e}")
    sys.exit(1)

def test_models():
    project_id = uuid4()
    parent_id = uuid4()

    # Test Create Model
    item_create = EstimationItemCreate(
        name="Concrete Foundation",
        unit="m3",
        quantity=100.5,
        project_id=project_id,
        is_compound=True
    )
    print(f"Created Item: {item_create}")

    # Test Child Item
    child_item = EstimationItemCreate(
        name="Material A",
        unit="m3",
        quantity=50.0,
        project_id=project_id,
        parent_id=parent_id,
        material_cost=150.0
    )
    print(f"Created Child Item: {child_item}")

    # Test DB Model
    db_item = EstimationItem(
        **item_create.model_dump(),
        id=uuid4(),
        created_at=datetime.now(),
        updated_at=datetime.now()
    )
    print(f"DB Model: {db_item}")

    print("Verification Successful!")

if __name__ == "__main__":
    test_models()
