"""本人による変更と、組織の管理者が手渡す一回限りの再設定。送信機能は持たない。"""
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.config import settings
from src.core.permissions import Role, can_assign_role, has_permission
from src.core.rate_limit import (
    PASSWORD_RATE_LIMIT, limiter, login_email_blocked, record_login_failure,
)
from src.core.security import get_password_hash, password_policy_error, token_digest, verify_password
from src.db.models import PasswordResetToken, RefreshToken, User

router = APIRouter()


class PasswordChangeRequest(BaseModel):
    current_password: SecretStr = Field(max_length=1024)
    new_password: SecretStr = Field(max_length=1024)


class ResetIssueRequest(BaseModel):
    user_id: UUID
    current_password: SecretStr = Field(max_length=1024)


class PasswordResetRequest(BaseModel):
    reset_token: SecretStr = Field(max_length=512)
    new_password: SecretStr = Field(max_length=1024)


class ResetIssueResponse(BaseModel):
    reset_token: str
    expires_at: datetime


def _unusable_token() -> HTTPException:
    return HTTPException(401, '再設定の印を使えません。管理者に再発行を依頼してください')


def _check_current_password(user: User, password: SecretStr) -> None:
    # ログインと同じアカウント単位の失敗枠も使い、別の総当たり口にしない。
    if login_email_blocked(user.email):
        raise HTTPException(429, 'パスワードの確認が続けて失敗しました。1分ほど待ってください')
    if not verify_password(password.get_secret_value(), user.hashed_password):
        record_login_failure(user.email)
        raise HTTPException(401, '現在のパスワードが正しくありません')


def _check_new_password(password: SecretStr) -> str:
    value = password.get_secret_value()
    if error := password_policy_error(value):
        raise HTTPException(400, error)
    return value


async def _lock_users(db: AsyncSession, org_id: UUID, ids: set[UUID]) -> dict[UUID, User]:
    # User → 印の順を全経路で守る。発行者と本人が逆になる場合もID順でそろえる。
    rows = (await db.execute(select(User).where(
        User.organization_id == org_id, User.id.in_(ids),
    ).order_by(User.id).with_for_update().execution_options(populate_existing=True))).scalars().all()
    return {user.id: user for user in rows}


def _check_authenticated_user(user: User | None, version: int) -> None:
    # 認証のSELECTの後、ロックを待つ間に失効していた場合も拒否する。
    if not user or not user.is_active or (user.token_version or 0) != version:
        raise HTTPException(401, '認証が失効しました。ログインし直してください')


async def _set_password(db: AsyncSession, user: User, password: str, response: Response) -> dict:
    user.hashed_password = get_password_hash(password)
    await db.flush()  # G4のDBトリガで世代も同じ取引内で進む。
    await db.refresh(user, attribute_names=['token_version'])
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    await db.commit()
    response.delete_cookie('access_token')
    response.delete_cookie('refresh_token')
    response.headers['Cache-Control'] = 'no-store'
    return {'status': 'success', 'message': 'パスワードを変更しました。ログインし直してください'}


