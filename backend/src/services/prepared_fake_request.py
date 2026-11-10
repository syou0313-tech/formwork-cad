"""Immutable, fixed-fixture preparation bound transitively into fake HTTP.

NOT a renderer, real consent, live pricing proof, or transport security boundary.
Only two built-in source byte strings and one built-in mock image are accepted.
"""
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json

from src.services.import_harness_contract import canonical_digest, canonical_json
from src.services.offline_comparison_adapters import freeze_contract, validate_run_binding
from src.services.fake_http_comparison import replay_preflight_http

FIXTURE_SOURCES = tuple(f"synthetic correspondence source {i}\n".encode() for i in range(2))
MOCK_IMAGE = b"fixed-synthetic-render-v1:not-an-image"
MOCK_CAP = {"provider": "mock", "model_snapshot": "mock-v1", "max_width": 32,
            "max_height": 32, "max_images": 256, "resize": "none", "kind": "synthetic_fixture"}


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _money(value):
    _require(type(value) is str and len(value) < 64, "explicit_cost_required")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("explicit_cost_required") from exc
    _require(number.is_finite() and Decimal("0.000000000001") <= number <= Decimal("1000000"), "positive_finite_cost_required")
    return number


@dataclass(frozen=True)
class PreparedFakeRequest:
    canonical_body: str
    source_snapshots: tuple

    @property
    def digest(self):
        return canonical_digest(json.loads(self.canonical_body))


def prepare_fake_request(*, source_manifest, source_snapshots, render_plan, model_cap, cost_plan):
    """Freeze explicit synthetic material; never accept real source/image bytes.

    Coverage is checked geometrically, not trusted from a caller boolean. Render
    sizes are synthetic pixel coordinates, not assertions about any actual PDF.
    """
    canonical_json(dict(source_manifest=source_manifest, render_plan=render_plan,
                        model_cap=model_cap, cost_plan=cost_plan))
    _require(type(source_snapshots) is tuple and len(source_snapshots) == 2 and
             all(type(v) is bytes for v in source_snapshots) and
             source_snapshots == FIXTURE_SOURCES, "fixed_synthetic_bytes_only")
    _require(type(source_manifest) is list and len(source_manifest) == 2,
             "complete_fixture_manifest_required")
    ids = []
    for entry, snapshot in zip(source_manifest, source_snapshots):
        _require(type(entry) is dict and set(entry) == {
            "document_id", "source_sha256", "page_count", "revision_id", "scope_id"}, "exact_source_manifest_required")
        _require(all(type(entry[k]) is str and entry[k].strip() for k in
                     ("document_id", "revision_id", "scope_id")), "explicit_source_identity_required")
        _require(type(entry["page_count"]) is int and 0 < entry["page_count"] <= 16,
                 "bounded_page_count_required")
        _require(entry["source_sha256"] == hashlib.sha256(snapshot).hexdigest(), "source_bytes_mismatch")
        ids.append(entry["document_id"])
    _require(len(set(ids)) == 2, "duplicate_document")
    _require(type(model_cap) is dict and model_cap == MOCK_CAP, "known_fixed_mock_cap_required")
    _require(type(render_plan) is list and 0 < len(render_plan) <= 32, "bounded_render_plan_required")
    expected = {(s["document_id"], page) for s in source_manifest for page in range(1, s["page_count"] + 1)}
    seen, image_count = set(), 0
    for page in render_plan:
        _require(type(page) is dict and set(page) == {
            "document_id", "page", "width", "height", "dpi", "rotation", "tiles", "renderer"}, "exact_render_plan_required")
        _require(type(page["page"]) is int and type(page["document_id"]) is str, "explicit_page_required")
        key = (page["document_id"], page["page"])
        _require(key in expected and key not in seen, "page_inventory_mismatch")
        seen.add(key)
        _require(all(type(page[k]) is int and 0 < page[k] <= 64 for k in ("width", "height")) and
                 type(page["dpi"]) is int and page["dpi"] == 200 and
                 type(page["rotation"]) is int and page["rotation"] == 0 and
                 page["renderer"] == "fixed_mock_not_pdf_render", "fixed_render_settings_required")
        tiles = page["tiles"]
        _require(type(tiles) is list and 0 < len(tiles) <= 256, "bounded_tiles_required")
        covered, boxes = set(), set()
        for tile in tiles:
            _require(type(tile) is list and len(tile) == 4 and all(type(x) is int for x in tile), "integer_tile_required")
            x0, y0, x1, y1 = tile
            _require(0 <= x0 < x1 <= page["width"] and 0 <= y0 < y1 <= page["height"] and
                     x1-x0 <= model_cap["max_width"] and y1-y0 <= model_cap["max_height"], "tile_bounds_or_cap")
            _require(tuple(tile) not in boxes, "duplicate_tile")
            boxes.add(tuple(tile))
            covered.update((x, y) for x in range(x0, x1) for y in range(y0, y1))
        _require(len(covered) == page["width"] * page["height"], "partial_coverage")
        image_count += len(tiles)
    _require(seen == expected, "page_inventory_mismatch")
    _require(image_count <= model_cap["max_images"], "image_cap_exceeded")
    _require(type(cost_plan) is dict and set(cost_plan) == {
        "kind", "budget", "planned_attempts", "upper_bound"} and cost_plan["kind"] == "synthetic_fixture", "exact_synthetic_cost_plan_required")
    budget = cost_plan["budget"]
    _require(type(budget) is dict and set(budget) == {
        "currency", "total_limit", "per_attempt_limit", "max_attempts", "rate_sha256"} and budget["currency"] == "USD", "explicit_budget_required")
    rate = budget["rate_sha256"]
    _require(type(rate) is str and len(rate) == 64 and all(c in "0123456789abcdef" for c in rate), "explicit_rate_required")
    _require(type(budget["max_attempts"]) is int and 0 < budget["max_attempts"] <= 10000 and
             type(cost_plan["planned_attempts"]) is int and
             cost_plan["planned_attempts"] == budget["max_attempts"], "attempt_cap_exceeded")
    upper, per, total = (_money(v) for v in (cost_plan["upper_bound"], budget["per_attempt_limit"], budget["total_limit"]))
    with localcontext() as context:
        context.prec = 160
        _require(upper <= per <= total and upper * cost_plan["planned_attempts"] <= total, "cost_cap_exceeded")
    body = dict(schema_version="prepared-fixed-fake-v1", source_manifest=source_manifest,
                snapshots=[dict(sha256=hashlib.sha256(v).hexdigest(), size_bytes=len(v)) for v in source_snapshots],
                render_plan=render_plan, model_cap=model_cap, cost_plan=cost_plan,
                mock_payload=dict(image_sha256=hashlib.sha256(MOCK_IMAGE).hexdigest(), image_count=image_count,
                                  kind="fixed_synthetic_not_rendered_source"))
    return PreparedFakeRequest(canonical_json(body), source_snapshots)


