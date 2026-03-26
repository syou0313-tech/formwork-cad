import asyncio
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from src.config import settings
from src.core.security import verify_password, get_password_hash

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def verify_auth():
    # Fix settings url for async
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    email = "test_admin@example.com"
    password = "password123"
    
    async with async_session() as db:
        try:
            logger.info(f"Checking user: {email}")
            result = await db.execute(text("SELECT hashed_password FROM users WHERE email = :email"), {"email": email})
            row = result.fetchone()
            
            if not row:
                logger.error(f"User {email} not found!")
                return
            
            db_hash = row[0]
            logger.info(f"DB Hash: {db_hash[:10]}...")
            
            is_valid = verify_password(password, db_hash)
            logger.info(f"Verify result for '{password}': {is_valid}")
            
            if not is_valid:
                logger.info("Verification failed. Regenerating hash and updating DB...")
                new_hash = get_password_hash(password)
                logger.info(f"New Hash: {new_hash[:10]}...")
                
                # Check validation of new hash immediately
                check_new = verify_password(password, new_hash)
                logger.info(f"Verify new hash locally: {check_new}")
                
                if check_new:
                    await db.execute(text("UPDATE users SET hashed_password = :hp WHERE email = :email"), 
                                     {"hp": new_hash, "email": email})
                    await db.commit()
                    logger.info("DB updated with new valid hash.")
                else:
                    logger.error("Something is wrong with hash generation logic itself.")
            else:
                logger.info("Password hash in DB is valid. The issue might be elsewhere.")
                
        except Exception as e:
            logger.error(f"Error during verification: {e}")
            raise
        finally:
            await db.close()

if __name__ == "__main__":
    asyncio.run(verify_auth())
