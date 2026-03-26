# -*- coding: utf-8 -*-
"""ST_3DArea Diagnostic Test - Verify PostGIS/SFCGAL behavior"""
from sqlalchemy import create_engine, text
from src.config import settings

engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", ""))

def run_test():
    print("=" * 60)
    print("ST_3DArea Diagnostic Test")
    print("=" * 60)
    
    with engine.connect() as conn:
        # Test 1: Simple 2D Polygon (should return 2D area)
        print("\nTest 1: 2D Polygon")
        try:
            result = conn.execute(text("""
                SELECT ST_Area(ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'))
            """)).scalar()
            print(f"  ST_Area: {result} (Expected: 1.0)")
        except Exception as e:
            print(f"  ERROR: {e}")
        
        # Test 2: 3D Polygon (Z coords)
        print("\nTest 2: 3D Polygon (POLYGON Z)")
        try:
            result = conn.execute(text("""
                SELECT ST_3DArea(ST_GeomFromText('POLYGON Z((0 0 0, 1 0 0, 1 1 0, 0 1 0, 0 0 0))'))
            """)).scalar()
            print(f"  ST_3DArea: {result} (Expected: 1.0)")
        except Exception as e:
            print(f"  ERROR: {e}")

        # Test 3: Extruded Polygon
        print("\nTest 3: Extruded Polygon (ST_Extrude)")
        try:
            result = conn.execute(text("""
                SELECT ST_3DArea(ST_Extrude(ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'), 0, 0, 1))
            """)).scalar()
            print(f"  ST_3DArea: {result} (Expected: 6.0 for unit cube)")
        except Exception as e:
            print(f"  ERROR: {e}")
            
        # Test 4: Check geometry type of extruded polygon
        print("\nTest 4: Geometry Type of Extruded")
        try:
            result = conn.execute(text("""
                SELECT ST_GeometryType(ST_Extrude(ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'), 0, 0, 1))
            """)).scalar()
            print(f"  Type: {result}")
        except Exception as e:
            print(f"  ERROR: {e}")

        # Test 5: Check if ST_MakeSolid affects area
        print("\nTest 5: ST_MakeSolid + ST_3DArea")
        try:
            result = conn.execute(text("""
                SELECT ST_3DArea(ST_MakeSolid(ST_Extrude(ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'), 0, 0, 1)))
            """)).scalar()
            print(f"  ST_3DArea after MakeSolid: {result}")
        except Exception as e:
            print(f"  ERROR: {e}")

        # Test 6: Check SFCGAL version
        print("\nTest 6: SFCGAL Version")
        try:
            result = conn.execute(text("SELECT postgis_sfcgal_version()")).scalar()
            print(f"  Version: {result}")
        except Exception as e:
            print(f"  ERROR: {e}")

        # Test 7: Check what ST_Dump returns for extruded geometry
        print("\nTest 7: ST_Dump on Extruded Geometry")
        try:
            result = conn.execute(text("""
                SELECT 
                    (d.dump).path, 
                    ST_GeometryType((d.dump).geom) as type,
                    ST_3DArea((d.dump).geom) as area
                FROM (
                    SELECT ST_Dump(ST_Extrude(ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'), 0, 0, 1)) as dump
                ) d
                LIMIT 10
            """)).fetchall()
            for row in result:
                print(f"  Path: {row.path}, Type: {row.type}, Area: {row.area}")
        except Exception as e:
            print(f"  ERROR: {e}")
        
        # Test 8: Fixed Query with SUM
        print("\nTest 8: FIXED - SUM of ST_Dump Areas")
        try:
            result = conn.execute(text("""
                SELECT SUM(ST_3DArea((d.dump).geom)) as total_area
                FROM (
                    SELECT ST_Dump(ST_Extrude(
                        ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'), 
                        0, 0, 1
                    )) as dump
                ) d
            """)).scalar()
            print(f"  SUM of Areas: {result} (Expected: 6.0)")
        except Exception as e:
            print(f"  ERROR: {e}")

    print("\n" + "=" * 60)

if __name__ == "__main__":
    run_test()
