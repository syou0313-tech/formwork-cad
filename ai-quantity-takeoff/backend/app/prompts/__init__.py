"""
プロンプト管理パッケージ

AIプロンプトのバージョン管理とパフォーマンス追跡を提供します。
"""

from .prompt_versions import (
    PromptType,
    PromptVersion,
    PromptRegistry,
    PerformanceMetrics,
    get_prompt_registry
)

# プロンプトを自動登録
from . import drawing_classification
from . import member_detection

__all__ = [
    "PromptType",
    "PromptVersion",
    "PromptRegistry",
    "PerformanceMetrics",
    "get_prompt_registry"
]
