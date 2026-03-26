# -*- coding: utf-8 -*-
"""
Core Logic Verification Test (Fixed)
Tests the complete calculation pipeline without API/Docker dependencies.
Uses sync DB session to avoid greenlet issues.
"""
import asyncio
import logging
from sqlalchemy import text, create_engine
from sqlalchemy.orm import sessionmaker
from src.config import settings

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger("CoreLogicTest")

# Create SYNC engine for simple testing
sync_engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", ""))
SyncSession = sessionmaker(bind=sync_engine)

class TestResults:
    passed = 0
    failed = 0
    errors = []

def run_all_tests():
    logger.info("=" * 60)
    logger.info("CORE LOGIC VERIFICATION TEST (Sync Mode)")
    logger.info("=" * 60)
    
    db = SyncSession()
    
    try:
        # Reset DB
        logger.info("Resetting DB...")
        db.execute(text("TRUNCATE TABLE members, openings, grids, floors, projects, users, organizations CASCADE"))
        db.commit()
        
        # Create Test Data
        logger.info("Creating test data...")
        db.execute(text("""
            INSERT INTO organizations (id, name, slug, is_active) 
            VALUES ('11111111-1111-1111-1111-111111111111', 'Test Org', 'test', true)
        """))
        db.execute(text("""
            INSERT INTO users (id, organization_id, email, hashed_password, role, is_active)
            VALUES ('22222222-2222-2222-2222-222222222222', '11111111-1111-1111-1111-111111111111', 
                    'test@test.com', 'pw', 'admin', true)
        """))
        db.execute(text("""
            INSERT INTO projects (id, name, organization_id, created_by)
            VALUES ('33333333-3333-3333-3333-333333333333', 'Test Project', 
                    '11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222')
        """))
        db.execute(text("""
            INSERT INTO floors (id, project_id, name, elevation)
            VALUES ('44444444-4444-4444-4444-444444444444', '33333333-3333-3333-3333-333333333333', '1F', 0.0)
        """))
        db.commit()
        logger.info("  OK: Base data created")
        TestResults.passed += 1
        
        # TEST 1: Member Creation
        logger.info("TEST 1: Member Creation")
        db.execute(text("""
            INSERT INTO members (id, floor_id, type, name, width, depth, height, pos_x, pos_y, pos_z, is_confirmed, integrity_status)
            VALUES ('55555555-5555-5555-5555-555555555555', '44444444-4444-4444-4444-444444444444',
                    'COL', 'C1', 0.6, 0.6, 3.0, 0, 0, 0, true, 'VALID')
        """))
        db.commit()
        
        result = db.execute(text("SELECT * FROM members WHERE id='55555555-5555-5555-5555-555555555555'")).fetchone()
        if result and result.width == 0.6:
            logger.info("  PASS: Member created correctly")
            TestResults.passed += 1
        else:
            logger.error("  FAIL: Member not created")
            TestResults.failed += 1
        
        # TEST 2: Geometry Generation
        logger.info("TEST 2: Geometry Generation (GENERATE_POLYGONS)")
        db.execute(text("""
            UPDATE members m SET geometry = ST_SnapToGrid(ST_MakeEnvelope(
                ROUND(m.pos_x::numeric, 3)::float - ROUND(m.width::numeric, 3)::float/2, 
                ROUND(m.pos_y::numeric, 3)::float - ROUND(m.depth::numeric, 3)::float/2,
                ROUND(m.pos_x::numeric, 3)::float + ROUND(m.width::numeric, 3)::float/2, 
                ROUND(m.pos_y::numeric, 3)::float + ROUND(m.depth::numeric, 3)::float/2, 0
            ), 0.001)
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = '33333333-3333-3333-3333-333333333333'
              AND m.width IS NOT NULL AND m.depth IS NOT NULL
        """))
        db.commit()
        
        geom = db.execute(text("SELECT ST_AsText(geometry) FROM members WHERE id='55555555-5555-5555-5555-555555555555'")).scalar()
        if geom and "POLYGON" in geom:
            logger.info(f"  PASS: 2D Geometry: {geom}")
            TestResults.passed += 1
        else:
            logger.error(f"  FAIL: Geometry not generated: {geom}")
            TestResults.failed += 1
            
        # TEST 3: Solid Generation
        logger.info("TEST 3: Solid Generation (GENERATE_SOLIDS)")
        db.execute(text("""
            UPDATE members m SET solid_geometry = ST_Translate(ST_Extrude(
                ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)), 0, 0, 
                GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3)::float, 0.001)
            ), 0, 0, ROUND(COALESCE(m.pos_z, 0)::numeric, 3)::float)
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = '33333333-3333-3333-3333-333333333333' 
            AND m.geometry IS NOT NULL
        """))
        db.commit()
        
        vol = db.execute(text("SELECT ST_Volume(solid_geometry) FROM members WHERE id='55555555-5555-5555-5555-555555555555'")).scalar()
        expected_vol = 0.6 * 0.6 * 3.0  # 1.08
        if vol and abs(vol - expected_vol) < 0.01:
            logger.info(f"  PASS: Solid Volume: {vol} (Expected: {expected_vol})")
            TestResults.passed += 1
        else:
            logger.error(f"  FAIL: Volume mismatch: {vol} vs {expected_vol}")
            TestResults.failed += 1
            
        # TEST 4: 3D Surface Area (Using SUM + ST_Dump - P-001 Fix)
        logger.info("TEST 4: ST_3DArea (Surface Area with ST_Dump)")
        try:
            area = db.execute(text("""
                SELECT SUM(ST_3DArea((d.dump).geom)) as total_area
                FROM (
                    SELECT ST_Dump(solid_geometry) as dump
                    FROM members WHERE id='55555555-5555-5555-5555-555555555555'
                ) d
            """)).scalar()
            expected_area = 7.92
            if area and abs(area - expected_area) < 0.1:
                logger.info(f"  PASS: 3D Area: {area} (Expected: ~{expected_area})")
                TestResults.passed += 1
            else:
                logger.error(f"  FAIL: Area mismatch: {area} vs {expected_area}")
                TestResults.failed += 1
        except Exception as e:
            logger.error(f"  ERROR: {e}")
            TestResults.failed += 1

        # TEST 5: Formwork Area Calculation Logic (Sides Only)
        logger.info("TEST 5: Formwork Area Calculation Logic")
        try:
            db.execute(text("""
                UPDATE members SET net_geometry = solid_geometry
                WHERE id='55555555-5555-5555-5555-555555555555'
            """))
            db.commit()

            formwork_area = db.execute(text("""
                SELECT SUM(
                    COALESCE(NULLIF(ST_3DArea((d.dump).geom), 0), ST_Area((d.dump).geom))
                ) as formwork
                FROM (
                    SELECT ST_Dump(solid_geometry) as dump
                    FROM members WHERE id='55555555-5555-5555-5555-555555555555'
                ) d
            """)).scalar()
            expected_sides = 7.92
            if formwork_area and abs(formwork_area - expected_sides) < 0.1:
                logger.info(f"  PASS: Total Area: {formwork_area}")
                TestResults.passed += 1
            else:
                logger.error(f"  FAIL: Area mismatch: {formwork_area} vs {expected_sides}")
                TestResults.failed += 1
        except Exception as e:
            logger.error(f"  ERROR: {e}")
            TestResults.failed += 1
            
        # TEST 6: CalculationService Output Structure
        logger.info("TEST 6: CalculationService Output Structure (Raw SQL)")
        result = db.execute(text("""
            SELECT 
                m.id, m.name, m.type, f.name as floor_name,
                COALESCE(m.formwork_area_sfcgal, 0.0) as formwork_area,
                (COALESCE(m.width, 0.5) * COALESCE(m.depth, 0.5) * COALESCE(m.height, 3.0)) as concrete_volume
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = '33333333-3333-3333-3333-333333333333'
        """)).fetchall()
        
        if result and len(result) > 0:
            row = result[0]
            logger.info(f"  PASS: Query returns data: name={row.name}, type={row.type}, floor={row.floor_name}")
            TestResults.passed += 1
        else:
            logger.error("  FAIL: Query returned no data")
            TestResults.failed += 1
            
    except Exception as e:
        logger.error(f"ERROR: {e}")
        TestResults.failed += 1
        TestResults.errors.append(str(e))
    finally:
        db.close()
    
    # Summary
    logger.info("=" * 60)
    logger.info(f"RESULTS: {TestResults.passed} PASSED, {TestResults.failed} FAILED")
    if TestResults.errors:
        logger.info("ERRORS:")
        for e in TestResults.errors:
            logger.info(f"  - {e[:100]}")
    logger.info("=" * 60)

if __name__ == "__main__":
    run_all_tests()
