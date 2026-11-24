"""隔離コピーの tests/test_reset_probe.py にだけ置く、DB リセットの通し検査。

01〜04 は順序も検査の一部。90 は意図したエラーとして別実行する。
既存の製品試験の期待値や件数には加えない。
"""
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.db.models import Base


_seen = {}


async def _empty(connection):
    for table in Base.metadata.sorted_tables:
        name = connection.dialect.identifier_preparer.format_table(table)
        assert (await connection.execute(text(f"SELECT count(*) FROM {name}"))).scalar_one() == 0, name


async def _identity(connection):
    organization = uuid4()
    project = uuid4()
    await connection.execute(text("INSERT INTO organizations (id,name,slug) VALUES (:id,'probe',:slug)"),
                             {"id": organization, "slug": str(organization)})
    await connection.execute(text("INSERT INTO projects (id,organization_id,name) VALUES (:id,:org,'probe')"),
                             {"id": project, "org": organization})
    operation = (await connection.execute(text(
        "INSERT INTO operation_logs(project_id,action_type,target_table) VALUES (:id,'PROBE','projects') RETURNING seq"
    ), {"id": project})).scalar_one()
    audit = (await connection.execute(text(
        "INSERT INTO org_audit_logs(organization_id,action_type) VALUES (:id,'PROBE') RETURNING seq"
    ), {"id": organization})).scalar_one()
    assert (operation, audit) == (1, 1)


async def test_01_commits_and_failed_transaction(async_db_engine, async_db_session):
    async with async_db_engine.begin() as connection:
        await _empty(connection)
        await _identity(connection)
        _seen['oid'] = (await connection.execute(text("SELECT 'organizations'::regclass::oid"))).scalar_one()
        _seen['pid'] = (await connection.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        await connection.execute(text("CREATE TEMP TABLE reset_probe_temp (n integer)"))
        await connection.execute(text("SET reset_probe.value = 'previous test'"))
    separate = create_async_engine(async_db_engine.url, poolclass=NullPool)
    try:
        async with separate.connect() as connection:
            assert (await connection.execute(text("SELECT count(*) FROM organizations"))).scalar_one() == 1
            assert (await connection.execute(text("SELECT pg_backend_pid()"))).scalar_one() != _seen['pid']
    finally:
        await separate.dispose()
    # 失敗した取引を残す。async_db_session の後始末の後、別接続で消去できる必要がある。
    with pytest.raises(DBAPIError):
        await async_db_session.execute(text("SELECT 1 / 0"))


async def test_02_empty_restarted_and_fresh_connection(async_db_engine):
    async with async_db_engine.begin() as connection:
        await _empty(connection)
        await _identity(connection)
        oid = (await connection.execute(text("SELECT 'organizations'::regclass::oid"))).scalar_one()
        if os.environ.get('FW_TEST_DB_RESET_MODE', 'recreate') == 'truncate':
            assert oid == _seen['oid'], '通常試験の間で表が作り直されている'
        else:
            assert oid != _seen['oid']
        assert (await connection.execute(text("SELECT pg_backend_pid()"))).scalar_one() != _seen['pid']
        assert (await connection.execute(text("SELECT to_regclass('pg_temp.reset_probe_temp')"))).scalar_one() is None
        assert not (await connection.execute(text("SELECT current_setting('reset_probe.value',true)"))).scalar_one()
        _seen['before_schema_oid'] = oid


@pytest.mark.db_schema
async def test_03_declared_schema_change(async_db_engine):
    async with async_db_engine.begin() as connection:
        await _empty(connection)
        oid = (await connection.execute(text("SELECT 'organizations'::regclass::oid"))).scalar_one()
        assert oid != _seen['before_schema_oid'], '構造変更試験へ入る前の表が残っている'
        _seen['schema_oid'] = oid
        await connection.execute(text('DROP INDEX ix_operation_logs_project_seq'))
        await connection.execute(text('''CREATE OR REPLACE FUNCTION reset_probe_trigger() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$'''))
        await connection.execute(text('''CREATE TRIGGER reset_probe_trigger BEFORE INSERT ON organizations
            FOR EACH ROW EXECUTE FUNCTION reset_probe_trigger()'''))
        await _identity(connection)


async def test_04_after_schema_change(async_db_engine):
    async with async_db_engine.begin() as connection:
        await _empty(connection)
        await _identity(connection)
        assert (await connection.execute(text("SELECT 'organizations'::regclass::oid"))).scalar_one() != _seen['schema_oid']
        assert (await connection.execute(text("SELECT to_regclass('ix_operation_logs_project_seq')"))).scalar_one()
        assert (await connection.execute(text("SELECT count(*) FROM pg_trigger WHERE tgname='reset_probe_trigger'"))).scalar_one() == 0
        # 従来の drop_all でも関数は残る。表の初期化と関数削除を混同しない。
        assert (await connection.execute(text("SELECT to_regprocedure('reset_probe_trigger()')"))).scalar_one()


@pytest.mark.parametrize('ddl', [
    'DROP INDEX ix_operation_logs_project_seq',
    'ALTER TABLE organizations ADD COLUMN unexpected integer',
    'ALTER TABLE organizations DROP CONSTRAINT organizations_slug_key',
    'ALTER SEQUENCE operation_logs_seq_seq INCREMENT BY 7',
    "CREATE TYPE reset_probe_type AS ENUM ('a','b')",
    'CREATE TABLE reset_probe_extra (id integer)',
    '''CREATE FUNCTION reset_probe_extra() RETURNS integer LANGUAGE sql AS 'SELECT 1' ''',
    '''CREATE TRIGGER reset_probe_extra BEFORE INSERT ON organizations
       FOR EACH ROW EXECUTE FUNCTION suppress_redundant_updates_trigger()''',
], ids=['index', 'column', 'constraint', 'sequence', 'type', 'table', 'function', 'trigger'])
async def test_90_undeclared_schema_change(async_db_engine, ddl):
    """truncate の後始末がエラーになり、次の試験へ進まないことを外側で確かめる。"""
    async with async_db_engine.begin() as connection:
        await connection.execute(text(ddl))


async def test_91_must_not_run_after_schema_error(async_db_engine):
    raise AssertionError('構造のエラー後に次の試験へ進んだ')


async def test_92_unclosed_connection(async_db_engine):
    separate = create_async_engine(async_db_engine.url, poolclass=NullPool)
    connection = await separate.connect()
    await connection.execute(text('SELECT 1'))
    _seen['leaked'] = (separate, connection)  # 隔離DBを片付けるまで保持して検出を試す。
