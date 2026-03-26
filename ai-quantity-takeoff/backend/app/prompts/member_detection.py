"""
部材検出プロンプト

構造図から柱、梁、壁、スラブを検出するためのプロンプトとFew-shot Examples
"""

from typing import Dict, List, Any
from app.prompts import PromptType, get_prompt_registry


# ========================================
# 柱検出プロンプト
# ========================================

COLUMN_DETECTION_PROMPT_V1_0_0 = """
あなたはプロの型枠積算士です。
構造図から柱を検出してください。

【検出手順】
1. 通り芯（グリッド線）を確認
2. 柱の位置を特定（通り芯の交点付近）
3. 柱の符号を読み取る（C1, C2など）
4. 柱の寸法を読み取る（幅×奥行、単位：mm）
5. 階数を確認（1F, 2F, 3Fなど）

【出力形式】
JSON形式で以下のように出力してください：
{
  "columns": [
    {
      "symbol": "C1",
      "width_mm": 500,
      "depth_mm": 500,
      "height_mm": 3000,
      "position": {
        "grid_x": "X1",
        "grid_y": "Y2"
      },
      "floor": "1F",
      "confidence": 0.95,
      "reasoning": "検出理由"
    }
  ],
  "total_count": 5,
  "detection_confidence": 0.92
}

【重要な注意事項】
- 寸法が読み取れない場合は null を設定し、confidence を低く設定
- 位置が不明な場合も confidence を低く設定
- 同じ符号の柱が複数ある場合は、それぞれ個別に検出
- 階高は図面に明記されていない場合、標準値（3000mm）を使用
- reasoning には具体的な根拠を記載
"""

COLUMN_DETECTION_EXAMPLES: List[Dict[str, Any]] = [
    {
        "description": "明確な柱の例",
        "input": {
            "image_description": "通り芯X1-Y1の交点に柱符号C1が明記され、寸法500×500が記載されている。階数は1Fと明記。"
        },
        "output": {
            "columns": [
                {
                    "symbol": "C1",
                    "width_mm": 500,
                    "depth_mm": 500,
                    "height_mm": 3000,
                    "position": {"grid_x": "X1", "grid_y": "Y1"},
                    "floor": "1F",
                    "confidence": 0.95,
                    "reasoning": "通り芯X1-Y1の交点に柱符号C1が明記され、寸法500×500が記載されているため"
                }
            ],
            "total_count": 1,
            "detection_confidence": 0.95
        }
    },
    {
        "description": "複数の柱",
        "input": {
            "image_description": "C1(500×500)がX1-Y1、X1-Y2、X1-Y3の3箇所に配置。C2(600×600)がX2-Y1に配置。"
        },
        "output": {
            "columns": [
                {
                    "symbol": "C1",
                    "width_mm": 500,
                    "depth_mm": 500,
                    "height_mm": 3000,
                    "position": {"grid_x": "X1", "grid_y": "Y1"},
                    "floor": "1F",
                    "confidence": 0.95,
                    "reasoning": "C1(500×500)がX1-Y1に明記"
                },
                {
                    "symbol": "C1",
                    "width_mm": 500,
                    "depth_mm": 500,
                    "height_mm": 3000,
                    "position": {"grid_x": "X1", "grid_y": "Y2"},
                    "floor": "1F",
                    "confidence": 0.95,
                    "reasoning": "C1(500×500)がX1-Y2に明記"
                },
                {
                    "symbol": "C1",
                    "width_mm": 500,
                    "depth_mm": 500,
                    "height_mm": 3000,
                    "position": {"grid_x": "X1", "grid_y": "Y3"},
                    "floor": "1F",
                    "confidence": 0.95,
                    "reasoning": "C1(500×500)がX1-Y3に明記"
                },
                {
                    "symbol": "C2",
                    "width_mm": 600,
                    "depth_mm": 600,
                    "height_mm": 3000,
                    "position": {"grid_x": "X2", "grid_y": "Y1"},
                    "floor": "1F",
                    "confidence": 0.95,
                    "reasoning": "C2(600×600)がX2-Y1に明記"
                }
            ],
            "total_count": 4,
            "detection_confidence": 0.95
        }
    }
]


