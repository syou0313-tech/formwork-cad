"""Whole monitor regression: synthetic Docker/Celery/curl; no real services."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

STUB = r'''import json, os, sys, types
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
log = Path(os.environ['CALL_LOG'])
def record(value):
    with log.open('a', encoding='utf-8') as f:
        f.write(json.dumps(value) + '\n')
def reject():
    record(['UNEXPECTED'])
    sys.exit(99)
record([name, *args])
identity = 'true synthetic-node ' + 'a'*64 + ' 2026-11-26T00:00:00Z'
fmt = '{{.State.Running}} {{.Config.Hostname}} {{.Id}} {{.State.StartedAt}}'
if name == 'docker':
    if args == ['inspect', '-f', fmt, 'synthetic-worker']:
        count = sum(json.loads(line) == [name, *args] for line in log.read_text().splitlines())
        if os.environ['MODE'] == 'identity_missing':
            sys.exit(1)
        if os.environ['MODE'] == 'restarted' and count == 2:
            identity = identity.replace('00:00:00Z', '00:00:01Z')
        print(identity)
        sys.exit(0)
    if args == ['exec', '-i', 'synthetic-api', 'timeout', '-k', '5', '30', 'python', '-', 'celery@synthetic-node']:
        mode = os.environ['MODE']
        node = args[-1]
        if mode == 'timeout':
            print('pong')
            sys.exit(124)
        def ping(**kwargs):
            if kwargs != dict(destination=[node], timeout=5, limit=2):
                reject()
            record(['PING', node])
            good = {node: {'ok': 'pong'}}
            if mode == 'broker_error':
                raise RuntimeError('synthetic broker error')
            return {'wrong_node': [{'celery@other': {'ok': 'pong'}}], 'duplicate': [good, good], 'no_reply': [], 'bad_reply': [{node: {'ok': 'not-pong'}}]}.get(mode, [good])
        src = types.ModuleType('src')
        src.__path__ = []
        app = types.ModuleType('src.celery_app')
        app.celery_app = types.SimpleNamespace(control=types.SimpleNamespace(ping=ping))
        sys.modules.update({'src': src, 'src.celery_app': app})
        sys.argv = ['-', node]
        exec(compile(sys.stdin.read(), '<monitor helper>', 'exec'), {'__name__': '__main__'})
        sys.exit(0)
    if len(args) == 4 and args[:2] == ['inspect', '-f'] and args[-1] in ('synthetic-worker', 'synthetic-api') and args[2].startswith('状態 '):
        if os.environ['INSPECT_FAIL'] == '1':
            sys.exit(124)
        print('synthetic state')
        sys.exit(0)
elif name == 'curl':
    if args == ['-s', '--max-time', '10', 'http://localhost:4041/api/tunnels']:
        origin = os.environ['TUNNEL']
        print(json.dumps({'tunnels': [{'public_url': origin}]} if origin else {'tunnels': []}, separators=(',', ':')))
        sys.exit(0)
    if args[:-1] == ['-s', '-o', '/dev/null', '-w', '%{http_code}', '--max-time', '25', '-H', 'ngrok-skip-browser-warning: 1'] and args[-1] in ('https://a.invalid/', 'https://a.invalid/api/health', 'https://b.invalid/', 'https://b.invalid/api/health'):
        code = os.environ['HEALTH_CODE' if args[-1].endswith('/api/health') else 'PAGE_CODE']
        print(code, end='')
        sys.exit(7 if code == '000' else 0)
reject()
'''


def blob(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def run(source):
    original = source.read_bytes()
    print('source_blob=' + blob(original))
    bash = shutil.which('bash')
    subprocess.run([bash, '-n', str(source)], check=True, timeout=3)
    results = []
    with tempfile.TemporaryDirectory(prefix='cad-targeted-lifecycle-') as tmp:
        root = Path(tmp)
        bindir, home, alerts = (root / name for name in ('bin', 'home', 'alerts'))
        for directory in (bindir, home, alerts):
            directory.mkdir()
        for name in ('tail', 'head', 'grep', 'cut', 'cat', 'rm', 'tr', 'date', 'timeout'):
            (bindir / name).symlink_to(shutil.which(name))
        for name in ('docker', 'curl'):
            path = bindir / name
            path.write_text('#!' + sys.executable + '\n' + STUB, encoding='utf-8')
            path.chmod(0o700)
        log = root / 'calls.jsonl'
        ws, ds, us = (home / name for name in ('.formwork-worker-fail', '.formwork-ngrok-fail', '.formwork-ngrok-url'))
        wa, da, ua = (alerts / name for name in ('【要対応】型枠CADの取込と積算が止まっています.txt', '【要対応】型枠CADが外から見えていません.txt', '【要対応】型枠CADのURLが変わりました.txt'))
        def val(path):
            return path.read_text(encoding='utf-8').strip() if path.exists() else None
        def step(label, mode='good', worker=None, down=None, tunnel='https://a.invalid', page='200', health='200', url='https://a.invalid', changed=False, inspect_fail=False):
            log.write_text('', encoding='utf-8')
            env = dict(PATH=str(bindir), HOME=str(home), LC_ALL='C.UTF-8', FORMWORK_ALERT_DIR=str(alerts), FORMWORK_BACKEND_CONTAINER='synthetic-api', FORMWORK_WORKER_CONTAINER='synthetic-worker', CALL_LOG=str(log), MODE=mode, TUNNEL=tunnel, PAGE_CODE=page, HEALTH_CODE=health, INSPECT_FAIL=str(int(inspect_fail)))
            p = subprocess.run([bash, str(source)], env=env, capture_output=True, text=True, timeout=4)
            calls = [json.loads(x) for x in log.read_text().splitlines()]
            worker_notice = worker is not None and int(worker) >= 2
            down_notice = down is not None and int(down) >= 2
            ids = sum(c[:3] == ['docker', 'inspect', '-f'] and c[3].startswith('{{.State.Running}}') for c in calls)
            diagnostics = sum(c[:3] == ['docker', 'inspect', '-f'] and c[3].startswith('状態 ') for c in calls)
            actual = (p.returncode, val(ws), val(ds), wa.exists(), da.exists(), val(us), ua.exists(), ids, diagnostics, sum(c[:2]==['docker','exec'] for c in calls), sum(c[0]=='PING' for c in calls), sum(c[0]=='curl' for c in calls))
            want = (0, worker, down, worker_notice, down_notice, url, changed, 2 if mode in ('good','restarted') else 1, 2 if worker_notice else 0, int(mode!='identity_missing'), int(mode not in ('identity_missing','timeout')), 3 if url else 1)
            ok = actual == want and not p.stderr and not p.stdout and ['UNEXPECTED'] not in calls
            if worker_notice:
                body = val(wa) or ''
                ok = ok and f'{worker} 回連続' in body and ('状態を取得できません' in body if inspect_fail else 'synthetic state' in body)
            if down_notice:
                ok = ok and f'連続失敗: {down} 回' in (val(da) or '')
            results.append(bool(ok))
            print(f'{label}: {"PASS" if ok else "FAIL"}')
            if not ok:
                print(f'  actual={actual!r} expected={want!r} stderr={p.stderr!r}')
        step('healthy_initial')
        step('wrong_worker_first_failure', mode='wrong_node', worker='1')
        step('timeout_second_failure', mode='timeout', worker='2')
        step('duplicate_third_failure', mode='duplicate', worker='3', inspect_fail=True)
        step('worker_recovery')
        step('identity_missing_first_failure', mode='identity_missing', worker='1')
        step('restart_second_failure', mode='restarted', worker='2')
        step('worker_recovery_after_restart')
        step('broker_error', mode='broker_error', worker='1')
        step('bad_reply', mode='bad_reply', worker='2')
        step('worker_recovery_after_bad_reply')
        step('health_failure_1', health='503', down='1')
        step('health_failure_2', health='503', down='2')
        step('health_recovery')
        step('url_change', tunnel='https://b.invalid', url='https://b.invalid', changed=True)
        step('saved_origin_failure', tunnel='', url='https://b.invalid', changed=True, page='000', health='000', down='1')
        step('both_fail', tunnel='', url='https://b.invalid', changed=True, page='000', health='000', down='2', mode='no_reply', worker='1')
        step('both_recover', tunnel='https://b.invalid', url='https://b.invalid', changed=True)
        us.unlink()
        ua.unlink()
        step('no_url_worker_failure', tunnel='', url=None, mode='no_reply', worker='1')
        step('no_url_worker_recovery', tunnel='', url=None)
    if source.read_bytes() != original:
        raise RuntimeError('source changed during test')
    print(f'{sum(results)}/{len(results)} passed; {len(results)-sum(results)} failed')
    return int(not all(results))


if __name__ == '__main__':
    sys.exit(run(Path(sys.argv[1]).resolve()))
