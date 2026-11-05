"""Read only: worker queue counts and health; never emit task arguments or config."""
import json
import subprocess
import urllib.request


def run_json(command: list[str]):
    result = subprocess.run(command, capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise RuntimeError("Runtime check command failed; raw output withheld")
    return json.loads(result.stdout.strip().splitlines()[-1])


worker_code = """
import json
from src.celery_app import celery_app
inspector = celery_app.control.inspect(timeout=5)
counts = {}
for name in ('active', 'reserved', 'scheduled'):
    reply = getattr(inspector, name)()
    counts[name] = None if not reply else sum(len(tasks) for tasks in reply.values())
ping = inspector.ping()
counts['responding_workers'] = len(ping or {})
print(json.dumps(counts))
"""

workers = run_json(["docker", "exec", "formwork-celery-dev", "python", "-c", worker_code])
services = {}
for service in ("formwork-backend-dev", "formwork-celery-dev", "formwork-frontend-dev"):
    state = run_json(["docker", "inspect", "--format", "{{json .State}}", service])
    services[service] = {
        "status": state["Status"], "started_at": state["StartedAt"],
        "health": state.get("Health", {}).get("Status"),
    }
with urllib.request.urlopen("http://127.0.0.1:8800/api/health", timeout=10) as response:
    body = json.load(response)
    health = {"http_status": response.status, "status": body.get("status"),
              "database": body.get("db")}
print(json.dumps({"workers": workers, "services": services, "health": health,
                  "worker_idle": all(workers[name] == 0 for name in ('active', 'reserved', 'scheduled'))
                                 and workers["responding_workers"] > 0}, indent=2))
