"""Exercise the actual shell probe and embedded Python with synthetic Docker/Celery."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

MOCK = r'''set -uo pipefail
WORKER_CONTAINER=synthetic-worker
BACKEND_CONTAINER=synthetic-api
timeout() {
    if [[ "$*" == "-k 2 15 docker inspect -f {{.State.Running}} {{.Config.Hostname}} {{.Id}} {{.State.StartedAt}} synthetic-worker" ]]; then
        if [[ -e "$COUNT" ]]; then
            printf '%s\n' "$AFTER"
            return "$AFTER_RC"
        fi
        : > "$COUNT"
        printf '%s\n' "$BEFORE"
        return "$BEFORE_RC"
    fi
    if [[ "$*" == "-k 5 45 docker exec -i synthetic-api timeout -k 5 30 python - celery@target" ]]; then
        : > "$CALLED"
        if [[ "$PING_RC" != 0 ]]; then
            printf 'pong\n'
            return "$PING_RC"
        fi
        "$PYTHON" - celery@target
        return $?
    fi
    : > "$UNEXPECTED"
    return 99
}
'''
MODULE = '''import json, os
class Control:
    def ping(self, **kwargs):
        if kwargs != {"destination": ["celery@target"], "timeout": 5, "limit": 2}:
            open(os.environ["UNEXPECTED"], "w").close()
            raise RuntimeError("wrong ping arguments")
        if os.environ["REPLIES"] == "raise":
            raise RuntimeError("synthetic broker failure")
        return json.loads(os.environ["REPLIES"])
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
    identity = 'true target ' + 'a'*64 + ' 2026-11-26T00:00:00Z'
    other = 'true target ' + 'b'*64 + ' 2026-11-26T00:00:00Z'
    good = [{'celery@target': {'ok': 'pong'}}]
    bad = [{'celery@other': {'ok': 'pong'}}]
    cases = [
        ('target', {}, 0, True),
        ('other_only', {'REPLIES': json.dumps(bad)}, 1, True),
        ('target_and_other', {'REPLIES': json.dumps(good+bad)}, 1, True),
        ('duplicate_name', {'REPLIES': json.dumps(good+good)}, 1, True),
        ('no_reply', {'REPLIES': '[]'}, 1, True),
        ('null_reply', {'REPLIES': 'null'}, 1, True),
        ('wrong_payload', {'REPLIES': '{"celery@target":{"ok":"pong"}}'}, 1, True),
        ('wrong_status', {'REPLIES': '[{"celery@target":{"ok":"no"}}]'}, 1, True),
        ('broker_error', {'REPLIES': 'raise'}, 1, True),
        ('timeout_with_pong', {'PING_RC': '124'}, 1, True),
        ('inspect_failed', {'BEFORE_RC': '1'}, 1, False),
        ('stopped', {'BEFORE': identity.replace('true ', 'false ', 1)}, 1, False),
        ('invalid_hostname', {'BEFORE': identity.replace('target', 'bad@name')}, 1, False),
        ('empty_identity', {'BEFORE': ''}, 1, False),
        ('recreated', {'AFTER': other}, 1, True),
        ('restarted', {'AFTER': identity.replace('00:00:00Z','00:01:00Z')}, 1, True),
        ('post_inspect_failed', {'AFTER_RC': '1'}, 1, True),
    ]
    passed = 0
    with tempfile.TemporaryDirectory(prefix='worker-probe-test-') as tmp:
        root = Path(tmp)
        (root/'src').mkdir()
        (root/'src'/'__init__.py').write_text('')
        (root/'src'/'celery_app.py').write_text(MODULE)
        script = root/'probe.sh'
        script.write_text(MOCK + helper + '\nprobe_worker\n', encoding='utf-8')
        for name, changes, expected, called in cases:
            paths = {key: str(root/key) for key in ('COUNT','CALLED','UNEXPECTED')}
            for path in paths.values():
                Path(path).unlink(missing_ok=True)
            env = dict(PATH='/usr/bin:/bin', LC_ALL='C.UTF-8', PYTHON=sys.executable,
                       PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE='1', BEFORE=identity,
                       AFTER=identity, BEFORE_RC='0', AFTER_RC='0', PING_RC='0',
                       REPLIES=json.dumps(good), **paths)
            env.update(changes)
            p = subprocess.run(['/bin/bash',str(script)], cwd=root, env=env,
                               capture_output=True, text=True, timeout=3)
            ok = p.returncode == expected and Path(paths['CALLED']).exists() == called and not Path(paths['UNEXPECTED']).exists() and not p.stdout and not p.stderr
            print(f'{name}: {"PASS" if ok else "FAIL"} rc={p.returncode}')
            passed += ok
    print(f'{passed}/{len(cases)} passed')
    return int(passed != len(cases))


if __name__ == '__main__':
    sys.exit(run(Path(sys.argv[1])))
