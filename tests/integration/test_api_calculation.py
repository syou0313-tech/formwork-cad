"""
統合テスト - 補正計算API
"""
import pytest
from fastapi.testclient import TestClient
from src.main import app

client = TestClient(app)


def test_productivity_adjustment_high_place():
    """補正計算API - 高所補正"""
    response = client.post(
        "/api/calculation/productivity/calculate-adjustment",
        json={
            "base_productivity": "0.20",
            "is_high_place": True,
            "height_meters": 10
        }
    )
    
    assert response.status_code == 200
    data = response.json()
    assert float(data["adjusted_productivity"]) == 0.30  # 0.20 × 1.5


def test_productivity_adjustment_multiple_conditions():
    """補正計算API - 複数条件"""
    response = client.post(
        "/api/calculation/productivity/calculate-adjustment",
        json={
            "base_productivity": "0.20",
            "is_high_place": True,
            "height_meters": 8,
            "is_narrow_space": True,
            "is_winter": True
        }
    )
    
    assert response.status_code == 200
    data = response.json()
    # 0.20 × 1.3 × 1.3 × 1.1 = 0.3718
    assert float(data["adjusted_productivity"]) == pytest.approx(0.3718, rel=0.01)


def test_productivity_statistics():
    """実績データ分析API - 歩掛統計"""
    response = client.get("/api/analysis/productivity-statistics")
    
    assert response.status_code == 200
    data = response.json()
    assert "count" in data
    assert "average" in data
