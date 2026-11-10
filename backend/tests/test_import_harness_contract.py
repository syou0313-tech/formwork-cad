"""Pure harness contracts: limits, reproducibility and adversarial JSON."""
from dataclasses import FrozenInstanceError, asdict
from decimal import Decimal
import pytest

from src.services.import_harness_contract import (
    DEPENDENCIES, STAGES, HarnessContractError, Limits, canonical_digest,
    canonical_json, dependencies, input_fingerprint, validate_artifact,
    validate_sha256, validate_stage, validate_unit_id,
)


def fingerprint(**changes):
    return input_fingerprint(**{
        "stage": "prepare", "unit_id": "document:1", "source_sha256": "a" * 64,
        "prompt_version": "prepare-v1", "schema_version": "reading-v2",
        "material_input": {"pages": [1, 2]}, **changes})


def artifact(**changes):
    return {"version": 1, "input_fingerprint": fingerprint(),
            "payload": {"members": []}, "unresolved": [], **changes}


def test_graph_is_fixed_and_dependencies_are_immutable():
    assert STAGES == ("prepare", "schedule", "plan", "match", "faces", "calculate", "verify")
    assert dependencies("match") == ("schedule", "plan")
    assert dependencies("schedule") == dependencies("plan") == ("prepare",)
    assert dependencies("verify") == ("calculate",)
    with pytest.raises(TypeError):
        DEPENDENCIES["verify"] = ()


@pytest.mark.parametrize("bad", ["", "adopt", "prepare ", [], None, True])
def test_invalid_stages_fail(bad):
    with pytest.raises(HarnessContractError, match="invalid_stage"):
        validate_stage(bad)


def test_limits_frozen_and_serializable():
    limits = Limits()
    assert asdict(limits)["max_attempts"] == 3
    with pytest.raises(FrozenInstanceError):
        limits.max_attempts = 999


@pytest.mark.parametrize("field", list(asdict(Limits())))
@pytest.mark.parametrize("value", [False, True, 0, -1, 1.2, "3", None, 10**100])
def test_limits_reject_bool_unbounded_and_nonintegral(field, value):
    with pytest.raises(HarnessContractError, match="invalid_limit"):
        Limits(**{field: value})


@pytest.mark.parametrize("value", ["../file", "/tmp/x", "a/b", "a\\b", "", ".", "..", "a b", "x"*129, "文書", [], None])
def test_unit_ids_are_not_paths_or_unbounded(value):
    with pytest.raises(HarnessContractError, match="invalid_unit_id"):
        validate_unit_id(value)


def test_valid_id_and_uppercase_hash_are_normalized():
    assert validate_unit_id("plan:p1.tile-02_v1") == "plan:p1.tile-02_v1"
    assert validate_sha256("A"*64) == "a"*64


@pytest.mark.parametrize("value", ["a"*63, "a"*65, "g"*64, "a"*63+"\n", None, 123])
def test_invalid_digest(value):
    with pytest.raises(HarnessContractError, match="invalid_sha256"):
        validate_sha256(value)


def test_canonical_key_order_and_unicode_are_reproducible():
    assert canonical_json({"z": 2, "a": "幅"}) == '{"a":"幅","z":2}'.encode()
    assert canonical_digest({"z": 2, "a": "幅"}) == canonical_digest({"a": "幅", "z": 2})
    assert canonical_digest([True]) != canonical_digest([1])
    assert canonical_digest({"v": None}) != canonical_digest({"v": 0})


@pytest.mark.parametrize("bad,code", [
    (float("nan"), "nonfinite_number"), (float("inf"), "nonfinite_number"),
    (float("-inf"), "nonfinite_number"), (10**1000, "number_too_large"),
    ({1: "a"}, "nonstring_key"), ({True: "a"}, "nonstring_key"),
    ((1,2), "invalid_json_type"), ({1,2}, "invalid_json_type"),
    (b"bytes", "invalid_json_type"), (Decimal("1.2"), "invalid_json_type"),
    ("\ud800", "invalid_unicode"),
])
def test_strict_json_types(bad, code):
    with pytest.raises(HarnessContractError, match=code):
        canonical_json({"payload": bad})


def test_cycles_rejected_but_shared_structures_allowed():
    shared = {"a": 1}
    assert canonical_json([shared, shared]) == b'[{"a":1},{"a":1}]'
    cycle = []; cycle.append(cycle)
    with pytest.raises(HarnessContractError, match="cyclic_json"):
        canonical_json(cycle)


def test_item_limit_counts_keys_and_values():
    assert canonical_json({"a": 1}, Limits(max_items=3)) == b'{"a":1}'
    with pytest.raises(HarnessContractError, match="item_limit"):
        canonical_json({"a": 1}, Limits(max_items=2))
    with pytest.raises(HarnessContractError, match="item_limit"):
        canonical_json(list(range(100)), Limits(max_items=10))


