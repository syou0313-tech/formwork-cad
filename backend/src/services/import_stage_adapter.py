"""Opt-in stage adapter: injectable offline callable, no API/Celery/provider wiring.

The caller owns source acquisition and independently field-labelled observations.
A model-generated catalog is NOT trusted input. This module does not implement OCR
or derive such a catalog from earlier reading contracts. Exact citations establish
provenance, not drawing accuracy. Uncatalogued/region-only readings are preserved
as proposals requiring review, never silently treated as verified numeric facts.

All completion paths of the composed harness recheck persisted original inputs.
Only ImportCandidates may be produced; no Member, approval or quantity is written.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, InvalidOperation
import inspect
import re
from typing import Any, Callable

from src.services.import_harness_contract import (
    STAGES, HarnessContractError, Limits, canonical_json, input_fingerprint,
    validate_sha256, validate_stage, validate_unit_id,
)
from src.services.import_stage_prompts import (
    EXECUTION_VERSIONS, PROMPT_VERSIONS, SCHEMA_VERSION, build_stage_prompt,
    review_issues, validate_stage_payload,
)

MODEL_STAGES = ("prepare", "schedule", "plan", "match")
_EVIDENCE_KEYS = {"id", "source_sha256", "page", "region", "text_quote"}
_FACT_KEYS = {"state", "value", "evidence_ids", "alternatives"}
_NUMBER = re.compile(r"(?<![\w.+\-\u2212\uff0b\uff0d\u00b1])([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(mm|m|\u339c)(?![\w.]|\s*[/^*\u00d7\u00b7\u22c5])")


def _error(code: str, path: str = "$") -> None:
    raise HarnessContractError(code, path)


def _codes(value: Any, path: str) -> list[str]:
    if type(value) is not list or any(type(x) is not str or not x.strip() or len(x) > 200 for x in value):
        _error("invalid_source_unresolved", path)
    return list(dict.fromkeys(value))


def _registry(entries: Any, source_sha256: str, page_count: int | None = None) -> dict[str, dict]:
    if type(entries) is not list:
        _error("invalid_source_evidence")
    registry = {}
    for index, entry in enumerate(entries):
        path = f"$.material.evidence[{index}]"
        if type(entry) is not dict or set(entry) != _EVIDENCE_KEYS:
            _error("invalid_source_evidence", path)
        identity = validate_unit_id(entry["id"])
        if identity in registry:
            _error("duplicate_source_evidence", path)
        if validate_sha256(entry["source_sha256"]) != source_sha256:
            _error("source_evidence_mismatch", path)
        if type(entry["page"]) is not int or entry["page"] < 1 or (page_count is not None and entry["page"] > page_count):
            _error("invalid_source_evidence", path)
        region, quote = entry["region"], entry["text_quote"]
        if region is not None and (type(region) is not list or len(region) != 4
                or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in region)
                or not region[0] < region[2] or not region[1] < region[3]):
            _error("invalid_source_evidence", path)
        if quote is not None and (type(quote) is not str or not quote.strip()):
            _error("invalid_source_evidence", path)
        if region is None and quote is None:
            _error("invalid_source_evidence", path)
        registry[identity] = deepcopy(entry)
    return registry


def _fact(value: Any, evidence_ids: list[str], *, unknown=False) -> dict:
    return {"state": "unknown" if unknown else "observed", "value": None if unknown else value,
            "evidence_ids": evidence_ids, "alternatives": []}


def _facts(stage: str, payload: dict):
    """Yield field identities, not inferred cross-column number associations."""
    if stage == "prepare":
        for row in payload["pages"]:
            yield row["id"], "role", _fact(row["role"], row["evidence_ids"], unknown=row["role"] == "unknown")
    elif stage == "schedule":
        for row in payload["member_types"]:
            yield row["id"], "type", _fact(row["type"], row["evidence_ids"], unknown=row["type"] == "unknown")
            yield row["id"], "mark", _fact(row["mark"], row["evidence_ids"])
            for field, fact in row["cross_section"].items():
                yield row["id"], f"cross_section.{field}", fact
    elif stage == "plan":
        for row in payload["instances"]:
            yield row["id"], "mark", row["mark"]
            for field, fact in row["position"].items():
                yield row["id"], f"position.{field}", fact
            for field in ("length_mm", "length_reference"):
                yield row["id"], field, row[field]


def _observations(material: dict, registry: dict[str, dict]) -> dict[tuple[str, str], dict]:
    """Catalog assertions must originate outside the model callback."""
    entries = material.get("observations", [])
    if type(entries) is not list:
        _error("invalid_source_observations")
    result = {}
    for row in entries:
        if type(row) is not dict or set(row) != {"entity_id", "field", "fact"}:
            _error("invalid_source_observations")
        entity_id = validate_unit_id(row["entity_id"])
        field = row["field"]
        if type(field) is not str or field not in {
                "role", "type", "mark", "cross_section.width_mm", "cross_section.depth_mm",
                "cross_section.thickness_mm", "cross_section.diameter_mm", "position.x_mm",
                "position.y_mm", "position.z_mm", "length_mm", "length_reference"}:
            _error("invalid_source_observations")
        fact = row["fact"]
        if type(fact) is not dict or set(fact) != _FACT_KEYS:
            _error("invalid_source_observations")
        state, value, refs, alternatives = (fact[k] for k in ("state", "value", "evidence_ids", "alternatives"))
        if state not in ("observed", "unknown", "conflict", "not_applicable"):
            _error("invalid_source_observations")
        if type(refs) is not list or any(type(ref) is not str or ref not in registry for ref in refs) or len(refs) != len(set(refs)):
            _error("invalid_source_observations")
        if type(alternatives) is not list:
            _error("invalid_source_observations")
        numeric = field.endswith("_mm")
        def valid_value(v):
            return (type(v) in (int, float)) if numeric else (type(v) is str and bool(v.strip()))
        if state == "observed" and (not valid_value(value) or not refs or alternatives):
            _error("invalid_source_observations")
        if state != "observed" and value is not None:
            _error("invalid_source_observations")
        if state == "conflict":
            if len(alternatives) < 2:
                _error("invalid_source_observations")
            for item in alternatives:
                if type(item) is not dict or set(item) != {"value", "evidence_ids"} or not valid_value(item["value"]):
                    _error("invalid_source_observations")
                if type(item["evidence_ids"]) is not list or not item["evidence_ids"] or any(
                        type(ref) is not str or ref not in registry for ref in item["evidence_ids"]):
                    _error("invalid_source_observations")
        elif alternatives:
            _error("invalid_source_observations")
        key = (entity_id, field)
        if key in result:
            _error("duplicate_source_observation")
        result[key] = deepcopy(fact)
    return result


def _literal_supported(field: str, fact: dict, registry: dict[str, dict]) -> bool:
    """Literal/unit support supplements a caller-supplied field mapping, not replaces it.

    Numbers are full decimal tokens: 80 cannot match 800. Metres may convert to
    millimetres exactly. No multiplication, averaging or drawing measurement.
    """
    texts = [registry[ref]["text_quote"] for ref in fact["evidence_ids"]]
    texts = [text for text in texts if text is not None]
    if not texts:
        return False
    value = fact["value"]
    if type(value) is str:
        pattern = re.compile(r"(?<!\w)" + re.escape(value) + r"(?!\w)")
        return any(pattern.search(text) for text in texts)
    if type(value) in (int, float):
        for text in texts:
            for match in _NUMBER.finditer(text):
                number, unit = match.group(1), match.group(2)
                try:
                    candidate = Decimal(number) * (1000 if unit == "m" else 1)
                    if candidate == Decimal(str(value)):
                        return True
                except InvalidOperation:
                    continue
    return False


def validate_grounded_payload(stage: str, payload: Any, *, material_input: Any,
                              dependency_outputs: dict, source_sha256: str,
                              limits: Limits = Limits(), page_count: int | None = None) -> tuple[dict, list[str]]:
    """Return detached proposal + review reasons; invalid provenance raises.

    Called both before handler return and from complete() with saved context.
    """
    stage = validate_stage(stage)
    source = validate_sha256(source_sha256)
    canonical_json({"material": material_input, "dependencies": dependency_outputs}, limits, kind="input")
    if type(material_input) is not dict or validate_sha256(material_input.get("source_sha256")) != source:
        _error("material_source_mismatch")
    registry = _registry(material_input.get("evidence"), source, page_count)
    observations = _observations(material_input, registry)
    inherited = _codes(material_input.get("unresolved", []), "$.material.unresolved")
    normalized = validate_stage_payload(stage, payload, source_sha256=source,
                                        dependencies=dependency_outputs, limits=limits)
    if stage == "match":
        registry = {}
        for dependency in dependency_outputs.values():
            for entry in dependency["payload"]["evidence"]:
                identity = entry["id"]
                if identity in registry and canonical_json(registry[identity]) != canonical_json(entry):
                    _error("ambiguous_dependency_evidence")
                registry[identity] = entry
    for entry in normalized["evidence"]:
        if canonical_json(registry.get(entry["id"])) != canonical_json(entry):
            _error("ungrounded_evidence")
    issues = [*inherited, *review_issues(stage, normalized, dependencies=dependency_outputs, limits=limits)]
    if stage == "prepare" and {entry["page"] for entry in registry.values()} - {row["page"] for row in normalized["pages"]}:
        issues.append("source_pages_omitted")
    output_facts = dict(((entity, field), fact) for entity, field, fact in _facts(stage, normalized))
    for key, fact in output_facts.items():
        source_fact = observations.get(key)
        if source_fact is not None and canonical_json(source_fact) != canonical_json(fact):
            downgrade = (source_fact["state"] in ("observed", "not_applicable")
                         and fact["state"] == "unknown")
            if source_fact["state"] == "observed" and fact["state"] == "conflict":
                downgrade = any(canonical_json(alternative["value"]) == canonical_json(source_fact["value"])
                    and set(source_fact["evidence_ids"]).issubset(alternative["evidence_ids"])
                    for alternative in fact["alternatives"])
            if not downgrade:
                _error("source_fact_mismatch")
            issues.append("source_fact_disagreement")
        if fact["state"] == "observed":
            if source_fact is None:
                issues.append("unverified_source_fact")
            elif not _literal_supported(key[1], source_fact, registry):
                issues.append("unverified_source_interpretation")
        elif fact["state"] == "not_applicable" and source_fact is None:
            issues.append("unverified_source_applicability")
    if set(observations) - set(output_facts):
        issues.append("source_observations_omitted")
    return normalized, list(dict.fromkeys(issues))


def _context_validator(stage: str, limits: Limits) -> Callable:
    def validate(payload, context):
        if context["stage"] != stage:
            _error("context_stage_mismatch")
        return validate_grounded_payload(stage, payload, material_input=context["material"],
            dependency_outputs=context["dependencies"], source_sha256=context["source_sha256"],
            limits=limits, page_count=context["page_count"])[1]
    return validate


def _payload_validator(stage: str, limits: Limits) -> Callable:
    def validate(payload):
        return review_issues(stage, validate_stage_payload(stage, payload, limits=limits), limits=limits)
    return validate


async def build_stage_artifact(*, stage: str, unit_id: str, claim: dict,
                               model_callable: Callable, limits: Limits = Limits()) -> dict:
    """Pure handler path; callback receives a detached bounded request, never state."""
    stage, unit_id = validate_stage(stage), validate_unit_id(unit_id)
    trusted = deepcopy(claim["input"])
    canonical_json(trusted, limits, kind="input")
    material, deps = trusted["material"], trusted["dependencies"]
    if type(material) is not dict:
        _error("invalid_stage_material")
    source = validate_sha256(material.get("source_sha256"))
    expected = input_fingerprint(stage=stage, unit_id=unit_id, source_sha256=source,
        prompt_version=PROMPT_VERSIONS[stage], schema_version=SCHEMA_VERSION,
        material_input=material, dependency_digests={key: item["digest"] for key, item in deps.items()}, limits=limits)
    if expected != claim["input_fingerprint"]:
        _error("claim_source_or_version_mismatch")
    registry = _registry(material.get("evidence"), source, claim.get("page_count"))
    _observations(material, registry)
    _codes(material.get("unresolved", []), "$.material.unresolved")
    if stage in MODEL_STAGES:
        prompt = build_stage_prompt(stage, deepcopy(trusted), source_sha256=source, limits=limits)
        result = model_callable(deepcopy(prompt))
        if inspect.isawaitable(result):
            result = await result
    else:
        # Do not call a model to invent geometry, quantities or verification.
        result = {"schema_version": SCHEMA_VERSION, "stage": stage, "source_sha256": source,
                  "evidence": [], "unresolved": [], "status": "deferred",
                  "reason": "deterministic_engine_required" if stage == "calculate" else "not_implemented"}
    normalized, issues = validate_grounded_payload(stage, result, material_input=material,
        dependency_outputs=deps, source_sha256=source, limits=limits, page_count=claim.get("page_count"))
    artifact = {"version": 1, "input_fingerprint": expected,
                "payload": normalized, "unresolved": issues}
    canonical_json(artifact, limits, kind="output")
    return artifact


class ImportStageAdapter:
    """Explicit opt-in composition, with required source checks on every complete.

    The injected callable is a synthetic/offline test dependency. No provider,
    credential resolution or default model exists here. API/Celery remain unwired.
    """
    def __init__(self, session_factory, *, model_callable: Callable, limits: Limits | None = None):
        from src.services.import_harness_service import ImportHarnessService
        if not callable(model_callable):
            _error("model_callable_required")
        self.limits = limits or Limits()
        self.model_callable = model_callable
        self.harness = ImportHarnessService(session_factory,
            validators={stage: _payload_validator(stage, self.limits) for stage in STAGES},
            context_validators={stage: _context_validator(stage, self.limits) for stage in STAGES},
            execution_versions=deepcopy(EXECUTION_VERSIONS), limits=self.limits)

    async def start(self, **kwargs):
        return await self.harness.start(**kwargs, prompt_versions=dict(PROMPT_VERSIONS), schema_version=SCHEMA_VERSION)

    def _handler(self, stage, unit_id):
        async def handle(claim):
            return await build_stage_artifact(stage=stage, unit_id=unit_id, claim=claim,
                                             model_callable=self.model_callable, limits=self.limits)
        return handle

    async def execute_unit(self, *, stage, unit_id, **kwargs):
        return await self.harness.execute_unit(stage=stage, unit_id=unit_id,
            handler=self._handler(stage, unit_id), **kwargs)

    async def retry_unit(self, *, stage, unit_id, **kwargs):
        return await self.harness.retry_unit(stage=stage, unit_id=unit_id,
            handler=self._handler(stage, unit_id), **kwargs)