# ========================================
# 梁検出プロンプト
# ========================================

BEAM_DETECTION_PROMPT_V1_0_0 = """
あなたはプロの型枠積算士です。
構造図から梁を検出してください。

【検出手順】
1. 通り芯（グリッド線）を確認
2. 梁の位置を特定（通り芯に沿って配置）
3. 梁の符号を読み取る（G1, B1など）
4. 梁の寸法を読み取る（幅×高さ、単位：mm）
5. 梁の長さを計算（始点と終点の距離）
6. 階数を確認（1F, 2F, 3Fなど）

【出力形式】
JSON形式で以下のように出力してください：
{
  "beams": [
    {
      "symbol": "G1",
      "width_mm": 300,
      "height_mm": 600,
      "length_mm": 6000,
      "start_position": {
        "grid_x": "X1",
        "grid_y": "Y1"
      },
      "end_position": {
        "grid_x": "X2",
        "grid_y": "Y1"
      },
      "floor": "1F",
      "confidence": 0.93,
      "reasoning": "検出理由"
    }
  ],
  "total_count": 8,
  "detection_confidence": 0.90
}

【重要な注意事項】
- 寸法が読み取れない場合は null を設定し、confidence を低く設定
- 長さは通り芯間の距離から計算（図面に明記されていない場合）
- 同じ符号の梁が複数ある場合は、それぞれ個別に検出
- reasoning には具体的な根拠を記載
"""

BEAM_DETECTION_EXAMPLES: List[Dict[str, Any]] = [
    {
        "description": "明確な梁の例",
        "input": {
            "image_description": "通り芯X1-X2間のY1上に梁符号G1が明記され、寸法300×600が記載されている。長さは6000mm。"
        },
        "output": {
            "beams": [
                {
                    "symbol": "G1",
                    "width_mm": 300,
                    "height_mm": 600,
                    "length_mm": 6000,
                    "start_position": {"grid_x": "X1", "grid_y": "Y1"},
                    "end_position": {"grid_x": "X2", "grid_y": "Y1"},
                    "floor": "1F",
                    "confidence": 0.93,
                    "reasoning": "通り芯X1-X2間のY1上に梁符号G1が明記され、寸法300×600、長さ6000mmが記載されているため"
                }
            ],
            "total_count": 1,
            "detection_confidence": 0.93
        }
    }
]


# ========================================
# 壁検出プロンプト
# ========================================

WALL_DETECTION_PROMPT_V1_0_0 = """
あなたはプロの型枠積算士です。
構造図から壁を検出してください。

【検出手順】
1. 壁の位置を特定（通常は外周部や耐力壁）
2. 壁の符号を読み取る（W1, W2など）
3. 壁の厚さを読み取る（単位：mm）
4. 壁の高さを読み取る（単位：mm）
5. 壁の長さを計算（始点と終点の距離）
6. 階数を確認（1F, 2F, 3Fなど）

【出力形式】
JSON形式で以下のように出力してください：
{
  "walls": [
    {
      "symbol": "W1",
      "thickness_mm": 150,
      "height_mm": 3000,
      "length_mm": 8000,
      "start_position": {
        "grid_x": "X1",
        "grid_y": "Y1"
      },
      "end_position": {
        "grid_x": "X1",
        "grid_y": "Y3"
      },
      "floor": "1F",
      "confidence": 0.91,
      "reasoning": "検出理由"
    }
  ],
  "total_count": 6,
  "detection_confidence": 0.88
}

【重要な注意事項】
- 厚さが読み取れない場合は標準値（150mm）を使用
- 高さは階高と同じ（図面に明記されていない場合）
- 長さは始点と終点の距離から計算
- reasoning には具体的な根拠を記載
"""

