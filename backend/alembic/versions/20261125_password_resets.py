"""手渡す再設定の印をハッシュで保存し、発行者の権限変更で閉じる。"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = '20261125_password_resets'
down_revision = '20261125_auth_generation'
branch_labels = None
depends_on = None


def install_reset_trigger(connection):
    # 無効化→再有効化でも印を復活させない。ログアウトだけなら手渡した印は残す。
    connection.execute(sa.text('''
        CREATE OR REPLACE FUNCTION revoke_issued_password_resets()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.hashed_password IS DISTINCT FROM OLD.hashed_password
               OR (OLD.is_active IS TRUE AND NEW.is_active IS NOT TRUE)
               OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
               OR NEW.role IS DISTINCT FROM OLD.role THEN
                UPDATE password_reset_tokens SET revoked_at = clock_timestamp()
                WHERE issued_by = OLD.id AND used_at IS NULL AND revoked_at IS NULL;
            END IF;
            RETURN NEW;
        END;
        $$
    '''))
    connection.execute(sa.text('DROP TRIGGER IF EXISTS users_revoke_issued_resets ON users'))
    connection.execute(sa.text('''
        CREATE TRIGGER users_revoke_issued_resets AFTER UPDATE ON users
        FOR EACH ROW EXECUTE FUNCTION revoke_issued_password_resets()
    '''))


def upgrade():
    op.create_table(
        'password_reset_tokens',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('organization_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('issued_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('token_hash', sa.String(64), nullable=False),
        sa.Column('token_version', sa.Integer(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('failed_attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('used_at', sa.DateTime(), nullable=True),
        sa.Column('revoked_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_password_reset_issuer_created', 'password_reset_tokens', ['issued_by', 'created_at'])
    op.create_index('ix_password_reset_user_created', 'password_reset_tokens', ['user_id', 'created_at'])
    install_reset_trigger(op.get_bind())


def downgrade():
    # 印は再発行が必要になる。変更済みのパスワード・G4の失効世代は戻さない。
    op.execute('DROP TRIGGER IF EXISTS users_revoke_issued_resets ON users')
    op.execute('DROP FUNCTION IF EXISTS revoke_issued_password_resets()')
    op.drop_table('password_reset_tokens')
