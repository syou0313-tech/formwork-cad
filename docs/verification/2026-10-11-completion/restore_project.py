"""Restore exact calculation rows to the explicitly isolated database only."""
import base64,hashlib,io,json
from pathlib import Path
from uuid import uuid4
import psycopg2
from psycopg2 import sql
from src.config import settings
from export_project import TABLES,TRIGGERS,copy_table
EXPECTED='postgresql+asyncpg://postgres@auditdb:5432/formwork_uacj_clone'
assert settings.DATABASE_URL==EXPECTED
source=json.loads(Path('/input/uacj-source.json').read_text())
conn=psycopg2.connect(EXPECTED.replace('postgresql+asyncpg','postgresql'))
conn.set_client_encoding('UTF8')
try:
    with conn.cursor() as cur:
        cur.execute("SELECT current_database()");assert cur.fetchone()[0]=='formwork_uacj_clone'
        for table in TABLES:
            cur.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(table)))
            assert cur.fetchone()[0]==0,table+' must be empty'
        cur.execute("SET LOCAL extra_float_digits=3; SET LOCAL DateStyle='ISO, YMD'; SET LOCAL timezone='UTC'")
        cur.execute('SET LOCAL session_replication_role=replica')
        ident=source['identity']; org=ident['organization_id'];uid=ident['created_by']
        assert org is not None,'Unexpected project without organization'
        cur.execute('INSERT INTO organizations (id,name,slug,is_active) VALUES (%s,%s,%s,true)',
                    (org,'Isolated quantity audit','isolated-uacj-audit'))
        if uid:
            cur.execute('INSERT INTO users (id,organization_id,email,hashed_password,role,is_active) VALUES (%s,%s,%s,%s,%s,true)',
                        (uid,org,'isolated-source-owner@example.invalid','disabled-audit-account','admin'))
        for table,item in source['tables'].items():
            raw=base64.b64decode(item['csv_base64'])
            assert hashlib.sha256(raw).hexdigest()==item['sha256']
            command=sql.SQL('COPY {} ({}) FROM STDIN WITH (FORMAT CSV, HEADER TRUE)').format(
                sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,item['columns'])))
            cur.copy_expert(command,io.StringIO(raw.decode('utf-8')))
        for revision in source['schema_revisions']:
            cur.execute('INSERT INTO alembic_version(version_num) VALUES (%s)',(revision,))
        cur.execute('SET LOCAL session_replication_role=origin')
        cur.execute(TRIGGERS);triggers=cur.fetchall()
        assert json.dumps(triggers)==json.dumps(source['triggers']), 'Trigger definitions changed'
        copies={table:copy_table(cur,table,predicate) for table,predicate in TABLES.items()}
        assert all(copies[t]['sha256']==v['sha256'] for t,v in source['tables'].items())
        cur.execute("""SELECT c.conname,cl.relname,ref.relname,
          ARRAY(SELECT attname FROM pg_attribute WHERE attrelid=c.conrelid AND attnum=ANY(c.conkey) ORDER BY array_position(c.conkey,attnum)),
          ARRAY(SELECT attname FROM pg_attribute WHERE attrelid=c.confrelid AND attnum=ANY(c.confkey) ORDER BY array_position(c.confkey,attnum))
          FROM pg_constraint c JOIN pg_class cl ON cl.oid=c.conrelid JOIN pg_class ref ON ref.oid=c.confrelid
          JOIN pg_namespace n ON n.oid=cl.relnamespace
          WHERE c.contype='f' AND n.nspname='public' AND cl.relname=ANY(%s) ORDER BY c.conname""",(list(TABLES),))
        checks=[]
        for name,table,target,keys,refs in cur.fetchall():
            nonnull=sql.SQL(' AND ').join(sql.SQL('a.{} IS NOT NULL').format(sql.Identifier(k)) for k in keys)
            match=sql.SQL(' AND ').join(sql.SQL('a.{}=b.{}').format(sql.Identifier(k),sql.Identifier(r)) for k,r in zip(keys,refs))
            query=sql.SQL('SELECT count(*) FROM {} a WHERE {} AND NOT EXISTS (SELECT 1 FROM {} b WHERE {})').format(
                sql.Identifier(table),nonnull,sql.Identifier(target),match)
            cur.execute(query);missing=cur.fetchone()[0]
            assert missing==0,name+' has missing references'
            checks.append({'constraint':name,'missing_references':missing})
        conn.commit()
    result={'status':'EXACT_CLONE','database':'formwork_uacj_clone',
       'tables':{t:{'count':v['count'],'sha256':v['sha256']} for t,v in copies.items()},
       'trigger_definitions_equal':True,'trigger_count':len(triggers),'foreign_keys':checks,
       'source_accounts_copied':False,'source_credentials_copied':False,
       'geometry_and_input_csvs_identical':True,'schema_revisions':source['schema_revisions']}
    Path('/evidence/clone-result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'status':result['status'],'member_count':copies['members']['count'],
                      'triggers_equal':True,'foreign_keys_checked':len(checks)}))
finally:conn.close()
