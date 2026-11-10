"""Synthetic confirmation-only reproduction: never accesses a database or AI."""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import json, os, sys
ROOT = Path(__file__).resolve().parents[3]
os.environ.update(DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:1/formwork_test_unresolved", DEBUG="true", JWT_SECRET_KEY="synthetic-evidence-only", GEMINI_API_KEY="", ANTHROPIC_API_KEY="", OPENAI_API_KEY="")
sys.path.insert(0, str(ROOT / "backend"))
from src.services.member_input_review import build_input_status, confirm_input
rows=[]
for unresolved in ["dimensions.axis_assignment", "member_association", "dimension_candidates.truncated", "参照断面の候補が複数"]:
    member=SimpleNamespace(name="SYNTHETIC-F2", type="FND", width=1.6, depth=1.6, height=.45,
        pos_x=0., pos_y=0., pos_z=.225, source_drawing_id=uuid4(), source_page=1, source_bbox=[.1,.1,.2,.2],
        ai_extracted={"input_evidence":{"version":1,"unresolved_fields":[unresolved]}},
        properties={"input_review":{"basis":"design","note":"原図を照合したという一般記述",
            "level_reference":"center","level_value_m":.225,"level_datum":"floor",
            "dimensions_checked":True,"position_checked":True}}, is_confirmed=False,
        review_source=None, needs_review=True, review_reason=unresolved)
    before=build_input_status(member,"design")
    confirm_input(member,uuid4(),"design")
    after=build_input_status(member,"design")
    rows.append({"unresolved_field":unresolved,"can_confirm_before":before["can_confirm"],
        "confirmed_after":after["is_confirmed"],"issues":after["issues"],
        "raw_unresolved_retained":member.ai_extracted["input_evidence"]["unresolved_fields"]})
result={"scope":"synthetic confirmation only; no real member, no database, no external AI", "cases":rows,
    "independent_rectangular_example":{"note":"Illustrative dimensions only, not an accepted customer quantity; excludes contacts/bottom and placement", "candidate_m":[1.6,1.6,.45], "alternative_m":[.8,1.6,.45], "candidate_volume_m3":1.6*1.6*.45,"alternative_volume_m3":.8*1.6*.45}}
print(json.dumps(result,ensure_ascii=False,indent=2))
