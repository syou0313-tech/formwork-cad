"""Provider-aware preflight contracts using synthetic facts and no external I/O."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest


PREFLIGHT = Path(__file__).resolve().with_name("preflight.py")
COMPOSE = ["docker", "compose", "-f", "synthetic-compose.yml"]
SERVICES = ("backend", "celery-worker")
SECRET_MARKER = "synthetic-secret-never-emit"


def _load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load verification module: {path.name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def preflight(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = _load_module(PREFLIGHT, "preflight_ai_contract_probe")

    def deny_io(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("preflight contract tests must not perform external I/O")

    monkeypatch.setattr(module, "_run", deny_io)
    monkeypatch.setattr(module.subprocess, "run", deny_io)
    monkeypatch.setattr(module.urllib.request, "urlopen", deny_io)
    return module


def _runtime(
    provider: str = "anthropic",
    *,
    present: bool = True,
    expiry: str = "valid",
) -> dict[str, Any]:
    return {
        "provider": provider,
        "environment_key_present": present,
        "environment_expiry_state": expiry,
    }


def _set_runtimes(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    backend: dict[str, Any] | None,
    worker: dict[str, Any] | None,
) -> list[str]:
    calls: list[str] = []
    values = {"backend": backend, "celery-worker": worker}

    def runtime(compose: list[str], service: str) -> dict[str, Any] | None:
        assert compose == COMPOSE
        assert service in SERVICES
        calls.append(service)
        return values[service]

    monkeypatch.setattr(preflight, "_ai_runtime", runtime)
    return calls


def _assert_check(check: dict[str, Any], expected_status: str) -> None:
    assert check["id"] == "ai_configuration"
    assert check["status"] == expected_status
    assert isinstance(check["summary"], str) and check["summary"]
    assert isinstance(check.get("facts", {}), dict)
    assert SECRET_MARKER not in json.dumps(check, ensure_ascii=False)


@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
def test_environment_only_uses_active_provider_and_both_services(
    preflight: ModuleType, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    expiry = "valid" if provider == "anthropic" else "not_applicable"
    runtime = _runtime(provider, expiry=expiry)
    calls = _set_runtimes(preflight, monkeypatch, runtime, runtime.copy())
    inactive = "gemini" if provider == "anthropic" else "anthropic"

    check = preflight._ai_configuration(
        COMPOSE, {provider: 0, inactive: 2}, account_ok=True
    )

    _assert_check(check, "PASS")
    assert set(calls) == set(SERVICES)


@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
@pytest.mark.parametrize("missing_service", SERVICES)
def test_environment_key_must_exist_in_each_service(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    missing_service: str,
) -> None:
    expiry = "valid" if provider == "anthropic" else "not_applicable"
    values = {service: _runtime(provider, expiry=expiry) for service in SERVICES}
    values[missing_service]["environment_key_present"] = False
    _set_runtimes(preflight, monkeypatch, values["backend"], values["celery-worker"])

    check = preflight._ai_configuration(
        COMPOSE, {"anthropic": 0, "gemini": 0}, account_ok=True
    )

    _assert_check(check, "BLOCKER")


@pytest.mark.parametrize("service", SERVICES)
@pytest.mark.parametrize(
    ("expiry", "status"),
    [("valid", "PASS"), ("not_set", "WARN"), ("expired", "BLOCKER"), ("invalid", "BLOCKER")],
)
def test_anthropic_environment_expiry_applies_to_each_service(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    service: str,
    expiry: str,
    status: str,
) -> None:
    values = {name: _runtime() for name in SERVICES}
    values[service]["environment_expiry_state"] = expiry
    _set_runtimes(preflight, monkeypatch, values["backend"], values["celery-worker"])

    check = preflight._ai_configuration(
        COMPOSE, {"anthropic": 0, "gemini": 0}, account_ok=True
    )

    _assert_check(check, status)


@pytest.mark.parametrize(
    ("backend", "worker"),
    [
        (None, _runtime()),
        (_runtime(), None),
        (None, None),
        (_runtime(), _runtime("gemini", expiry="not_applicable")),
    ],
)
def test_unknown_runtime_or_provider_mismatch_blocks_even_with_organization_key(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    backend: dict[str, Any] | None,
    worker: dict[str, Any] | None,
) -> None:
    _set_runtimes(preflight, monkeypatch, backend, worker)

    check = preflight._ai_configuration(
        COMPOSE, {"anthropic": 1, "gemini": 1}, account_ok=True
    )

    _assert_check(check, "BLOCKER")


def test_invalid_account_never_reports_ai_ready(
    preflight: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_runtimes(preflight, monkeypatch, _runtime(), _runtime())

    check = preflight._ai_configuration(
        COMPOSE, {"anthropic": 0, "gemini": 0}, account_ok=False
    )

    _assert_check(check, "BLOCKER")


@pytest.mark.parametrize("count", [-1, True, 1.0, "1", None, {}, 2, 10**30])
def test_invalid_or_ambiguous_active_provider_count_blocks(
    preflight: ModuleType, monkeypatch: pytest.MonkeyPatch, count: Any
) -> None:
    _set_runtimes(preflight, monkeypatch, _runtime(), _runtime())

    check = preflight._ai_configuration(
        COMPOSE, {"anthropic": count, "gemini": 0}, account_ok=True
    )

    _assert_check(check, "BLOCKER")


def test_missing_active_provider_count_is_not_assumed_zero(
    preflight: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_runtimes(preflight, monkeypatch, _runtime(), _runtime())

    check = preflight._ai_configuration(COMPOSE, {"gemini": 0}, account_ok=True)

    _assert_check(check, "BLOCKER")


@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
@pytest.mark.parametrize("present", [True, False])
@pytest.mark.parametrize("expiry", ["valid", "expired", "invalid", "not_set"])
def test_one_organization_key_remains_unverified_without_decryption(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    present: bool,
    expiry: str,
) -> None:
    runtime = _runtime(
        provider,
        present=present,
        expiry=expiry if provider == "anthropic" else "not_applicable",
    )
    _set_runtimes(preflight, monkeypatch, runtime, runtime.copy())
    counts = {"anthropic": 0, "gemini": 0, provider: 1}

    check = preflight._ai_configuration(COMPOSE, counts, account_ok=True)

    _assert_check(check, "WARN")
    assert check["facts"]["source"] == "organization_unverified"


@pytest.mark.parametrize("service", SERVICES)
@pytest.mark.parametrize(
    "payload",
    [
        _runtime(),
        _runtime("gemini", expiry="not_applicable"),
        _runtime(expiry="not_set"),
        _runtime(expiry="expired"),
        _runtime(expiry="invalid"),
        _runtime(present=False),
    ],
)
def test_runtime_returns_only_valid_redacted_facts(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    service: str,
    payload: dict[str, Any],
) -> None:
    calls: list[list[str]] = []

    def run(command: list[str], *, timeout: int = 60) -> Any:
        calls.append(command)
        return preflight.CommandResult(returncode=0, stdout=json.dumps(payload))

    monkeypatch.setattr(preflight, "_run", run)

    assert preflight._ai_runtime(COMPOSE, service) == payload
    assert len(calls) == 1
    assert calls[0][: len(COMPOSE)] == COMPOSE
    assert service in calls[0]


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {**_runtime(), "provider": "unknown"},
        {**_runtime(), "provider": SECRET_MARKER},
        {**_runtime(), "provider": ["anthropic"]},
        {**_runtime(), "environment_key_present": 1},
        {**_runtime(), "environment_key_present": "true"},
        {**_runtime(), "environment_key_present": None},
        {**_runtime(), "environment_expiry_state": SECRET_MARKER},
        {**_runtime(), "environment_expiry_state": []},
        {key: value for key, value in _runtime().items() if key != "environment_key_present"},
        {key: value for key, value in _runtime().items() if key != "environment_expiry_state"},
    ],
)
def test_runtime_rejects_unknown_provider_and_malformed_fact_types(
    preflight: ModuleType, monkeypatch: pytest.MonkeyPatch, payload: Any
) -> None:
    monkeypatch.setattr(
        preflight,
        "_run",
        lambda *args, **kwargs: preflight.CommandResult(0, json.dumps(payload)),
    )

    result = preflight._ai_runtime(COMPOSE, "backend")

    assert result is None
    assert SECRET_MARKER not in json.dumps(result)


@pytest.mark.parametrize(
    ("returncode", "stdout"),
    [(1, SECRET_MARKER), (127, ""), (0, "not-json"), (0, '{"provider":')],
)
def test_runtime_process_or_json_failure_is_unavailable_without_raw_output(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: str,
) -> None:
    monkeypatch.setattr(
        preflight,
        "_run",
        lambda *args, **kwargs: preflight.CommandResult(returncode, stdout),
    )

    assert preflight._ai_runtime(COMPOSE, "backend") is None


def test_runtime_never_copies_extra_fields_into_result(
    preflight: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = {**_runtime(), "api_key": SECRET_MARKER, "unexpected": SECRET_MARKER}
    monkeypatch.setattr(
        preflight,
        "_run",
        lambda *args, **kwargs: preflight.CommandResult(0, json.dumps(payload)),
    )

    result = preflight._ai_runtime(COMPOSE, "backend")

    assert result is None or result == _runtime()
    assert SECRET_MARKER not in json.dumps(result)


@pytest.mark.parametrize("account_hash", [None, "", SECRET_MARKER, "a" * 63, "g" * 64])
def test_invalid_account_selector_returns_new_ai_check_without_io(
    preflight: ModuleType, account_hash: str | None
) -> None:
    checks = preflight._organization_facts(COMPOSE, account_hash)

    assert len(checks) == 4
    assert checks[0]["id"] == "trial_account"
    assert checks[0]["status"] == "BLOCKER"
    _assert_check(checks[1], "BLOCKER")
    assert SECRET_MARKER not in json.dumps(checks)


@pytest.mark.parametrize(
    ("account_count", "active", "role", "organization_active", "account_ok"),
    [
        (1, True, "owner", True, True),
        (0, True, "owner", True, False),
        (2, True, "owner", True, False),
        (1, False, "owner", True, False),
        (1, True, "viewer", True, False),
        (1, True, "owner", False, False),
    ],
)
def test_organization_facts_routes_both_counts_and_account_gate(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    account_count: int,
    active: bool,
    role: str,
    organization_active: bool,
    account_ok: bool,
) -> None:
    facts = {
        "account_count": account_count,
        "account_active": active,
        "roles": [role],
        "organization_active": organization_active,
        "gemini_key_count": 2,
        "anthropic_key_count": 1,
        "unit_price_count": 3,
        "positive_price_count": 2,
        "unexpected": SECRET_MARKER,
    }
    monkeypatch.setattr(
        preflight,
        "_run",
        lambda *args, **kwargs: preflight.CommandResult(0, json.dumps(facts)),
    )
    calls: list[tuple[list[str], dict[str, int], bool]] = []
    sentinel = {
        "id": "ai_configuration",
        "status": "WARN" if account_ok else "BLOCKER",
        "summary": "Synthetic provider configuration",
        "facts": {"source": "organization_unverified"},
    }

    def configuration(
        compose: list[str], provider_key_counts: dict[str, int], *, account_ok: bool
    ) -> dict[str, Any]:
        calls.append((compose, provider_key_counts, account_ok))
        return sentinel

    monkeypatch.setattr(preflight, "_ai_configuration", configuration)

    checks = preflight._organization_facts(COMPOSE, "a" * 64)

    assert len(checks) == 4
    assert checks[1] == sentinel
    assert calls == [(COMPOSE, {"gemini": 2, "anthropic": 1}, account_ok)]
    assert SECRET_MARKER not in json.dumps(checks)


@pytest.mark.parametrize("stdout", ["not-json", "null", "[]", SECRET_MARKER])
def test_unavailable_organization_facts_preserve_four_check_contract(
    preflight: ModuleType, monkeypatch: pytest.MonkeyPatch, stdout: str
) -> None:
    monkeypatch.setattr(
        preflight,
        "_run",
        lambda *args, **kwargs: preflight.CommandResult(0, stdout),
    )

    checks = preflight._organization_facts(COMPOSE, "a" * 64)

    assert len(checks) == 4
    assert checks[0]["status"] == "BLOCKER"
    _assert_check(checks[1], "BLOCKER")
    assert SECRET_MARKER not in json.dumps(checks)


@pytest.mark.parametrize(
    ("provider", "expiry", "key", "expected"),
    [
        ("anthropic", "2999-01-01T00:00:00+00:00", SECRET_MARKER, _runtime()),
        (
            "anthropic", "2000-01-01T00:00:00+00:00", SECRET_MARKER,
            _runtime(expiry="expired"),
        ),
        (
            "anthropic", "2999-01-01T00:00:00", SECRET_MARKER,
            _runtime(expiry="invalid"),
        ),
        ("anthropic", SECRET_MARKER, SECRET_MARKER, _runtime(expiry="invalid")),
        ("anthropic", 123, SECRET_MARKER, _runtime(expiry="invalid")),
        ("anthropic", "", SECRET_MARKER, _runtime(expiry="not_set")),
        (
            "anthropic", "2999-01-01T00:00:00+00:00", "",
            _runtime(present=False),
        ),
        (
            "gemini", SECRET_MARKER, SECRET_MARKER,
            _runtime("gemini", expiry="not_applicable"),
        ),
        (SECRET_MARKER, SECRET_MARKER, SECRET_MARKER, {"provider": "unsupported"}),
    ],
)
def test_runtime_probe_parses_expiry_without_loading_real_settings_or_printing_secrets(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider: str,
    expiry: Any,
    key: str,
    expected: dict[str, Any],
) -> None:
    fake_package = ModuleType("src")
    fake_package.__path__ = []
    fake_config = ModuleType("src.config")
    fake_config.settings = SimpleNamespace(
        AI_PROVIDER=provider,
        ANTHROPIC_API_KEY=key,
        GEMINI_API_KEY=key,
        ANTHROPIC_API_KEY_EXPIRES_AT=expiry,
    )
    fake_package.config = fake_config
    monkeypatch.setitem(sys.modules, "src", fake_package)
    monkeypatch.setitem(sys.modules, "src.config", fake_config)

    exec(compile(preflight.AI_RUNTIME_PROBE, "<synthetic-ai-runtime-probe>", "exec"), {})

    captured = capsys.readouterr()
    assert captured.err == ""
    assert len(captured.out.splitlines()) == 1
    assert json.loads(captured.out) == expected
    assert SECRET_MARKER not in captured.out
    assert "API_KEY" not in captured.out


@pytest.mark.parametrize(("status", "expected_exit"), [("READY", 0), ("BLOCKED", 1)])
def test_default_output_preserves_original_preflight_evidence(
    preflight: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    status: str,
    expected_exit: int,
) -> None:
    repo_root = tmp_path / "synthetic-repo"
    script = repo_root / "docs/verification/2026-08-31-dan-trial/preflight.py"
    script.parent.mkdir(parents=True)
    original = script.with_name("preflight-result.json")
    original_bytes = b'{"evidence":"preserve-original-bytes"}\n'
    original.write_bytes(original_bytes)
    output = script.with_name("preflight-latest.json")
    monkeypatch.setattr(preflight, "__file__", str(script))
    result = {
        "schema_version": 1,
        "overall_status": status,
        "summary": {"PASS": int(status == "READY"), "WARN": 0,
                    "BLOCKER": int(status == "BLOCKED"), "NOT_RUN": 0},
        "checks": [],
    }

    def build(args: Any, actual_root: Path) -> dict[str, Any]:
        assert actual_root == repo_root
        assert args.output == output
        return result

    monkeypatch.setattr(preflight, "_build_result", build)

    assert preflight.main([]) == expected_exit
    assert json.loads(output.read_text(encoding="utf-8")) == result
    assert original.read_bytes() == original_bytes
    assert set(script.parent.iterdir()) == {original, output}
