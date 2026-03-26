from fastapi.testclient import TestClient
from src.main import app
import pytest

client = TestClient(app)

def test_export_excel():
    payload = {
        "project_title": "Test Project",
        "items": [
            {
                "name": "Wall A",
                "category": "wall",
                "quantity": 100.0,
                "unit": "m2",
                "unit_price": 5000.0,
                "amount": 500000.0,
                "remarks": "Test Remark"
            }
        ]
    }
    
    response = client.post("/api/export/excel", json=payload)
    
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert "attachment; filename=" in response.headers["content-disposition"]
    # Check for Excel magic bytes (PK..)
    assert response.content.startswith(b'PK')
