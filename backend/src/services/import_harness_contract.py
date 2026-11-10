"""Pure, bounded contracts for the staged import harness.

No model calls, database access, adoption or approval occurs in this module.
Byte limits constrain serialized JSON, not model token usage or request charges.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
import re
from types import MappingProxyType
from typing import Any, Literal

STAGES = ("prepare", "schedule", "plan", "match", "faces", "calculate", "verify")
DEPENDENCIES = MappingProxyType({
    "prepare": (), "schedule": ("prepare",), "plan": ("prepare",),
    "match": ("schedule", "plan"), "faces": ("match",),
    "calculate": ("faces",), "verify": ("calculate",),
})
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_SHA = re.compile(r"[0-9a-fA-F]{64}\Z")


class HarnessContractError(ValueError):
    """A stable diagnostic code and structural path, without payload contents."""
    def __init__(self, code: str, path: str = "$") -> None:
        self.code, self.path = code, path
        super().__init__(f"{code} at {path}")


@dataclass(frozen=True, slots=True)
class Limits:
    max_input_bytes: int = 262_144
    max_output_bytes: int = 524_288
    max_items: int = 10_000
    max_attempts: int = 3
    lease_seconds: int = 300
    max_depth: int = 16

    def __post_init__(self) -> None:
        bounds = {
            "max_input_bytes": 4 * 1024 * 1024,
            "max_output_bytes": 4 * 1024 * 1024,
            "max_items": 100_000, "max_attempts": 10,
            "lease_seconds": 3600, "max_depth": 64,
        }
        for key, upper in bounds.items():
            value = getattr(self, key)
            if type(value) is not int or not 1 <= value <= upper:
                raise HarnessContractError("invalid_limit", f"$.{key}")


def validate_stage(stage: Any) -> str:
    if not isinstance(stage, str) or stage not in STAGES:
        raise HarnessContractError("invalid_stage")
    return stage


def dependencies(stage: Any) -> tuple[str, ...]:
    return DEPENDENCIES[validate_stage(stage)]


def validate_unit_id(unit_id: Any) -> str:
    if not isinstance(unit_id, str) or not _ID.fullmatch(unit_id):
        raise HarnessContractError("invalid_unit_id")
    return unit_id


def validate_sha256(value: Any) -> str:
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise HarnessContractError("invalid_sha256")
    return value.lower()


def _version(value: Any) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise HarnessContractError("invalid_version")
    return value


def canonical_json(value: Any, limits: Limits = Limits(), *,
                   kind: Literal["input", "output"] = "input") -> bytes:
    """Validate and incrementally encode exact JSON types under finite limits.

    Nodes (containers, keys and values) count toward max_items. A single giant
    string/container is rejected before serialization; JSONEncoder is drained
    chunk by chunk and never builds an unbounded output string. Shared objects
    are valid; recursive cycles are not. Booleans are JSON booleans, never numbers.
    """
    if not isinstance(limits, Limits):
        raise HarnessContractError("invalid_limits")
    if kind not in ("input", "output"):
        raise HarnessContractError("invalid_kind")
    maximum = limits.max_input_bytes if kind == "input" else limits.max_output_bytes
    count = 0
    minimum_bytes = 0
    active: set[int] = set()

    def spend(size: int, path: str) -> None:
        nonlocal minimum_bytes
        minimum_bytes += size
        if minimum_bytes > maximum:
            raise HarnessContractError("byte_limit", path)


    def walk(node: Any, depth: int, path: str) -> None:
        nonlocal count
        count += 1
        if count > limits.max_items:
            raise HarnessContractError("item_limit", path)
        if depth > limits.max_depth:
            raise HarnessContractError("depth_limit", path)
        node_type = type(node)
        if node is None or node_type is bool:
            spend(4 if node is None or node is True else 5, path)
            return
        if node_type is int:
            if node.bit_length() > 256:
                raise HarnessContractError("number_too_large", path)
            spend(len(str(node)), path)
            return
        if node_type is float:
            if not math.isfinite(node):
                raise HarnessContractError("nonfinite_number", path)
            spend(len(repr(node)), path)
            return
        if node_type is str:
            if len(node) + 2 > maximum - minimum_bytes:
                raise HarnessContractError("byte_limit", path)
            try:
                size = len(node.encode("utf-8"))
            except UnicodeEncodeError as exc:
                raise HarnessContractError("invalid_unicode", path) from exc
            # Escapes may be longer, never shorter; final encoding checks exact bytes.
            spend(size + 2, path)
            return
        if node_type not in (dict, list):
            raise HarnessContractError("invalid_json_type", path)
        if len(node) > limits.max_items - count:
            raise HarnessContractError("item_limit", path)
        spend(2 + max(0, len(node) - 1) + (len(node) if node_type is dict else 0), path)
        identity = id(node)
        if identity in active:
            raise HarnessContractError("cyclic_json", path)
        active.add(identity)
        try:
            if node_type is dict:
                for key, item in node.items():
                    if type(key) is not str:
                        raise HarnessContractError("nonstring_key", path)
                    walk(key, depth + 1, path + ".<key>")
                    walk(item, depth + 1, path + ".<value>")
            else:
                for index, item in enumerate(node):
                    walk(item, depth + 1, f"{path}[{index}]")
        finally:
            active.remove(identity)

    walk(value, 0, "$")
    encoded = bytearray()
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False,
                               sort_keys=True, separators=(",", ":"))
    for chunk in encoder.iterencode(value):
        data = chunk.encode("utf-8")
        if len(encoded) + len(data) > maximum:
            raise HarnessContractError("byte_limit")
        encoded.extend(data)
    return bytes(encoded)


def canonical_digest(value: Any, limits: Limits = Limits(), *,
                     kind: Literal["input", "output"] = "input") -> str:
    return hashlib.sha256(canonical_json(value, limits, kind=kind)).hexdigest()


def input_fingerprint(*, stage: str, unit_id: str, source_sha256: str,
                      prompt_version: str, schema_version: str, material_input: Any,
                      dependency_digests: dict[str, str] | None = None,
                      limits: Limits = Limits()) -> str:
    """Bind cached work to exact source, instruction/schema versions and inputs.

    Dependency keys may identify stage units (e.g. prepare:document). The DB
    owner validates graph completeness and derives them from completed records;
    this pure fingerprint helper does not decide whether dependencies are ready.
    """
    stage = validate_stage(stage)
    if dependency_digests is None:
        dependency_digests = {}
    if type(dependency_digests) is not dict or len(dependency_digests) > 128:
        raise HarnessContractError("invalid_dependency_digests")
    if any(type(key) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}", key)
           for key in dependency_digests):
        raise HarnessContractError("invalid_dependency_key")
    deps = {key: validate_sha256(value) for key, value in dependency_digests.items()}
    # Check the material independently before wrapping it in fingerprint metadata.
    material_digest = canonical_digest(material_input, limits, kind="input")
    envelope = {
        "version": 1, "stage": stage, "unit_id": validate_unit_id(unit_id),
        "source_sha256": validate_sha256(source_sha256),
        "prompt_version": _version(prompt_version), "schema_version": _version(schema_version),
        "material_sha256": material_digest, "dependency_digests": deps,
    }
    # Fixed-size metadata must not consume the caller's material-input budget.
    return canonical_digest(envelope, Limits(max_input_bytes=65536, max_items=1024))


def validate_artifact(artifact: Any, *, expected_fingerprint: str,
                      limits: Limits = Limits()) -> dict:
    """Validate the checkpoint envelope; payload semantics belong to each stage.

    `unresolved=[]` is not human approval and is never sufficient to publish.
    The JSON byte budget covers the complete persisted artifact envelope.
    """
    canonical_json(artifact, limits, kind="output")
    required = {"version", "input_fingerprint", "payload", "unresolved"}
    if type(artifact) is not dict or set(artifact) != required:
        raise HarnessContractError("invalid_artifact_keys")
    if type(artifact["version"]) is not int or artifact["version"] != 1:
        raise HarnessContractError("invalid_artifact_version")
    fingerprint = validate_sha256(artifact["input_fingerprint"])
    if fingerprint != validate_sha256(expected_fingerprint):
        raise HarnessContractError("artifact_fingerprint_mismatch")
    if type(artifact["payload"]) is not dict:
        raise HarnessContractError("invalid_artifact_payload")
    unresolved = artifact["unresolved"]
    if type(unresolved) is not list or any(
        type(item) is not str or not item.strip() or len(item) > 512
        for item in unresolved
    ):
        raise HarnessContractError("invalid_unresolved")
    result = deepcopy(artifact)
    result["input_fingerprint"] = fingerprint
    return result
