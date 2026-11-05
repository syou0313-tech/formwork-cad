"""Run source-audited inputs through the existing HTTP API and normal calculation worker.

Customer drawings and the independent expected values remain outside the repository.
This runner never modifies existing accounts/projects and never calls an external AI.
"""
import argparse
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import secrets
from uuid import uuid4

import httpx
from sqlalchemy import text

from src.config import settings
from src.core.security import get_password_hash
from src.db.models import Organization, User
from src.db.session import async_session_maker


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if settings.DATABASE_URL != 'postgresql+asyncpg://postgres@auditdb:5432/formwork_test_noritake_e2e':
        raise RuntimeError('This runner is restricted to the isolated task database')
    # DEBUG enables SQL parameter logging; credentials generated for this run
    # must remain in memory rather than appearing in verification output.
    async_session_maker.kw['bind'].echo = False
    case_path, target = Path(args.case), Path(args.output)
    if target.exists():
        raise RuntimeError('Existing evidence must not be overwritten')
    case = json.loads(case_path.read_text(encoding='utf-8-sig'))
    pdf = Path(case['pdf_path'])
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == case['pdf_sha256']
    password, token = secrets.token_urlsafe(32), uuid4().hex
    email = f'noritake-audit-{token}@example.invalid'
    async with async_session_maker() as db:
        org = Organization(id=uuid4(), name='則武・数量の独立検算', slug=f'noritake-{token}')
        db.add(org)
        await db.flush()
        user = User(id=uuid4(), organization_id=org.id, email=email,
                    hashed_password=get_password_hash(password), full_name='図面照合の検証担当', role='member')
        db.add(user)
        await db.commit()
    evidence = {'started_at_utc': datetime.now(timezone.utc).isoformat(),
                'case': case['case_key'], 'basis': case['basis'], 'scope': case['scope'],
                'case_sha256': hashlib.sha256(case_path.read_bytes()).hexdigest(),
                'source_sha256': case['pdf_sha256'], 'existing_project_modified': False,
                'external_ai_request': False, 'human_practitioner_acceptance': False,
                'whole_drawing_final_quantities': False, 'status': 'RUNNING'}
    target.parent.mkdir(parents=True, exist_ok=True)

    def save() -> None:
        target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    async with httpx.AsyncClient(base_url='http://auditapi:8000', timeout=180) as client:
        async def call(method: str, path: str, expected: int = 200, **kwargs):
            response = await client.request(method, path, **kwargs)
            if response.status_code != expected:
                raise RuntimeError(f'{method} {path}: {response.status_code}: {response.text[:1200]}')
            return response.json()

        logged_in = False
        try:
            await call('POST', '/api/auth/login', json={'email': email, 'password': password})
            logged_in = True
            project = await call('POST', '/api/projects', json={
                'name': case['project_name'], 'quantity_basis': case['basis'], 'description': case['scope']})
            pid, fid = project['id'], project['floors'][0]['id']
            evidence['project_id'] = pid
            with pdf.open('rb') as stream:
                drawing = await call('POST', f'/api/projects/{pid}/drawings',
                                     files={'file': (pdf.name, stream, 'application/pdf')})
            payloads = []
            for item in case['members']:
                payload = dict(item['payload'])
                payload.update(source_drawing_id=drawing['id'], source_page=1, confirm_input=False)
                payloads.append(payload)
            created = await call('POST', f'/api/floors/{fid}/members/bulk', json=payloads)
            assert len(created) == len(payloads)
            assert all(not row['input_status']['is_confirmed'] for row in created)
            evidence['saved_unconfirmed_count'] = len(created)
            save()
            # The bulk save has a normal background geometry pass. Read all saved inputs
            # after it finishes; confirmation is a separate explicit action.
            current = await call('GET', f'/api/floors/{fid}/members')
            for row in current['members']:
                original = next(p for p in payloads if p['name'] == row['name'])
                for key in ('width', 'depth', 'height', 'pos_x', 'pos_y'):
                    assert abs(float(row[key]) - float(original[key])) < 1e-9, (row['name'], key)
            for attempt in range(30):
                response = await client.patch(f'/api/floors/{fid}/members/bulk-update', json={
                    'member_ids': [row['id'] for row in created], 'updates': {'confirm_input': True}})
                if response.status_code != 409:
                    if response.status_code != 200:
                        raise RuntimeError(f'Confirmation returned {response.status_code}: {response.text[:1200]}')
                    confirm = response.json()
                    break
                current = await call('GET', f'/api/floors/{fid}/members')
                assert {r['id'] for r in current['members']} == {r['id'] for r in created}
                for row in current['members']:
                    original = next(p for p in payloads if p['name'] == row['name'])
                    assert all(abs(float(row[key]) - float(original[key])) < 1e-9
                               for key in ('width', 'depth', 'height', 'pos_x', 'pos_y'))
                evidence['confirmation_conflicts_rechecked'] = attempt + 1
                await asyncio.sleep(1)
            else:
                raise TimeoutError('Confirmation remained in conflict with background calculation')
            evidence['confirmation_result'] = confirm
            saved = await call('GET', f'/api/floors/{fid}/members')
            assert all(row['input_status']['is_confirmed'] for row in saved['members'])
            evidence['saved_inputs'] = saved
            accepted = await call('POST', f'/api/projects/{pid}/calculation/recalc', expected=202)
            for _ in range(600):
                task = await call('GET', f"/api/spatial-calc/tasks/{accepted['task_id']}")
                status = str(task['status']).upper()
                if status in ('COMPLETED', 'FAILED', 'CANCELLED'):
                    evidence['task'] = task
                    if status != 'COMPLETED':
                        raise RuntimeError(f'Normal calculation worker ended with {status}')
                    break
                await asyncio.sleep(1)
            else:
                raise TimeoutError('Normal calculation worker did not finish')
            result = await call('GET', f'/api/projects/{pid}/calculation')
            evidence['calculation'] = result
            evidence['calculation_scope'] = await call('GET', f'/api/projects/{pid}/calculation-scope')
            async with async_session_maker() as db:
                raw = (await db.execute(text('''
                    SELECT m.name,m.concrete_volume,ST_Volume(m.solid_geometry) AS gross_geometry_volume,
                      (SELECT r.input_values->'concrete_volume_basis'->>'adopted_volume_m3'
                       FROM calculation_reasons r WHERE r.member_id=m.id AND r.project_id=f.project_id
                         AND r.calculation_type='formwork' ORDER BY r.created_at DESC,r.id DESC LIMIT 1)
                      AS unrounded_concrete_volume
                    FROM members m JOIN floors f ON f.id=m.floor_id
                    WHERE f.project_id=CAST(:pid AS uuid) ORDER BY m.name
                '''), {'pid':pid})).mappings().all()
                evidence['raw_saved_quantities'] = [dict(r) for r in raw]
            raw_by_name = {r['name']: r for r in raw}
            details = {row['name']: row for row in result['details']}
            comparisons = []
            for item in case['members']:
                actual = details[item['payload']['name']]
                for key, expected in item.get('expected', {}).items():
                    delta = Decimal(str(actual[key])) - Decimal(str(expected))
                    comparisons.append({'member': item['payload']['name'], 'metric': key,
                                        'expected': expected, 'actual': actual[key],
                                        'difference': str(delta), 'passed': delta == 0,
                                        'formula': item.get('formula')})
                if 'expected_raw_volume' in item:
                    actual_raw = raw_by_name[item['payload']['name']]['unrounded_concrete_volume']
                    assert actual_raw is not None, 'Missing unrounded quantity evidence'
                    expected_raw = item['expected_raw_volume']
                    delta = Decimal(str(actual_raw)) - Decimal(str(expected_raw))
                    comparisons.append({'member':item['payload']['name'], 'metric':'raw_concrete_volume',
                        'expected':expected_raw, 'actual':actual_raw, 'difference':str(delta),
                        'tolerance_m3':'0.000000001', 'passed':abs(delta) <= Decimal('0.000000001')})
            for key, expected in case.get('expected_totals', {}).items():
                delta = Decimal(str(result[key])) - Decimal(str(expected))
                comparisons.append({'metric': key, 'expected': expected, 'actual': result[key],
                                    'difference': str(delta), 'passed': delta == 0})
            evidence['comparisons'] = comparisons
            evidence['status'] = 'PASS' if comparisons and all(r['passed'] for r in comparisons) else 'MISMATCH'
        except Exception as exc:
            evidence['status'] = 'ERROR'
            evidence['error'] = str(exc)
            raise
        finally:
            if logged_in:
                response = await client.post('/api/auth/logout')
                evidence['logged_out'] = response.status_code == 200
            evidence['finished_at_utc'] = datetime.now(timezone.utc).isoformat()
            save()
    print(json.dumps({'case': case['case_key'], 'status': evidence['status'],
                      'comparisons': len(evidence.get('comparisons', []))}, ensure_ascii=False))
    if evidence['status'] != 'PASS':
        raise SystemExit(1)


if __name__ == '__main__':
    asyncio.run(main())
