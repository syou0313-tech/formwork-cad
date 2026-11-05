"""Task-only Docker cleanup. Default is dry-run; no host files or images removed."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent
NETWORK = "formwork-noritake-1009-internal"
NETWORK_ID = "fb3eb4ba9c10d61bc71228aabfb67dcbf87de1d7f8e678323449b46ff36a829e"
CORE = {"formwork-noritake-1009-" + suffix for suffix in ("api", "worker", "db", "redis")}
KNOWN_TESTS = {"formwork-noritake-1009-" + suffix for suffix in (
    "memberapi", "memberapi-grid", "volume", "volume2", "volume3", "volume4", "volume5", "volume6",
    "rounding-probe", "exact-consumer", "nonrect-opening-probe", "nonrect-opening-probe-2",
    "nonrect-opening-probe-3", "geometry-full", "nonrect-red", "nonrect-green",
)} | {"formwork-outline-review-outline-position-red", "formwork-outline-review-outline-position-green"}
UPLOADS = "formwork-noritake-1009-uploads"
ANONYMOUS_VOLUMES = {
    "formwork-noritake-1009-db": ("/var/lib/postgresql/data", "62a7d0a7e0ef0f7a46bf83ac1b9169182d9be60ed11a90aa795bc79befa5c665"),
    "formwork-noritake-1009-redis": ("/data", "9283bee425d8715cf1e8c37e0b099e649690169f8b569b64d8943308ad360a53"),
}


def run(*args: str, timeout: int = 60) -> str:
    process = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if process.returncode:
        raise RuntimeError(f"Docker command failed with exit {process.returncode}; raw output withheld")
    return process.stdout.strip()


def write(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def network_containers() -> set[str]:
    return set(run("docker", "ps", "-aq", "--no-trunc", "--filter", f"network={NETWORK_ID}").splitlines())


def metadata(container: str) -> dict:
    template = ('{"id":{{json .Id}},"name":{{json .Name}},"status":{{json .State.Status}},'
                '"image":{{json .Image}},"networks":{{json .NetworkSettings.Networks}},'
                '"mounts":{{json .Mounts}}}')
    value = json.loads(run("docker", "inspect", "--format", template, container))
    value["name"] = value["name"].lstrip("/")
    return value


def consumers(volume: str) -> set[str]:
    return set(run("docker", "ps", "-aq", "--no-trunc", "--filter", f"volume={volume}").splitlines())


def inspect_plan() -> dict:
    environment = json.loads((EVIDENCE / "environment.json").read_text())
    api_environment = json.loads((EVIDENCE / "api-environment.json").read_text())
    if (environment["network"] != NETWORK or not environment["network_internal"]
            or api_environment["network"] != NETWORK or api_environment["upload_volume"] != UPLOADS
            or set(api_environment["containers"]) | {environment["database_container"]} != CORE):
        raise RuntimeError("Creation evidence differs from this task's explicit resource names")
    network = json.loads(run("docker", "network", "inspect", NETWORK, "--format",
                             '{"id":{{json .Id}},"name":{{json .Name}},"internal":{{json .Internal}}}'))
    if network != {"id": NETWORK_ID, "name": NETWORK, "internal": True}:
        raise RuntimeError("Network identity/internal flag changed; no cleanup")
    ids = network_containers()
    rows = [metadata(identifier) for identifier in sorted(ids)]
    by_name = {row["name"]: row for row in rows}
    if not CORE.issubset(by_name):
        raise RuntimeError("Expected core task containers are missing; inspect manually")
    volumes = {UPLOADS, *(value[1] for value in ANONYMOUS_VOLUMES.values())}
    for row in rows:
        if row["name"] not in CORE | KNOWN_TESTS:
            raise RuntimeError("Unknown container on task network; no cleanup")
        networks = row["networks"]
        if set(networks) != {NETWORK} or networks[NETWORK]["NetworkID"] != NETWORK_ID:
            raise RuntimeError("A target also belongs to another network; no cleanup")
        if row["name"] not in CORE and row["status"] not in ("exited", "created", "dead"):
            raise RuntimeError("A test container is still active; wait and preserve its exit log")
        if row["name"] in CORE and row["status"] not in ("running", "exited", "created"):
            raise RuntimeError("A core container has an unexpected transitional state")
        expected_image = (environment["database_image"] if row["name"].endswith("-db")
                          else None if row["name"].endswith("-redis") else environment["backend_image"])
        if expected_image and row["image"] != expected_image:
            raise RuntimeError("Task container image differs from creation evidence")
        for mount in row["mounts"]:
            if mount["Type"] == "volume" and mount["Name"] not in volumes:
                raise RuntimeError("Unexpected volume attached to a cleanup target")
    for name, (destination, volume) in ANONYMOUS_VOLUMES.items():
        attached = [(mount["Destination"], mount.get("Name")) for mount in by_name[name]["mounts"]
                    if mount["Type"] == "volume"]
        if attached != [(destination, volume)] or not re.fullmatch(r"[0-9a-f]{64}", volume):
            raise RuntimeError("Anonymous DB/Redis volume identity differs from observed task metadata")
    for name in ("formwork-noritake-1009-api", "formwork-noritake-1009-worker"):
        if not any(mount["Type"] == "volume" and mount["Name"] == UPLOADS
                   and mount["Destination"] == "/uploads" for mount in by_name[name]["mounts"]):
            raise RuntimeError("Task upload volume is not attached as expected")
    volume_plan = []
    for volume in sorted(volumes):
        volume_info = json.loads(run("docker", "volume", "inspect", volume, "--format",
            '{"name":{{json .Name}},"driver":{{json .Driver}},"has_options":{{if .Options}}true{{else}}false{{end}}}'))
        if volume_info != {"name": volume, "driver": "local", "has_options": False}:
            raise RuntimeError("Unexpected volume driver/options; no cleanup")
        linked = consumers(volume)
        if not linked or not linked.issubset(ids):
            raise RuntimeError("A volume has a non-task consumer or changed ownership; no cleanup")
        volume_plan.append({"name": volume, "consumer_count": len(linked)})
    return {"network": network, "containers": [
        {"id": row["id"], "name": row["name"], "status": row["status"], "image": row["image"],
         "bind_mounts_preserved_count": sum(mount["Type"] == "bind" for mount in row["mounts"])} for row in rows],
        "volumes": volume_plan, "host_files_preserved": True, "images_preserved": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = HERE / f"cleanup-{'apply' if args.apply else 'dry-run'}-{stamp}.json"
    plan = inspect_plan()
    result = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "apply_requested": args.apply,
              "plan": plan, "actions": [], "completed": False,
              "exit_logs_preservation": "Root verifies all test/process exit evidence is saved before --apply."}
    if not args.apply:
        result["completed"] = True
        result["resource_changes"] = False
        write(output, result)
        print(json.dumps({"dry_run": True, "plan_valid": True, "evidence": str(output)}))
        return
    # Do not collect or delete logs here. Root has already preserved final test
    # and process-exit evidence before invoking --apply. No new permission step.
    try:
        repeat = inspect_plan()
        if repeat != plan:
            raise RuntimeError("Resources changed during preflight; run a fresh dry-run")
        by_name = {row["name"]: row for row in plan["containers"]}
        for suffix, grace in (("api", 30), ("worker", 660), ("redis", 30), ("db", 60)):
            row = by_name["formwork-noritake-1009-" + suffix]
            if row["status"] == "running":
                run("docker", "stop", "--time", str(grace), row["id"], timeout=grace + 60)
                result["actions"].append({"action": "stop", "container": row["name"]})
        # Recheck the whole set after stopping. A late test must never lose its DB.
        stopped_plan = inspect_plan()
        if ({row["id"] for row in stopped_plan["containers"]}
                != {row["id"] for row in plan["containers"]}
                or any(row["status"] not in ("exited", "created", "dead") for row in stopped_plan["containers"])):
            raise RuntimeError("A new/running container appeared; retain all containers and volumes")
        for row in stopped_plan["containers"]:
            run("docker", "rm", row["id"])
            result["actions"].append({"action": "remove_container", "container": row["name"]})
        for volume in plan["volumes"]:
            if consumers(volume["name"]):
                raise RuntimeError("Volume acquired another consumer; preserve it")
            run("docker", "volume", "rm", volume["name"])
            result["actions"].append({"action": "remove_volume", "name": volume["name"]})
        if network_containers():
            raise RuntimeError("Network acquired another container; preserve it")
        run("docker", "network", "rm", NETWORK_ID)
        result["actions"].append({"action": "remove_network", "name": NETWORK})
        result["completed"] = True
    except Exception as error:
        result["error"] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        raise
    finally:
        result["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        write(output, result)
    print(json.dumps({"completed": True, "evidence": str(output)}))


if __name__ == "__main__":
    main()
