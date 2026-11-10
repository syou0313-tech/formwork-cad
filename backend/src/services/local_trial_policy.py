"""Fixed, dated local-trial cost/payload policy. No credentials, storage or HTTP.

Policy construction and byte serialization do not authorize sending. The caller
must bind this complete policy and immutable images to current consent/budget,
check evidence expiry at prepare/approval/claim, and keep unresolved reservations.
"""
import base64
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import io
import json

from PIL import Image, UnidentifiedImageError

from src.services.local_trial_contract import ENDPOINT, PROMPTS, SCHEMA_JSON, STAGES, SYSTEM

EVIDENCE_CHECKED_AT = "2026-11-09T20:10:33.225137+00:00"
EVIDENCE_VALID_UNTIL = "2026-11-10T20:10:33.225137+00:00"
API_VERSION = "2023-06-01"
_MODELS = ("claude-fable-5-1", "claude-fable-5-1", "claude-sonnet-5-5")
_OUTPUTS = (8192, 8192, 2048)
_RATES = (("10", "50"), ("10", "50"), ("2", "10"))
_PNG_LIMIT = 5 * 1024 * 1024


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("utf-8")


def canonical_sha256(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _provider_result_schema():
    # Claude structured outputs only supports minItems of 0/1 and no maxItems.
    # Keep the exact four-coordinate contract in the local validator and retain
    # both schemas in the signed policy rather than send unsupported keywords.
    schema = json.loads(SCHEMA_JSON)
    box = schema["properties"]["observations"]["items"]["properties"]["bbox_px"]
    box.pop("minItems")
    box.pop("maxItems")
    box["description"] = "Exactly four integers [x0, y0, x1, y1], a positive half-open box in the supplied image's pixels."
    return schema


def build_trial_policy(region_count: int) -> dict:
    _require(type(region_count) is int and 1 <= region_count <= 4, "one_to_four_regions_required")
    stages = []
    for stage, model, output, rates, prompt in zip(STAGES, _MODELS, _OUTPUTS, _RATES, PROMPTS):
        bound = Decimal(rates[0]) + Decimal(rates[1]) * output / Decimal(1000000)
        stages.append(dict(stage=stage, model=model, max_input_tokens=1000000,
            max_output_tokens=output, output_includes_thinking=True,
            input_usd_per_million=rates[0], output_usd_per_million=rates[1],
            per_attempt_limit_usd=str(bound), thinking_type="adaptive",
            effort="medium" if stage == "classify" else "high", prompt=prompt))
    per_region = sum((Decimal(stage["per_attempt_limit_usd"]) for stage in stages), Decimal(0))
    body = dict(
        version="local-trial-policy-v1", endpoint=ENDPOINT, api_version=API_VERSION,
        region_count=region_count, maximum_attempts=region_count * 3, stages=stages,
        system=SYSTEM, result_schema=json.loads(SCHEMA_JSON),
        provider_result_schema=_provider_result_schema(),
        evidence=dict(checked_at=EVIDENCE_CHECKED_AT, valid_until=EVIDENCE_VALID_UNTIL,
            method="GET", endpoint="https://api.anthropic.com/v1/models/{id}",
            api_version=API_VERSION, inference_requests=0,
            models=[dict(id=model, max_input_tokens=1000000, max_tokens=128000,
                         image_input_supported=True, adaptive_thinking_supported=True,
                         disabled_thinking_supported=False)
                    for model in ("claude-fable-5-1", "claude-sonnet-5-5")],
            pricing_source="https://platform.claude.com/docs/en/about-claude/pricing",
            long_context_premium=False),
        image=dict(media_type="image/png", max_width=1792, max_height=1792,
            max_bytes=_PNG_LIMIT, one_image_per_request=True,
            transformations={"oversized_image": "error"}, resize_allowed=False),
        service_tier="standard_only", inference_geo="global", stream=False,
        retries=0, fallback_requests=0, continuation_requests=0, repair_requests=0,
        tools=False, cache=False, history=False, batch=False, fast_mode=False,
        independent_reread_receives_prior_result=False,
        currency="USD", per_region_limit_usd=str(per_region),
        total_limit_usd=str(per_region * region_count),
        bound_kind="conservative_api_subtotal_excluding_taxes_fees_fx",
        actual_cost_estimate_usd=None, invoice_total_limit=None,
        approval_granted=False, live_attempts_authorized=0,
        automatic_release_on_failure=False,
        unknown_outcome="retain_full_reservation_and_stop_run",
    )
    return {**body, "digest": canonical_sha256(body)}


def validate_trial_policy(policy) -> dict:
    _require(type(policy) is dict, "fixed_trial_policy_required")
    try:
        expected = build_trial_policy(policy.get("region_count"))
        _require(canonical_bytes(policy) == canonical_bytes(expected), "trial_policy_changed")
    except (TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("invalid_trial_policy") from exc
    return expected


def require_trial_policy_current(policy, now: datetime) -> None:
    current = validate_trial_policy(policy)
    _require(type(now) is datetime and now.tzinfo is not None and now.utcoffset() is not None,
             "aware_policy_check_time_required")
    instant = now.astimezone(timezone.utc)
    _require(datetime.fromisoformat(current["evidence"]["checked_at"]) <= instant
             < datetime.fromisoformat(current["evidence"]["valid_until"]), "trial_policy_evidence_expired")


def inspect_trial_image(image: bytes) -> dict:
    """Validate PNG bytes in memory without resizing/reencoding or file access."""
    _require(type(image) is bytes and 0 < len(image) <= _PNG_LIMIT, "bounded_png_bytes_required")
    try:
        with Image.open(io.BytesIO(image)) as decoded:
            _require(decoded.format == "PNG", "png_required")
            width, height = decoded.size
            _require(1 <= width <= 1792 and 1 <= height <= 1792, "image_dimensions_exceeded")
            _require(getattr(decoded, "n_frames", 1) == 1, "single_frame_png_required")
            _require(decoded.mode in ("RGB", "RGBA", "L", "LA", "P"), "supported_png_mode_required")
            decoded.verify()
        with Image.open(io.BytesIO(image)) as decoded:
            decoded.load()
            # Reject EXIF orientation rather than silently rotate the selected region.
            _require(decoded.getexif().get(274, 1) == 1, "image_orientation_unverified")
    except (OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("invalid_png") from exc
    return dict(width=width, height=height, size_bytes=len(image),
                sha256=hashlib.sha256(image).hexdigest())


def build_trial_payload(policy, roi_index: int, stage: str, image: bytes) -> dict:
    """Serialize one fixed request, never send. No prior answer or extra input accepted."""
    current = validate_trial_policy(policy)
    _require(type(roi_index) is int and 0 <= roi_index < current["region_count"], "selected_region_required")
    _require(type(stage) is str and stage in STAGES, "known_trial_stage_required")
    inspect_trial_image(image)
    spec = next(item for item in current["stages"] if item["stage"] == stage)
    return dict(model=spec["model"], max_tokens=spec["max_output_tokens"],
        system=current["system"], stream=False, service_tier="standard_only", inference_geo="global",
        thinking={"type": "adaptive"},
        output_config={"effort": spec["effort"], "format": {
            "type": "json_schema", "schema": deepcopy(current["provider_result_schema"])}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
             "data": base64.b64encode(image).decode("ascii")},
             "transformations": {"oversized_image": "error"}},
            {"type": "text", "text": spec["prompt"]},
        ]}])


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate_result_key")
        result[key] = value
    return result


