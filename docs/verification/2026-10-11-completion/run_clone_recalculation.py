import asyncio,hashlib,json,secrets,time
from dataclasses import asdict
from datetime import datetime,timezone
from pathlib import Path
from uuid import UUID,uuid4
import httpx
from sqlalchemy import text
from src.config import settings
from src.db.models import User
from src.db.session import async_session_maker,engine
from src.core.security import get_password_hash
from scripts.quantity_snapshot import fetch_quantities,write_csv
from scripts.quantity_diff import diff_snapshots
assert settings.DATABASE_URL=='postgresql+asyncpg://postgres@auditdb:5432/formwork_uacj_clone'
PID=UUID('45e3180f-0de0-46a4-9c49-8ee8b5026b5d')
OUT=Path('/audit-output');target=OUT/'uacj-recalculation.json';assert not target.exists()
engine.echo=False
async def state(db):
    values=(await db.execute(text('''
      SELECT m.id::text,m.type,m.width,m.depth,m.height,m.pos_x,m.pos_y,m.pos_z,m.properties,m.ai_extracted,
             m.is_locked,m.is_locked_by_approval,m.is_confirmed,m.grid_id_x::text,m.grid_id_y::text,
             m.offset_x,m.offset_y,m.offset_z,m.formwork_type::text,m.location_type::text,m.bottom_face_policy,
             m.source_drawing_id::text,m.source_page,m.is_deleted,f.elevation,f.story_height
      FROM members m JOIN floors f ON f.id=m.floor_id WHERE f.project_id=:pid ORDER BY m.id
    '''),{'pid':PID})).mappings().all()
    return hashlib.sha256(json.dumps([dict(r) for r in values],sort_keys=True,default=str).encode()).hexdigest()
async def main():
    result={'started_at_utc':datetime.now(timezone.utc).isoformat(),'source_modified':False,'runs':[]}
    password=secrets.token_urlsafe(32);email='clone-audit-'+uuid4().hex+'@example.invalid'
    async with async_session_maker() as db:
        org=(await db.execute(text('SELECT organization_id FROM projects WHERE id=:pid'),{'pid':PID})).scalar_one()
        db.add(User(id=uuid4(),organization_id=org,email=email,hashed_password=get_password_hash(password),full_name='Isolated Audit',role='member'))
        await db.commit()
        result['input_hash_before']=await state(db)
        rows=await fetch_quantities(db,PID)
        write_csv(rows,OUT/'uacj-before-recalc.csv')
        await db.rollback()
    async with httpx.AsyncClient(base_url='http://cloneapi:8000',timeout=90) as client:
        async def call(method,path,expected=200,**kwargs):
            r=await client.request(method,path,**kwargs)
            assert r.status_code==expected,(method,path,r.status_code)
            return r.json()
        await call('POST','/api/auth/login',json={'email':email,'password':password})
        try:
            for number in (1,2):
                start=time.monotonic()
                accepted=await call('POST',f'/api/projects/{PID}/calculation/recalc',expected=202)
                run={'number':number,'task_id':accepted['task_id'],'progress':[]}
                result['runs'].append(run)
                last=None
                for _ in range(2400):
                    task=await call('GET',f"/api/spatial-calc/tasks/{accepted['task_id']}")
                    payload=task.get('result') or {}
                    current=(task['status'],payload.get('progress'),payload.get('phase'),payload.get('message'))
                    if current!=last:
                        run['progress'].append({'elapsed_seconds':round(time.monotonic()-start,3),'status':task['status'],
                            'percent':payload.get('progress'),'phase':payload.get('phase'),'message':payload.get('message')})
                        last=current
                        target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
                    if str(task['status']).upper() in ('COMPLETED','FAILED','CANCELLED'):
                        run['task']=task;break
                    await asyncio.sleep(.25)
                else:raise TimeoutError('Isolated calculation did not finish')
                assert str(task['status']).upper()=='COMPLETED',task.get('error')
                run['elapsed_seconds']=round(time.monotonic()-start,3)
                run['api_calculation']=await call('GET',f'/api/projects/{PID}/calculation')
                run['scope']=await call('GET',f'/api/projects/{PID}/calculation-scope')
                async with async_session_maker() as db:
                    run['input_hash_after']=await state(db)
                    rows=await fetch_quantities(db,PID)
                    current=OUT/f'uacj-after-recalc-{number}.csv';write_csv(rows,current)
                    run['snapshot_rows']=[asdict(r) for r in rows]
                    run['old_baseline_difference']=asdict(diff_snapshots(OUT/'uacj-before-recalc.csv',current))
                    if number==2:
                        second=diff_snapshots(OUT/'uacj-after-recalc-1.csv',current)
                        run['repeat_difference']=asdict(second);run['repeat_identical']=not second.has_diff
                    await db.rollback()
                run['input_preserved']=run['input_hash_after']==result['input_hash_before']
                assert run['input_preserved']
                target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
                print(json.dumps({'run':number,'status':task['status'],'seconds':run['elapsed_seconds'],
                    'intermediate_steps':len([p for p in run['progress'] if p['status']=='RUNNING' and 0<(p['percent'] or 0)<100]),
                    'saved_total':run['old_baseline_difference']['total_after'],'changed_members':len(run['old_baseline_difference']['changed'])}),flush=True)
        finally:
            await client.post('/api/auth/logout')
    result['finished_at_utc']=datetime.now(timezone.utc).isoformat();result['completed']=True
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    await engine.dispose()
asyncio.run(main())
