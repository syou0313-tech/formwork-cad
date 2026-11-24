"""
API 依存関係
認証・マルチテナント対応版
"""
from typing import AsyncGenerator
from uuid import UUID

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.permissions import Role, has_permission
from src.core.security import token_matches_user, verify_token
from src.db.models import Floor, Grid, Member, Opening, Project, User
from src.db.session import async_session_maker


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """DBセッションを取得"""
    async with async_session_maker() as session:
        try:
            yield session
        finally:
            await session.close()


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
    access_token: str | None = Cookie(default=None)
) -> User:
    """現在の認証済みユーザーを取得

    HttpOnly Cookieからトークンを取得し、検証後ユーザーを返す
    """
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="認証が必要です",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # トークン検証
    payload = verify_token(access_token, expected_type="access")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="無効なトークンです",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # ユーザー取得
    user_id = UUID(payload.sub)
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="ユーザーが見つかりません",
        )

    if not token_matches_user(payload, user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="認証が無効になりました。もう一度ログインしてください",
        )

    return user


async def get_current_user_optional(
    request: Request,
    db: AsyncSession = Depends(get_db),
    access_token: str | None = Cookie(default=None)
) -> User | None:
    """現在のユーザーを取得（オプション）

    認証が必須でない場合に使用
    """
    if not access_token:
        return None

    payload = verify_token(access_token, expected_type="access")
    if not payload:
        return None

    user_id = UUID(payload.sub)
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if token_matches_user(payload, user):
        return user

    return None


def get_current_org_id(current_user: User = Depends(get_current_user)) -> UUID:
    """現在のユーザーの組織IDを取得

    IDOR対策: 全クエリでこのIDを使用してフィルタリング
    """
    return current_user.organization_id


# =============================================================================
# 承認済み（確定）プロジェクトへの書き込み禁止（2026-08-03 段階4-1）
# =============================================================================
#
# なぜ共通の依存にするのか:
#     着手時の実測（grep -rn approved src/api/*.py）では、承認済みかどうかを見ている
#     場所は承認API自身（projects.py の approve_project）だけだった。つまり承認後でも
#     部材を1本追加すれば総数量が増え、元請へ出した数字と DB の数字が黙って食い違う。
#     ルートごとに if を書く方式は「新しく足したルートに書き忘れる」で必ず破れるので、
#     入口の依存として1箇所に置き、tests/test_projects.py の走査テストで
#     **全書き込みルートが依存を持っていること**を機械確認する。
#
# 返すのは 409 CONFLICT:
#     権限が足りない（403）のではなく、**対象の状態が編集を受け付けない**。
#     管理者でも書けない。書きたければ承認を取り消す（revoke-approval）。
#
# 何を止めないか:
#     読み取り・帳票出力・スナップショット作成は止めない（確定後にやることそのもの）。
#     承認の取消（revoke-approval）も当然止めない。

APPROVED_STATUS = "approved"

_APPROVED_DETAIL = (
    "このプロジェクトは承認（確定）済みのため変更できません。"
    "変更するには先に承認を取り消してください（提出済みの数量が黙って動くことを防ぐための制限です）"
)


def _is_approved(project: Project) -> bool:
    """承認済みか。settings が未設定・status キー無しは未承認として扱う"""
    settings = project.settings or {}
    return settings.get("status") == APPROVED_STATUS


def _mark_guard(func):
    """走査テストが「このルートは編集可否ガードを持つ」と判定するための印

    関数名の文字列一致で判定すると、名前を変えた瞬間に網が黙って外れる。
    属性で印を付け、tests 側は属性を見る。
    """
    func.__project_editable_guard__ = True
    return func


# パスやクエリから project_id を解決できないルート（例: AI エージェントの execute は
# 確認トークンの中にしか project_id が無い）が、自分で依存を定義するための公開名。
# 「共通依存を付けられない」はガードを外してよい理由にならない（2026-08-03 段階4 是正）。
mark_project_editable_guard = _mark_guard


async def assert_project_editable(
    db: AsyncSession, project_id: UUID, org_id: UUID
) -> Project:
    """依存注入を使えない場所から同じ判定を呼ぶための入口

    require_project_editable と**同じ関数**（_fetch_project_or_404 / _reject_if_approved）を
    通す。ここで独自に settings を読むと、承認判定が2系統に割れて片方だけ古くなる。
    """
    return _reject_if_approved(await _fetch_project_or_404(db, project_id, org_id))


async def _fetch_project_or_404(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        # 他組織のプロジェクトは「無い」と答える（存在を漏らさない・既存 IDOR 規約と同じ）
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


def _reject_if_approved(project: Project) -> Project:
    if _is_approved(project):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_APPROVED_DETAIL)
    return project


