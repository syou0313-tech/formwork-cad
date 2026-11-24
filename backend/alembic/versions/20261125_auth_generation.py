"""通行証の世代と更新用通行証のハッシュ保存。

既存の通行証は世代0として継続する。旧APIを止めてから移行すること。
降格ではハッシュを使用不能な印にする（平文へは戻せない）。世代とトリガは
旧コードにも無害な追加列として保持し、再昇格で失効済み通行証を復活させない。
"""
import hashlib

import sqlalchemy as sa
from alembic import op

revision = '20261125_auth_generation'
down_revision = '20261112_reasons_member_index'
branch_labels = None
depends_on = None


def install_generation_trigger(connection):
    # ORM・保守用の一括UPDATEの双方で、変更と失効を同じ取引にする。
    connection.execute(sa.text('''
        CREATE OR REPLACE FUNCTION advance_user_token_generation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.hashed_password IS DISTINCT FROM OLD.hashed_password
               OR (OLD.is_active IS TRUE AND NEW.is_active IS NOT TRUE)
               OR NEW.organization_id IS DISTINCT FROM OLD.organization_id THEN
                NEW.token_version := GREATEST(COALESCE(OLD.token_version, 0) + 1,
                                               COALESCE(NEW.token_version, 0));
            END IF;
            RETURN NEW;
        END;
        $$
    '''))
    connection.execute(sa.text('DROP TRIGGER IF EXISTS users_token_generation ON users'))
    connection.execute(sa.text('''
        CREATE TRIGGER users_token_generation BEFORE UPDATE ON users
        FOR EACH ROW EXECUTE FUNCTION advance_user_token_generation()
    '''))


def upgrade():
    connection = op.get_bind()
    # downgradeでも世代を残すため、再昇格は履歴を引き継ぐ。
    if 'token_version' not in {c['name'] for c in sa.inspect(connection).get_columns('users')}:
        op.add_column('users', sa.Column('token_version', sa.Integer(), nullable=True))
    op.add_column('refresh_tokens', sa.Column('token_hash', sa.String(64), nullable=True))
    op.create_unique_constraint('uq_refresh_tokens_token_hash', 'refresh_tokens', ['token_hash'])
    op.alter_column('refresh_tokens', 'token', existing_type=sa.String(512), nullable=True)
    table = sa.table('refresh_tokens', sa.column('id'), sa.column('token'), sa.column('token_hash'))
    result = connection.execute(sa.select(table.c.id, table.c.token).where(table.c.token.is_not(None)))
    while rows := result.fetchmany(500):
        connection.execute(
            table.update().where(table.c.id == sa.bindparam('row_id')).values(
                token=None, token_hash=sa.bindparam('digest')),
            [{'row_id': row.id, 'digest': hashlib.sha256(row.token.encode()).hexdigest()}
             for row in rows],
        )
    install_generation_trigger(connection)


def downgrade():
    table = sa.table('refresh_tokens', sa.column('id'), sa.column('token'), sa.column('token_hash'))
    op.execute(table.update().where(table.c.token.is_(None)).values(
        token=sa.func.concat('revoked-sha256:', sa.func.coalesce(table.c.token_hash,
                                                             sa.cast(table.c.id, sa.String())))))
    op.drop_constraint('uq_refresh_tokens_token_hash', 'refresh_tokens', type_='unique')
    op.drop_column('refresh_tokens', 'token_hash')
    op.alter_column('refresh_tokens', 'token', existing_type=sa.String(512), nullable=False)
    # token_versionとそのトリガを消すと、世代0の古い通行証が再昇格後に復活する。
