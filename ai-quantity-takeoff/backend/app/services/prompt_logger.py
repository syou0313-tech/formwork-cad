"""
プロンプト実行ログサービス

AIプロンプトの実行履歴を記録し、トレーサビリティを確保します。
"""

from datetime import datetime
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from uuid import UUID

from app.models.spatial import AIDecisionLog
from app.prompts import PromptType, get_prompt_registry


class PromptLogger:
    """プロンプト実行ログ"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.registry = get_prompt_registry()
    
    async def log_execution(
        self,
        project_id: str,
        prompt_type: PromptType,
        input_data: Dict[str, Any],
        output_data: Dict[str, Any],
        confidence: float,
        reasoning: str,
        execution_time_ms: Optional[float] = None,
        success: bool = True
    ) -> int:
        """プロンプト実行をログに記録
        
        Args:
            project_id: プロジェクトID
            prompt_type: プロンプトタイプ
            input_data: 入力データ
            output_data: 出力データ
            confidence: 信頼度（0.0-1.0）
            reasoning: 判定理由
            execution_time_ms: 実行時間（ミリ秒）
            success: 成功したかどうか
            
        Returns:
            ログID
        """
        # 最新のプロンプトバージョンを取得
        prompt_version_obj = self.registry.get_latest(prompt_type)
        prompt_version = prompt_version_obj.version if prompt_version_obj else "unknown"
        
        # ログを作成
        log = AIDecisionLog(
            project_id=UUID(project_id),
            agent_type=prompt_type.value,
            decision_type="detection",
            input_data=input_data,
            output_data=output_data,
            confidence=confidence,
            reasoning=reasoning,
            prompt_version=prompt_version,
            created_at=datetime.now()
        )
        
        self.db.add(log)
        await self.db.commit()
        await self.db.refresh(log)
        
        # メトリクスを更新
        if prompt_version_obj:
            prompt_version_obj.increment_execution(success=success)
            if execution_time_ms:
                # 平均実行時間を更新
                current_avg = prompt_version_obj.metrics.avg_execution_time_ms or 0
                current_count = prompt_version_obj.metrics.execution_count
                new_avg = (current_avg * (current_count - 1) + execution_time_ms) / current_count
                prompt_version_obj.metrics.avg_execution_time_ms = new_avg
        
        return log.id
    
    async def get_logs_by_project(
        self,
        project_id: str,
        prompt_type: Optional[PromptType] = None,
        limit: int = 100
    ) -> list:
        """プロジェクトのログを取得
        
        Args:
            project_id: プロジェクトID
            prompt_type: プロンプトタイプ（Noneの場合は全て）
            limit: 取得件数
            
        Returns:
            ログのリスト
        """
        stmt = select(AIDecisionLog).where(
            AIDecisionLog.project_id == UUID(project_id)
        )
        
        if prompt_type:
            stmt = stmt.where(AIDecisionLog.agent_type == prompt_type.value)
        
        stmt = stmt.order_by(AIDecisionLog.created_at.desc()).limit(limit)
        
        result = await self.db.execute(stmt)
        logs = result.scalars().all()
        
        return logs
    
    async def get_log_by_id(self, log_id: int) -> Optional[AIDecisionLog]:
        """ログIDからログを取得
        
        Args:
            log_id: ログID
            
        Returns:
            ログ、存在しない場合はNone
        """
        stmt = select(AIDecisionLog).where(AIDecisionLog.id == log_id)
        result = await self.db.execute(stmt)
        log = result.scalar_one_or_none()
        
        return log
    
    async def get_statistics(
        self,
        project_id: str,
        prompt_type: Optional[PromptType] = None
    ) -> Dict[str, Any]:
        """統計情報を取得
        
        Args:
            project_id: プロジェクトID
            prompt_type: プロンプトタイプ（Noneの場合は全て）
            
        Returns:
            統計情報
        """
        logs = await self.get_logs_by_project(
            project_id=project_id,
            prompt_type=prompt_type,
            limit=1000
        )
        
        if not logs:
            return {
                "total_count": 0,
                "avg_confidence": 0.0,
                "high_confidence_count": 0,
                "low_confidence_count": 0
            }
        
        total_count = len(logs)
        avg_confidence = sum(log.confidence for log in logs) / total_count
        high_confidence_count = sum(1 for log in logs if log.confidence >= 0.8)
        low_confidence_count = sum(1 for log in logs if log.confidence < 0.5)
        
        return {
            "total_count": total_count,
            "avg_confidence": avg_confidence,
            "high_confidence_count": high_confidence_count,
            "low_confidence_count": low_confidence_count,
            "high_confidence_ratio": high_confidence_count / total_count,
            "low_confidence_ratio": low_confidence_count / total_count
        }
