"""Fixed synthetic-only entrypoint. No endpoint/model/credential options."""
from pathlib import Path
import hashlib, json, subprocess, sys
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
COMMAND = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
           "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--tmpfs", "/tmp",
           "--mount", f"type=bind,source={ROOT / 'backend/src'},target=/workspace/backend/src,readonly",
           "--mount", f"type=bind,source={ROOT / 'backend/tests'},target=/workspace/backend/tests,readonly",
           "--mount", f"type=bind,source={HERE},target=/workspace/docs/verification/2026-11-10-offline-comparison,readonly",
           "--workdir", "/workspace/backend"]
for item in ("GEMINI_API_KEY=", "ANTHROPIC_API_KEY=", "OPENAI_API_KEY=", "DEBUG=true",
             "JWT_SECRET_KEY=synthetic-only", "UPLOAD_DIR=/tmp/synthetic", "PYTHONDONTWRITEBYTECODE=1",
             "PYTHONPATH=/workspace/backend:/workspace/backend/tests",
             "DATABASE_URL=postgresql+asyncpg://unused:unused@127.0.0.1:1/unused"):
    COMMAND += ["-e", item]
COMMAND += ["--entrypoint", "python", "formwork-cad-backend", "-B"]
def hashes():
    files = [*ROOT.glob("backend/src/**/*.py"), *ROOT.glob("backend/tests/test_*.py"), *HERE.glob("*.py")]
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}
def main():
    if len(sys.argv) != 1:
        raise SystemExit("No model/endpoint/options accepted; fixed synthetic run only")
    before = hashes()
    tests = subprocess.run(COMMAND + ["-m", "pytest", "--noconftest", "-p", "no:cacheprovider", "-q",
        "tests/test_offline_comparison.py", "tests/test_offline_comparison_adversarial.py", "tests/test_import_stage_adapter.py",
        "tests/test_independent_reading_review.py"], capture_output=True, text=True, timeout=120)
    (HERE/"runner-tests.txt").write_text(tests.stdout + tests.stderr)
    probe = subprocess.run(COMMAND + ["/workspace/docs/verification/2026-11-10-offline-comparison/probe.py"],
                           capture_output=True, text=True, timeout=60)
    after = hashes()
    (HERE/("synthetic-component-results.json" if probe.returncode == 0 else "probe-error.txt")).write_text(probe.stdout + (probe.stderr if probe.returncode else ""))
    if probe.returncode == 0:
        (HERE/"comparison_manifest.json").write_text(json.dumps(json.loads(probe.stdout)["manifest"], indent=2))
    (HERE/"runner-evidence.json").write_text(json.dumps({"command":COMMAND,
        "test_exit_code":tests.returncode, "probe_exit_code":probe.returncode,
        "source_unchanged":before==after,"sha256_before":before,"sha256_after":after},indent=2))
    print(tests.stdout + tests.stderr)
    if probe.returncode: print(probe.stdout + probe.stderr)
    return tests.returncode or probe.returncode or int(before != after)
if __name__ == "__main__": sys.exit(main())
