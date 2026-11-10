"""Reattach to the still-running test after the host command session exited 143."""
from pathlib import Path
import datetime
import hashlib
import importlib.util
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET

OUT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('full_harness', OUT / 'run_full_backend.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
TEST = 'fw-trial-image-full-73c804257d-test'
DB = 'fw-trial-image-full-73c804257d-db'
NETWORK = 'fw-trial-image-full-73c804257d-net'


def checked(args):
    return subprocess.check_output(args, text=True).strip()


def main():
    details = json.loads(checked(['docker', 'inspect', TEST]))[0]
    assert details['State']['Running']
    assert set(details['NetworkSettings']['Networks']) == {NETWORK}
    assert checked(['docker', 'network', 'inspect', NETWORK, '--format', '{{.Internal}}']) == 'true'
    mounts = {item['Destination']: item for item in details['Mounts'] if item['Type'] == 'bind'}
    assert not mounts['/app']['RW'] and not mounts['/repo']['RW']
    frozen = Path(mounts['/app']['Source'])
    repo = Path(mounts['/repo']['Source'])
    before = harness.hashes(frozen)
    assert before == harness.hashes(harness.FIXED) == harness.hashes(harness.ROOT / 'backend')
    repo_hashes = {name: hashlib.sha256((repo / name).read_bytes()).hexdigest() for name in harness.REPO_FILES}
    started = datetime.datetime.fromisoformat(details['State']['StartedAt'].replace('Z', '+00:00'))
    report = dict(started_at_utc=details['State']['StartedAt'],
        image_tag=harness.IMAGE, image_id=details['Image'],
        db_image_id=checked(['docker', 'inspect', DB, '--format', '{{.Image}}']),
        fixed_path=str(harness.FIXED), frozen_path=str(frozen), source_hashes=before,
        repo_contract_hashes=repo_hashes, containers=[DB, TEST], network=NETWORK,
        network_internal=True, real_ai_requests=0, production_services_touched=False,
        command_inside_container=details['Config']['Entrypoint'] + details['Config']['Cmd'],
        host_session_recovery={'exit_code': 143, 'test_process_continued': True,
            'container_pid': details['State']['Pid'], 'container_id': details['Id'],
            'reattached_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()})
    (OUT / 'host-session-loss.json').write_text(json.dumps(report['host_session_recovery'], indent=2) + '\n')
    shutil.copy2(OUT / 'backend-full.log', OUT / 'before-host-session-loss.log')
    log_process = None
    try:
        with (OUT / 'backend-full.log').open('w') as log:
            log_process = subprocess.Popen(['docker', 'logs', '--follow', TEST], stdout=log, stderr=subprocess.STDOUT)
            completed = subprocess.run(['docker', 'wait', TEST], capture_output=True, text=True, timeout=5400)
            assert completed.returncode == 0, completed.stderr
            report['exit_code'] = int(completed.stdout.strip())
            log_process.wait(timeout=30)
        report['seconds'] = round((datetime.datetime.now(datetime.timezone.utc) - started).total_seconds(), 2)
        root = ET.parse(OUT / 'backend-full-junit.xml').getroot()
        report['test_suites'] = [dict(suite.attrib) for suite in root.iter('testsuite')]
        report['fixed_unchanged'] = before == harness.hashes(harness.FIXED)
        report['frozen_unchanged'] = before == harness.hashes(frozen)
        report['current_matches_fixed'] = before == harness.hashes(harness.ROOT / 'backend')
        report['repo_contract_unchanged'] = all(hashlib.sha256((harness.ROOT / n).read_bytes()).hexdigest() == s for n, s in repo_hashes.items())
        report['image_tag_still_matches'] = checked(['docker', 'image', 'inspect', harness.IMAGE, '--format', '{{.Id}}']) == details['Image']
    except Exception as error:
        report['error'] = f'{type(error).__name__}: {error}'
        raise
    finally:
        if log_process and log_process.poll() is None:
            log_process.terminate()
        subprocess.run(['docker', 'stop', TEST], capture_output=True, timeout=30)
        subprocess.run(['docker', 'stop', DB], capture_output=True, timeout=30)
        subprocess.run(['docker', 'network', 'rm', NETWORK], capture_output=True, timeout=30)
        names = set(checked(['docker', 'ps', '-a', '--format', '{{.Names}}']).splitlines())
        networks = set(checked(['docker', 'network', 'ls', '--format', '{{.Name}}']).splitlines())
        report['owned_services_removed'] = TEST not in names and DB not in names and NETWORK not in networks
        report['finished_at_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (OUT / 'backend-full-result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k not in ('source_hashes', 'repo_contract_hashes')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
