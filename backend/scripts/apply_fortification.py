
import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from src.config import settings

async def apply_sql():
    print("Connecting to DB...")
    db_url = settings.DATABASE_URL
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")

    engine = create_async_engine(db_url, echo=True)
    
    # Define statements manually to avoid parsing issues
    statements = [
        "CREATE EXTENSION IF NOT EXISTS postgis_sfcgal CASCADE",
        "ALTER TABLE members ADD COLUMN IF NOT EXISTS concrete_volume float8",
        "ALTER TABLE members ADD COLUMN IF NOT EXISTS solid_volume float8",
        "ALTER TABLE members ADD COLUMN IF NOT EXISTS formwork_area_sfcgal float8",
        """
        CREATE OR REPLACE FUNCTION maintain_geometry_properties() RETURNS trigger AS $$
        BEGIN
            -- A) Validation (Gatekeeper) & Solid Volume
            IF NEW.solid_geometry IS NOT NULL AND NOT ST_IsEmpty(NEW.solid_geometry) THEN
                -- Validation
                IF NOT ST_IsSolid(NEW.solid_geometry) THEN
                    RAISE WARNING 'Invalid Solid Geometry detected (ID: %). ST_IsSolid=False.', NEW.id;
                END IF;

                -- Calculation
                BEGIN
                    NEW.solid_volume := ST_Volume(NEW.solid_geometry);
                EXCEPTION WHEN OTHERS THEN
                    RAISE WARNING 'ST_Volume failed for Solid (ID: %): %', NEW.id, SQLERRM;
                    NEW.solid_volume := 0;
                END;
            ELSE
                NEW.solid_volume := 0;
            END IF;

            -- B) Net Geometry Logic (Concrete Volume & Area)
            IF NEW.net_geometry IS NOT NULL AND NOT ST_IsEmpty(NEW.net_geometry) THEN
                 -- Calculation
                BEGIN
                    NEW.concrete_volume := ST_Volume(NEW.net_geometry);
                EXCEPTION WHEN OTHERS THEN
                    RAISE WARNING 'ST_Volume failed for Net (ID: %): %', NEW.id, SQLERRM;
                    NEW.concrete_volume := 0;
                END;
                
                BEGIN
                    NEW.formwork_area_sfcgal := ST_3DArea(NEW.net_geometry);
                EXCEPTION WHEN OTHERS THEN
                     RAISE WARNING 'ST_3DArea failed for Net (ID: %): %', NEW.id, SQLERRM;
                     NEW.formwork_area_sfcgal := 0;
                END;
            ELSE
                NEW.concrete_volume := 0;
                NEW.formwork_area_sfcgal := 0;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """,
        "DROP TRIGGER IF EXISTS trg_maintain_props ON members",
        """
        CREATE TRIGGER trg_maintain_props
        BEFORE INSERT OR UPDATE ON members
        FOR EACH ROW EXECUTE FUNCTION maintain_geometry_properties()
        """,
        "UPDATE members SET id = id WHERE solid_volume IS NULL OR concrete_volume IS NULL"
    ]
    
    async with engine.begin() as conn:
        print("Executing Statements...")
        for stmt in statements:
            print(f"Executing: {stmt[:50]}...")
            await conn.execute(text(stmt))
    
    print("Done.")

if __name__ == "__main__":
    # Adjust path if running from root
    if not os.path.exists("backend/scripts/fortify_db.sql"):
        os.chdir("c:/Users/syou/.gemini/antigravity/scratch/formwork-cad")
    
    import sys
    # Add backend to path to import config
    sys.path.append(os.getcwd() + "/backend")
    
    asyncio.run(apply_sql())
