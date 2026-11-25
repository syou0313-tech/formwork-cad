"""Run the complete monitor against synthetic commands and temporary state only."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

STUB = r'''import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ['CALL_LOG'], 'a', encoding='utf-8') as f:
    f.write(json.dumps([name, *args]) + '\n')
if name == 'docker':
    if args == ['exec', 'synthetic-api', 'timeout', '-k', '5', '30', 'celery', '-A', 'src.celery_app:celery_app', 'inspect', 'ping', '--timeout', '5']:
        print(os.environ['PING_TEXT'])
        sys.exit(int(os.environ['PING_RC']))
    if len(args) == 4 and args[:2] == ['inspect', '-f'] and args[-1] in ('synthetic-worker', 'synthetic-api'):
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
with open(os.environ['CALL_LOG'], 'a', encoding='utf-8') as f:
    f.write(json.dumps(['UNEXPECTED']) + '\n')
print('unexpected synthetic command', file=sys.stderr)
sys.exit(99)
'''


def blob(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def run(source):
    original = source.read_bytes()
    print('source_blob=' + blob(original))
    bash = shutil.which('bash')
    if not bash:
        raise RuntimeError('bash unavailable')
    subprocess.run([bash, '-n', str(source)], check=True, timeout=3)
    results = []
    with tempfile.TemporaryDirectory(prefix='cad-monitor-synthetic-') as tmp:
        root = Path(tmp)
        bindir = root / 'bin'
        bindir.mkdir()
        for command in ('tail', 'head', 'grep', 'cut', 'cat', 'rm', 'tr', 'date', 'timeout'):
            target = shutil.which(command)
            if not target:
                raise RuntimeError('required tool unavailable: ' + command)
            (bindir / command).symlink_to(target)
        for command in ('docker', 'curl'):
            stub = bindir / command
            stub.write_text('#!' + sys.executable + '\n' + STUB, encoding='utf-8')
            stub.chmod(0o700)
        home = root / 'home'
        alerts = root / 'alerts'
        home.mkdir()
        alerts.mkdir()
        log = root / 'calls.jsonl'
        worker_state = home / '.formwork-worker-fail'
        page_state = home / '.formwork-ngrok-fail'
        url_state = home / '.formwork-ngrok-url'
        worker_alert = alerts / '【要対応】型枠CADの取込と積算が止まっています.txt'
        page_alert = alerts / '【要対応】型枠CADが外から見えていません.txt'
        url_alert = alerts / '【要対応】型枠CADのURLが変わりました.txt'
        def val(path):
            return path.read_text(encoding='utf-8').strip() if path.exists() else None
        def step(label, ping_rc=0, ping_text='    pong', tunnel='https://a.invalid', page='200', health='200', inspect_fail=False, worker=None, down=None, worker_notice=False, down_notice=False, url='https://a.invalid', changed=False, inspect_count=0, curl_count=3):
            log.write_text('', encoding='utf-8')
            env = dict(PATH=str(bindir), HOME=str(home), LC_ALL='C.UTF-8', FORMWORK_ALERT_DIR=str(alerts), FORMWORK_BACKEND_CONTAINER='synthetic-api', FORMWORK_WORKER_CONTAINER='synthetic-worker', CALL_LOG=str(log), PING_RC=str(ping_rc), PING_TEXT=ping_text, TUNNEL=tunnel, PAGE_CODE=page, HEALTH_CODE=health, INSPECT_FAIL=str(int(inspect_fail)))
            p = subprocess.run([bash, str(source)], env=env, capture_output=True, text=True, timeout=4)
            calls = [json.loads(x) for x in log.read_text(encoding='utf-8').splitlines()]
            actual = (p.returncode, val(worker_state), val(page_state), worker_alert.exists(), page_alert.exists(), val(url_state), url_alert.exists(), sum(c[:2] == ['docker','inspect'] for c in calls), sum(c[0]=='curl' for c in calls), sum(c[:2]==['docker','exec'] for c in calls))
            want = (0, worker, down, worker_notice, down_notice, url, changed, inspect_count, curl_count, 1)
            ok = actual == want and not p.stderr and not p.stdout and ['UNEXPECTED'] not in calls
            if worker_notice:
                body = val(worker_alert) or ''
                ok = ok and f'{worker} 回連続' in body and ('状態を取得できません' in body if inspect_fail else 'synthetic state' in body)
            if down_notice:
                ok = ok and f'連続失敗: {down} 回' in (val(page_alert) or '')
            results.append(bool(ok))
            print(f'{label}: {"PASS" if ok else "FAIL"}')
            if not ok:
                print(f'  actual={actual!r} expected={want!r} stderr={p.stderr!r}')
        step('healthy_initial')
        step('worker_failure_1_nonzero_pong', ping_rc=1, worker='1')
        step('worker_failure_2_timeout_pong', ping_rc=124, worker='2', worker_notice=True, inspect_count=2)
        step('worker_failure_3_warning_text', ping_text='Warning: missing pong reply', worker='3', worker_notice=True, inspect_fail=True, inspect_count=2)
        step('worker_recovery_clears_notice')
        step('health_failure_1_worker_healthy', health='503', down='1')
        step('health_failure_2_worker_healthy', health='503', down='2', down_notice=True)
        step('health_recovery_clears_notice')
        step('tunnel_url_changed', tunnel='https://b.invalid', url='https://b.invalid', changed=True)
        step('tunnel_missing_uses_saved_origin', tunnel='', url='https://b.invalid', changed=True, page='000', health='000', down='1')
        step('both_fail_second_health_failure', tunnel='', url='https://b.invalid', changed=True, page='000', health='000', down='2', down_notice=True, ping_rc=1, ping_text='no response', worker='1')
        step('both_recover', tunnel='https://b.invalid', url='https://b.invalid', changed=True)
        url_state.unlink()
        url_alert.unlink()
        step('no_known_url_worker_still_checked', tunnel='', url=None, curl_count=1, ping_rc=1, ping_text='no response', worker='1')
        step('no_known_url_worker_recovery', tunnel='', url=None, curl_count=1)
    if source.read_bytes() != original:
        raise RuntimeError('source changed during test')
    print(f'{sum(results)}/{len(results)} passed; {len(results)-sum(results)} failed')
    return int(not all(results))


if __name__ == '__main__':
    sys.exit(run(Path(sys.argv[1]).resolve()))
