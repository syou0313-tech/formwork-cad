"""Synthetic indistinguishability check; no Docker, Redis or network access."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

MOCK = r'''set -uo pipefail
WORKER_CONTAINER=synthetic-worker
BACKEND_CONTAINER=synthetic-api
timeout() {
    if [[ "$*" == '-k 2 15 docker inspect -f {{.State.Running}} {{.Config.Hostname}} {{.Id}} {{.State.StartedAt}} synthetic-worker' ]]; then
        printf '%s\n' "$IDENTITY"
    elif [[ "$*" == '-k 5 45 docker exec -i synthetic-api timeout -k 5 30 python - celery@target' ]]; then
        "$PYTHON" - celery@target
    else
        : > "$UNEXPECTED"
        return 99
    fi
}
'''
MODULE = '''import os
class Control:
    def ping(self, **kwargs):
        if kwargs != {"destination": ["celery@target"], "timeout": 5, "limit": 2}:
            open(os.environ["UNEXPECTED"], "w").close()
            raise RuntimeError("unexpected call")
        open(os.environ["CALLED"], "w").close()
        return [{"celery@target": {"ok": "pong"}}]
class App:
    control = Control()
celery_app = App()
'''


def run(source):
    text = source.read_text(encoding='utf-8')
    start = text.index('worker_identity() {\n')
    end = text.index('check_worker() {\n') if 'check_worker() {\n' in text else len(text)
    helper = text[start:end]
    print('helper_sha256=' + hashlib.sha256(helper.encode()).hexdigest())
    subprocess.run(['/bin/bash', '-n', str(source)], check=True, timeout=3)
    with tempfile.TemporaryDirectory(prefix='same-name-review-') as tmp:
        root = Path(tmp)
        (root/'src').mkdir()
        (root/'src'/'__init__.py').write_text('')
        (root/'src'/'celery_app.py').write_text(MODULE)
        script = root/'probe.sh'
        script.write_text(MOCK + helper + '\nprobe_worker\n', encoding='utf-8')
        env = dict(PATH='/usr/bin:/bin', LC_ALL='C.UTF-8', PYTHON=sys.executable,
                   PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE='1',
                   IDENTITY='true target ' + 'a'*64 + ' 2026-11-26T00:00:00Z',
                   UNEXPECTED=str(root/'unexpected'), CALLED=str(root/'called'))
        # The labels are external ground truth, not visible to the probe.
        # Docker says running in both worlds; only one same-name reply arrives.
        for label, expected in [('actual_target_only', 0), ('same_name_other_only', 1)]:
            (root/'called').unlink(missing_ok=True)
            p = subprocess.run(['/bin/bash', str(script)], cwd=root, env=env,
                               capture_output=True, text=True, timeout=3)
            if (root/'unexpected').exists() or not (root/'called').exists() or p.stdout or p.stderr:
                raise RuntimeError('invalid test setup')
            print(f'{label}: expected={expected} actual={p.returncode}')
            if p.returncode != expected:
                print('FAIL: indistinguishable reply accepted')
                return 1
    return 0


if __name__ == '__main__':
    sys.exit(run(Path(sys.argv[1])))
