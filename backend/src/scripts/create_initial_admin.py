"""空のデータベースに、最初の組織と管理者を対話入力で作る。"""
import asyncio
import getpass
import sys
import warnings
from uuid import uuid4

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from src.config import settings
from src.core.permissions import Role
from src.core.security import get_password_hash, normalize_email, password_policy_error
from src.db.models import Organization, User


class SetupError(Exception):
    """利用者にそのまま表示してよい初期設定のエラー。"""


def read_account() -> tuple[str, str, str]:
    name = input("組織名: ").strip()
    if not 1 <= len(name) <= 255:
        raise SetupError("組織名は1〜255文字で入力してください。")
    try:
        email = normalize_email(TypeAdapter(EmailStr).validate_python(input("メールアドレス: ")))
    except ValidationError:
        raise SetupError("メールアドレスの形式を確認してください。") from None
    with warnings.catch_warnings():
        # 端末が非表示入力に対応しない場合の、標準入力へのフォールバックを止める。
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("パスワード: ")
        if error := password_policy_error(password):
            raise SetupError(error)
        if password != getpass.getpass("パスワードをもう一度入力してください: "):
            raise SetupError("パスワードが一致しません。")
    return name, email, get_password_hash(password)


async def require_empty(db: AsyncSession) -> None:
    if await db.scalar(select(select(Organization.id).exists() | select(User.id).exists())):
        raise SetupError("組織または利用者が登録済みのため、初期管理者を作成できません。")


async def create_initial_admin(engine: AsyncEngine) -> None:
    # 入力に時間がかかっても、他の接続を待たせない。
    async with AsyncSession(engine) as db:
        await require_empty(db)
    name, email, hashed_password = read_account()
    async with AsyncSession(engine) as db, db.begin():
        # 他の初期化や通常の INSERT が終わるのを待ち、確定した状態でもう一度調べる。
        await db.execute(text("LOCK TABLE organizations, users IN SHARE ROW EXCLUSIVE MODE"))
        await require_empty(db)
        organization = Organization(name=name, slug=f"org-{uuid4().hex}")
        # 組織名・メンバー管理と所有者の招待には所有者が必要。最初の一人が担う。
        db.add(User(organization=organization, email=email, hashed_password=hashed_password,
                    role=Role.OWNER.value, is_active=True))


async def run() -> None:
    url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url, isolation_level="READ COMMITTED", hide_parameters=True)
    try:
        await create_initial_admin(engine)
    finally:
        await engine.dispose()


def main() -> int:
    if len(sys.argv) != 1 or not sys.stdin.isatty():
        print("引数を付けず、対話端末で実行してください。", file=sys.stderr)
        return 1
    try:
        asyncio.run(run())
    except SetupError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
        print("入力を中断しました。", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError):
        print("データベースに接続・保存できませんでした。接続先と初期化状態を確認してください。", file=sys.stderr)
        return 1
    print("初期管理者を作成しました。入力したメールアドレスで組織所有者としてログインできます。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
