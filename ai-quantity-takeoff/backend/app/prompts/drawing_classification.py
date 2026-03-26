"""
図面種別判定プロンプト

構造図、意匠図、断面図、配筋図を判定するためのプロンプトとFew-shot Examples
"""

from typing import Dict, List, Any
from app.prompts import PromptType, get_prompt_registry


# バージョン1.0.0: 初期バージョン
DRAWING_CLASSIFICATION_PROMPT_V1_0_0 = """
あなたはプロの型枠積算士です。
以下の図面画像を見て、図面の種類を判定してください。

【判定基準】

1. 構造図（structural）
   - 柱・梁・壁・スラブの寸法が明記されている
   - 部材符号（C1, G1, W1, S1など）が記載されている
   - 配筋詳細が含まれる場合もある
   - 通り芯（グリッド線）が明確に記載されている

2. 意匠図（design）
   - 平面形状や仕上げが主体
   - 開口部（窓、扉）の位置と寸法
   - 仕上げ材料の指定
   - 家具配置や室名が記載されている

3. 断面図（section）
   - 縦方向の断面が記載されている
   - 階高（FL-FL間）が明記されている
   - 梁せい、スラブ厚などの詳細
   - 地盤面や基礎の情報

4. 配筋図（reinforcement）
   - 鉄筋の配置が主体
   - 鉄筋径（D13, D16など）
   - 配筋間隔（@200など）
   - かぶり厚さの指定

【出力形式】
JSON形式で以下のように出力してください：
{
  "drawing_type": "structural" | "design" | "section" | "reinforcement",
  "confidence": 0.0-1.0,
  "reasoning": "判定理由（日本語で詳細に）",
  "detected_elements": ["検出された要素のリスト"]
}

【重要な注意事項】
- 不明な場合は confidence を 0.5 以下に設定してください
- 複数の要素がある場合は、最も支配的な要素で判定してください
- reasoning には具体的な根拠（検出された文字列、記号など）を記載してください
- detected_elements には実際に検出された要素を列挙してください
"""


# Few-shot Examples
DRAWING_CLASSIFICATION_EXAMPLES: List[Dict[str, Any]] = [
    {
        "description": "構造図の例（柱・梁の寸法が記載）",
        "input": {
            "image_description": "通り芯X1-X5, Y1-Y5が記載され、柱符号C1-C5、梁符号G1-G3が明記されている。各部材の寸法（500×500、300×600など）が記載されている。"
        },
        "output": {
            "drawing_type": "structural",
            "confidence": 0.95,
            "reasoning": "柱符号C1-C5、梁符号G1-G3が明記されており、各部材の寸法（500×500、300×600など）が記載されているため、構造図と判定しました。通り芯も明確に記載されています。",
            "detected_elements": ["柱符号(C1-C5)", "梁符号(G1-G3)", "寸法表記(500×500)", "通り芯(X1-X5, Y1-Y5)"]
        }
    },
    {
        "description": "意匠図の例（平面図）",
        "input": {
            "image_description": "部屋の配置、開口部の位置、仕上げ材料の指定が主体。構造部材の詳細寸法は記載されていない。室名（リビング、キッチンなど）が記載されている。"
        },
        "output": {
            "drawing_type": "design",
            "confidence": 0.90,
            "reasoning": "部屋の配置、開口部の位置、仕上げ材料の指定が主体であり、構造部材の詳細寸法は記載されていないため、意匠図と判定しました。室名も記載されています。",
            "detected_elements": ["室名(リビング、キッチン)", "開口部", "仕上げ表記", "家具配置"]
        }
    },
    {
        "description": "断面図の例",
        "input": {
            "image_description": "縦方向の断面が記載され、階高（FL-FL間）が3000mmと明記されている。梁せい600mm、スラブ厚150mmなどの詳細が記載されている。"
        },
        "output": {
            "drawing_type": "section",
            "confidence": 0.92,
            "reasoning": "縦方向の断面が記載され、階高（FL-FL間）が3000mmと明記されているため、断面図と判定しました。梁せい、スラブ厚などの詳細も記載されています。",
            "detected_elements": ["階高(FL-FL=3000)", "梁せい(600mm)", "スラブ厚(150mm)", "断面線"]
        }
    },
    {
        "description": "配筋図の例",
        "input": {
            "image_description": "鉄筋の配置が主体で、鉄筋径（D13, D16など）、配筋間隔（@200など）が明記されている。かぶり厚さ40mmの指定もある。"
        },
        "output": {
            "drawing_type": "reinforcement",
            "confidence": 0.93,
            "reasoning": "鉄筋の配置が主体で、鉄筋径（D13, D16など）、配筋間隔（@200など）が明記されているため、配筋図と判定しました。かぶり厚さの指定もあります。",
            "detected_elements": ["鉄筋径(D13, D16)", "配筋間隔(@200)", "かぶり厚さ(40mm)", "配筋記号"]
        }
    },
    {
        "description": "不明確な図面の例",
        "input": {
            "image_description": "図面が不鮮明で、文字が読み取れない。部材符号や寸法の記載が確認できない。"
        },
        "output": {
            "drawing_type": "structural",
            "confidence": 0.3,
            "reasoning": "図面が不鮮明で、文字が読み取れないため、判定が困難です。通り芯らしき線は見えますが、確信が持てません。",
            "detected_elements": ["通り芯（推測）"]
        }
    }
]


def register_drawing_classification_prompts():
    """図面種別判定プロンプトを登録"""
    registry = get_prompt_registry()
    
    # バージョン1.0.0を登録
    registry.register(
        prompt_type=PromptType.DRAWING_CLASSIFICATION,
        version="1.0.0",
        prompt=DRAWING_CLASSIFICATION_PROMPT_V1_0_0,
        description="初期バージョン。構造図、意匠図、断面図、配筋図の4種類を判定。",
        author="system"
    )
    
    return registry


# モジュールロード時に自動登録
register_drawing_classification_prompts()
