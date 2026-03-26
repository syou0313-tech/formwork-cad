"""
テスト設定ファイル

pytest の設定とフィクスチャを定義
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from src.db.database import Base

# テスト用データベース (メモリ内SQLite)
TEST_DATABASE_URL = "sqlite:///:memory:"


@pytest.fixture(scope="function")
def test_db():
    """テスト用データベースセッション"""
    engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    
    # テーブル作成
    Base.metadata.create_all(bind=engine)
    
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        # テーブル削除
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def sample_material():
    """テスト用材料データ"""
    from src.db.models import Material
    from decimal import Decimal
    
    return Material(
        id=1,
        name="テスト合板",
        category="型枠材",
        specification="12mm",
        unit="m2",
        unit_price=Decimal("1200"),
        reuse_count=3,
        loss_rate=Decimal("5.5"),
        is_active=True
    )


@pytest.fixture
def sample_labor_type():
    """テスト用労務種別データ"""
    from src.db.models import LaborType
    from decimal import Decimal
    
    return LaborType(
        id=1,
        name="型枠大工",
        daily_wage=Decimal("25000"),
        skill_level="熟練",
        hourly_wage=Decimal("3125"),
        social_insurance_rate=Decimal("15.0"),
        allowance_amount=Decimal("2000"),
        grade=3,
        is_active=True
    )


@pytest.fixture
def sample_productivity():
    """テスト用歩掛データ"""
    from src.db.models import LaborProductivity
    from decimal import Decimal
    
    return LaborProductivity(
        id=1,
        formwork_type_id=1,
        labor_type_id=1,
        productivity=Decimal("0.25"),
        base_productivity=Decimal("0.20"),
        height_factor=Decimal("1.0"),
        narrow_space_factor=Decimal("1.0"),
        winter_factor=Decimal("1.0"),
        is_active=True
    )