WALL_DETECTION_EXAMPLES: List[Dict[str, Any]] = [
    {
        "description": "明確な壁の例",
        "input": {
            "image_description": "X1通り上のY1-Y3間に壁符号W1が明記され、厚さ150mm、高さ3000mmが記載されている。"
        },
        "output": {
            "walls": [
                {
                    "symbol": "W1",
                    "thickness_mm": 150,
                    "height_mm": 3000,
                    "length_mm": 8000,
                    "start_position": {"grid_x": "X1", "grid_y": "Y1"},
                    "end_position": {"grid_x": "X1", "grid_y": "Y3"},
                    "floor": "1F",
                    "confidence": 0.91,
                    "reasoning": "X1通り上のY1-Y3間に壁符号W1が明記され、厚さ150mm、高さ3000mmが記載されているため"
                }
            ],
            "total_count": 1,
            "detection_confidence": 0.91
        }
    }
]


# ========================================
# スラブ検出プロンプト
# ========================================

SLAB_DETECTION_PROMPT_V1_0_0 = """
あなたはプロの型枠積算士です。
構造図からスラブ（床）を検出してください。

【検出手順】
1. スラブの範囲を特定（通常は通り芯で囲まれた領域）
2. スラブの符号を読み取る（S1, S2など）
3. スラブの厚さを読み取る（単位：mm）
4. スラブの範囲を特定（始点と終点の通り芯）
5. 階数を確認（1F, 2F, 3Fなど）

【出力形式】
JSON形式で以下のように出力してください：
{
  "slabs": [
    {
      "symbol": "S1",
      "thickness_mm": 150,
      "area_range": {
        "grid_x_from": "X1",
        "grid_x_to": "X3",
        "grid_y_from": "Y1",
        "grid_y_to": "Y3"
      },
      "floor": "1F",
      "confidence": 0.89,
      "reasoning": "検出理由"
    }
  ],
  "total_count": 3,
  "detection_confidence": 0.87
}

【重要な注意事項】
- 厚さが読み取れない場合は標準値（150mm）を使用
- 範囲は通り芯で指定
- 開口部（階段、エレベーターなど）は別途検出
- reasoning には具体的な根拠を記載
"""

SLAB_DETECTION_EXAMPLES: List[Dict[str, Any]] = [
    {
        "description": "明確なスラブの例",
        "input": {
            "image_description": "X1-X3、Y1-Y3の範囲にスラブ符号S1が明記され、厚さ150mmが記載されている。"
        },
        "output": {
            "slabs": [
                {
                    "symbol": "S1",
                    "thickness_mm": 150,
                    "area_range": {
                        "grid_x_from": "X1",
                        "grid_x_to": "X3",
                        "grid_y_from": "Y1",
                        "grid_y_to": "Y3"
                    },
                    "floor": "1F",
                    "confidence": 0.89,
                    "reasoning": "X1-X3、Y1-Y3の範囲にスラブ符号S1が明記され、厚さ150mmが記載されているため"
                }
            ],
            "total_count": 1,
            "detection_confidence": 0.89
        }
    }
]


def register_member_detection_prompts():
    """部材検出プロンプトを登録"""
    registry = get_prompt_registry()
    
    # 柱検出プロンプト
    registry.register(
        prompt_type=PromptType.COLUMN_DETECTION,
        version="1.0.0",
        prompt=COLUMN_DETECTION_PROMPT_V1_0_0,
        description="柱検出プロンプト。通り芯、符号、寸法を検出。",
        author="system"
    )
    
    # 梁検出プロンプト
    registry.register(
        prompt_type=PromptType.BEAM_DETECTION,
        version="1.0.0",
        prompt=BEAM_DETECTION_PROMPT_V1_0_0,
        description="梁検出プロンプト。通り芯、符号、寸法、長さを検出。",
        author="system"
    )
    
    # 壁検出プロンプト
    registry.register(
        prompt_type=PromptType.WALL_DETECTION,
        version="1.0.0",
        prompt=WALL_DETECTION_PROMPT_V1_0_0,
        description="壁検出プロンプト。符号、厚さ、高さ、長さを検出。",
        author="system"
    )
    
    # スラブ検出プロンプト
    registry.register(
        prompt_type=PromptType.SLAB_DETECTION,
        version="1.0.0",
        prompt=SLAB_DETECTION_PROMPT_V1_0_0,
        description="スラブ検出プロンプト。符号、厚さ、範囲を検出。",
        author="system"
    )
    
    return registry


# モジュールロード時に自動登録
register_member_detection_prompts()
