"""One authorized three-stage paid trial over public HTTP -> actual Celery.

Adapted copy of ../2026-11-10-trial-live/run_live_trial.py for the run after the recovery.
Only the preconditions and the private paths differ (the interrupted release left
deployment-result.json at exit 1 and never ran its browser check). The request sequence,
the assertions on the prepared row and image, and the no-retry rule are unchanged.

Never retries a POST. The exclusive private marker is the same file the original script
uses, so the paid trial can start only once across both scripts. Original images and
inference results remain outside the repository.
"""
import datetime
import hashlib
import json
import os
import struct
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

OUT = Path(__file__).resolve().parent
LIVE = OUT.parent / '2026-11-10-trial-live'
RECOVERY = OUT.parent / '2026-11-10-trial-live-recovery'
RELEASE = Path('/home/syou/backups/formwork-cad/trial-live-20261110-0645')
PRIVATE = Path('/home/syou/backups/formwork-cad/trial-live-run-20261110')
ORIGIN = 'https://regular-varsity-reverend.ngrok-free.dev'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def private_json(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def main():
    assert sys.argv[1:] == ['--send-authorized-trial']
    recovery = json.loads((RECOVERY / 'recovery-result.json').read_text())
    assert recovery['mode'] == 'apply' and recovery['exit_code'] == 0 and all(recovery['checks'].values())
    flags = json.loads((OUT / 'trial-flag-enable-result.json').read_text())
    assert flags['exit_code'] == 0 and all(flags['checks'].values())
    assert all(item == {'enabled': True, 'organization_id': '0d78d371-6941-430b-a444-4bf818a7e233'}
               for item in flags['runtime_flags'].values())
    browser = json.loads((RECOVERY / 'browser/results-readonly-public-skip-header.json').read_text())
    assert browser['exit_code'] == 0 and browser['unintended_write_requests'] == 0
    probe = json.loads((OUT / 'provider-shape-probe.json').read_text())
    assert len(probe) == 2 and all(item['http_ok'] and item['product_usage_check'] == 'accepted'
                                   and item['product_result_check'] == 'accepted' for item in probe)
    selected = json.loads((LIVE / 'selected-target.json').read_text())
    session = json.loads((PRIVATE / 'session-private.json').read_text())
    assert datetime.datetime.now(datetime.timezone.utc) < datetime.datetime.fromisoformat(session['expires_at_utc']) - datetime.timedelta(minutes=15)
    marker = RELEASE / 'live-trial-started.json'
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    start = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with os.fdopen(fd, 'w') as stream:
        json.dump({'started_at_utc': start, 'selection_id': str(uuid.uuid4())}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    directory_fd = os.open(RELEASE, os.O_DIRECTORY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    selection_id = json.loads(marker.read_text())['selection_id']
    private = PRIVATE / 'live-trial'
    private.mkdir(mode=0o700)
    report = {'started_at_utc': start, 'selection_id': selection_id, 'http': [],
              'authorization': 'User approved the single paid local trial on 2026-11-10 after the recovery.',
              'planned_calls': 3, 'api_subtotal_limit_usd': '22.83968',
              'invoice_total_usd': None, 'automatic_post_retries': 0, 'quantity_adoption': False}
    opener = build_opener(NoRedirect())
    headers = {'Cookie': 'access_token=' + session['cookies']['access_token'],
               'ngrok-skip-browser-warning': 'true', 'Accept': 'application/json'}
    base = '/api/floors/' + selected['floor_id'] + '/local-trial-'

    def request(method, path, payload=None, expected=200, image=False):
        assert path.startswith(base) and '://' not in path
        if method == 'POST':
            assert path in {base + 'preview', base + 'preparations'} or path.endswith(('/approval', '/execute'))
        raw = json.dumps(payload).encode() if payload is not None else None
        try:
            with opener.open(Request(ORIGIN + path, data=raw, method=method,
                headers={**headers, **({'Content-Type': 'application/json'} if raw else {})}), timeout=180) as response:
                status, body = response.status, response.read()
        except HTTPError as error:
            status, body = error.code, error.read()
        report['http'].append({'method': method, 'path': path, 'status': status,
                               'at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()})
        if status != expected:
            failure = private / ('http-error-' + str(len(report['http'])) + '.body')
            fd = os.open(failure, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(body)
        assert status == expected, 'Public API status ' + str(status) + '; POST not retried'
        return body if image else json.loads(body)

    try:
        selection = {name: selected[name] for name in ('mode', 'drawing_id', 'page', 'source_sha256', 'regions')}
        selection['selection_id'] = selection_id
        preview = request('POST', base + 'preview', selection)
        private_json(private / 'preview.json', preview)
        assert preview['planned_call_count'] == 3 and preview['live_attempts_authorized'] == 0
        row = request('POST', base + 'preparations', {**selection, 'preview_digest': preview['preview_digest']})
        private_json(private / 'prepared.json', row)
        report['trial_id'] = row['id']
        assert row['status'] == 'prepared' and row['planned_call_count'] == 3 and row['live_enabled'] is True
        assert row['destination'] == 'https://api.anthropic.com/v1/messages'
        assert set(row['models']) == {'claude-fable-5-1', 'claude-sonnet-5-5'}
        assert Decimal(row['api_subtotal_upper_bound_usd']) == Decimal('22.83968')
        assert len(row['images']) == 1
        image = row['images'][0]
        assert all(image[key] == selected['image'][key] for key in ('width', 'height', 'sha256'))
        png = request('GET', image['image_url'], image=True)
        assert png[:8] == b'\x89PNG\r\n\x1a\n'
        assert struct.unpack('>II', png[16:24]) == (1790, 1790)
        assert hashlib.sha256(png).hexdigest() == selected['image']['sha256']
        (private / 'sent-image.png').write_bytes(png)
        (private / 'sent-image.png').chmod(0o600)
        report['image_matches_manually_inspected_crop'] = True
        report['source_sha256'] = selected['source_sha256']
        report['image_sha256'] = selected['image']['sha256']
        trial_path = base + 'preparations/' + row['id']
        row = request('POST', trial_path + '/approval', {
            'generation': row['generation'], 'contract_digest': row['contract_digest'],
            'api_subtotal_limit_usd': row['api_subtotal_upper_bound_usd'], 'consent': True})
        private_json(private / 'approved.json', row)
        assert row['status'] == 'approved' and row['approval_status'] == 'approved'
        report['execution_post_attempted_at_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (OUT / 'live-trial-result.json').write_text(json.dumps(report, indent=2) + '\n')
        row = request('POST', trial_path + '/execute', {
            'generation': row['generation'], 'contract_digest': row['contract_digest']}, expected=202)
        private_json(private / 'queued.json', row)
        assert row['status'] == 'running'
        print(json.dumps({'event': 'queued', 'trial_id': row['id'], 'maximum_provider_requests': 3}), flush=True)
        deadline = time.monotonic() + 840
        while row['status'] == 'running' and time.monotonic() < deadline:
            time.sleep(5)
            row = request('GET', trial_path)
            private_json(private / 'latest.json', row)
        report['status'] = row['status']
        report['quantity_adoption'] = row.get('result', {}).get('quantity_adoption') if row.get('result') else None
        report['completed_regions'] = len((row.get('result') or {}).get('regions', []))
        report['result_sha256'] = hashlib.sha256(json.dumps(row.get('result'), sort_keys=True).encode()).hexdigest()
        assert row['status'] == 'review_ready', 'Trial did not finish with a reviewable result; no resending'
        assert report['completed_regions'] == 1 and report['quantity_adoption'] is False
        report['exit_code'] = 0
    except Exception as error:
        report['exit_code'] = 1
        report['error_type'] = type(error).__name__
        # Deliberately omit exception body: HTTP/provider bodies may contain private content.
    finally:
        report['finished_at_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (OUT / 'live-trial-result.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({key: report.get(key) for key in ('exit_code', 'trial_id', 'status', 'completed_regions', 'error_type')}))
    return report['exit_code']


if __name__ == '__main__':
    sys.exit(main())
