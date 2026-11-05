"""Export one project's calculation data without account or credential tables."""
import base64,hashlib,io,json
from datetime import datetime,timezone
import psycopg2
from psycopg2 import sql
from src.config import settings
PID='45e3180f-0de0-46a4-9c49-8ee8b5026b5d'
TABLES={
 'projects':'id=%s', 'floors':'project_id=%s',
 'grids':'floor_id IN (SELECT id FROM floors WHERE project_id=%s)',
 'drawings':'project_id=%s',
 'members':'floor_id IN (SELECT id FROM floors WHERE project_id=%s)',
 'openings':'member_id IN (SELECT m.id FROM members m JOIN floors f ON f.id=m.floor_id WHERE f.project_id=%s)',
 'anchors':'project_id=%s', 'member_schedules':'project_id=%s', 'calculation_reasons':'project_id=%s'}
TRIGGERS="""SELECT c.relname,t.tgname,pg_get_triggerdef(t.oid),pg_get_functiondef(t.tgfoid)
 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE NOT t.tgisinternal AND n.nspname='public' ORDER BY c.relname,t.tgname"""
def copy_table(cur,table,predicate):
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s AND is_generated='NEVER' ORDER BY ordinal_position",(table,))
    columns=[row[0] for row in cur.fetchall()]
    query=sql.SQL('SELECT {} FROM {} WHERE '+predicate+' ORDER BY id').format(
        sql.SQL(',').join(map(sql.Identifier,columns)),sql.Identifier(table))
    query=cur.mogrify(query,(PID,)).decode()
    buffer=io.StringIO()
    cur.copy_expert('COPY ('+query+') TO STDOUT WITH (FORMAT CSV, HEADER TRUE)',buffer)
    raw=buffer.getvalue().encode('utf-8')
    cur.execute(sql.SQL('SELECT count(*) FROM {} WHERE '+predicate).format(sql.Identifier(table)),(PID,))
    return {'columns':columns,'count':cur.fetchone()[0], 'sha256':hashlib.sha256(raw).hexdigest(),
            'csv_base64':base64.b64encode(raw).decode()}
def main():
    conn=psycopg2.connect(settings.DATABASE_URL.replace('postgresql+asyncpg://','postgresql://'))
    conn.set_client_encoding('UTF8')
    conn.set_session(readonly=True,isolation_level='REPEATABLE READ')
    out={'project_id':PID,'started_at_utc':datetime.now(timezone.utc).isoformat()}
    try:
        states=[]
        def start(cur):
            cur.execute("SET LOCAL statement_timeout='30s'; SET LOCAL lock_timeout='5s'; SET LOCAL extra_float_digits=3; SET LOCAL DateStyle='ISO, YMD'; SET LOCAL timezone='UTC'")
            cur.execute('SHOW transaction_read_only'); readonly=cur.fetchone()[0]
            cur.execute('SHOW transaction_isolation'); isolation=cur.fetchone()[0]
            assert readonly=='on' and isolation=='repeatable read'
            states.append({'read_only':readonly,'isolation':isolation})
        with conn.cursor() as cur:
            start(cur)
            cur.execute('SELECT current_database(),current_user'); db,user=cur.fetchone()
            out['source_database']=db;out['source_database_user']=user
            cur.execute('SELECT id::text,organization_id::text,created_by::text,related_project_id::text FROM projects WHERE id=%s',(PID,))
            row=cur.fetchone();assert row is not None
            out['identity']=dict(zip(('id','organization_id','created_by','related_project_id'),row))
            assert row[3] is None,'Related project is outside this export'
            cur.execute('SELECT version_num FROM alembic_version');out['schema_revisions']=[r[0] for r in cur.fetchall()]
            cur.execute(TRIGGERS);out['triggers']=cur.fetchall()
            out['tables']={table:copy_table(cur,table,predicate) for table,predicate in TABLES.items()}
        conn.rollback()
        with conn.cursor() as cur:
            start(cur)
            after={table:copy_table(cur,table,predicate)['sha256'] for table,predicate in TABLES.items()}
        conn.rollback()
        assert after=={k:v['sha256'] for k,v in out['tables'].items()}
        out.update(status='READ_OK',transactions=states,source_tables_unchanged=True,
                   finished_at_utc=datetime.now(timezone.utc).isoformat())
        print(json.dumps(out,ensure_ascii=False))
    finally:conn.close()
if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(json.dumps({'status':'ERROR','type':type(exc).__name__,'sqlstate':getattr(exc,'pgcode',None)}))
        raise SystemExit(1)
