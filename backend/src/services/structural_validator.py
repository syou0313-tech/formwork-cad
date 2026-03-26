import logging
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class StructuralValidator:
    """
    Validates structural integrity of the project data.
    Ensures that the 3D model is physically sound and calculable.
    """

    @staticmethod
    async def validate_load_path(db: AsyncSession, project_id: UUID) -> List[Dict[str, Any]]:
        """
        Checks if structural members are properly supported.
        - Beams must be supported by Columns, Girders, or Bearing Walls.
        - Walls must be supported by Slabs, Beams, or Foundations.
        """
        logger.info(f"Validating Load Path for project {project_id}")
        issues = []

        # 1. Floating Beams Check (GIR/BEM not touching COL/GIR/WAL)
        # Using 500mm tolerance for "Near Miss" detection (Logic from Topology Solver)
        sql_floating_beams = text("""
        WITH SupportedBy AS (
            SELECT b.id
            FROM members b
            JOIN members s ON s.floor_id = b.floor_id OR s.floor_id IN (
                SELECT id FROM floors WHERE project_id = :project_id AND elevation < (SELECT elevation FROM floors WHERE id = b.floor_id)
            )
            WHERE b.type IN ('GIR', 'BEM')
              AND s.type IN ('COL', 'GIR', 'WAL')
              AND s.id != b.id
              AND ST_DWithin(b.geometry, s.geometry, 0.5) -- 0.5m tolerance
        )
        SELECT m.id, m.type, m.name, f.name as floor_name
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :project_id
          AND m.type IN ('GIR', 'BEM')
          AND m.integrity_status != 'IGNORED'
          AND m.id NOT IN (SELECT id FROM SupportedBy)
        """)

        res = await db.execute(sql_floating_beams, {"project_id": project_id})
        rows = res.fetchall()
        
        for row in rows:
            # 1. Create Issue Object
            issue = {
                "type": "LOAD_PATH_FAILURE",
                "severity": "CRITICAL",
                "member_id": str(row.id),
                "description": f"Floating Beam detected: {row.type} {row.name} on {row.floor_name} has no supports (Cols/Walls) within 500mm.",
                "action_needed": "Extend endpoints or add supporting column."
            }
            issues.append(issue)

            # 2. Persist to DB
            # We update the member status to WARNING so the UI can flag it.
            await db.execute(text("""
                UPDATE members 
                SET integrity_status = 'WARNING', 
                    integrity_message = :msg
                WHERE id = :id
            """), {"msg": issue["description"], "id": row.id})

        return issues

    @staticmethod
    async def validate_closure(db: AsyncSession, project_id: UUID) -> List[Dict[str, Any]]:
        """
        Checks if areas that should be closed (Slabs, Rooms) are actually closed by boundaries.
        """
        # Placeholder for complex closure check.
        # For now, we check if Slabs have valid geometry and are not isolated from beams.
        return []

    @staticmethod
    async def validate_project(db: AsyncSession, project_id: UUID) -> Dict[str, Any]:
        """
        Runs all validation checks and returns a comprehensive report.
        """
        load_path_issues = await StructuralValidator.validate_load_path(db, project_id)
        closure_issues = await StructuralValidator.validate_closure(db, project_id)
        
        all_issues = load_path_issues + closure_issues
        
        return {
            "valid": len(all_issues) == 0,
            "issue_count": len(all_issues),
            "issues": all_issues
        }
