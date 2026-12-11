import asyncio
import secrets
import sys

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import get_password_hash, verify_password
from src.db.models import Organization, User
from src.scripts import create_initial_admin as setup


@pytest.mark.asyncio
async def test_create_login_and_refuse_repeat(async_db_engine, real_client, monkeypatch):
    password = secrets.token_urlsafe(24)
    answers = iter(["架空の試験組織", " Operator@Example.com "])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(setup.getpass, "getpass", lambda prompt: password)
    await setup.create_initial_admin(async_db_engine)
    async with AsyncSession(async_db_engine) as db:
        user = (await db.scalars(select(User))).one()
        assert (user.role, user.is_active, user.email) == ("owner", True, "operator@example.com")
        assert verify_password(password, user.hashed_password)
        assert (await db.scalars(select(Organization.name))).one() == "架空の試験組織"
    response = await real_client.post("/api/auth/login", json={"email": user.email, "password": password})
    assert response.status_code == 200
    renamed = await real_client.put("/api/organizations/current", json={"name": "試験組織の新しい名前"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "試験組織の新しい名前"
    with pytest.raises(setup.SetupError, match="登録済み"):
        await setup.create_initial_admin(async_db_engine)


@pytest.mark.asyncio
async def test_organization_without_users_blocks_creation(async_db_engine):
    async with AsyncSession(async_db_engine) as db, db.begin():
        db.add(Organization(name="試験組織", slug="existing"))
    with pytest.raises(setup.SetupError, match="登録済み"):
        await setup.create_initial_admin(async_db_engine)
    async with AsyncSession(async_db_engine) as db:
        assert not (await db.scalars(select(User))).all()
        assert (await db.scalars(select(Organization.slug))).one() == "existing"


@pytest.mark.asyncio
async def test_concurrent_setup_creates_one_admin(async_db_engine, monkeypatch):
    # 両方とも最初の空確認を通した上で、同時に作成へ進ませる。
    checked = asyncio.Barrier(2)
    original_check = setup.require_empty
    attempts = 0

    async def wait_after_precheck(db):
        nonlocal attempts
        await original_check(db)
        attempts += 1
        if attempts <= 2:
            await asyncio.wait_for(checked.wait(), timeout=10)

    monkeypatch.setattr(setup, "require_empty", wait_after_precheck)
    hashed = get_password_hash(secrets.token_urlsafe(24))
    monkeypatch.setattr(setup, "read_account", lambda: ("試験", "admin@example.com", hashed))
    results = await asyncio.gather(setup.create_initial_admin(async_db_engine),
                                   setup.create_initial_admin(async_db_engine), return_exceptions=True)
    assert results.count(None) == 1
    assert sum(isinstance(result, setup.SetupError) for result in results) == 1
    async with AsyncSession(async_db_engine) as db:
        assert len((await db.scalars(select(User))).all()) == 1
        assert len((await db.scalars(select(Organization))).all()) == 1


@pytest.mark.parametrize("answers,passwords,message", [
    (["", "operator@example.com"], [], "組織名"),
    (["現場", "invalid"], [], "メールアドレス"),
    (["現場", "a@example.com"], ["short"], "8文字以上"),
    (["現場", "a@example.com"], ["password123"], "よく使われる"),
    (["現場", "a@example.com"], ["格" * 25], "長すぎ"),
    (["現場", "a@example.com"], ["valid-in-test", "different"], "一致しません"),
])
def test_input_rejected(monkeypatch, answers, passwords, message):
    answers, passwords = iter(answers), iter(passwords)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(setup.getpass, "getpass", lambda _: next(passwords))
    with pytest.raises(setup.SetupError, match=message):
        setup.read_account()


@pytest.mark.parametrize("extra_args,tty", [(["ignored"], True), ([], False)])
def test_rejects_arguments_and_noninteractive_input(monkeypatch, capsys, extra_args, tty):
    monkeypatch.setattr(sys, "argv", ["create_initial_admin", *extra_args])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: tty)
    assert setup.main() == 1
    assert "対話端末" in capsys.readouterr().err
