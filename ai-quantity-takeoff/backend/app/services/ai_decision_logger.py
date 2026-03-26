"""
AI意思決定ロガー

すべてのAI判断を記録し、追跡可能にする
"""

import json
import uuid
from datetime import datetime
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

class AIDecisionLogger:
    """
    AI意思決定ロガー
    
    すべてのAI判断を`ai_decision_log`テーブルに記録
    """
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def log_decision(
        self,
        project_id: str,
        agent_type: str,  # scanner, logic, validator
        decision_type: str,  # page_classification, member_detection, dimension_extraction, etc.
        input_data: Dict[str, Any],
        output_data: Dict[str, Any],
        prompt_version: str = "1.0.0",
        confidence: Optional[float] = None,
        reasoning: Optional[str] = None
    ) -> str:
        """
        AI判断を記録
        
        Args:
            project_id: プロジェクトID
            agent_type: エージェントタイプ（scanner/logic/validator）
            decision_type: 判断タイプ（page_classification等）
            input_data: 入力データ
            output_data: 出力データ
            prompt_version: プロンプトバージョン
            confidence: 信頼度（0.0-1.0）
            reasoning: 判断理由
            
        Returns:
            decision_id: 判断ID
        """
        decision_id = str(uuid.uuid4())
        
        query = text("""
            INSERT INTO ai_decision_log (
                id, project_id, agent_type, decision_type,
                input_data, output_data, prompt_version,
                confidence, reasoning, created_at
            ) VALUES (
                :id, :project_id, :agent_type, :decision_type,
                :input_data, :output_data, :prompt_version,
                :confidence, :reasoning, NOW()
            )
        """)
        
        await self.db.execute(query, {
            "id": decision_id,
            "project_id": project_id,
            "agent_type": agent_type,
            "decision_type": decision_type,
            "input_data": json.dumps(input_data),
            "output_data": json.dumps(output_data),
            "prompt_version": prompt_version,
            "confidence": confidence,
            "reasoning": reasoning
        })
        
        await self.db.commit()
        
        print(f"📝 [AI DECISION LOG] {agent_type}/{decision_type} → {decision_id}")
        
        return decision_id
    
    async def get_decisions(
        self,
        project_id: str,
        agent_type: Optional[str] = None,
        decision_type: Optional[str] = None
    ) -> list:
        """
        AI判断履歴を取得
        
        Args:
            project_id: プロジェクトID
            agent_type: エージェントタイプでフィルタ（任意）
            decision_type: 判断タイプでフィルタ（任意）
            
        Returns:
            判断履歴のリスト
        """
        conditions = ["project_id = :project_id"]
        params = {"project_id": project_id}
        
        if agent_type:
            conditions.append("agent_type = :agent_type")
            params["agent_type"] = agent_type
        
        if decision_type:
            conditions.append("decision_type = :decision_type")
            params["decision_type"] = decision_type
        
        where_clause = " AND ".join(conditions)
        
        query = text(f"""
            SELECT 
                id, agent_type, decision_type,
                input_data, output_data, prompt_version,
                confidence, reasoning, created_at
            FROM ai_decision_log
            WHERE {where_clause}
            ORDER BY created_at DESC
        """)
        
        result = await self.db.execute(query, params)
        rows = result.fetchall()
        
        return [
            {
                "id": str(row[0]),
                "agent_type": row[1],
                "decision_type": row[2],
                "input_data": row[3],
                "output_data": row[4],
                "prompt_version": row[5],
                "confidence": row[6],
                "reasoning": row[7],
                "created_at": row[8].isoformat() if row[8] else None
            }
            for row in rows
        ]
    
    async def get_decision_summary(self, project_id: str) -> Dict[str, Any]:
        """
        AI判断のサマリーを取得
        
        Args:
            project_id: プロジェクトID
            
        Returns:
            サマリー情報
        """
        query = text("""
            SELECT 
                agent_type,
                decision_type,
                COUNT(*) as count,
                AVG(confidence) as avg_confidence
            FROM ai_decision_log
            WHERE project_id = :project_id
            GROUP BY agent_type, decision_type
            ORDER BY agent_type, decision_type
        """)
        
        result = await self.db.execute(query, {"project_id": project_id})
        rows = result.fetchall()
        
        summary = {}
        for row in rows:
            agent_type = row[0]
            if agent_type not in summary:
                summary[agent_type] = {}
            
            summary[agent_type][row[1]] = {
                "count": row[2],
                "avg_confidence": float(row[3]) if row[3] else None
            }
        
        return summary
