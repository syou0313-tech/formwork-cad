"""Offline arithmetic only. No API, credentials, PDFs, or runtime imports."""
import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone

RATES = {"claude-fable-5-1": (10, 50), "claude-sonnet-5-5": (2, 10)}
SOURCES = [
 "https://claude.com/pricing",
 "https://platform.claude.com/docs/en/about-claude/pricing",
 "https://platform.claude.com/docs/en/build-with-claude/vision",
 "https://platform.claude.com/docs/en/build-with-claude/vision-coordinates",
 "https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost",
 "https://platform.claude.com/docs/en/models/fable-5-1/overview",
 "https://platform.claude.com/docs/en/models/sonnet-5-5/overview",
]
def integer(v, minimum=0):
    if type(v) is not int or v < minimum:
        raise ValueError("Expected bounded non-negative integer")
    return v

def visual_tokens(width, height):
    integer(width, 1); integer(height, 1)
    tokens = ((width + 27)//28) * ((height + 27)//28)
    if max(width, height)>2576 or tokens>4784:
        raise ValueError("Would trigger model resize: reject, never downsample")
    return tokens

def tiles(extent, side=1792, overlap=320):
    integer(extent, 1); integer(side, 1); integer(overlap)
    if overlap >= side: raise ValueError("Invalid overlap")
    return 1 if extent<=side else 1+(extent-side+side-overlap-1)//(side-overlap)

def usd(micro):
    integer(micro)
    return str(micro//1000000)+"."+str(micro%1000000).zfill(6)

def price(model, input_tokens, output_tokens, calls, attempts=1):
    if model not in RATES: raise ValueError("Unknown model/rate: stop")
    for n in (input_tokens, output_tokens, calls): integer(n)
    integer(attempts,1)
    if input_tokens>1000000 or output_tokens>128000 or calls>100000 or attempts>4:
        raise ValueError("Outside this planner's explicitly bounded scope")
    ri,ro=RATES[model]
    return (input_tokens*ri+output_tokens*ro)*calls*attempts

def scenario(name, fable_calls, sonnet_calls, cap_usd, fable_output=8192, sonnet_output=2048, attempts=1):
    rows=[]
    for model,n,out in [("claude-fable-5-1",fable_calls,fable_output),("claude-sonnet-5-5",sonnet_calls,sonnet_output)]:
        micro=price(model,16384,out,n,attempts)
        rows.append({"model":model,"logical_calls":n,"max_attempts_per_call":attempts,
          "max_http_attempts":n*attempts,"input_tokens_including_images_cap":16384,
          "output_tokens_including_thinking_cap":out,"upper_cost_usd":usd(micro)})
    total=sum(price(r["model"],16384,r["output_tokens_including_thinking_cap"],r["logical_calls"],attempts) for r in rows)
    return {"name":name,"rows":rows,"max_http_attempts":(fable_calls+sonnet_calls)*attempts,
      "conditional_upper_cost_usd":usd(total),"candidate_api_subtotal_cap_usd":str(cap_usd),
      "cap_covers_conditional_reservation":cap_usd*1000000>=total,
      "actual_input_tokens":None,"actual_output_tokens":None,"actual_cost_usd":None,
      "invoice_total_usd":None,"executable":False,"user_approved":False}

def plan():
    n=2*tiles(12571)*tiles(13427)
    return {
      "schema_version":"large-drawing-cost-plan-v1","prepared_date_label":"2026-11-10",
      "source_verified_date_utc":"2026-11-09","sources":SOURCES,
      "status":"proposal_only_not_authorization_not_runtime_budget",
      "provider":"anthropic","endpoint":"https://api.anthropic.com/v1/messages",
      "rates_usd_per_million":{k:{"input":str(v[0]),"output":str(v[1])} for k,v in RATES.items()},
      "image_cap":{"max_edge":2576,"max_visual_tokens":4784,"patch_px":28,
        "proposed_tile_side_px":1792,"proposed_overlap_px":320,"tile_visual_tokens":4096,
        "dpi":200,"provisional_page_extent_px":[12571,13427],"pages":2,
        "tiles_per_page":n//2,"total_tiles":n,"actual_rendered_extents_verified_here":False},
      "input_limit":{"total_tokens_per_request":16384,"includes_image_tokens":True,
        "remaining_text_schema_wrappers_allowance_at_full_tile":12288,
        "actual_payload_count":None,"upper_bound_proven":False,
        "proof_required":"Exact serialized system/messages/schema/few-shot/history and provider overhead must have a justified total upper bound; do not use chars/4 or assume image tokens are the whole input.",
        "count_endpoint_used":False},
      "conditions":["standard first-party global inference only","no prompt caching or server tools",
        "no batch discount, fast mode or premium service tier","one lossless image per request",
        "no hidden SDK retries or automatic repair/continuation requests",
        "independent reread receives original ROI, not the first answer",
        "8192 output includes all billed thinking; truncation is failure, not success",
        "every failed/unknown attempt retains full reservation; stop whole run on unknown",
        "rates/fees/input proof unknown => stop before sending",
        "tax, currency conversion and card fees unknown; caps are API subtotals only"],
      "scenarios":[
        scenario("roi_smoke_4_regions_extract_and_reread",8,4,6),
        scenario("two_pages_one_extract_and_one_independent_reread",2*n,n,200),
        scenario("four_arm_two_repetitions_illustrative_1_1_3_4_pass_envelope",n*9*2,n*4*2,1800),
        scenario("roi_existing_65536_output_4_attempts_WARNING",8,4,120,65536,65536,4)],
      "four_arm_envelope":{"passes_per_tile":{"current_bulk":1,"prompt_schema_only":1,"staged":3,"staged_crosscheck_independent":4},
        "repetitions":2,"classification_per_arm_repeat_per_tile":1,
        "actual_call_graph_verified":False,"is_frozen_legacy_equivalent":False,
        "warning":"Illustration only. Retiling legacy changes baseline; actual legacy full-page mode conflicts with no-resize. Exact four-arm total remains unknown until frozen adapters and call graph exist."},
      "full_comparison_actual_total":None,"live_calls_made":0}
if __name__=="__main__":
    print(json.dumps(plan(),ensure_ascii=False,indent=2))
