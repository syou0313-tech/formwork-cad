"""
プロンプトバージョン管理システム

このモジュールは、AIプロンプトのバージョン管理とパフォーマンス追跡を提供します。

主要機能:
- プロンプトのバージョン管理
- パフォーマンスメトリクスの追跡
- プロンプトレジストリ
"""

from datetime import datetime
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum


class PromptType(str, Enum):
    """プロンプトタイプ"""
    DRAWING_CLASSIFICATION = "drawing_classification"
    COLUMN_DETECTION = "column_detection"
    BEAM_DETECTION = "beam_detection"
    WALL_DETECTION = "wall_detection"
    SLAB_DETECTION = "slab_detection"
    DIMENSION_EXTRACTION = "dimension_extraction"
    ANNOTATION_READING = "annotation_reading"


@dataclass
class PerformanceMetrics:
    """パフォーマンスメトリクス"""
    accuracy: Optional[float] = None  # 精度（0.0-1.0）
    precision: Optional[float] = None  # 適合率
    recall: Optional[float] = None  # 再現率
    f1_score: Optional[float] = None  # F1スコア
    avg_confidence: Optional[float] = None  # 平均信頼度
    execution_count: int = 0  # 実行回数
    success_count: int = 0  # 成功回数
    failure_count: int = 0  # 失敗回数
    avg_execution_time_ms: Optional[float] = None  # 平均実行時間（ms）
    
    def update(self, **kwargs):
        """メトリクスを更新"""
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    def to_dict(self) -> Dict[str, Any]:
        """辞書形式に変換"""
        return {
            "accuracy": self.accuracy,
            "precision": self.precision,
            "recall": self.recall,
            "f1_score": self.f1_score,
            "avg_confidence": self.avg_confidence,
            "execution_count": self.execution_count,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "avg_execution_time_ms": self.avg_execution_time_ms
        }


@dataclass
class PromptVersion:
    """プロンプトバージョン"""
    version: str
    prompt: str
    created_at: datetime
    description: str = ""
    author: str = "system"
    is_active: bool = True
    metrics: PerformanceMetrics = field(default_factory=PerformanceMetrics)
    
    def add_metric(self, metric_name: str, value: float):
        """メトリクスを追加"""
        self.metrics.update(**{metric_name: value})
    
    def increment_execution(self, success: bool = True):
        """実行回数をインクリメント"""
        self.metrics.execution_count += 1
        if success:
            self.metrics.success_count += 1
        else:
            self.metrics.failure_count += 1
    
    def to_dict(self) -> Dict[str, Any]:
        """辞書形式に変換"""
        return {
            "version": self.version,
            "prompt": self.prompt,
            "created_at": self.created_at.isoformat(),
            "description": self.description,
            "author": self.author,
            "is_active": self.is_active,
            "metrics": self.metrics.to_dict()
        }


class PromptRegistry:
    """プロンプトレジストリ
    
    すべてのプロンプトを管理し、バージョン管理とパフォーマンス追跡を提供します。
    """
    
    def __init__(self):
        self.prompts: Dict[PromptType, List[PromptVersion]] = {}
        self._initialize_default_prompts()
    
    def _initialize_default_prompts(self):
        """デフォルトプロンプトを初期化"""
        # 各プロンプトタイプの空リストを作成
        for prompt_type in PromptType:
            self.prompts[prompt_type] = []
    
    def register(
        self,
        prompt_type: PromptType,
        version: str,
        prompt: str,
        description: str = "",
        author: str = "system"
    ) -> PromptVersion:
        """プロンプトを登録
        
        Args:
            prompt_type: プロンプトタイプ
            version: バージョン番号（例: "1.0.0"）
            prompt: プロンプト文字列
            description: 説明
            author: 作成者
            
        Returns:
            登録されたPromptVersion
        """
        # 既存のバージョンをチェック
        existing_versions = self.prompts.get(prompt_type, [])
        for pv in existing_versions:
            if pv.version == version:
                raise ValueError(
                    f"Version {version} already exists for {prompt_type}"
                )
        
        # 新しいバージョンを作成
        pv = PromptVersion(
            version=version,
            prompt=prompt,
            created_at=datetime.now(),
            description=description,
            author=author,
            is_active=True
        )
        
        # 既存のアクティブバージョンを非アクティブ化
        for existing_pv in existing_versions:
            existing_pv.is_active = False
        
        # 登録
        if prompt_type not in self.prompts:
            self.prompts[prompt_type] = []
        self.prompts[prompt_type].append(pv)
        
        return pv
    
    def get_latest(self, prompt_type: PromptType) -> Optional[PromptVersion]:
        """最新のプロンプトを取得
        
        Args:
            prompt_type: プロンプトタイプ
            
        Returns:
            最新のPromptVersion、存在しない場合はNone
        """
        versions = self.prompts.get(prompt_type, [])
        if not versions:
            return None
        
        # アクティブなバージョンを優先
        active_versions = [pv for pv in versions if pv.is_active]
        if active_versions:
            return active_versions[-1]
        
        # アクティブなバージョンがない場合は最新を返す
        return versions[-1]
    
    def get_version(
        self,
        prompt_type: PromptType,
        version: str
    ) -> Optional[PromptVersion]:
        """特定バージョンのプロンプトを取得
        
        Args:
            prompt_type: プロンプトタイプ
            version: バージョン番号
            
        Returns:
            指定されたPromptVersion、存在しない場合はNone
        """
        versions = self.prompts.get(prompt_type, [])
        for pv in versions:
            if pv.version == version:
                return pv
        return None
    
    def get_all_versions(
        self,
        prompt_type: PromptType
    ) -> List[PromptVersion]:
        """すべてのバージョンを取得
        
        Args:
            prompt_type: プロンプトタイプ
            
        Returns:
            PromptVersionのリスト
        """
        return self.prompts.get(prompt_type, [])
    
    def set_active(
        self,
        prompt_type: PromptType,
        version: str
    ) -> bool:
        """特定バージョンをアクティブに設定
        
        Args:
            prompt_type: プロンプトタイプ
            version: バージョン番号
            
        Returns:
            成功した場合True
        """
        versions = self.prompts.get(prompt_type, [])
        
        # すべてを非アクティブ化
        for pv in versions:
            pv.is_active = False
        
        # 指定されたバージョンをアクティブ化
        for pv in versions:
            if pv.version == version:
                pv.is_active = True
                return True
        
        return False
    
    def get_metrics(
        self,
        prompt_type: PromptType,
        version: Optional[str] = None
    ) -> Optional[PerformanceMetrics]:
        """メトリクスを取得
        
        Args:
            prompt_type: プロンプトタイプ
            version: バージョン番号（Noneの場合は最新）
            
        Returns:
            PerformanceMetrics、存在しない場合はNone
        """
        if version:
            pv = self.get_version(prompt_type, version)
        else:
            pv = self.get_latest(prompt_type)
        
        return pv.metrics if pv else None
    
    def to_dict(self) -> Dict[str, Any]:
        """辞書形式に変換"""
        result = {}
        for prompt_type, versions in self.prompts.items():
            result[prompt_type.value] = [pv.to_dict() for pv in versions]
        return result


# グローバルレジストリインスタンス
_global_registry: Optional[PromptRegistry] = None


def get_prompt_registry() -> PromptRegistry:
    """グローバルプロンプトレジストリを取得
    
    Returns:
        PromptRegistryインスタンス
    """
    global _global_registry
    if _global_registry is None:
        _global_registry = PromptRegistry()
    return _global_registry