def _observations(body, width, height):
    _require(type(width) is int and type(height) is int and 1 <= width <= 1792
             and 1 <= height <= 1792, "result_image_dimensions_required")
    _require(type(body) is dict and set(body) == {"classification", "observations", "warnings"},
             "exact_trial_result_shape_required")
    _require(type(body["classification"]) is str and body["classification"] in {
        "foundation", "slab", "other", "unknown"}, "known_classification_required")
    observations, warnings = body["observations"], body["warnings"]
    _require(type(observations) is list and len(observations) <= 1000, "bounded_observations_required")
    _require(type(warnings) is list and len(warnings) <= 128
             and all(type(warning) is str and len(warning) <= 2000 for warning in warnings),
             "bounded_warnings_required")
    for observation in observations:
        _require(type(observation) is dict and set(observation) == {"text", "bbox_px", "uncertain"},
                 "exact_observation_shape_required")
        _require(type(observation["text"]) is str and len(observation["text"]) <= 8192,
                 "bounded_observation_text_required")
        _require(type(observation["uncertain"]) is bool, "explicit_uncertainty_required")
        box = observation["bbox_px"]
        _require(type(box) is list and len(box) == 4 and all(type(n) is int for n in box),
                 "integer_pixel_bbox_required")
        _require(0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height,
                 "result_bbox_outside_image")
    return deepcopy(body)


def validate_trial_result(response, width: int, height: int) -> dict:
    """Accept only a finished JSON observation result; never adopt quantities.

    Provider envelope metadata may contain usage/id/model. Only one text block
    supplies the schema, and thinking blocks cannot supply an alternate answer.
    """
    _require(type(response) is dict and response.get("stop_reason") == "end_turn",
             "complete_trial_response_required")
    content = response.get("content")
    _require(type(content) is list and 1 <= len(content) <= 32, "bounded_response_content_required")
    texts = []
    for block in content:
        _require(type(block) is dict and type(block.get("type")) is str
                 and block["type"] in {"text", "thinking", "redacted_thinking"},
                 "unexpected_response_block")
        if block["type"] == "text":
            _require(type(block.get("text")) is str, "json_result_text_required")
            texts.append(block["text"])
    _require(len(texts) == 1 and len(texts[0]) <= 200000, "one_bounded_json_result_required")
    try:
        body = json.loads(texts[0], object_pairs_hook=_unique_object,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite_result")))
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("invalid_result_json") from exc
    return _observations(body, width, height)


def compare_independent_results(first, second, *, width: int, height: int) -> dict:
    """Keep both independent observations. Agreement is not human confirmation."""
    original = _observations(first, width, height)
    reread = _observations(second, width, height)
    def signature(value):
        return value["classification"], sorted(canonical_bytes(item) for item in value["observations"])
    mismatch = signature(original) != signature(reread)
    uncertain = any(item["uncertain"] for value in (original, reread) for item in value["observations"])
    requires_review = (mismatch or uncertain or bool(original["warnings"] or reread["warnings"])
                       or "unknown" in (original["classification"], reread["classification"])
                       or not original["observations"] or not reread["observations"]
                       or any(not item["text"].strip() for value in (original, reread)
                              for item in value["observations"]))
    return dict(first=original, independent_reread=reread, mismatch=mismatch,
                uncertain=uncertain, requires_review=requires_review,
                human_confirmed=False, quantity_adoption_permitted=False)
