"""Remove only the task-owned disposable DB and network after consumers exit."""
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
NETWORK = "cad-completion-20261006"
DATABASE = "cad-completion-db-20261006"
names = subprocess.check_output(
    ["docker", "ps", "-a", "--filter", f"network={NETWORK}", "--format", "{{.Names}}"],
    text=True).splitlines()
assert names == [DATABASE], f"Unexpected active consumers: {names}"
subprocess.run(["docker", "rm", "-f", DATABASE], check=True, capture_output=True, timeout=60)
subprocess.run(["docker", "network", "rm", NETWORK], check=True, capture_output=True, timeout=60)
result = {"completed_at_utc": datetime.now(timezone.utc).isoformat(),
          "removed_containers": [DATABASE], "removed_networks": [NETWORK],
          "development_containers_untouched": True, "evidence_files_preserved": True,
          "frontend_images_preserved": True}
(HERE / "cleanup.json").write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
