"""Tiny paid preflight before the single authorized trial: does the real provider accept the
product's exact request shape, and does the product's own usage/result validation accept the
real response shape?

Sends the product's own payload (build_trial_payload) with a blank synthetic 28x28 PNG
(no customer data) once per model. Prints no response content and no credential: only the
HTTP outcome, usage keys/values, stop_reason and whether the product validators pass.
Runs inside the live API container; bypasses the trial ledger on purpose (no DB access).
"""
import json
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent
CODE = r'''
import asyncio, io, json
from decimal import Decimal
from PIL import Image
from src.config import settings
from src.services.local_trial_policy import build_trial_policy, build_trial_payload, validate_trial_result
from src.services import local_trial_workflow as wf

async def main():
    buffer = io.BytesIO(); Image.new("RGB", (28, 28), "white").save(buffer, format="PNG")
    png = buffer.getvalue()
    policy = build_trial_policy(1)
    out = []
    for stage_name in ("extract", "classify"):
        stage = next(s for s in policy["stages"] if s["stage"] == stage_name)
        payload = build_trial_payload(policy, 0, stage_name, png)
        payload["max_tokens"] = 1024  # probe only: bound the cost; the trial keeps the policy value
        item = {"stage": stage_name, "model": stage["model"], "request_keys": sorted(payload),
                "output_config_keys": sorted(payload["output_config"]), "effort": payload["output_config"]["effort"]}
        try:
            response = await wf.send_trial_http(payload, settings.ANTHROPIC_API_KEY)
        except Exception as error:
            item.update(sent=True, http_ok=False, error=type(error).__name__ + ": " + str(error)[:80])
            out.append(item); continue
        usage = response.get("usage") or {}
        item.update(sent=True, http_ok=True, response_model=response.get("model"), stop_reason=response.get("stop_reason"),
                    stop_details_present=response.get("stop_details") is not None,
                    content_block_types=[b.get("type") for b in response.get("content", [])],
                    top_level_keys=sorted(response), usage=usage)
        try:
            parsed = wf.response_usage(response, stage)
            item["product_usage_check"] = "accepted"
            cost = (Decimal(parsed.input_tokens) * Decimal(stage["input_usd_per_million"])
                    + Decimal(parsed.output_tokens) * Decimal(stage["output_usd_per_million"])) / Decimal(1000000)
            item["cost_usd"] = str(cost)
        except Exception as error:
            item["product_usage_check"] = "REJECTED " + type(error).__name__ + ": " + str(error)[:80]
        try:
            validate_trial_result(response, 28, 28)
            item["product_result_check"] = "accepted"
        except Exception as error:
            item["product_result_check"] = "rejected " + type(error).__name__ + ": " + str(error)[:80]
        out.append(item)
    print(json.dumps(out))
asyncio.run(main())
'''


def main():
    assert sys.argv[1:] == ["--send-two-synthetic-requests"]
    result = subprocess.run(["docker", "exec", "-i", "formwork-backend-dev", "python", "-B", "-"],
                            input=CODE, text=True, capture_output=True, timeout=600)
    if result.returncode != 0:
        print("probe failed to run:", result.stderr.strip().splitlines()[-1][:200] if result.stderr.strip() else "no stderr")
        raise SystemExit(1)
    report = json.loads(result.stdout.splitlines()[-1])
    (OUT / "provider-shape-probe.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
