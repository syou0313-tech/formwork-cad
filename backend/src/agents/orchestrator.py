# 翔理論: オーケストレーター (AgentOrchestrator)
# 18エージェントを3パスで統括するコントローラー

import logging
from dataclasses import dataclass, field
from typing import Optional
from uuid import UUID

from src.agents.base_agent import AgentResult, DetectedMember

# Pass 1: 共通系
from src.agents.grid_agent import GridAgent
from src.agents.legend_agent import LegendAgent

# Pass 2: 部材系
from src.agents.column_agent import ColumnAgent
from src.agents.girder_agent import GirderAgent
from src.agents.beam_agent import BeamAgent
from src.agents.wall_agent import WallAgent
from src.agents.wall_opening_agent import WallOpeningAgent
from src.agents.slab_agent import SlabAgent
from src.agents.slab_opening_agent import SlabOpeningAgent
from src.agents.stair_agent import StairAgent
from src.agents.foundation_agent import FoundationAgent
from src.agents.foundation_beam_agent import FoundationBeamAgent
from src.agents.pit_agent import PitAgent
from src.agents.doma_agent import DomaAgent
from src.agents.parapet_agent import ParapetAgent
from src.agents.eave_agent import EaveAgent
from src.agents.handrail_wall_agent import HandrailWallAgent

# Pass 3: 監査系
from src.agents.audit_agent import AuditAgent

logger = logging.getLogger(__name__)


@dataclass
class AnalysisResult:
    """図面解析の最終結果"""
    project_id: Optional[UUID] = None
    floor_name: str = ""
    grids: dict = field(default_factory=dict)
    legend: dict = field(default_factory=dict)
    members: list[DetectedMember] = field(default_factory=list)
    audit_result: str = "PENDING"
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    total_processing_time_ms: float = 0.0
    total_token_usage: int = 0


class AgentOrchestrator:
    """
    翔理論: 18エージェント・オーケストレーター
    
    3パス方式で図面を解析し、全部材を検出する。
    
    Pass 1: 通り芯・凡例（共通基盤）
    Pass 2: 15部材エージェント（並列可能）
    Pass 3: 監査エージェント（最終チェック）
    """
    
    def __init__(self):
        """全エージェントを初期化"""
        # Pass 1: 共通系
        self.grid_agent = GridAgent()
        self.legend_agent = LegendAgent()
        
        # Pass 2: 部材系
        self.member_agents = [
            ColumnAgent(),
            GirderAgent(),
            BeamAgent(),
            WallAgent(),
            WallOpeningAgent(),
            SlabAgent(),
            SlabOpeningAgent(),
            StairAgent(),
            FoundationAgent(),
            FoundationBeamAgent(),
            PitAgent(),
            DomaAgent(),
            ParapetAgent(),
            EaveAgent(),
            HandrailWallAgent(),
        ]
        
        # Pass 3: 監査系
        self.audit_agent = AuditAgent()
        
        logger.info(f"Orchestrator initialized with {len(self.member_agents) + 3} agents")
    
    async def analyze_drawing(
        self, 
        image_path: str,
        floor_name: str = "1F",
        project_id: Optional[UUID] = None
    ) -> AnalysisResult:
        """
        翔理論: 3パス方式で図面を解析
        
        Args:
            image_path: 図面画像のパス
            floor_name: 階名（例: 1F, 2F）
            project_id: プロジェクトID
        
        Returns:
            AnalysisResult: 解析結果
        """
        import time
        start_time = time.time()
        
        result = AnalysisResult(
            project_id=project_id,
            floor_name=floor_name
        )
        
        try:
            # ========== Pass 1: 通り芯・凡例 ==========
            logger.info("=== Pass 1: 通り芯・凡例検出 ===")
            
            grid_result = await self.grid_agent.analyze_image(image_path)
            result.grids = self._extract_grids(grid_result)
            result.total_token_usage += grid_result.token_usage
            result.warnings.extend(grid_result.warnings)
            
            legend_result = await self.legend_agent.analyze_image(image_path)
            result.legend = self._extract_legend(legend_result)
            result.total_token_usage += legend_result.token_usage
            result.warnings.extend(legend_result.warnings)
            
            logger.info(f"Pass 1 完了: Grid={len(result.grids)}, Legend={len(result.legend)}")
            
            # ========== Pass 2: 部材検出 ==========
            logger.info("=== Pass 2: 部材検出 ===")
            
            context = {
                "grids": result.grids,
                "legend": result.legend,
                "wall_ids": [],
                "slab_ids": [],
            }
            
            for agent in self.member_agents:
                logger.info(f"  Running {agent.AGENT_NAME}...")
                agent_result = await agent.analyze_image(image_path, context)
                
                # 部材を追加
                result.members.extend(agent_result.members)
                result.total_token_usage += agent_result.token_usage
                result.warnings.extend(agent_result.warnings)
                result.errors.extend(agent_result.errors)
                
                # 親子関係用のID更新
                if agent.MEMBER_TYPE == "WAL":
                    context["wall_ids"] = [m.label for m in agent_result.members]
                elif agent.MEMBER_TYPE == "SLB":
                    context["slab_ids"] = [m.label for m in agent_result.members]
            
            logger.info(f"Pass 2 完了: {len(result.members)} 部材検出")
            
            # ========== Pass 3: 監査 ==========
            logger.info("=== Pass 3: 監査 ===")
            
            audit_context = {
                "detected_members": result.members,
                "grids": result.grids,
                "legend": result.legend,
            }
            
            audit_result = await self.audit_agent.analyze_image(image_path, audit_context)
            result.audit_result = self._evaluate_audit(audit_result)
            result.total_token_usage += audit_result.token_usage
            result.warnings.extend(audit_result.warnings)
            
            logger.info(f"Pass 3 完了: Audit={result.audit_result}")
            
        except Exception as e:
            logger.error(f"Analysis failed: {e}")
            result.errors.append(f"解析エラー: {str(e)}")
            result.audit_result = "ERROR"
        
        result.total_processing_time_ms = (time.time() - start_time) * 1000
        logger.info(f"解析完了: {result.total_processing_time_ms:.0f}ms, {result.total_token_usage} tokens")
        
        return result
    
    def _extract_grids(self, result: AgentResult) -> dict:
        """GridAgent の結果から通り芯情報を抽出"""
        # 実装はJSONパース結果に依存
        return {}
    
    def _extract_legend(self, result: AgentResult) -> dict:
        """LegendAgent の結果から凡例情報を抽出"""
        # 実装はJSONパース結果に依存
        return {}
    
    def _evaluate_audit(self, result: AgentResult) -> str:
        if result.errors:
            return "FAIL"
        elif len([w for w in result.warnings if "欠落" in w or "不一致" in w]) > 0:
            return "NEEDS_REVIEW"
        else:
            return "PASS"

# Global Instance
orchestrator = AgentOrchestrator()