def require_member_role(current_user: User = Depends(get_current_user)) -> User:
    """作業系（データを書き換える／計算を走らせる／他人の実行を止める）ルートの役割チェック。

    なぜ要るか（2026-08-11 バグハント）:
        作成・削除・承認・部材更新には元から has_permission があるのに、
        取込・積算実行・undo・座標補正・タスク中止などには1つも無く、
        **閲覧専用ユーザー（viewer）が実行できる状態**だった。
        2026-08-10 に PUT /api/projects で見つけた穴と同じ類型が横に広がっていた。

    方針:
        - viewer に開くのは「見る」と「出す」だけ。出力は require_export_permission
          （export.py）が別に管理しており、そちらは意図的に viewer を通す
        - 役割が判定できないユーザー（role が NULL・未知文字列）は通さない。
          招待が中断したアカウントや壊れた行で作業を走らせない
        - 承認済み案件の凍結は require_project_editable が別に見る（役割とは別軸）
    """
    role = getattr(current_user, "role", None)
    if not isinstance(role, str) or not has_permission(role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この操作を行う権限がありません（閲覧専用のアカウントです）",
        )
    return current_user


@_mark_guard
async def require_project_editable(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
) -> Project:
    """パスに project_id を持つ書き込みルート用"""
    return _reject_if_approved(await _fetch_project_or_404(db, project_id, org_id))


@_mark_guard
async def require_floor_editable(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
) -> Project:
    """パスに floor_id を持つ書き込みルート用"""
    result = await db.execute(
        select(Project)
        .join(Floor, Floor.project_id == Project.id)
        .where(Floor.id == floor_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="階が見つかりません")
    return _reject_if_approved(project)


@_mark_guard
async def require_member_editable(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
) -> Project:
    """パスに member_id を持つ書き込みルート用"""
    result = await db.execute(
        select(Project)
        .join(Floor, Floor.project_id == Project.id)
        .join(Member, Member.floor_id == Floor.id)
        .where(Member.id == member_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Member not found")
    return _reject_if_approved(project)


@_mark_guard
async def require_opening_editable(
    opening_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
) -> Project:
    """パスに opening_id を持つ書き込みルート用"""
    result = await db.execute(
        select(Project)
        .join(Floor, Floor.project_id == Project.id)
        .join(Member, Member.floor_id == Floor.id)
        .join(Opening, Opening.member_id == Member.id)
        .where(Opening.id == opening_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="開口部が見つかりません")
    return _reject_if_approved(project)


@_mark_guard
async def require_grid_editable(
    grid_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
) -> Project:
    """パスに grid_id を持つ書き込みルート用"""
    result = await db.execute(
        select(Project)
        .join(Floor, Floor.project_id == Project.id)
        .join(Grid, Grid.floor_id == Floor.id)
        .where(Grid.id == grid_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="通り芯が見つかりません")
    return _reject_if_approved(project)


@_mark_guard
async def require_snapshot_project_editable(
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
) -> Project:
    """パスに snapshot_id を持つ書き込みルート用（復元・削除）

    スナップショットの復元は「過去の数量で現在を上書きする」操作で、
    承認済み案件に対して走れば提出済みの数字が丸ごと入れ替わる。
    """
    from src.db.models import Snapshot

    result = await db.execute(
        select(Project)
        .join(Snapshot, Snapshot.project_id == Project.id)
        .where(Snapshot.id == snapshot_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")
    return _reject_if_approved(project)


@_mark_guard
async def require_member_snapshot_project_editable(
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
):
    """AI エージェントの部材スナップショット（member_snapshots）用

    ⚠ 上の require_snapshot_project_editable とはテーブルが違う。
    こちらは AI 指示の実行前に1部材だけを退避する `member_snapshots` で、
    ORM モデルが無く ai_agent_api が CREATE TABLE IF NOT EXISTS で作る。
    そのためテーブル自体が未作成のことがあり、その場合は
    ルート本体と同じく「見つからない」(404) として扱う（500 にしない）。
    """
    from sqlalchemy import text

    if (await db.execute(
        text("SELECT to_regclass('public.member_snapshots')")
    )).scalar() is None:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

    row = (await db.execute(text("""
        SELECT p.id AS project_id, p.settings AS settings
        FROM member_snapshots ms
        JOIN projects p ON p.id = ms.project_id
        WHERE ms.id = :sid AND p.organization_id = :org
    """), {"sid": str(snapshot_id), "org": str(org_id)})).first()

    if row is None:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")
    if (row.settings or {}).get("status") == APPROVED_STATUS:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_APPROVED_DETAIL)
    return row.project_id


# 走査テストと本番コードで同じ集合を見るための正典。
# 新しい形（例: パスに drawing_id しか無いルート）を足したらここにも足す。
PROJECT_EDITABLE_GUARDS = (
    require_project_editable,
    require_floor_editable,
    require_member_editable,
    require_opening_editable,
    require_grid_editable,
    require_snapshot_project_editable,
    require_member_snapshot_project_editable,
)
