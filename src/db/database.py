"""
データベース接続設定モジュール

SQLAlchemyエンジンとセッションの設定
"""
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from src.core.config import settings

# データベースエンジンの作成
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if "sqlite" in settings.database_url else {},
    echo=settings.debug  # デバッグモードでSQLをログ出力
)

# セッションローカルの作成
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# ベースクラスの作成
Base = declarative_base()


def get_db():
    """
    データベースセッションを取得する依存性注入関数
    
    FastAPIのDependsで使用される
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
