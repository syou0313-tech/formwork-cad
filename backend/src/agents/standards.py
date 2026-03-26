from typing import Dict, Any

class StandardsSpecialist:
    """
    Agent responsible for providing the correct calculation rules 
    based on Japanese MLIT standards.
    """
    
    async def retrieve_rules(self, project_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Returns a dictionary of applicable rules.
        For MVP, this returns a hardcoded set of common Sekisan rules.
        """
        return {
            "opening_deduction_threshold": 0.5, # m2
            "wall_center_vs_inner": "WALL_CORE", # Default for structural
            "column_deduction": True,
            "rebar_anchorage_ratio": 40,
            "formwork_loss_rate": 0.03
        }

standards_specialist = StandardsSpecialist()
