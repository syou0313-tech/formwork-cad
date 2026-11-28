"""Run the existing two-group comparison with optional temporary DB storage."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "completion-condition-1"))
import run_ci_backend_groups as groups

DB_DATA = "/var/lib/postgresql/data"
MOUNT_OPTIONS = "rw,size=1g"


def with_tmpfs(command, db_image):
    """Change only the isolated PostGIS data mount. Keep all server settings."""
    if command[:3] != ["docker", "run", "-d"] or command[-1] != db_image:
        return command
    name = command[command.index("--name") + 1]
    if not (name.startswith("fwgroups-s14-tmpfs-") and name.endswith("-db")):
        return command
    return [*command[:-1], "--tmpfs", f"{DB_DATA}:{MOUNT_OPTIONS}", command[-1]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("storage", choices=["volume", "tmpfs"])
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    run = groups.run
    if args.storage == "tmpfs":
        db_image = run(["docker", "image", "inspect", groups.IMAGES["db"], "--format", "{{.Id}}"])

        def run_with_tmpfs(command, **kwargs):
            updated = with_tmpfs(command, db_image)
            result = run(updated, **kwargs)
            if updated is not command:
                name = command[command.index("--name") + 1]
                mount = json.loads(run([
                    "docker", "inspect", "--format", "{{json .HostConfig.Tmpfs}}", name,
                ]))
                if mount != {DB_DATA: MOUNT_OPTIONS}:
                    raise RuntimeError(f"Unexpected temporary storage configuration: {name}")
                (args.output / f"{name}-mount.json").write_text(json.dumps(mount) + "\n")
            return result

        groups.run = run_with_tmpfs
    return groups.main([
        f"s14-{args.storage}", "--groups", "2", "--baseline-junit", str(args.baseline),
        "--baseline-commit", args.commit, "--output", str(args.output),
    ])


if __name__ == "__main__":
    sys.exit(main())
