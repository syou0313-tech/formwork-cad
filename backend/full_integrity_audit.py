
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member, Floor, Project
from sqlalchemy import select, text

async def audit_integrity():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return

        print(f"=== Integrity Audit Report: {proj.name} ===")
        
        # 1. Integrity Status Breakdown
        res = await db.execute(select(Member.integrity_status, text("count(id)")).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id))).group_by(Member.integrity_status))
        status_counts = res.all()
        print("\n[Integrity Status Breakdown]")
        for status, count in status_counts:
            print(f"- {status:8}: {count} members")

        # 2. List WARNING/INVALID members
        res = await db.execute(select(Member).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id)), Member.integrity_status != 'VALID'))
        faulty = res.scalars().all()
        if faulty:
            print("\n[Suspicious Members (Integrity Warning/Invalid)]")
            for m in faulty:
                print(f"- ID: {m.id} | Name: {m.name:5} | Type: {m.type:3} | Status: {m.integrity_status:8} | Msg: {m.integrity_message}")
        else:
            print("\n[✓] No members with static integrity warnings (All geometry is valid).")

        # 3. Analyze the 17 "Uncalculated/Zero Area" members specifically
        res = await db.execute(select(Member).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id)), (Member.formwork_area_sfcgal.is_(None)) | (Member.formwork_area_sfcgal == 0)))
        zeros = res.scalars().all()
        print(f"\n[Analysis of Uncalculated/Zero Area Members ({len(zeros)} items)]")
        for m in zeros:
            # Check contact with other members
            res_contact = await db.execute(text("""
                SELECT m2.name, m2.type, 
                       ST_Area(ST_Intersection(ST_Envelope(m1.geometry), ST_Envelope(m2.geometry))) as overlap_env_area
                FROM members m1, members m2
                WHERE m1.id = :mid AND m1.id <> m2.id
                AND ST_Intersects(m1.geometry, m2.geometry)
            """), {"mid": str(m.id)})
            contacts = res_contact.all()
            
            contact_str = ", ".join([f"{c[0]}({c[1]})" for c in contacts])
            print(f"- {m.name:5}({m.type}) ID: {str(m.id)[:8]}... | Status: {'NULL Area' if m.formwork_area_sfcgal is None else '0.0 Area'} | Contacts: {contact_str if contact_str else 'NONE'}")

if __name__ == "__main__":
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    asyncio.run(audit_integrity())