@router.post('/password/change')
@limiter.limit(PASSWORD_RATE_LIMIT)
async def change_password(
    request: Request, response: Response, data: PasswordChangeRequest,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    version = current_user.token_version or 0
    user_id = current_user.id
    users = await _lock_users(db, org_id, {user_id})
    user = users.get(user_id)
    _check_authenticated_user(user, version)
    _check_current_password(user, data.current_password)
    return await _set_password(db, user, _check_new_password(data.new_password), response)


@router.post('/password-reset/issue', response_model=ResetIssueResponse)
@limiter.limit(PASSWORD_RATE_LIMIT)
async def issue_password_reset(
    request: Request, response: Response, data: ResetIssueRequest,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    actor_id, version = current_user.id, current_user.token_version or 0
    users = await _lock_users(db, org_id, {actor_id, data.user_id})
    actor, target = users.get(actor_id), users.get(data.user_id)
    _check_authenticated_user(actor, version)
    if not has_permission(actor.role, Role.ADMIN):
        raise HTTPException(403, '再設定の印を発行する権限がありません')
    _check_current_password(actor, data.current_password)
    if not target or not target.is_active:
        raise HTTPException(404, '対象の利用者が見つかりません')
    if not can_assign_role(actor.role, target.role):
        raise HTTPException(403, '自分より上の役割の利用者には発行できません')

    # REPEATABLE READでは読むロックだけでは古いCOUNTを使える。行を更新し、
    # 同時要求を40001（既存の409応答）にして、再試行時に最新件数を数えさせる。
    await db.execute(update(User).where(
        User.organization_id == org_id, User.id.in_({actor_id, target.id}),
    ).values(updated_at=func.clock_timestamp()))
    now = datetime.utcnow()
    since = now - timedelta(hours=1)
    for scope in (PasswordResetToken.issued_by == actor_id,
                  PasswordResetToken.user_id == target.id):
        count = await db.scalar(select(func.count()).select_from(PasswordResetToken).where(
            PasswordResetToken.organization_id == org_id,
            PasswordResetToken.created_at >= since, scope,
        ))
        if count >= settings.PASSWORD_RESET_ISSUE_LIMIT_PER_HOUR:
            raise HTTPException(429, '再設定の印の発行が上限に達しました。1時間ほど待ってください')

    await db.execute(update(PasswordResetToken).where(
        PasswordResetToken.organization_id == org_id,
        PasswordResetToken.user_id == target.id,
        PasswordResetToken.used_at.is_(None), PasswordResetToken.revoked_at.is_(None),
    ).values(revoked_at=now))
    record_id = uuid4()
    raw_token = f'{record_id}.{secrets.token_urlsafe(32)}'
    expires = now + timedelta(minutes=settings.PASSWORD_RESET_TTL_MINUTES)
    db.add(PasswordResetToken(
        id=record_id, organization_id=org_id, user_id=target.id, issued_by=actor_id,
        token_hash=token_digest(raw_token), token_version=target.token_version or 0,
        expires_at=expires, created_at=now,
    ))
    await db.commit()
    response.headers['Cache-Control'] = 'no-store'
    return ResetIssueResponse(reset_token=raw_token, expires_at=expires.replace(tzinfo=timezone.utc))


@router.post('/password/reset')
@limiter.limit(PASSWORD_RATE_LIMIT)
async def reset_password(
    request: Request, response: Response, data: PasswordResetRequest,
    db: AsyncSession = Depends(get_db),
):
    raw_token = data.reset_token.get_secret_value()
    # 発行する印はASCIIのみ。不正なUnicodeをハッシュ化へ渡さない。
    if not raw_token.isascii():
        raise _unusable_token()
    try:
        record_id = UUID(raw_token.split('.', 1)[0])
    except ValueError:
        raise _unusable_token()
    # この印が組織を決める資格情報。まずIDで引き、User → 印の順にロックし直す。
    record = await db.get(PasswordResetToken, record_id)
    if not record or not record.issued_by:
        raise _unusable_token()
    users = await _lock_users(db, record.organization_id, {record.user_id, record.issued_by})
    record = (await db.execute(select(PasswordResetToken).where(
        PasswordResetToken.id == record_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if not record:
        raise _unusable_token()
    target, actor = users.get(record.user_id), users.get(record.issued_by)
    if (record.used_at or record.revoked_at or record.expires_at <= datetime.utcnow()
            or record.failed_attempts >= settings.PASSWORD_RESET_MAX_ATTEMPTS
            or not target or not target.is_active
            or (target.token_version or 0) != record.token_version
            or not actor or not actor.is_active
            or not has_permission(actor.role, Role.ADMIN)
            or not can_assign_role(actor.role, target.role)):
        raise _unusable_token()
    if not secrets.compare_digest(record.token_hash, token_digest(raw_token)):
        record.failed_attempts += 1
        await db.commit()  # 401でも失敗回数は消さない。
        raise _unusable_token()
    password = _check_new_password(data.new_password)
    record.used_at = datetime.utcnow()
    return await _set_password(db, target, password, response)
