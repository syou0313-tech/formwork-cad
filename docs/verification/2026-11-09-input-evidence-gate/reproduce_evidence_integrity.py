"""Read-only synthetic evidence-integrity observations before a fix."""
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
import json, os, sys
ROOT=Path(__file__).resolve().parents[3]
os.environ.update(DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:1/formwork_test_unresolved", DEBUG="true", JWT_SECRET_KEY="synthetic-only", GEMINI_API_KEY="", ANTHROPIC_API_KEY="", OPENAI_API_KEY="")
sys.path.insert(0,str(ROOT/"backend"))
from src.services.member_input_review import input_fingerprint
from src.services.extraction_validation_service import ExtractionValidationService
base={"input_evidence":{"unresolved_fields":["depth"]},
      "input_evidence_alternatives":[{"dimension_candidates":[{"basis":"design","width":.8,"depth":1.6,"height":.45}]}],
      "schedule_evidence":{"width":800,"depth":1600,"source_page":2},"plan_read":{"width":.8}}
member=SimpleNamespace(name="SYNTHETIC",type="FND",width=.8,depth=1.6,height=.45,properties={},ai_extracted=base)
old=input_fingerprint(member); hashes=[]
for key in ["input_evidence_alternatives","schedule_evidence","plan_read"]:
    member.ai_extracted=deepcopy(base)
    member.ai_extracted[key]={"changed":"synthetic evidence changed"}
    hashes.append({"changed_key":key,"fingerprint_invalidated":input_fingerprint(member)!=old})
normal=[]
for label,raw in [("overflow",[f"issue-{i}" for i in range(33)]),("string","depth"),("malformed_entry",["depth",{"field":"width"}])]:
    source={"width":.8,"depth":1.6,"height":.45,"input_evidence":{"unresolved_fields":raw}}
    result=ExtractionValidationService.normalize_input_evidence(source)
    normal.append({"input":label,"saved_unresolved_fields":result["unresolved_fields"]})
print(json.dumps({"scope":"synthetic/no database/no external AI","fingerprint_cases":hashes,"normalization_cases":normal},ensure_ascii=False,indent=2))
