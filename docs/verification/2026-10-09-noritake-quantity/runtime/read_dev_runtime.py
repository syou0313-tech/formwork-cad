"""Read aggregate dev runtime state without exposing task bodies or configuration."""
from datetime import datetime, timezone
import argparse
import json
from pathlib import Path
import re
import subprocess
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SERVICES = ("formwork-backend-dev", "formwork-celery-dev", "formwork-frontend-dev")

WORKER_PROBE = r'''
import json
import logging
logging.disable(logging.CRITICAL)
from src.celery_app import celery_app
inspector = celery_app.control.inspect(timeout=5)
result = {}
responders = []
for name in ('active', 'reserved', 'scheduled'):
    reply = getattr(inspector, name)()
    result[name] = None if not reply else sum(len(tasks) for tasks in reply.values())
    responders.append(set(reply or {}))
ping = inspector.ping()
responders.append(set(ping or {}))
result['responding_workers'] = len(ping or {})
active_queues = inspector.active_queues()
responders.append(set(active_queues or {}))
result['response_sets_consistent'] = bool(responders[0]) and all(r == responders[0] for r in responders)
names = set(celery_app.amqp.queues)
for queues in (active_queues or {}).values():
    names.update(q['name'] for q in queues)
with celery_app.connection_for_read() as connection:
    channel = connection.channel()
    client = channel.client
    buckets = [(name, priority) for name in names for priority in channel.priority_steps]
    bucket_counts = [client.llen(channel._q_for_pri(name, priority)) for name, priority in buckets]
    # SCAN returns Redis metadata only. LLEN never fetches task bodies. Checking
    # every list also catches an old/unsubscribed queue absent from active_queues.
    list_keys = list(client.scan_iter(_type='list'))
    all_list_counts = [client.llen(key) for key in list_keys]
    result['broker'] = {
        'configured_or_subscribed_queue_count': len(names),
        'priority_steps': list(channel.priority_steps),
        'priority_bucket_count': len(buckets),
        'ready_count_all_registered_priorities': sum(bucket_counts),
        'nonempty_registered_priority_buckets': sum(n > 0 for n in bucket_counts),
        'all_redis_list_key_count': len(list_keys),
        'all_redis_list_message_count': sum(all_list_counts),
        'unacked_hash_count': client.hlen(channel.unacked_key),
        'unacked_index_count': client.zcard(channel.unacked_index_key),
    }
print(json.dumps(result))
'''


def command(args: list[str], timeout: int = 90) -> str:
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Command failed (exit {result.returncode}); raw output withheld")
    return result.stdout.strip()


def revision(command_name: str) -> list[str]:
    output = command(["docker", "exec", "formwork-backend-dev", "alembic", command_name])
    revisions = []
    for line in output.splitlines():
        match = re.fullmatch(r"([A-Za-z0-9_]+)(?:\s+\([^\n]*\))*", line.strip())
        if match:
            revisions.append(match.group(1))
    if not revisions:
        raise RuntimeError("No migration revision returned; raw output withheld")
    return sorted(set(revisions))


def collect() -> dict:
    workers = json.loads(command(["docker", "exec", "formwork-celery-dev", "python", "-c", WORKER_PROBE]).splitlines()[-1])
    services = {}
    template = ('{"status":{{json .State.Status}},"started_at":{{json .State.StartedAt}},'
                '"health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}},'
                '"image_id":{{json .Image}}}')
    for name in SERVICES:
        services[name] = json.loads(command(["docker", "inspect", "--format", template, name]))
    with urllib.request.urlopen("http://127.0.0.1:8800/api/health", timeout=10) as response:
        body = json.load(response)
        health = {"http_status": response.status, "status": body.get("status"), "database": body.get("db")}
    current, heads = revision("current"), revision("heads")
    broker = workers["broker"]
    idle = (workers["responding_workers"] > 0 and workers["response_sets_consistent"]
            and all(workers[key] == 0 for key in ("active", "reserved", "scheduled"))
            and all(broker[key] == 0 for key in (
                "ready_count_all_registered_priorities", "all_redis_list_message_count",
                "unacked_hash_count", "unacked_index_count")))
    return {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "read_only": True, "workers": workers, "services": services, "health": health,
        "schema": {"current": current, "heads": heads, "matches_head": current == heads},
        "worker_idle": idle, "restart_performed": False, "project_data_read_or_changed": False,
        "limitations": ["Aggregate snapshot only; new work can arrive immediately afterward.",
                        "This does not prove the versions already imported by running processes."],
    }


def save(path: Path, result: dict) -> None:
    # Keep each observed snapshot; do not overwrite an earlier result.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = collect()
    if args.output:
        save(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
