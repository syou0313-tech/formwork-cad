"""
ベーススキーマとカスタム型定義

プロジェクト全体で使用する共通のPydantic型とシリアライザーを定義
"""

from typing import Annotated
from pydantic import PlainSerializer


def serialize_bytes(value: bytes) -> str:
    """
    bytes型を安全な文字列表現に変換
    
    Args:
        value: バイト列
        
    Returns:
        "<bytes: {サイズ} bytes>" 形式の文字列
    """
    return f"<bytes: {len(value)} bytes>"


# bytes型が来たら自動でサイズ表記に変換するアノテーション
SafeBytes = Annotated[
    bytes,
    PlainSerializer(
        serialize_bytes,
        return_type=str,
        when_used='json'
    )
]


__all__ = ['SafeBytes', 'serialize_bytes']
