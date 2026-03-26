
import asyncio
import sys
import os
import logging
from uuid import uuid4
from sqlalchemy import text, select

from dotenv import load_dotenv

# Add backend directory to sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../"))
sys.path.append(backend_dir)

# Explicitly load .env
env_path = os.path.join(backend_dir, ".env")
print(f"[Audit] Loading .env from: {env_path}")
load_dotenv(env_path)

from src.db.session import get_db_session

from src.services.import_pipeline_service import ImportPipelineService
from src.services.export_service import ExportService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.models import Project, Floor, Member

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def run_final_audit():
    print("\n" + "="*60)
    print("      FINAL SYSTEM AUDIT (PM HEALTH CHECK)      ")
    print("="*60 + "\n")

    audit_report = {
        "AI_IMPORT": "PENDING",
        "DB_INTEGRITY": "PENDING",
        "CALCULATION": "PENDING",
        "EXPORT": "PENDING"
    }

    async with get_db_session() as db:
        project_id = uuid4()
        floor_id = uuid4()

        try:
            # --- 1. SETUP ---
            print("[SETUP] Creating Test Environment...")
            db.add(Project(id=project_id, name="Audit Project", organization_id=None))
            db.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
            await db.commit()
            print("  > Project & Floor Created.")

            # --- 2. AI IMPORT CHECK ---
            print("\n[CHECK 1] AI Import Pipeline (Mock Mode)...")
            try:
                result = await ImportPipelineService.run_import_pipeline(
                    db=db,
                    project_id=project_id,
                    image_data=b"audit_dummy_data",
                    floor_id=floor_id,
                    use_mock=True
                )
                if result["status"] == "SUCCESS":
                    print(f"  > Success. Extracted {result['extracted_count']} members.")
                    audit_report["AI_IMPORT"] = "PASS"
                else:
                    print(f"  > Failed: {result.get('error')}")
                    audit_report["AI_IMPORT"] = "FAIL"
            except Exception as e:
                print(f"  > Exception: {e}")
                audit_report["AI_IMPORT"] = "CRITICAL FAIL"

            # --- 3. DB INTEGRITY CHECK ---
            print("\n[CHECK 2] Database Integrity...")
            try:
                stmt = select(Member).where(Member.floor_id == floor_id)
                members = (await db.execute(stmt)).scalars().all()
                if len(members) > 0:
                    # Check connection to Coordinate Resolver results
                    resolved_count = sum(1 for m in members if m.pos_x is not None)
                    print(f"  > Valid Members in DB: {len(members)}")
                    print(f"  > Coordinate Resolved: {resolved_count}/{len(members)}")
                    audit_report["DB_INTEGRITY"] = "PASS"
                else:
                    print("  > No members found in DB after pipeline.")
                    audit_report["DB_INTEGRITY"] = "FAIL"
            except Exception as e:
                print(f"  > Exception: {e}")
                audit_report["DB_INTEGRITY"] = "FAIL"

            # --- 4. CALCULATION CHECK ---
            print("\n[CHECK 3] Spatial Calculation & Quantity Survey...")
            try:
                # Force Trigger Calculation (Mock pipeline might skip it or user needs to press button)
                print("  > Triggering Full Spatial Calculation...")
                await SpatialCalculationServiceV2.run_full_pipeline(db, project_id)
                await db.commit() # Ensure results are persisted
                
                # Re-fetch members to get updated areas
                members = (await db.execute(select(Member).where(Member.floor_id == floor_id))).scalars().all()

                # Check for formwork_area
                # Note: SFCGAL area is stored in formwork_area_sfcgal, mapped to formwork_area property usually
                has_area = any(m.formwork_area_sfcgal is not None and m.formwork_area_sfcgal > 0 for m in members)
                if has_area:
                    print(f"  > Formwork Area calculated successfully. ({len(members)} members)")
                    audit_report["CALCULATION"] = "PASS"
                else:
                    print("  > Formwork Area is missing.")
                    audit_report["CALCULATION"] = "FAIL"
            except Exception as e:
                 print(f"  > Exception: {e}")
                 audit_report["CALCULATION"] = "FAIL"

            # --- 5. EXPORT CHECK ---
            print("\n[CHECK 4] Export Functionality (CSV)...")
            try:
                # Mock Export
                # Need to construct result_data expected by ExportService
                result_data = {
                    "project_id": project_id,
                    "total_formwork_area": sum((m.formwork_area_sfcgal or 0) for m in members),
                    "total_concrete_volume": sum((m.concrete_volume or 0) for m in members),
                    "details": [
                        {
                            "name": m.name, 
                            "type": m.type, 
                            "floor_name": "1F", 
                            "formwork_area": m.formwork_area_sfcgal,
                            "concrete_volume": m.concrete_volume
                        } for m in members
                    ]
                }
                
                # Correct method call
                export_io = ExportService.export_csv(result_data)
                csv_content = export_io.getvalue()
                
                if len(csv_content) > 0:
                    print("  > Export Service executed. CSV generated.")
                    audit_report["EXPORT"] = "PASS"
                else:
                    print("  > Export Failed: Empty output.")
                    audit_report["EXPORT"] = "FAIL"
            except Exception as e:
                print(f"  > Exception: {e}")
                audit_report["EXPORT"] = "FAIL"

        except Exception as e:
            print(f"\n[FATAL] Setup or Execution failed: {e}")
            await db.rollback()

        finally:
            # --- TEARDOWN ---
            print("\n[TEARDOWN] Cleaning up...")
            try:
                # Ensure we are in a clean state for Teardown
                await db.rollback()
                await db.execute(text("DELETE FROM members WHERE floor_id = :fid"), {"fid": floor_id})
                await db.execute(text("DELETE FROM floors WHERE id = :pid"), {"pid": floor_id})
                await db.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": project_id})
                await db.commit()
            except Exception as e:
                print(f"Teardown failed (might be expected if setup failed): {e}")

    # --- REPORT SUMMARY ---
    print("\n" + "="*60)
    print("      AUDIT RESULT SUMMARY      ")
    print("="*60)
    all_pass = True
    for key, val in audit_report.items():
        status_icon = "[OK]" if val == "PASS" else "[NG]"
        print(f" {status_icon} {key.ljust(15)}: {val}")
        if val != "PASS": all_pass = False

    if all_pass:
        print("\n >> RESULT: SYSTEM GREEN. READY FOR RELEASE.")
    else:
        print("\n >> RESULT: SYSTEM RED. FIX REQUIRED.")
    print("="*60 + "\n")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run_final_audit())
