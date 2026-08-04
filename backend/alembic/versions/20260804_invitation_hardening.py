"""メールの大小無視一意化 + 転籍の記録 + 転籍受諾の試行回数（段階5-確定）

2026-08-04 の敵対検証で段階5-1 の成果物に残っていた穴を塞ぐ。

## 1) lower(email) の一意インデックス（uq_users_email だけでは足りない）
`uq_users_email` は **生の email 列**に張られているため、`Dan@x.jp` と `dan@x.jp` は
別値として両方通る。実測で、一意制約が入ったDBに対して2組織へ大小違いの同一メールを
直接 INSERT でき、`lower(email)` で引くと2行返る状態が作れた。
その状態になると `_find_users_by_email` が2行返し、招待も転籍も 409 で詰む。

「1メール＝1ユーザー＝1組織」を **DB が機械的に保証する**と宣言している以上、
lower(email) の関数一意インデックスで閉じる。

**既存データに大小違いの重なりがあれば、この移行は停止する**（消さない・選ばない）。
どの行かを全部出して、人が決めてから再実行させる。段階5-1 の
`20260803_users_email_uq` が「警告だけ」にしていたものを、ここで本気で閉じる。

## 2) 所属の移動を記録する（invitations.transferred_from_organization_id）
転籍は `users.organization_id` と `role` を上書きするだけで、移動の事実がどこにも
残っていなかった。移動元の組織IDは応答JSONに一度返るのみ。
移動元の管理者から見ると「利用者一覧から人が黙って消える」だけで、
いつ・誰の招待で・どこへ抜けたのかを後から追う手段が無い。

監査ログ（`operation_logs`）は `project_id` が NOT NULL なので受け皿にできない。
招待行そのものが移動の記録なので、そこに「どこから来たか」を1列足す。
これで移動元の組織から
`SELECT * FROM invitations WHERE transferred_from_organization_id = <自組織>`
で追える（＝抜けた人の履歴が移動元にも残る）。

## 3) 転籍受諾の失敗回数（invitations.failed_attempts）
`POST /api/invitations/accept-transfer` は認証不要で、本人確認が
リクエスト本文の `current_password` だけ。しかもレート制限のデコレータが無く、
既定の 300回/分 が適用されていた（ログインは 10回/分）。
＝**ログイン保護の外側に、実質30倍緩いパスワード総当たり口を新設していた**。

対策はレート制限（API側）と、この列による**招待ごとの試行上限**の二段。
IPを変えられてもこの列は招待に紐づくので、1枚の招待で試せる回数が有限になる。
上限に達した招待は使用済みとして閉じる（作り直しは認証＋レート制限＋記録の下でしかできない）。

Revision ID: 20260804_invite_hardening
Revises: 20260803_bg_task_org
Create Date: 2026-08-04
"""
import sqlalchemy as sa
from alembic import op

# sa.dialects.postgresql は遅延サブモジュールで、誰かが先に import していないと
# `sa.dialects.postgresql.UUID` は AttributeError になる。
# 直前の移行（20260803_background_task_org）は alembic/env.py が src.db.models を
# 読む副作用に暗黙依存していて、env.py の import を整理した瞬間に落ちる形だった。
# ここでは明示的に import して、この1ファイル単体で完結させる
from sqlalchemy.dialects import postgresql

revision = "20260804_invite_hardening"
down_revision = "20260803_bg_task_org"
branch_labels = None
depends_on = None


_LOWER_DUPLICATE_SQL = sa.text("""
    SELECT lower(u.email) AS lowered,
           count(*) AS cnt,
           string_agg(
               '  - id=' || u.id::text
               || ' / メール=' || u.email
               || ' / 組織=' || COALESCE(o.name, '(不明:' || u.organization_id::text || ')')
               || ' / 氏名=' || COALESCE(u.full_name, '(未設定)')
               || ' / ロール=' || u.role
               || ' / 有効=' || COALESCE(u.is_active::text, 'NULL')
               || ' / 作成=' || COALESCE(u.created_at::text, '(不明)')
               || ' / 最終ログイン=' || COALESCE(u.last_login_at::text, '(なし)'),
               chr(10) ORDER BY u.created_at NULLS LAST
           ) AS detail
    FROM users u
    LEFT JOIN organizations o ON o.id = u.organization_id
    GROUP BY lower(u.email)
    HAVING count(*) > 1
    ORDER BY lower(u.email)
""")


