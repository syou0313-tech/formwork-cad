"""Record native stability and remove only this run's disposable resources."""
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
NETWORK = "cad-precision-20261006"
DATABASE = "cad-precision-db-20261006"
CANDIDATE = "cad-precision-ui-20261006"


def command(args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=60)


def main():
    deployed = json.loads((HERE / "runtime-deploy.json").read_text())
    full = json.loads((HERE / "backend-full-run.json").read_text())
    assert deployed["passed"] and full["shell_exit_code"] == 0 and full["source_unchanged"]
    started = full["started_at_utc"]
    logs = command(["docker", "logs", "--since", started, DATABASE])
    native = [line for line in (logs.stdout + logs.stderr).splitlines()
              if re.search(r"terminated by signal|PANIC:|database system is in recovery mode", line)]
    stability = {"since_utc": started, "native_fatal_count": len(native),
                 "native_fatal_lines": native, "passed": not native}
    (HERE / "native-stability-final.json").write_text(json.dumps(stability, indent=2))
    assert not native, "Inspect native failure before cleanup"
    attached = json.loads(command(["docker", "network", "inspect", NETWORK,
                                   "--format", "{{json .Containers}}"]).stdout)
    assert {v["Name"] for v in attached.values()} == {DATABASE}
    candidate_image = command(["docker", "inspect", CANDIDATE, "--format", "{{.Image}}"]).stdout.strip()
    assert candidate_image == deployed["frontend_image"]
    command(["docker", "rm", "-f", CANDIDATE])
    command(["docker", "rm", "-f", DATABASE])
    command(["docker", "network", "rm", NETWORK])
    names = command(["docker", "ps", "-a", "--format", "{{.Names}}"]).stdout.splitlines()
    assert CANDIDATE not in names and DATABASE not in names
    networks = command(["docker", "network", "ls", "--format", "{{.Name}}"]).stdout.splitlines()
    assert NETWORK not in networks
    result = {"completed_at_utc": datetime.now(timezone.utc).isoformat(),
              "removed_containers": [CANDIDATE, DATABASE], "removed_network": NETWORK,
              "actual_project_database_removed": False, "evidence_files_retained": True,
              "passed": True}
    (HERE / "cleanup.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
