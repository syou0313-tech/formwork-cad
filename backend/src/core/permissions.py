"""
RBAC権限管理
ロールベースアクセス制御
"""
from enum import Enum

from fastapi import HTTPException, status


class Role(str, Enum):
    """ユーザーロール"""
    OWNER = "owner"      # 組織オーナー：全権限
    ADMIN = "admin"      # 管理者：プロジェクト全操作 + 招待
    MEMBER = "member"    # メンバー：プロジェクト作成・編集
    VIEWER = "viewer"    # 閲覧者：閲覧のみ


# ロール階層（上位ロールは下位ロールの権限を含む）
ROLE_HIERARCHY = {
    Role.OWNER: 4,
    Role.ADMIN: 3,
    Role.MEMBER: 2,
    Role.VIEWER: 1,
}


def has_permission(user_role: str, required_role: Role) -> bool:
    """ユーザーが必要なロール以上の権限を持っているか"""
    try:
        # DBに保存されているroleが大文字の場合も対応
        user_role_enum = Role(user_role.lower())
        return ROLE_HIERARCHY.get(user_role_enum, 0) >= ROLE_HIERARCHY.get(required_role, 0)
    except ValueError:
        return False


def can_assign_role(actor_role: str, target_role: str | Role) -> bool:
    """招待で与えてよい役割か（作成者の役割まで。所有者を与えられるのは所有者だけ）"""
    try:
        target = target_role if isinstance(target_role, Role) else Role(str(target_role).lower())
    except ValueError:
        return False
    return has_permission(actor_role or "", target)


class Permission:
    """権限定義"""

    # 組織管理
    MANAGE_ORGANIZATION = (Role.OWNER,)
    INVITE_USERS = (Role.OWNER, Role.ADMIN)
    MANAGE_USERS = (Role.OWNER,)

    # プロジェクト
    CREATE_PROJECT = (Role.OWNER, Role.ADMIN, Role.MEMBER)
    EDIT_PROJECT = (Role.OWNER, Role.ADMIN, Role.MEMBER)
    DELETE_PROJECT = (Role.OWNER, Role.ADMIN)  # MEMBERは自分のみ（別途チェック）
    VIEW_PROJECT = (Role.OWNER, Role.ADMIN, Role.MEMBER, Role.VIEWER)

    # 積算
    RUN_CALCULATION = (Role.OWNER, Role.ADMIN, Role.MEMBER)
    EXPORT_DATA = (Role.OWNER, Role.ADMIN, Role.MEMBER, Role.VIEWER)


def require_permission(allowed_roles: tuple[Role, ...]):
    """FastAPI Dependencyとして使用する権限チェック関数を返す

    Usage:
        @router.post("/invitations")
        async def create_invitation(
            current_user: User = Depends(require_permission(Permission.INVITE_USERS))
        ):
            ...
    """

    async def permission_checker(current_user=None):
        # current_user は Depends(get_current_user) から取得
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="認証が必要です"
            )

        user_role = current_user.role
        if not any(has_permission(user_role, role) for role in allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="この操作を行う権限がありません"
            )

        return current_user

    return permission_checker