def _fail_on_case_duplicates(conn) -> None:
    """大小無視で重なるメールがあれば、一覧を添えて停止する（消さない・選ばない）"""
    rows = conn.execute(_LOWER_DUPLICATE_SQL).fetchall()
    if not rows:
        return

    listing = "\n\n".join(
        f"[{row.lowered}] {row.cnt} 件\n{row.detail}" for row in rows
    )
    raise RuntimeError(
        "lower(email) の一意インデックスを張れません。\n"
        "大文字小文字だけが違う同じメールアドレスのユーザーが複数あります。\n"
        "\n"
        f"{listing}\n"
        "\n"
        "この移行は自動でどれかを消したり小文字化したりしません\n"
        "（どちらが本人かは機械には判断できず、書き換えた1行は戻せないため）。\n"
        "人が次のいずれかを決めてから、もう一度 alembic upgrade head を実行してください:\n"
        "  1. 残す1件を決め、他方を別のメールアドレスへ変更する\n"
        "     例) UPDATE users SET email='name+orgB@example.com' WHERE id='<残さない側のid>';\n"
        "  2. 他方が不要なアカウントなら、本人・管理者に確認したうえで無効化する\n"
        "     例) UPDATE users SET is_active=false, email='disabled+<id>@invalid'"
        " WHERE id='<不要な側のid>';\n"
        "  3. 同一人物が2社を兼務しているなら、所属を移す導線\n"
        "     （POST /api/invitations/accept-transfer）で片方へ集約してください"
    )


def _has_column(conn, table: str, column: str) -> bool:
    return bool(conn.execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def upgrade() -> None:
    conn = op.get_bind()

    # ---- 1) lower(email) の一意インデックス --------------------------------
    _fail_on_case_duplicates(conn)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email_lower "
        "ON users (lower(email))"
    )

    # ---- 2) 転籍の記録 ------------------------------------------------------
    if not _has_column(conn, "invitations", "transferred_from_organization_id"):
        op.add_column(
            "invitations",
            sa.Column("transferred_from_organization_id",
                      postgresql.UUID(as_uuid=True), nullable=True),
        )
        # 移動元の組織が消えても「誰かがどこかへ移った」記録は残す（SET NULL）。
        # 履歴を組織の削除に巻き込ませない
        op.create_foreign_key(
            "fk_invitations_transferred_from_org",
            "invitations", "organizations",
            ["transferred_from_organization_id"], ["id"],
            ondelete="SET NULL",
        )
        # 移動元の組織から「うちから抜けた人」を引くための索引
        op.create_index(
            "ix_invitations_transferred_from",
            "invitations", ["transferred_from_organization_id"],
        )

    # ---- 3) 転籍受諾の失敗回数 ---------------------------------------------
    if not _has_column(conn, "invitations", "failed_attempts"):
        op.add_column(
            "invitations",
            sa.Column("failed_attempts", sa.Integer(), nullable=False,
                      server_default=sa.text("0")),
        )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_users_email_lower")
    op.execute("DROP INDEX IF EXISTS ix_invitations_transferred_from")
    op.execute("ALTER TABLE invitations "
               "DROP CONSTRAINT IF EXISTS fk_invitations_transferred_from_org")
    op.execute("ALTER TABLE invitations "
               "DROP COLUMN IF EXISTS transferred_from_organization_id")
    op.execute("ALTER TABLE invitations DROP COLUMN IF EXISTS failed_attempts")
