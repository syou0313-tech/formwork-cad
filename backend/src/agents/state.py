# 翔理論 v6.0: Agent State Schema
# 4エージェントアーキテクチャにおける共有状態定義

import operator
from dataclasses import dataclass
from typing import Annotated, Any, Dict, List, TypedDict

# 既存ツールからの型定義をインポート（必要に応じて）
# from .grid_scout import GridSystem

@dataclass
class ValidationFlag:
    """検証フラグ"""
    target_id: str
    issue_type: str  # "HALLUCINATION", "MISSING_DATA", "CONSISTENCY_ERROR"
    message: str
    severity: str    # "CRITICAL", "WARNING"

class ExecutionPlanItem(TypedDict):
    """実行計画の各ステップ"""
    step_id: int
    task_type: str       # "GRID_DETECTION", "COLUMN_EXTRACTION", "BEAM_EXTRACTION", etc.
    target_area: Dict    # { "x": ..., "y": ..., "w": ..., "h": ... } aka ROI
    context_files: List[str] # 参照すべきファイルパス
    instruction: str     # 具体的な指示

class AgentState(TypedDict):
    """
    エージェント共有状態 (Context Hygieneを維持するための構造化データ)
    """
    # --- 入力情報 ---
    image_path: str
    project_id: str

    # --- Decomposerの出力 ---
    execution_plan: List[ExecutionPlanItem]
    current_step_index: int
    # 翔理論 Phase 8: GridScout (OpenCV) の精密座標データを保持
    precise_grid_system: Dict[str, Any]

    # --- Executorの出力 (Map-Reduce的に追記される) ---
    # operator.add により、各ステップの結果がリストに追加されていく
    raw_extractions: Annotated[List[Dict[str, Any]], operator.add]

    # --- Verifierの出力 ---
    # 検証済みで確定した部材リスト
    verified_members: Annotated[List[Dict[str, Any]], operator.add]
    # 発生した検証エラー/フラグ
    validation_flags: Annotated[List[ValidationFlag], operator.add]
    # 翔理論 v6.0 Gap B: リトライループ用
    rejected_items: List[Dict[str, Any]]  # Verifier が Reject した項目
    correction_instructions: Dict[str, str]  # item_id → 修正指示

    # --- Synthesizerの出力 ---
    final_output_json: Dict[str, Any]

    # --- 制御用メタデータ ---
    retry_count: int
    max_retries: int  # リトライ上限 (デフォルト: 3)
    error_log: Annotated[List[str], operator.add]
    is_complete: bool
