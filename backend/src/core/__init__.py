"""認証の公開名は必要な時だけ読む。暗号の保守道具はアプリ設定を読まない。"""
from importlib import import_module

__all__ = [
    "verify_password",
    "get_password_hash",
    "create_access_token",
    "create_refresh_token",
    "verify_token",
    "generate_invitation_token",
    "Role",
    "Permission",
    "has_permission",
    "require_permission",
]


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(name)
    module = "permissions" if name in {"Role", "Permission", "has_permission", "require_permission"} else "security"
    return getattr(import_module(f"src.core.{module}"), name)
