# 翔理論 v6.0: LangGraph Orchestrator
# 4エージェント統合オーケストレーター

import logging
from typing import Any, Dict

from .decomposer_agent import DecomposerAgent
from .executor_agent import ExecutorAgent
from .state import AgentState
from .synthesizer_agent import SynthesizerAgent
from .verifier_agent import VerifierAgent

logger = logging.getLogger(__name__)

class LangGraphOrchestrator:
    """
    LangGraph Orchestrator (Lite版)
    
    4エージェント(Decomposer, Executor, Verifier, Synthesizer)の
    状態遷移と実行フローを管理する。
    
    フロー:
    [Start] -> Decomposer -> (Task Generation)
                 |
        [Loop] -> Executor (Task Execution)
                 | (until/finish)
        Verifier (Validation & Inference)
                 |
        Synthesizer (Reporting) -> [End]
    """

    def __init__(self, scale_mm_per_pixel: float = 35.0):
        self.decomposer = DecomposerAgent()
        self.executor = ExecutorAgent(scale_mm_per_pixel=scale_mm_per_pixel)
        self.verifier = VerifierAgent(scale_mm_per_pixel=scale_mm_per_pixel)
        self.synthesizer = SynthesizerAgent(scale_mm_per_pixel=scale_mm_per_pixel)

    async def run_workflow(self, image_path: str) -> Dict[str, Any]:
        """
        ワークフローの実行 (翔理論 v6.0 Gap B: リトライループ対応)
        """
        MAX_RETRIES = 3

        # 1. 状態初期化
        state: AgentState = {
            "image_path": image_path,
            "project_id": "temp_project",
            "execution_plan": [],
            "current_step_index": 0,
            "raw_extractions": [],
            "verified_members": [],
            "validation_flags": [],
            "rejected_items": [],
            "correction_instructions": {},
            "final_output_json": {},
            "retry_count": 0,
            "max_retries": MAX_RETRIES,
            "error_log": [],
            "is_complete": False,
            "precise_grid_system": {}
        }

        logger.info("[Orchestrator] Workflow Started.")

        try:
            # --- Node 1: Decomposer ---
            logger.info(">>> Node: Decomposer")
            state_update = self.decomposer.run(state)
            self._update_state(state, state_update)

            if "error_log" in state_update and state_update["error_log"]:
                logger.error("Decomposer failed.")
                return state["final_output_json"]

            # --- Node 2: Executor Loop ---
            logger.info(f">>> Node: Executor (Plan Size: {len(state['execution_plan'])})")

            while state["current_step_index"] < len(state["execution_plan"]):
                step_update = await self.executor.run_step(state)

                if "raw_extractions" in step_update:
                    state["raw_extractions"].extend(step_update["raw_extractions"])
                    del step_update["raw_extractions"]

                self._update_state(state, step_update)

            # --- Node 3: Verifier (with Retry Loop) ---
            while state["retry_count"] < MAX_RETRIES:
                logger.info(f">>> Node: Verifier (Attempt {state['retry_count'] + 1})")
                verify_update = await self.verifier.run(state)
                self._update_state(state, verify_update)

                rejected = state.get("rejected_items", [])
                if not rejected:
                    logger.info("[Orchestrator] All items verified. No retries needed.")
                    break

                logger.warning(
                    f"[Orchestrator] {len(rejected)} items rejected. "
                    f"Retry {state['retry_count'] + 1}/{MAX_RETRIES}..."
                )

                # リトライ: rejected_items を raw_extractions に戻し、再検証
                # Note: 本来は Executor を再実行すべきだが、現状は検証のみ再実行
                state["retry_count"] += 1
                # rejected items はそのまま保持（次の検証で再評価される）

            if state["retry_count"] >= MAX_RETRIES and state.get("rejected_items"):
                logger.warning(
                    f"[Orchestrator] Max retries reached. "
                    f"{len(state['rejected_items'])} items remain rejected."
                )

            # --- Node 4: Synthesizer ---
            logger.info(">>> Node: Synthesizer")
            synth_update = self.synthesizer.run(state)
            self._update_state(state, synth_update)

            logger.info("[Orchestrator] Workflow Completed Successfully.")

        except Exception as e:
            logger.error(f"[Orchestrator] Critical Error: {e}", exc_info=True)
            state["error_log"].append(str(e))

        return state["final_output_json"]

    def _update_state(self, state: AgentState, updates: Dict[str, Any]):
        """状態辞書の更新"""
        for k, v in updates.items():
            state[k] = v
