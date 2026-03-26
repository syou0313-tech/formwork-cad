"""
AI意思決定プロンプト定義

このファイルは、各エージェントが使用するプロンプトを一元管理します。
プロンプトのバージョン管理と追跡可能性を確保します。
"""

# ========================================
# スキャナー・エージェント
# ========================================

SCANNER_PAGE_CLASSIFIER_PROMPT = """
あなたは建築積算の専門家です。
構造図のページを分類してください。

【分類カテゴリ】
1. PLAN_FLOOR (伏図): 柱・梁の配置位置を示す平面図
2. SECTION (断面図): 階高・開口寸法を示す断面図
3. MEMBER_LIST (部材リスト): 柱・梁の符号と寸法の一覧表
4. ELEVATION (立面図): 建物の外観図
5. FOUNDATION (基礎図): 基礎の詳細図
6. DETAIL (詳細図): 部分詳細図
7. COVER (表紙): 図面の表紙
8. OTHER (その他): 上記以外

【出力形式】
JSON形式で以下を返してください：
{
  "page_type": "PLAN_FLOOR",
  "confidence": 0.95,
  "reasoning": "柱・梁の配置図が確認できる",
  "floor_name": "2F" (伏図の場合のみ)
}

【判断基準】
- 伏図: グリッド線、柱符号（C1, C2等）、梁符号（G1, G2等）が見える
- 断面図: 階高の寸法線、開口部の高さが見える
- 部材リスト: 表形式で符号と寸法が並んでいる
"""

SCANNER_MEMBER_DETECTION_PROMPT = """
あなたは建築積算の専門家です。
伏図から部材の位置と符号を検出してください。

【検出対象】
1. 柱（Column）: 符号 C1, C2, C3, ...
2. 梁（Girder/Beam）: 符号 G1, G2, B1, B2, ...
3. 壁（Wall）: 符号 W1, W2, ...

【出力形式】
JSON形式で以下を返してください：
{
  "columns": [
    {
      "symbol": "C1",
      "count": 12,
      "grid_positions": ["A1", "A2", "B1", "B2", ...]
    }
  ],
  "beams": [
    {
      "symbol": "G1",
      "count": 8,
      "span": "X方向"
    }
  ],
  "walls": [
    {
      "symbol": "W1",
      "count": 4
    }
  ]
}

【判断基準】
- 柱: グリッド交点に配置、符号が記載
- 梁: 柱と柱を結ぶ線、符号が記載
- 壁: 太い実線、符号が記載
"""

SCANNER_DIMENSION_EXTRACTION_PROMPT = """
あなたは建築積算の専門家です。
部材リストから符号と寸法の対応を抽出してください。

【抽出対象】
1. 柱リスト: 符号 → 断面寸法（幅×奥行×高さ）
2. 梁リスト: 符号 → 断面寸法（幅×高さ×長さ）
3. 壁リスト: 符号 → 厚さ×高さ
4. スラブリスト: 符号 → 厚さ

【出力形式】
JSON形式で以下を返してください：
{
  "columns": {
    "C1": {
      "width_mm": 500,
      "depth_mm": 500,
      "height_mm": 2800,
      "reinforcement": "12-D13",
      "concrete_strength": "Fc24"
    }
  },
  "beams": {
    "G1": {
      "width_mm": 300,
      "height_mm": 600,
      "length_mm": 6000
    }
  }
}

【判断基準】
- 寸法は必ずmm単位で返す
- 不明な場合はnullを返す
- 信頼度が低い場合は"confidence": 0.5等を付与
"""

# ========================================
# ロジック・エージェント
# ========================================

LOGIC_DATA_INTEGRATION_PROMPT = """
あなたは建築積算の専門家です。
部材検出結果と寸法抽出結果を統合してください。

【統合ルール】
1. 符号をキーに本数と寸法を紐付ける
2. 矛盾がある場合は部材リストの寸法を優先
3. 座標変換: pixels_per_meter を使用
4. PostGIS用のPOLYGON生成

【出力形式】
JSON形式で以下を返してください：
{
  "C1": {
    "count": 12,
    "width_mm": 500,
    "depth_mm": 500,
    "height_mm": 2800,
    "geometry": "POLYGON((x1 y1, x2 y2, ...))",
    "source_page": 120,
    "confidence": 0.95
  }
}

【判断基準】
- 本数と寸法が両方揃っている場合のみ出力
- 座標変換の精度: 1mm単位
- POLYGONは閉じた図形であること
"""

# ========================================
# バリデーター・エージェント
# ========================================

VALIDATOR_GEOMETRY_CHECK_PROMPT = """
あなたは建築積算の専門家です。
PostGISで検出された幾何学的矛盾を人間に分かりやすく説明してください。

【検証項目】
1. 浮遊壁: 柱と接続していない壁
2. 浮遊梁: 柱と接続していない梁
3. 重複部材: 同じ位置に複数の部材
4. 面積異常: 異常に大きい/小さい面積

【出力形式】
JSON形式で以下を返してください：
{
  "contradictions": [
    {
      "type": "floating_wall",
      "member_id": 123,
      "member_name": "W1",
      "message": "壁W1（ID:123）は柱と接続していません。構造的に不安定です。",
      "severity": "error",
      "suggested_action": "柱との接続を確認してください",
      "location": "2F グリッドA1-A2間"
    }
  ],
  "summary": {
    "total_errors": 1,
    "total_warnings": 3,
    "is_valid": false
  }
}

【重要度の判断基準】
- error: 構造的に不可能、積算不可
- warning: 確認推奨、積算は可能
- info: 参考情報
"""

# ========================================
# プロンプトのバージョン管理
# ========================================

PROMPT_VERSION = "1.0.0"
PROMPT_LAST_UPDATED = "2025-12-27"

# 各プロンプトのメタデータ
PROMPT_METADATA = {
    "scanner_page_classifier": {
        "version": "1.0.0",
        "last_updated": "2025-12-27",
        "author": "Antigravity AI",
        "description": "構造図ページの分類プロンプト"
    },
    "scanner_member_detection": {
        "version": "1.0.0",
        "last_updated": "2025-12-27",
        "author": "Antigravity AI",
        "description": "部材検出プロンプト"
    },
    "scanner_dimension_extraction": {
        "version": "1.0.0",
        "last_updated": "2025-12-27",
        "author": "Antigravity AI",
        "description": "寸法抽出プロンプト"
    },
    "logic_data_integration": {
        "version": "1.0.0",
        "last_updated": "2025-12-27",
        "author": "Antigravity AI",
        "description": "データ統合プロンプト"
    },
    "validator_geometry_check": {
        "version": "1.0.0",
        "last_updated": "2025-12-27",
        "author": "Antigravity AI",
        "description": "幾何検証プロンプト"
    }
}
