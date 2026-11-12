"""見張り: ソフトが正解を見ずに、読めていない・足りない所を見つけ、不足の量の幅と質問を付けて示す（計画の追記 9）。

見張りは数量の列を書き換えない（答えの棚の速い流し方の対象）。保存するのは人の答えだけ。
"""
from .core import (
    DEFAULT_THRESHOLDS,
    SETTING_ANSWERS,
    THRESHOLD_BOUNDS,
    THRESHOLD_PREFIX,
    WATCH_VERSION,
    Option,
    Suspicion,
    summarize,
    thresholds_from,
)
from .floor_coverage import floor_coverage

__all__ = [
    "DEFAULT_THRESHOLDS", "SETTING_ANSWERS", "THRESHOLD_BOUNDS", "THRESHOLD_PREFIX", "WATCH_VERSION",
    "Option", "Suspicion", "floor_coverage", "summarize", "thresholds_from",
]