def test_depth_limit_and_exact_boundary():
    assert canonical_json([[None]], Limits(max_depth=2)) == b'[[null]]'
    with pytest.raises(HarnessContractError, match="depth_limit"):
        canonical_json([[[None]]], Limits(max_depth=2))


def test_byte_limit_accounts_for_json_escaping_and_utf8():
    assert canonical_json("幅", Limits(max_input_bytes=5)) == '"幅"'.encode()
    with pytest.raises(HarnessContractError, match="byte_limit"):
        canonical_json("幅", Limits(max_input_bytes=4))
    with pytest.raises(HarnessContractError, match="byte_limit"):
        canonical_json("\n\n", Limits(max_input_bytes=5))
    with pytest.raises(HarnessContractError, match="byte_limit"):
        canonical_json("a"*1000, Limits(max_input_bytes=10))


def test_input_and_output_budgets_are_distinct():
    limits = Limits(max_input_bytes=5, max_output_bytes=8)
    assert canonical_json("123456", limits, kind="output") == b'"123456"'
    with pytest.raises(HarnessContractError, match="byte_limit"):
        canonical_json("123456", limits)
    with pytest.raises(HarnessContractError, match="invalid_kind"):
        canonical_json({}, limits, kind="other")


@pytest.mark.parametrize("change", [
    {"stage": "plan"}, {"unit_id": "document:2"}, {"source_sha256": "b"*64},
    {"prompt_version": "prepare-v2"}, {"schema_version": "reading-v3"},
    {"material_input": {"pages": [2,1]}},
    {"dependency_digests": {"prepare:document": "b"*64}},
])
def test_fingerprint_binds_every_material_version(change):
    assert fingerprint(**change) != fingerprint()


def test_dependency_unit_keys_and_order():
    a = {"prepare:document": "a"*64, "prepare:page-2": "b"*64}
    b = dict(reversed(list(a.items())))
    assert fingerprint(dependency_digests=a) == fingerprint(dependency_digests=b)
    assert fingerprint(source_sha256="A"*64) == fingerprint()
    # Graph completeness is enforced by the owning service, not this hash helper.
    assert len(fingerprint(stage="match", dependency_digests=a)) == 64


@pytest.mark.parametrize("deps", [[], {"a/b":"a"*64}, {True:"a"*64}, {"x":"not-a-sha"}, {f"p:{i}":"a"*64 for i in range(129)}])
def test_bad_dependency_digest_contract(deps):
    with pytest.raises(HarnessContractError):
        fingerprint(dependency_digests=deps)


def test_fingerprint_checks_input_before_wrapping():
    assert len(fingerprint(material_input={}, limits=Limits(max_input_bytes=2))) == 64
    with pytest.raises(HarnessContractError, match="byte_limit"):
        fingerprint(material_input={"large": "a"*100}, limits=Limits(max_input_bytes=10))


def test_artifact_is_detached_and_no_approval_inferred():
    raw = artifact(payload={"approved": True, "members": [{"width": None}]}, unresolved=["width"])
    result = validate_artifact(raw, expected_fingerprint=fingerprint())
    raw["payload"]["members"][0]["width"] = 2
    assert result["payload"]["members"][0]["width"] is None
    # Opaque payload fields are not approval; the service must never adopt them.
    assert result["unresolved"] == ["width"]


@pytest.mark.parametrize("change,code", [
    ({"version": True}, "invalid_artifact_version"),
    ({"version": 2}, "invalid_artifact_version"),
    ({"input_fingerprint": "b"*64}, "artifact_fingerprint_mismatch"),
    ({"payload": []}, "invalid_artifact_payload"),
    ({"unresolved": None}, "invalid_unresolved"),
    ({"unresolved": [""]}, "invalid_unresolved"),
    ({"unresolved": [False]}, "invalid_unresolved"),
    ({"unresolved": ["x"*513]}, "invalid_unresolved"),
    ({"approved": True}, "invalid_artifact_keys"),
])
def test_bad_artifact_is_rejected(change, code):
    with pytest.raises(HarnessContractError, match=code):
        validate_artifact(artifact(**change), expected_fingerprint=fingerprint())


def test_artifact_envelope_budget_and_missing_required_keys():
    with pytest.raises(HarnessContractError, match="byte_limit"):
        validate_artifact(artifact(), expected_fingerprint=fingerprint(), limits=Limits(max_output_bytes=50))
    raw = artifact();del raw["unresolved"]
    with pytest.raises(HarnessContractError, match="invalid_artifact_keys"):
        validate_artifact(raw, expected_fingerprint=fingerprint())


def test_cumulative_walk_budget_stops_before_later_payload_traversal():
    # The encoder is not reached and the trailing unsupported object is not walked.
    with pytest.raises(HarnessContractError, match="byte_limit"):
        canonical_json(["a"*8, "b"*8, object()], Limits(max_input_bytes=20))
