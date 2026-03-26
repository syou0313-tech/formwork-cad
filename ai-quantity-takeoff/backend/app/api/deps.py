"""
Dependency injection for API endpoints
"""
from app.db.database import get_db

# get_dbは既にdatabase.pyで定義されているため、再エクスポート
__all__ = ["get_db"]
