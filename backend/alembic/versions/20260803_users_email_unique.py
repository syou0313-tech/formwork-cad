"""users.email に一意制約 + invitations.allow_transfer（2社目投入の前提・段階5-1）

## 直す不具合（2026-08-03 実測で再現済み）
`users.email` には非一意の `ix_users_email` しか無く、同じメールアドレスが
2つの組織に入ることを DB が許していた。`src/api/auth.py` のログインは
組織を指定せず `select(User).where(User.email == ...)` → `scalar_one_or_none()`
なので、重複が1組でも出来た瞬間に

    sqlalchemy.exc.MultipleResultsFound: Multiple rows were found when one or none was required

が出て 500 になり、**重複した双方のユーザーがログインできなくなる**。
2社目を入れて同じ担当者メールを招待した瞬間に踏む。

## 既存データを黙って消さない
重複があった場合、この移行は **片方を削除・改名せずに停止する**。
どの行が重複しているか（id / 組織名 / ロール / 有効フラグ / 作成日時）を
例外メッセージに全部出し、人が「どちらを残すか」を決めてから再実行させる。
どちらが本物かは機械には分からない。推測で消した1行は取り返しがつかない。

## 大文字小文字の違いは移行では触らない
`Dan@x.jp` と `dan@x.jp` はこの一意制約では別物として通る。ログインも
完全一致なので 500 にはならず、直ちに壊れるわけではない。既存データを
一括で小文字化すると「黙って値を書き換える」ことになるので移行では行わず、
**検出して警告を出すだけ**にする。新規に増えることは
`src/api/invitations.py` 側の大小無視チェックで防ぐ。

Revision ID: 20260803_users_email_uq
Revises: 20260803_calc_stale
Create Date: 2026-08-03
"""
import sqlalchemy as sa
from alembic import op

revision = "20260803_users_email_uq"
down_revision = "20260803_calc_stale"
branch_labels = None
depends_on = None


# 重複の一覧。誰がどの組織に居るのかまで出さないと人は判断できない
_DUPLICATE_SQL = sa.text("""
    SELECT u.email AS email,
           count(*) AS cnt,
           string_agg(
               '  - id=' || u.id::text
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
    GROUP BY u.email
    HAVING count(*) > 1
    ORDER BY u.email
""")

# 完全一致では重複しないが、大小無視だと重なるもの（停止はさせず警告のみ）
_CASE_DUPLICATE_SQL = sa.text("""
    SELECT lower(u.email) AS lowered,
           string_agg(u.email || ' (' || COALESCE(o.name, '?') || ')', ', ') AS detail
    FROM users u
    LEFT JOIN organizations o ON o.id = u.organization_id
    GROUP BY lower(u.email)
    HAVING count(*) > 1
       AND count(DISTINCT u.email) = count(*)
    ORDER BY lower(u.email)
""")


def _fail_on_duplicates(conn) -> None:
    """重複メールがあれば、一覧を添えて移行を止める（消さない・選ばない）"""
    rows = conn.execute(_DUPLICATE_SQL).fetchall()
    if not rows:
        return

    blocks = []
    for row in rows:
        blocks.append(f"[{row.email}] {row.cnt} 件\n{row.detail}")
    listing = "\n\n".join(blocks)

    raise RuntimeError(
        "users.email に一意制約を張れません。同じメールアドレスのユーザーが複数あります。\n"
        "このまま2社目を入れると、下記のユーザーは全員ログイン時に 500 になります。\n"
        "\n"
        f"{listing}\n"
        "\n"
        "この移行は自動でどれかを消したり書き換えたりしません（どちらが本人かは\n"
        "機械には判断できず、消した行は戻せないため）。\n"
        "人が次のいずれかを決めてから、もう一度 alembic upgrade head を実行してください:\n"
        "  1. 残す1件を決め、他方のユーザーを別のメールアドレスへ変更する\n"
        "     例) UPDATE users SET email='name+orgB@example.com' WHERE id='<残さない側のid>';\n"
        "  2. 他方が不要なアカウントなら、先に本人・管理者に確認したうえで無効化する\n"
        "     例) UPDATE users SET is_active=false, email='disabled+<id>@invalid'"
        " WHERE id='<不要な側のid>';\n"
        "  3. 同一人物が2社を兼務していて両方残したい場合は、\n"
        "     所属を移す導線（POST /api/invitations/accept-transfer）で片方へ集約するか、\n"
        "     組織ごとに別のメールアドレスを用意してください\n"
        "     （現行モデルは1メール=1ユーザー=1組織で、複数組織所属は表現できません）"
    )


def _warn_on_case_duplicates(conn) -> None:
    """大小違いの重なりは止めないが、黙認もしない（気づける形で出す）"""
    rows = conn.execute(_CASE_DUPLICATE_SQL).fetchall()
    for row in rows:
        print(
            "[警告] 大文字小文字だけが違うメールアドレスが併存しています: "
            f"{row.detail} — ログインは完全一致なので直ちには壊れませんが、"
            "同一人物の二重アカウントの可能性があります。人が確認してください。",
            flush=True,
        )


def upgrade() -> None:
    conn = op.get_bind()

    # 1) 既存データの重複を先に検出して止める（消さない）
    _fail_on_duplicates(conn)
    _warn_on_case_duplicates(conn)

    # 2) 一意制約。既に同名制約があれば作り直さない（create_all 済みDBでも通す）
    exists = conn.execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conname = 'uq_users_email'"
    )).scalar()
    if not exists:
        op.create_unique_constraint("uq_users_email", "users", ["email"])

    # 3) 非一意の旧索引を落とす。一意制約の索引が同じ列を覆うので検索性能は落ちない
    op.execute("DROP INDEX IF EXISTS ix_users_email")

    # 4) 転籍招待フラグ。既存行は false（＝転籍を許可していない）で埋まる
    has_col = conn.execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'invitations' AND column_name = 'allow_transfer'"
    )).scalar()
    if not has_col:
        op.add_column(
            "invitations",
            sa.Column("allow_transfer", sa.Boolean(), nullable=False,
                      server_default=sa.text("false")),
        )


def downgrade() -> None:
    # 一意制約を外して旧索引へ戻す（データは触らない）
    op.execute("DROP INDEX IF EXISTS ix_users_email")
    op.create_index("ix_users_email", "users", ["email"])
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS uq_users_email")
    op.execute("ALTER TABLE invitations DROP COLUMN IF EXISTS allow_transfer")
