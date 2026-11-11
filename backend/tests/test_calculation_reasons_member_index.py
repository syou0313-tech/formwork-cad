"""計算根拠の表を部材で引く索引（2026-11-12・計画の追記 3 の確認 B）。

モデルと移行が同じ索引を言っていること、移行が「上げる → 下げる → 上げる」で通ること、
部材ごとに最新の根拠を引く問い合わせがこの索引を使えることを確かめる。値は変えない移行なので、
行の中身が前後で同じことも見る。
"""

import importlib.util
from pathlib import Path
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from src.db.models import CALCULATION_REASONS_MEMBER_INDEX_NAME, CalculationReason, Floor, Member, Project

MIGRATION_PATH = Path(__file__).parents[1] / "alembic/versions/20261112_reasons_member_index.py"
INDEX_EXISTS = text(
    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
    "AND tablename = 'calculation_reasons' AND indexname = :name"
)
ROWS_DIGEST = text(
    "SELECT count(*), md5(COALESCE(string_agg(md5(r::text), '' ORDER BY r.id::text), '')) FROM calculation_reasons r"
)


async def _member_with_reasons(db, user, organization, kinds):
    """案件・階・部材を 1 つずつ作り、その部材の計算根拠を足す（計算は走らせない）"""
    project = Project(id=uuid4(), name="計算根拠の索引", created_by=user.id, organization_id=organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    member = Member(id=uuid4(), floor_id=floor.id, name="C1", type="COL", width=.6, depth=.6, height=3,
                    pos_x=0, pos_y=0, pos_z=1.5)
    db.add_all([project, floor, member])
    await db.flush()
    db.add_all([CalculationReason(
        id=uuid4(), project_id=project.id, member_id=member.id, calculation_type=kind,
        rule_applied="試験", input_values={"kind": kind}, output_value=1.25, reasoning="試験の根拠") for kind in kinds])
    await db.commit()
    return project.id, member.id


def _load_migration():
    spec = importlib.util.spec_from_file_location("reasons_member_index_migration", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_model_and_migration_declare_the_same_index():
    migration = _load_migration()
    index = next(item for item in CalculationReason.__table__.indexes
                 if item.name == CALCULATION_REASONS_MEMBER_INDEX_NAME)

    assert [column.name for column in index.columns] == ["member_id"]
    assert index.unique is False
    assert migration.INDEX_NAME == CALCULATION_REASONS_MEMBER_INDEX_NAME
    assert migration.down_revision == "20261111_member_face_classes"
    # alembic_version.version_num は 32 文字まで。長い名前は、移行の最後に版を書く所で落ちる
    assert len(migration.revision) <= 32


async def test_migration_goes_up_down_up_without_changing_rows(
    async_db_engine, async_db_session, test_user, test_organization,
):
    migration = _load_migration()
    await _member_with_reasons(async_db_session, test_user, test_organization, ("formwork", "formwork_b", "error"))

    def run(step):
        def inner(sync_connection):
            previous = migration.op
            migration.op = Operations(MigrationContext.configure(sync_connection))
            try:
                getattr(migration, step)()
            finally:
                migration.op = previous
        return inner

    async def state():
        async with async_db_engine.connect() as connection:
            found = (await connection.execute(INDEX_EXISTS, {"name": CALCULATION_REASONS_MEMBER_INDEX_NAME})).scalar()
            digest = tuple((await connection.execute(ROWS_DIGEST)).one())
        return found, digest

    # 試験の DB はモデルから作るので、索引がもうある。移行の直前の形（索引なし）へ戻してから通す
    async with async_db_engine.begin() as connection:
        await connection.execute(text(f'DROP INDEX "{CALCULATION_REASONS_MEMBER_INDEX_NAME}"'))
    before_index, before_rows = await state()
    assert before_index is None and before_rows[0] == 3

    seen = []
    for step in ("upgrade", "downgrade", "upgrade"):
        async with async_db_engine.begin() as connection:
            await connection.run_sync(run(step))
        seen.append(await state())

    (up_index, up_rows), (down_index, down_rows), (again_index, again_rows) = seen
    assert up_index is not None and "(member_id)" in up_index and "UNIQUE" not in up_index
    assert down_index is None
    assert again_index == up_index
    # 値は変えない（行の数と中身の要約が、どの段でも同じ）
    assert up_rows == down_rows == again_rows == before_rows


async def test_latest_reason_lookup_can_use_the_index(async_db_engine, async_db_session, test_user, test_organization):
    """部材ごとの読み出しが索引で引けること（表が小さいと計画は順に読む方を選ぶので、順読みを止めて確かめる）"""
    project_id, member_id = await _member_with_reasons(async_db_session, test_user, test_organization, ("formwork",))

    async with async_db_engine.connect() as connection:
        await connection.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(row[0] for row in (await connection.execute(text(
            "EXPLAIN SELECT calculation_type, reasoning FROM calculation_reasons r "
            "WHERE r.member_id = :member AND r.project_id = :project "
            "AND calculation_type IN ('formwork', 'error') ORDER BY created_at DESC, id DESC LIMIT 1"
        ), {"member": member_id, "project": project_id})).all())
        await connection.rollback()

    assert CALCULATION_REASONS_MEMBER_INDEX_NAME in plan
