# 翔理論 v6.0: Synthesizer Agent
# 統合・整形エージェント

import logging
from typing import Any, Dict

from .state import AgentState

logger = logging.getLogger(__name__)

# Sho Theory v6.0: Prompt Injection
try:
    from ..prompts.synthesizer import SYSTEM_PROMPT_SYNTHESIZER as SYNTHESIZER_PROMPT
except ImportError:
    SYNTHESIZER_PROMPT = """
    ### Role: データ統合官 (Fallback)
    (Prompt loading failed. Check backend/src/prompts/synthesizer.py)
    """

class SynthesizerAgent:
    """
    統合・整形エージェント (Synthesizer)
    
    役割:
    Verifierによって確定された部材リスト(verified_members)を統合し、
    最終的なJSON成果物(detected_structure.json)を生成する。
    
    機能:
    1. JSONスキーマへのマッピング
    2. IDの採番と一意性保証
    3. メタデータ（スケール、グリッド情報など）の付与
    """

    def __init__(self, scale_mm_per_pixel: float = 35.0):
        self.scale = scale_mm_per_pixel

    def run(self, state: AgentState) -> Dict[str, Any]:
        """
        最終出力の生成
        """
        logger.info("Synthesizer: 最終出力を生成中...")

        verified_items = state["verified_members"]
        image_path = state["image_path"]

        # 最終出力用辞書 (セクション別)
        classified_output = {
            "columns": [], "girders": [], "beams": [], "walls": [], "slabs": [],
            "foundations": [], "foundation_beams": [], "stairs": [], "pits": [],
            "domas": [], "parapets": [], "handrail_walls": [], "eaves": [],
            "wall_openings": [], "slab_openings": [], "others": []
        }

        # ID管理用カウンタ
        counters = {"C": 1, "G": 1, "B": 1, "W": 1, "S": 1, "X": 1}

        # Type -> Section Mapping
        TYPE_TO_SECTION = {
            "COLUMN": "columns", "GIRDER": "girders", "BEAM": "beams",
            "WALL": "walls", "SLAB": "slabs", "FOUNDATION": "foundations",
            "FOUNDATION_BEAM": "foundation_beams", "STAIR": "stairs",
            "PIT": "pits", "DOMA": "domas", "PARAPET": "parapets",
            "HANDRAIL_WALL": "handrail_walls", "EAVE": "eaves",
            "OPENING": "wall_openings", "WALL_OPENING": "wall_openings", 
            "SLAB_OPENING": "slab_openings"
        }

        for item in verified_items:
            # タイプコードの決定
            m_type_raw = item["type"].upper()
            m_type = m_type_raw
            
            # Decide Label Prefix
            prefix = "X"
            if m_type == "COLUMN": prefix = "C"
            elif m_type == "WALL": prefix = "W"
            elif m_type == "BEAM": prefix = "B"
            elif m_type == "GIRDER": prefix = "G"
            elif m_type == "SLAB": prefix = "S"
            elif "OPENING" in m_type: prefix = "OP"

            # ラベル生成
            label = f"{prefix}{counters.get(prefix, 0)}"
            counters[prefix] = counters.get(prefix, 0) + 1

            # 座標変換 (Center/Size -> p1/p2)
            cx, cy = item["center"]
            w_mm, h_mm = item["size_mm"]
            w_px = w_mm / self.scale
            h_px = h_mm / self.scale

            x1 = cx - w_px / 2
            y1 = cy - h_px / 2
            x2 = cx + w_px / 2
            y2 = cy + h_px / 2

            # メンバーオブジェクト構築
            member_obj = {
                "id": str(item["id"]),
                "type": m_type.lower(), # Preservation of type
                "label": label, # Script uses 'label'
                "name": label,  # Also 'name'
                "center": [int(cx), int(cy)], # Script uses 'center' (pixel)
                "geometry": [[int(x1), int(y1)], [int(x2), int(y2)]], # Script supports geometry check
                "dimensions": {
                    "width": float(w_mm),
                    "depth": float(h_mm),
                    "height": 3000.0
                },
                "properties": {
                    "confidence": item.get("confidence", 0.0),
                    "note": item.get("note", "")
                }
            }
            
            # Add to correct section
            section = TYPE_TO_SECTION.get(m_type, "others")
            classified_output[section].append(member_obj)

        # 凡例情報の構築
        legend_data = {}
        for item in state.get("raw_extractions", []):
             if item.get("type") == "LEGEND_DATA":
                 legend_data = item.get("data", {})
                 break

        # グリッド情報の構築 (Executor -> raw_extractions AND Decomposer -> precise_grid_system)
        grids_data = {"X": [], "Y": []}
        
        # 翔理論 Phase 8: 精密グリッド優先
        precise_grids = state.get("precise_grid_system", {})
        if precise_grids:
            logger.info("Synthesizer: Decomposer(OpenCV)由来の精密グリッドを採用します。")
            if "scale" in precise_grids:
                self.scale = precise_grids["scale"] # スケールも上書き
            
            # X軸
            for line in precise_grids.get("x_lines", []):
                grids_data["X"].append({
                    "id": f"grid_x_{line['coordinate']}",
                    "label": line["label"],
                    "center": [int(line["coordinate"]), 0], # Yはダミー
                    "coordinate": line["coordinate"],
                    "confidence": 1.0 # OpenCV検出なので高信頼
                })
            # Y軸
            for line in precise_grids.get("y_lines", []):
                grids_data["Y"].append({
                    "id": f"grid_y_{line['coordinate']}",
                    "label": line["label"],
                    "center": [0, int(line["coordinate"])], # Xはダミー
                    "coordinate": line["coordinate"],
                    "confidence": 1.0
                })
        else:
            # Fallback (VLM Only)
            logger.warning("Synthesizer: 精密グリッドが見つかりません。VLMの検出結果(raw_extractions)を使用します。")
            raw_items = state.get("raw_extractions", [])
            for item in raw_items:
                if item.get("type") == "GRID":
                    axis = item.get("grid_axis", "X")
                    label = item.get("grid_label", "?")
                    coord = item.get("grid_coord", 0)
                    if axis in ["X", "Y"]:
                        grids_data[axis].append({
                            "id": str(item.get("id", "")),
                            "label": label,
                            "center": item.get("center", [0,0]), # Script needs center for coord calc
                            "coordinate": coord,
                            "confidence": item.get("confidence", 0.0)
                        })
        
        # Sort grids by coordinate
        grids_data["X"].sort(key=lambda x: x["coordinate"])
        grids_data["Y"].sort(key=lambda x: x["coordinate"])

        # 最終JSON構造 (Flatten classifier keys into root)
        final_output = {
            "metadata": {
                "image_path": image_path,
                "scale_mm_per_pixel": self.scale,
                "agent_version": "v6.0-4agents"
            },
            "grids": grids_data, 
            "legend": legend_data,
            "warnings": [f.message for f in state["validation_flags"]],
            **classified_output # Spread columns, walls, etc.
        }
        
        total_members = sum(len(v) for v in classified_output.values())
        logger.info(f"Synthesizer: 生成完了. Members: {total_members}")

        return {
            "final_output_json": final_output,
            "is_complete": True
        }
