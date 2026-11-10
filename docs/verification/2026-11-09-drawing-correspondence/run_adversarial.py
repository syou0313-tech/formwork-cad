"""Independent offline correspondence adversarial tests; no database or network."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
out = Path(__file__).resolve().parent
label = sys.argv[1] if len(sys.argv) > 1 else "independent"
assert label.isalnum()
targets = [
    root / "backend/src/services/drawing_correspondence.py",
    root / "backend/src/services/drawing_correspondence_adapter.py",
    root / "backend/tests/test_drawing_correspondence_adversarial.py",
]
def hashes():
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in targets}
before = hashes()
command = [
    "docker", "run", "--rm", "--pull", "never", "--network", "none",
    "--read-only", "--tmpfs", "/tmp",
    "--mount", f"type=bind,source={root}/backend,target=/app,readonly",
    "--workdir", "/app", "-e", "PYTHONDONTWRITEBYTECODE=1",
    "--entrypoint", "python", "formwork-cad-backend", "-B", "-m", "pytest",
    "tests/test_drawing_correspondence_adversarial.py",
    "--noconftest", "-q", "-p", "no:cacheprovider", "--tb=short",
]
result = subprocess.run(command, capture_output=True, text=True, timeout=120)
after = hashes()
(out / f"{label}-adversarial-output.txt").write_text(result.stdout + result.stderr)
(out / f"{label}-adversarial-result.json").write_text(json.dumps({
    "command": command, "exit_code": result.returncode, "source_unchanged": before == after,
    "before_sha256": before, "after_sha256": after,
}, indent=2))
print(result.stdout + result.stderr)
print("Source unchanged:", before == after)
raise SystemExit(result.returncode or int(before != after))

