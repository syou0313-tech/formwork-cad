"""確かめと現場ごとの決めごとの表（板 T-Q0 の (2)(3)・2026-11-29）。

モデルと移行が同じ表・列・制約・索引を言っていること、移行が「上げる → 下げる → 上げる」で通ること、
表の守り（同じ確かめを重ねない・答えの無い「答えた」を作らない・範囲ごとに 1 つの決めごと）が DB で効くことを確かめる。
"""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from src.db import models
from src.db.models import Confirmation, EstimatingConvention, Floor, Member, Project

MIGRATION_PATH = Path(__file__).parents[1] / "alembic/versions/20261129_confirmations.py"
TABLES = ("estimating_conventions", "confirmations")


def _load_migration():
    spec = importlib.util.spec_from_file_location("confirmations_migration", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(migration, step):
    def inner(sync_connection):
        previous = migration.op
        migration.op = Operations(MigrationContext.configure(sync_connection))
        try:
            getattr(migration, step)()
        finally:
            migration.op = previous
    return inner


def _shape(sync_connection):
    """DB にある 2 つの表の形（列・制約・索引の名前）。無い表は None"""
    inspector = inspect(sync_connection)
    names = set(inspector.get_table_names())
    out = {}
    for table in TABLES:
        if table not in names:
            out[table] = None
            continue
        out[table] = {
            # 型は長さまで（String(16) と String(64) を同じにしない）、既定は DB の式のまま比べる
            "columns": {c["name"]: (str(c["type"]), c["nullable"], c.get("default"))
                        for c in inspector.get_columns(table)},
            # 制約と索引は名前だけでなく、DB が持つ式（CHECK の本文・部分索引の条件）で比べる
            "definitions": sorted(sync_connection.execute(text(
                "SELECT conname::text, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = CAST(CAST(:a AS text) AS regclass)"
                " UNION ALL SELECT indexname::text, indexdef FROM pg_indexes WHERE tablename = CAST(:b AS text)"),
                {"a": table, "b": table}).all()),
            "checks": sorted(c["name"] for c in inspector.get_check_constraints(table)),
            "uniques": sorted(c["name"] for c in inspector.get_unique_constraints(table)),
            "indexes": sorted((i["name"], bool(i["unique"])) for i in inspector.get_indexes(table)
                              if i["name"] not in {c["name"] for c in inspector.get_unique_constraints(table)}),
            "fks": sorted((tuple(f["constrained_columns"]), f["referred_table"], (f.get("options") or {}).get("ondelete"))
                          for f in inspector.get_foreign_keys(table)),
        }
    return out


def test_model_and_migration_share_the_same_values():
    migration = _load_migration()
    assert migration.down_revision == "20261125_password_resets"
    # alembic_version.version_num は 32 文字まで
    assert len(migration.revision) <= 32
    assert migration.CONFIRMATION_KINDS == models.CONFIRMATION_KINDS
    assert migration.CONFIRMATION_STATUSES == models.CONFIRMATION_STATUSES
    assert migration.CONVENTION_SCOPES == models.CONVENTION_SCOPES


async def test_migration_matches_the_model_and_goes_up_down_up(async_db_engine):
    migration = _load_migration()
    async with async_db_engine.begin() as connection:
        from_model = await connection.run_sync(_shape)          # create_all が作った形（モデル）
    assert all(from_model[t] is not None for t in TABLES)

    async with async_db_engine.begin() as connection:
        for table in TABLES:
            await connection.execute(text(f'DROP TABLE "{table}"'))
        await connection.run_sync(_run(migration, "upgrade"))
        from_migration = await connection.run_sync(_shape)
    assert from_migration == from_model

    async with async_db_engine.begin() as connection:
        await connection.run_sync(_run(migration, "downgrade"))
        assert await connection.run_sync(_shape) == {t: None for t in TABLES}
        await connection.run_sync(_run(migration, "upgrade"))
        assert await connection.run_sync(_shape) == from_model


async def _project_with_member(db, user, organization):
    project = Project(id=uuid4(), name="確かめの土台", created_by=user.id, organization_id=organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4.0)
    member = Member(id=uuid4(), floor_id=floor.id, name="G1", type="BEAM", width=.4, depth=.8, height=6,
                    pos_x=0, pos_y=0, pos_z=4)
    db.add_all([project, floor, member])
    await db.flush()
    return project.id, member.id


def _confirmation(project_id, **overrides):
    values = dict(id=uuid4(), project_id=project_id, kind="reading", source="watch:beam_framing", stage=2,
                  target_key="beam_framing:2F", fingerprint="2F|BEAM|G1|X1-X2",
                  question="この梁は X1〜X2 の柱の間に架かっていますか")
    values.update(overrides)
    return Confirmation(**values)


async def test_the_same_confirmation_is_not_stored_twice(async_db_session, test_user, test_organization):
    db = async_db_session
    project_id, member_id = await _project_with_member(db, test_user, test_organization)
    db.add(_confirmation(project_id, member_id=member_id))
    await db.commit()
    row = (await db.execute(select(Confirmation))).scalar_one()
    assert (row.status, row.options, row.evidence) == ("open", [], [])

    db.add(_confirmation(project_id))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    # 図面の質疑は読みの確かめと別の行（同じ所でも混ぜない）
    db.add(_confirmation(project_id, kind="drawing_query"))
    await db.commit()


@pytest.mark.parametrize("overrides", [
    {"kind": "guess"},
    {"status": "done"},
    {"stage": 8},
    {"status": "answered"},                                         # 答えの無い「答えた」
    {"status": "answered", "answer": {"value": "yes"}},             # 答えた時刻が無い
])
async def test_rows_that_break_the_rules_are_refused(async_db_session, test_user, test_organization, overrides):
    db = async_db_session
    project_id, _ = await _project_with_member(db, test_user, test_organization)
    db.add(_confirmation(project_id, **overrides))
    with pytest.raises(IntegrityError):
        await db.commit()


async def test_answered_row_keeps_the_answer_and_who(async_db_session, test_user, test_organization):
    db = async_db_session
    project_id, _ = await _project_with_member(db, test_user, test_organization)
    user_id = test_user.id
    db.add(_confirmation(project_id, status="answered", answer={"value": "yes"}, answered_by=user_id,
                         answered_at=datetime.now(timezone.utc)))
    await db.commit()
    row = (await db.execute(select(Confirmation))).scalar_one()
    assert row.answer == {"value": "yes"} and row.answered_by == user_id


async def test_one_convention_per_scope_and_key(async_db_session, test_user, test_organization):
    db = async_db_session
    project_id, _ = await _project_with_member(db, test_user, test_organization)
    org = test_organization.id

    def convention(**overrides):
        values = dict(id=uuid4(), organization_id=org, scope="organization", key="slab_beam_contact", value="deduct")
        values.update(overrides)
        return EstimatingConvention(**values)

    db.add_all([
        convention(),
        convention(scope="contractor", contractor="元請 A"),
        convention(scope="contractor", contractor="元請 B", value="keep"),
        convention(scope="project", project_id=project_id, value="keep"),
    ])
    await db.commit()

    for duplicate in (convention(), convention(scope="contractor", contractor="元請 A"),
                      convention(scope="project", project_id=project_id)):
        db.add(duplicate)
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()

    # 範囲に要る相手が無い・要らない相手がある行は断る
    for broken in (convention(scope="contractor"), convention(scope="project"),
                   convention(scope="organization", project_id=project_id), convention(scope="site")):
        db.add(broken)
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


async def test_deleting_a_project_or_member_keeps_the_rules(async_db_session, test_user, test_organization):
    db = async_db_session
    project_id, member_id = await _project_with_member(db, test_user, test_organization)
    confirmation = _confirmation(project_id, member_id=member_id)
    confirmation_id = confirmation.id
    org = test_organization.id
    db.add(confirmation)
    await db.flush()
    db.add_all([
        EstimatingConvention(id=uuid4(), organization_id=org, scope="organization",
                             key="slab_beam_contact", value="deduct", confirmation_id=confirmation_id),
        EstimatingConvention(id=uuid4(), organization_id=org, scope="project",
                             project_id=project_id, key="slab_beam_contact", value="keep"),
    ])
    await db.commit()

    # 部材を消しても確かめは残る（部材の参照だけ外れる）
    await db.execute(text("DELETE FROM members WHERE id = :id"), {"id": member_id})
    await db.commit()
    db.expire_all()
    row = (await db.execute(select(Confirmation))).scalar_one()
    assert row.member_id is None

    # 案件を消すと、その案件の確かめと案件の範囲の決めごとが消え、組織の決めごとは根拠の参照だけ外れて残る
    await db.execute(text("DELETE FROM floors WHERE project_id = :id"), {"id": project_id})
    await db.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
    await db.commit()
    db.expire_all()
    assert (await db.execute(select(Confirmation))).scalars().all() == []
    left = (await db.execute(select(EstimatingConvention))).scalars().all()
    assert [(c.scope, c.confirmation_id) for c in left] == [("organization", None)]
