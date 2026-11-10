"""Read the actual trial ledger and safe HTTP receipt metadata; never resend.

Copy of ../2026-11-10-trial-live/collect_live_usage.py; it reads this directory's result.
The rates are the published first-party prices (Fable 5.1: 10 / 50, Sonnet 5.5: 2 / 10 USD per
million input / output tokens), checked against the provider usage independently of the app.
"""
import datetime
import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path
from uuid import UUID

OUT = Path(__file__).resolve().parent


def main():
    trial = json.loads((OUT / 'live-trial-result.json').read_text())
    trial_id = str(UUID(trial['trial_id']))
    sql = """BEGIN READ ONLY;
SELECT json_build_object('stage',b.binding->>'stage','rate',b.binding->'rate',
'state',a.state,'attempt_id',a.attempt_id,'payload_sha256',a.payload_sha256,
'usage',a.usage,'upper_bound_usd',a.upper_bound::text,'estimated_usd',a.estimated::text,
'claimed_at',a.claimed_at,'budget_committed_usd',b.committed::text,'blocked',b.blocked)
FROM ai_budgets b JOIN ai_budget_attempts a ON a.budget_id=b.id
WHERE b.trial_id='%s' ORDER BY a.claimed_at;
COMMIT;""" % trial_id
    process = subprocess.run(['docker', 'exec', '-i', 'formwork-db-dev', 'psql', '-X', '-q',
        '-U', 'postgres', '-d', 'formwork_dev', '-At', '-v', 'ON_ERROR_STOP=1'],
        input=sql, text=True, capture_output=True, check=True)
    attempts = [json.loads(line) for line in process.stdout.splitlines()]
    costs = []
    for attempt in attempts:
        assert attempt['stage'] in {'extract', 'independent_reread', 'classify'}
        if attempt['usage'] is not None:
            usage = attempt['usage']
            expected_rates = (Decimal('2'), Decimal('10')) if attempt['stage'] == 'classify' else (Decimal('10'), Decimal('50'))
            assert Decimal(attempt['rate']['input_usd_per_million']) == expected_rates[0]
            assert Decimal(attempt['rate']['output_usd_per_million']) == expected_rates[1]
            assert not usage['cache_creation_input_tokens'] and not usage['cache_read_input_tokens']
            calculated = (Decimal(usage['input_tokens']) * expected_rates[0]
                          + Decimal(usage['output_tokens']) * expected_rates[1]) / Decimal(1000000)
            assert calculated == Decimal(attempt['estimated_usd'])
            attempt['independent_cost_check'] = True
            costs.append(calculated)
    logs = subprocess.run(['docker', 'logs', '--since', trial['started_at_utc'], 'formwork-celery-dev'],
                          text=True, capture_output=True, check=True)
    receipts = [{'status': int(status), 'request_id': request_id} for status, request_id in re.findall(
        r'local_trial_provider_response status=(\d{3}) request_id=(req_[A-Za-z0-9_-]{1,124}|-)(?=\s|$)',
        logs.stdout + logs.stderr)]
    report = {'trial_id': trial_id, 'checked_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'attempts': attempts, 'provider_receipts': receipts, 'attempt_count': len(attempts),
        'known_usage_count': len(costs), 'known_usage_subtotal_usd': str(sum(costs, Decimal(0))),
        'invoice_total_usd': None, 'billing_source': 'provider_usage_times_verified_rates',
        'automatic_retries': 0, 'all_usage_known': len(costs) == len(attempts),
        'duplicate_attempts': len(attempts) - len({item['attempt_id'] for item in attempts}),
        'three_stages_finished': len(attempts) == 3 and all(item['state'] == 'estimated' for item in attempts)}
    (OUT / 'live-usage.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({key: value for key, value in report.items() if key not in {'attempts', 'provider_receipts'}}))


if __name__ == '__main__':
    main()
