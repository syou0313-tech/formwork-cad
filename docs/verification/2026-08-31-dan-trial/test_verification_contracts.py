"""Fail-closed CLI contracts for the committed verification utilities."""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest


HERE = Path(__file__).resolve().parent
VERIFIER = HERE.parent / "2026-08-26-jww-manual-validation/verify_tiled_merge.py"
PREFLIGHT = HERE / "preflight.py"


def _load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load verification module: {path.name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_verifier_sha_mismatch_fails_under_optimized_python(tmp_path: Path) -> None:
    tree = ast.parse(VERIFIER.read_text(encoding="utf-8"))
    assert not any(isinstance(node, ast.Assert) for node in ast.walk(tree))

    output = tmp_path / "sha-mismatch.json"
    probe = """
import importlib.util
import pathlib
import sys

script = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("optimized_verifier_probe", script)
if spec is None or spec.loader is None:
    raise SystemExit(3)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
module.EXPECTED_GROUND_TRUTH_SHA256 = "0" * 64
raise SystemExit(module.main(["--output", sys.argv[2]]))
"""
    completed = subprocess.run(
        [sys.executable, "-O", "-c", probe, str(VERIFIER), str(output)],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 1
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["passed"] is False
    assert result["assertions"]["ground_truth_sha_exact"] is False
    assert all(
        value is True
        for name, value in result["assertions"].items()
        if name != "ground_truth_sha_exact"
    )


def test_verifier_build_failure_writes_failure_result(tmp_path: Path) -> None:
    verifier = _load_module(VERIFIER, "verifier_build_failure_probe")
    output = tmp_path / "build-failure.json"

    exit_code = verifier.main(
        [
            "--ground-truth",
            str(tmp_path / "missing-ground-truth.json"),
            "--output",
            str(output),
        ]
    )

    result = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 1
    assert result["passed"] is False
    assert result["assertions"] == {"result_built": False}
    assert result["error_code"] == "E_VERIFIER_RESULT_BUILD"


@pytest.mark.parametrize(
    ("overall_status", "expected_exit"),
    [("BLOCKED", 1), ("READY_WITH_WARNINGS", 0), ("READY", 0)],
)
def test_preflight_exit_contract(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    overall_status: str,
    expected_exit: int,
) -> None:
    preflight = _load_module(PREFLIGHT, f"preflight_probe_{overall_status}")
    result = {
        "schema_version": 1,
        "overall_status": overall_status,
        "summary": {"PASS": 1, "WARN": 0, "BLOCKER": 0, "NOT_RUN": 0},
        "checks": [],
    }
    monkeypatch.setattr(preflight, "_build_result", lambda args, repo_root: result)
    output = tmp_path / f"{overall_status}.json"

    exit_code = preflight.main(["--output", str(output)])

    assert exit_code == expected_exit
    assert json.loads(output.read_text(encoding="utf-8"))["overall_status"] == overall_status
