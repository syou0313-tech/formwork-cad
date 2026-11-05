"""Read only: compare finished fixed364 quantities with the independent cell oracle."""
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ROOT=Path('/repo/docs/verification/2026-10-09-noritake-quantity')


async def main():
    oracle=json.loads((ROOT/'fixed-364-volume-oracle.json').read_text())
    run=json.loads((ROOT/'backend-verification-final/fixed-axis-memo/fixed-oracle-run.json').read_text())
    if 'finished_at_utc' not in run:
        raise RuntimeError('Wait for the fixed probe to finish before comparison')
    expected={r['name']:r for r in oracle['rows']}
    engine=create_async_engine('postgresql+asyncpg://postgres@auditdb:5432/formwork_test_quantity_oracle')
    try:
        async with engine.connect() as db:
            await db.execute(text('SET TRANSACTION READ ONLY'))
            assert (await db.execute(text('SELECT current_database()'))).scalar_one()=='formwork_test_quantity_oracle'
            candidates=(await db.execute(text("""SELECT id FROM projects
                WHERE name='Fixed 364 quantity verification' AND created_at>=:started
                ORDER BY created_at"""),{'started':datetime.fromisoformat(run['started_at_utc']).replace(tzinfo=None)})).scalars().all()
            if len(candidates)!=1:
                raise RuntimeError(f'Expected one synthetic project from this run, found {len(candidates)}')
            rows=(await db.execute(text("""SELECT m.name,m.type,m.formwork_area,m.formwork_area_sfcgal,
                    m.concrete_volume,m.is_locked,r.input_values
                FROM members m JOIN floors f ON f.id=m.floor_id
                LEFT JOIN LATERAL (SELECT input_values FROM calculation_reasons
                    WHERE member_id=m.id AND calculation_type='formwork_b'
                    ORDER BY created_at DESC,id DESC LIMIT 1) r ON true
                WHERE f.project_id=:pid ORDER BY m.name"""),{'pid':candidates[0]})).mappings().all()
            assert len(rows)==len(expected)==364
            actual=[]
            for row in rows:
                e=expected[row['name']]
                proof=row['input_values'] or {}
                raw=proof.get('remaining_volume_before_openings_exact_m3')
                actual.append({'name':row['name'],'type':row['type'],
                    'expected_m3':e['current_contract_rounded_m3'],
                    'actual_saved_m3':str(row['concrete_volume']),
                    'saved_matches':Decimal(str(row['concrete_volume']))==Decimal(e['current_contract_rounded_m3']),
                    'expected_exact_m3':e['remaining_exact_m3'],'actual_exact_m3':raw,
                    'exact_matches':raw is not None and Decimal(raw)==Decimal(e['remaining_exact_m3']),
                    'legacy_gross_m3':e['legacy_rounded_m3'],
                    'formula_a_m2':str(row['formwork_area']),
                    'geometry_b_m2':str(row['formwork_area_sfcgal']),
                    'manual_lock':bool(row['is_locked']),
                    'bottom_formwork':proof.get('bottom_formwork'),
                    'basis':proof.get('calculation_mode')})
            result={'checked_at_utc':datetime.now(timezone.utc).isoformat(),
                'project_id':str(candidates[0]),'read_only_transaction':True,
                'fixture_sha256':oracle['fixture_sha256'],
                'unchanged_probe_source':run['probe_modified'] is False,
                'source_unchanged':run['source_unchanged'],
                'expected_total_m3':oracle['current_contract_member_rounded_sum_m3'],
                'actual_total_m3':str(sum(Decimal(r['actual_saved_m3']) for r in actual)),
                'saved_mismatch_count':sum(not r['saved_matches'] for r in actual),
                'exact_mismatch_count':sum(not r['exact_matches'] for r in actual),
                'formwork_a_total_m2':str(sum(Decimal(r['formula_a_m2']) for r in actual)),
                'formwork_b_total_m2':str(sum(Decimal(r['geometry_b_m2']) for r in actual)),
                'scope':'Independent current-priority volume oracle; not formwork B or drawing total acceptance',
                'rows':actual}
            print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:
        await engine.dispose()


if __name__=='__main__':
    asyncio.run(main())
