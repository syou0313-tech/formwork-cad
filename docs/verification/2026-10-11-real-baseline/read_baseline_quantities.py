"""Read only the existing baseline project's quantities; no pytest or recalculation."""
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import json
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from src.db.session import engine
from scripts.quantity_snapshot import fetch_quantities, total_adopted_area

STAGE='init'
PID=UUID('45e3180f-0de0-46a4-9c49-8ee8b5026b5d')

async def protect(db):
    global STAGE
    STAGE="protect_set_transaction"
    await db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
    await db.execute(text("SET LOCAL statement_timeout = '30s'"))
    await db.execute(text("SET LOCAL lock_timeout = '5s'"))
    state={k:await db.scalar(text('SHOW '+name)) for k,name in
           [('read_only','transaction_read_only'),('isolation','transaction_isolation')]}
    assert state=={'read_only':'on','isolation':'repeatable read'}
    return state

async def fingerprint(db):
    global STAGE
    STAGE="fingerprint"
    query=text("""
      SELECT count(*) AS member_count,
        md5(COALESCE(string_agg(md5(m::text),'' ORDER BY m.id),'')) AS member_fingerprint
      FROM members m JOIN floors f ON f.id=m.floor_id WHERE f.project_id=:pid
    """)
    return dict((await db.execute(query,{'pid':PID})).mappings().one())

async def main():
    global STAGE
    engine.echo=False
    result={'started_at_utc':datetime.now(timezone.utc).isoformat(),'project_id':str(PID),
            'recalculated':False,'baseline_updated':False,'pytest_on_main_db':False}
    try:
        async with AsyncSession(engine) as db:
            result['transaction']=await protect(db)
            result['fingerprint_before']=await fingerprint(db)
            STAGE='project_metadata'
            project=(await db.execute(text("""
              SELECT id,name,quantity_basis,calculation_stale_at,calculation_stale_reason,
                settings->>'status' AS stored_approval_status
              FROM projects WHERE id=:pid
            """),{'pid':PID})).mappings().first()
            result['project_exists']=project is not None
            if project is not None:
                result['project']={k:str(v) if isinstance(v,(UUID,datetime)) else v for k,v in project.items()}
                STAGE='fetch_quantities'
                rows=await fetch_quantities(db,PID)
                result['rows']=[asdict(row) for row in rows]
                result['stored_adopted_total_m2']=total_adopted_area(rows)
                STAGE='member_state'
                result['member_state']=dict((await db.execute(text("""
                  SELECT count(*) AS active_members,
                    count(*) FILTER(WHERE m.is_locked) AS manually_locked,
                    count(*) FILTER(WHERE m.is_locked_by_approval) AS approval_locked,
                    count(*) FILTER(WHERE m.is_confirmed) AS input_confirmed,
                    count(*) FILTER(WHERE m.needs_review) AS needs_review,
                    count(*) FILTER(WHERE m.formwork_area IS NULL) AS formula_a_missing,
                    count(*) FILTER(WHERE m.formwork_area_sfcgal IS NULL) AS geometry_b_missing
                  FROM members m JOIN floors f ON f.id=m.floor_id
                  WHERE f.project_id=:pid AND COALESCE(m.is_deleted,false)=false
                """),{'pid':PID})).mappings().one())
            await db.rollback()
        async with AsyncSession(engine) as db:
            result['after_transaction']=await protect(db)
            result['fingerprint_after']=await fingerprint(db)
            await db.rollback()
        result['saved_member_data_unchanged']=result['fingerprint_before']==result['fingerprint_after']
        assert result['saved_member_data_unchanged']
        result['status']='READ_OK' if result['project_exists'] else 'TARGET_MISSING'
        result['finished_at_utc']=datetime.now(timezone.utc).isoformat()
        print(json.dumps(result,ensure_ascii=False))
    finally:
        await engine.dispose()

if __name__=='__main__':
    try: asyncio.run(main())
    except Exception as exc:
        chain=[]
        error=exc
        while error is not None and len(chain)<5:
            chain.append({'type':type(error).__name__,'sqlstate':getattr(error,'sqlstate',None) or getattr(error,'pgcode',None)})
            error=getattr(error,'orig',None) or error.__cause__
        print(json.dumps({'status':'ERROR','error_type':type(exc).__name__,'stage':STAGE,'error_chain':chain,'detail_omitted_to_protect_connection_data':True}))
        raise SystemExit(1)
