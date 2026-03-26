
import asyncio
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from src.config import settings
from src.core.security import get_password_hash

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def create_test_user():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    email = "test_admin@example.com"
    password = "password123"
    hashed_password = get_password_hash(password)
    
    async with async_session() as db:
        try:
            import uuid
            
            # Check/Create Organization
            org_result = await db.execute(text("SELECT id FROM organizations LIMIT 1"))
            org_id = org_result.scalar()
            
            if not org_id:
                logger.info("Creating default organization.")
                org_id = uuid.uuid4()
                await db.execute(text("""
                    INSERT INTO organizations (id, name, slug) VALUES (:id, 'Test Org', 'test-org')
                """), {"id": org_id})
                
            # Check if user exists
            result = await db.execute(text("SELECT id FROM users WHERE email = :email"), {"email": email})
            user = result.scalar()
            
            if user:
                logger.info(f"User {email} already exists. Updating password.")
                await db.execute(text("""
                    UPDATE users 
                    SET hashed_password = :hp, full_name = 'Test Admin', role = 'admin', is_active = true, organization_id = :org_id
                    WHERE email = :email
                """), {"hp": hashed_password, "email": email, "org_id": org_id})
            else:
                logger.info(f"Creating user {email}.")
                await db.execute(text("""
                    INSERT INTO users (id, email, hashed_password, full_name, role, is_active, organization_id)
                    VALUES (:id, :email, :hp, 'Test Admin', 'admin', true, :org_id)
                """), {"id": uuid.uuid4(), "email": email, "hp": hashed_password, "org_id": org_id})
            
            await db.commit()
            logger.info("Test user created/updated successfully.")
            
        except Exception as e:
            logger.error(f"Error creating test user: {e}")
            await db.rollback()
            raise
        finally:
            await db.close()

if __name__ == "__main__":
    asyncio.run(create_test_user())