def _validated(prepared):
    _require(type(prepared) is PreparedFakeRequest, "prepared_request_required")
    body = json.loads(prepared.canonical_body)
    rebuilt = prepare_fake_request(source_manifest=body["source_manifest"],
        source_snapshots=prepared.source_snapshots, render_plan=body["render_plan"],
        model_cap=body["model_cap"], cost_plan=body["cost_plan"])
    _require(rebuilt == prepared, "prepared_snapshot_changed")
    return body


def bind_prepared_contract(prepared, configurations):
    body = _validated(prepared)
    configs = deepcopy(configurations)
    for config in configs.values():
        _require(config["source_manifest"] == body["source_manifest"] and
                 config["budget"] == body["cost_plan"]["budget"] and
                 config["model"]["provider"] == body["model_cap"]["provider"] and
                 config["model"]["model_snapshot"] == body["model_cap"]["model_snapshot"] and
                 config["model"]["parameters"] == {}, "prepared_configuration_mismatch")
        config["preprocessing_sha256"] = prepared.digest
    return freeze_contract(configs)


async def replay_prepared_fake(*, prepared, service, budget_context, contract, method,
                               attempt_id, request_id, outcome):
    body = _validated(prepared)
    frozen_contract = deepcopy(contract)
    configuration = frozen_contract["configurations"][method]
    validate_run_binding(frozen_contract, method, configuration)
    expected = bind_prepared_contract(prepared, frozen_contract["configurations"])
    _require(expected == frozen_contract, "prepared_contract_mismatch")
    # Existing gate rechecks actual fixture files, approval, expiry and limits at
    # reserve AND claim. Snapshot is immutable across awaits, never read again.
    result = await replay_preflight_http(service=service, budget_context=budget_context,
        contract=frozen_contract, method=method, configuration=configuration,
        attempt_id=attempt_id, request_id=request_id,
        upper_bound=_money(body["cost_plan"]["upper_bound"]), outcome=outcome)
    return {**result, "prepared_digest": prepared.digest,
            "mock_payload": deepcopy(body["mock_payload"]),
            "snapshot_origin": "fixed_synthetic_bytes_only", "real_render_verified": False}
