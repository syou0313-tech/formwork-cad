"""No-network frozen renderer tests with the dedicated dependency image."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import tempfile
import sys

root = Path(__file__).resolve().parents[4]
out = Path(__file__).resolve().parent
label = sys.argv[1] if len(sys.argv) > 1 else "final"
assert label.isalnum()
frozen = Path(tempfile.mkdtemp(prefix="formwork-trial-render-proof-"))
for directory in ("src", "tests"):
    shutil.copytree(root / "backend" / directory, frozen / directory,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
for name in ("pytest.ini", "requirements.txt"):
    shutil.copy2(root / "backend" / name, frozen / name)
relevant = ["src/services/local_trial_render.py", "src/services/drawing_service.py",
            "src/services/drawing_preprocess_service.py", "src/services/jww_preprocess_service.py",
            "src/services/image_tiling_service.py", "tests/test_local_trial_render.py",
            "tests/test_drawing_preprocess.py", "tests/test_jww_preprocess.py", "requirements.txt", "pytest.ini"]
def hashes(base):
    return {name: hashlib.sha256((base / name).read_bytes()).hexdigest() for name in relevant}
before = hashes(frozen)
command = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
           "--tmpfs", "/tmp", "--mount", f"type=bind,source={frozen},target=/app,readonly",
           "--workdir", "/app", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "DEBUG=true",
           "-e", "JWT_SECRET_KEY=synthetic", "-e", "GEMINI_API_KEY=", "-e", "ANTHROPIC_API_KEY=",
           "--entrypoint", "python", "formwork-trial-render-test:20261110", "-B", "-m", "pytest",
           "--noconftest", "tests/test_local_trial_render.py", "tests/test_drawing_preprocess.py::TestDetectMime",
           "tests/test_drawing_preprocess.py::TestPdfPaging", "tests/test_drawing_preprocess.py::TestPrepareImage",
           "tests/test_jww_preprocess.py", "-q", "-p", "no:cacheprovider", "--tb=short"]
process = subprocess.run(command, capture_output=True, text=True, timeout=300)
(out / f"{label}-output.txt").write_text(process.stdout + process.stderr)
result = {"command": command, "exit_code": process.returncode, "frozen_path": str(frozen),
          "frozen_unchanged": hashes(frozen) == before,
          "source_matches_frozen": hashes(root / "backend") == before, "sha256": before}
(out / f"{label}-result.json").write_text(json.dumps(result, indent=2))
print(process.stdout + process.stderr)
print(json.dumps({k: v for k, v in result.items() if k not in ("command", "sha256")}))
raise SystemExit(process.returncode or not result["frozen_unchanged"] or not result["source_matches_frozen"])
