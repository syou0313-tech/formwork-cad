
import sys
import os
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from src.db.models import Base

def debug():
    try:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        print("Models created successfully.")
    except Exception as e:
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    debug()
