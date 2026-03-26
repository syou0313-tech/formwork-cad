# マルチエージェントアーキテクチャ設計 v2.0

**作成日**: 2025年12月28日  
**改訂日**: 2025年12月31日（経験値統合）  
**目的**: AIの役割を専門化し、精度とトークン効率を向上

---

## 重要な経験値（2025-12-31追加）

> [!CAUTION]
> **過去の失敗**: 「AIがデータを拾えていない」問題が発生した根本原因は、**プロンプトの不完全さ**と**2段階抽出の欠如**にあった。

### 発見された問題

1. **仕様と配置の分離が不十分**: 符号表から「仕様」は抽出されたが、伏図から「配置（どこにあるか）」が抽出されていなかった
2. **グリッド座標の指示不足**: AIに「グリッド交点の座標を返せ」という明確な指示がなかった
3. **検証ループの欠如**: 抽出結果に欠損がないかをチェックする仕組みがなかった

### 解決策

**2段階抽出パイプライン**を導入：

- **Phase 1**: 符号表ページから「部材仕様」を抽出（符号、寸法、配筋）
- **Phase 2**: 伏図ページから「配置座標」を抽出（符号、グリッド座標）
- **Phase 3**: 統合・検証（仕様と配置をマージし、欠損をチェック）

---

## エージェント設計（改訂版）

### 全体フロー

```mermaid
flowchart TB
    subgraph Input["入力"]
        PDF["📄 構造図PDF"]
    end
    
    subgraph Phase1["Phase 1: ページ分類"]
        A1["🏷️ Agent 1: ページ分類"]
    end
    
    subgraph Phase2["Phase 2: 仕様抽出"]
        A2["📋 Agent 2: 符号表抽出"]
    end
    
    subgraph Phase3["Phase 3: 配置抽出"]
        A3["📍 Agent 3: 配置抽出"]
    end
    
    subgraph Phase4["Phase 4: 統合・検証"]
        A4["🔗 Agent 4: 統合"]
        A5["✅ Agent 5: 検証"]
    end
    
    PDF --> A1
    A1 --> A2
    A1 --> A3
    A2 --> A4
    A3 --> A4
    A4 --> A5
```

---

## Agent 1: ページ分類エージェント

**役割**: 図面ページを種別ごとに分類する

**重要**: 積算に必要なページを漏れなく特定すること

### プロンプト

```python
PAGE_CLASSIFICATION_PROMPT_V2_0_0 = """
あなたは建築積算の専門家です。
この構造図ページを分類してください。

【分類カテゴリ】
1. `plan_floor` - 伏図（柱・梁・壁の配置が描かれている）
   - 例: "1階伏図", "2階床伏図", "3階梁伏図"
   - 特徴: グリッド線（①②③... x A/B/C...）、柱符号（C1, C2）、梁符号（G1, B1）

2. `member_list` - 部材リスト（符号と寸法の一覧表）
   - 例: "柱リスト", "梁リスト", "壁リスト"
   - 特徴: 表形式、符号・寸法・配筋が記載

3. `section` - 断面図
   - 例: "軸組図", "断面詳細"

4. `foundation` - 基礎図
   - 例: "基礎伏図", "杭伏図"

5. `other` - その他

【出力形式】
{
  "page_type": "plan_floor" | "member_list" | "section" | "foundation" | "other",
  "floor": "1F" | "2F" | "3F" | "RF" | null,
  "estimation_value": "1階床伏図、柱・梁配置",
  "confidence": 0.95,
  "reasoning": "グリッド線と柱符号C1-C3が確認できるため伏図と判定"
}

【積算士の目】
- `plan_floor` は配置座標を抽出するために必須
- `member_list` は部材仕様を抽出するために必須
- 両方が揃わないと完全な積算データは作成できない
"""
```

---

## Agent 2: 符号表抽出エージェント（仕様抽出）

**役割**: 部材リストページから符号・寸法・配筋を抽出する

**重要**: 符号表にある**全ての部材**を漏れなく抽出すること

### プロンプト

```python
MEMBER_SPEC_EXTRACTION_PROMPT_V2_0_0 = """
あなたは建築積算の専門家です。
この部材リスト（符号表）から、全ての部材仕様を抽出してください。

【抽出対象】
1. 柱リスト: C1, C2, C3... の符号、断面寸法（幅×奥行）、配筋
2. 梁リスト: G1, G2, B1... の符号、断面寸法（幅×高さ）、配筋
3. 壁リスト: W1, W2, EW18... の符号、厚さ、配筋
4. スラブリスト: S1, S2... の符号、厚さ

【出力形式】
{
  "list_type": "column_list" | "beam_list" | "wall_list" | "slab_list",
  "members": [
    {
      "symbol": "C1",
      "member_type": "column",
      "dimensions": {
        "width_mm": 600,
        "depth_mm": 600
      },
      "reinforcement": {
        "main": "12-D22",
        "hoop": "D10@100"
      },
      "concrete_fc": 27,
      "applicable_floors": ["1F", "2F", "3F"],
      "confidence": 0.95
    }
  ],
  "total_count": 5
}

【重要な注意事項】
1. 表にある**全ての行**を抽出すること。見落としは積算誤差に直結する
2. 符号名は図面に記載されている通り**忠実に**記録する
   - 例: "EW18A" と "EW18B" は別の符号として扱う
   - 例: "W1" と "W2" は別の符号として扱う
3. 寸法の単位を確認する（mm, cm, m）
4. 不明な値は null とし、confidence を下げる
5. 配筋仕様も可能な限り抽出する

【よくあるミス】
- 壁符号で "W12", "W15", "W20A", "W20B" などのバリエーションを見落とす
- 耐震壁 "EW18A", "EW18B", "EW20" を見落とす
- 開口壁 "KW22" を見落とす
"""
```

---

## Agent 3: 配置抽出エージェント

**役割**: 伏図ページから部材の配置座標（グリッド座標）を抽出する

**重要**: 全てのグリッド交点を確認し、配置された部材を**漏れなく**抽出すること

### プロンプト

```python
PLACEMENT_EXTRACTION_PROMPT_V2_0_0 = """
あなたは建築積算の専門家です。
この伏図から、部材の配置座標を抽出してください。

【グリッドシステム】
X軸（横方向）: {x_axis}  ← 例: ①, ②, ③, ④, ⑤, ⑥
Y軸（縦方向）: {y_axis}  ← 例: A, B, C, D, E, F, G

【抽出対象】
1. 柱 (C1, C2, C3, P1等)
   - グリッド交点の座標 (grid_x, grid_y)
   - 例: C1が①通りとA通りの交点にある → {{"grid_x": "①", "grid_y": "A"}}

2. 梁 (G1, G2, B1, FB1等)
   - 始点と終点のグリッド (from_grid, to_grid)
   - 例: G1が①-Aから⑥-Aまで → {{"from_grid": "①-A", "to_grid": "⑥-A"}}

3. 壁 (W1, W2, EW18等)
   - 始点と終点のグリッド (start_grid, end_grid)
   - 例: W1が①-Aから①-Gまで → {{"start_grid": "①-A", "end_grid": "①-G"}}

【出力形式】
{{
  "floor": "{floor}",
  "placements": [
    {{
      "symbol": "C1",
      "category": "column",
      "grid_x": "①",
      "grid_y": "A",
      "note": "隅柱"
    }},
    {{
      "symbol": "G1",
      "category": "beam",
      "from_grid": "①-A",
      "to_grid": "⑥-A",
      "note": "X方向大梁"
    }},
    {{
      "symbol": "W1",
      "category": "wall",
      "start_grid": "①-A",
      "end_grid": "①-G",
      "note": "外壁"
    }}
  ],
  "total_count": 50
}}

【積算士の目】（最重要）

1. **グリッド交点を網羅的にスキャンせよ**
   - 全てのX軸とY軸の交点を確認
   - 交点に柱符号があれば記録

2. **梁は始点・終点を正確に記録せよ**
   - X方向梁: Y座標が同じで、X座標が異なる
   - Y方向梁: X座標が同じで、Y座標が異なる

3. **壁は外周・内部を両方確認せよ**
   - 外壁: 建物の外周に配置
   - 内壁: 建物内部の間仕切り
   - 耐震壁: EWで始まる符号
   - 開口壁: KWで始まる符号

4. **見落としやすい要素**
   - 中間グリッド（例: 1.5, 2.5）にある部材
   - 小さな開口壁 (KW22)
   - 片持ち梁 (CG1)
   - 基礎梁 (FB1-FB12)

5. **符号を忠実に記録せよ**
   - AIが勝手に符号を作成してはいけない
   - 図面に記載されている符号をそのまま使用

【よくあるミス（過去の失敗事例）】
- W12, W15, W20A, W20B が「仕様はあるが配置がない」状態になった
  → 原因: 伏図からの配置抽出が不完全だった
  → 対策: 符号表にある全ての符号が伏図にも存在することを確認

- locations が空配列になる問題
  → 原因: グリッド座標の抽出漏れ
  → 対策: 1階→2階→3階と順にスキャンし、各階で全符号を確認
"""
```

---

## Agent 4: 統合エージェント

**役割**: Agent 2（仕様）とAgent 3（配置）の結果を統合する

**重要**: 全ての符号が「仕様」と「配置」の両方を持つことを保証する

### プロンプト

```python
INTEGRATION_PROMPT_V2_0_0 = """
あなたは建築積算の品質管理者です。
以下の2つのデータを統合してください。

【入力1: 部材仕様（Agent 2出力）】
{member_specs}

【入力2: 配置座標（Agent 3出力）】
{placements}

【統合ルール】
1. 同じ symbol を持つデータを結合する
2. 仕様データに配置がない場合 → エラーとして報告
3. 配置データに仕様がない場合 → 警告として報告

【出力形式】
{
  "unified_members": [
    {
      "symbol": "C1",
      "member_type": "column",
      "dimensions": {"width_mm": 600, "depth_mm": 600},
      "locations": [
        {"grid_x": "①", "grid_y": "A", "floors": ["1F", "2F", "3F"]},
        {"grid_x": "⑥", "grid_y": "A", "floors": ["1F", "2F", "3F"]}
      ]
    }
  ],
  "validation": {
    "errors": ["W12: 配置なし（仕様のみ存在）"],
    "warnings": [],
    "is_valid": false
  }
}

【品質チェック】
- 全ての符号に locations が存在すること
- locations が空配列の部材がないこと
- 重複配置がないこと
"""
```

---

## Agent 5: 検証エージェント

**役割**: 統合結果に欠損や矛盾がないかを検証する

**重要**: 積算の正確性を保証するための最終チェック

### プロンプト

```python
VALIDATION_PROMPT_V2_0_0 = """
あなたは積算の鬼です。
以下の統合データに問題がないかを検証してください。

【入力: 統合データ】
{unified_data}

【検証項目】
1. 欠損チェック
   - 仕様あり・配置なしの部材がないか
   - locations が空配列の部材がないか

2. 整合性チェック
   - グリッド座標がgrid_systemの範囲内か
   - 階数がfloor_heightsの範囲内か

3. 重複チェック
   - 同一座標に同一符号が複数ないか

4. 論理チェック
   - 片持ち梁(CG*)は2F以上のみか
   - 基礎梁(FB*)は1Fのみか
   - スラブ(S*)は全階にあるか

【出力形式】
{
  "is_valid": true | false,
  "errors": [
    {
      "level": "ERROR",
      "category": "empty_location",
      "message": "壁 W12: locationsが空（配置情報なし）",
      "member_symbol": "W12"
    }
  ],
  "warnings": [],
  "statistics": {
    "columns": {"specs": 4, "instances": 28},
    "beams": {"specs": 16, "instances": 32},
    "walls": {"specs": 14, "instances": 47},
    "slabs": {"specs": 1, "instances": 3}
  }
}

【積算士の目】
- エラーが1件でもあれば is_valid = false
- 警告は許容するが、ユーザーへの通知は必要
- 統計情報で「仕様数」と「インスタンス数」の整合性を確認
"""
```

---

## オーケストレーション（改訂版）

```python
class MultiAgentOrchestrator:
    """マルチエージェントオーケストレーター v2.0"""
    
    async def process_drawing(
        self,
        project_id: str,
        images: List[bytes],
        grid_system: Dict
    ) -> ProcessingResult:
        """図面を処理"""
        
        # Phase 1: ページ分類
        classifications = []
        for i, image in enumerate(images):
            result = await self.page_classifier.classify(image)
            result["page_index"] = i
            classifications.append(result)
        
        # 積算対象ページを抽出
        plan_pages = [c for c in classifications if c["page_type"] == "plan_floor"]
        list_pages = [c for c in classifications if c["page_type"] == "member_list"]
        
        # Phase 2: 仕様抽出（並列実行）
        spec_tasks = [
            self.spec_extractor.extract(images[c["page_index"]])
            for c in list_pages
        ]
        all_specs = await asyncio.gather(*spec_tasks)
        
        # Phase 3: 配置抽出（並列実行）
        placement_tasks = [
            self.placement_extractor.extract(
                images[c["page_index"]],
                floor=c["floor"],
                grid_system=grid_system
            )
            for c in plan_pages
        ]
        all_placements = await asyncio.gather(*placement_tasks)
        
        # Phase 4: 統合
        unified = await self.integrator.integrate(
            specs=all_specs,
            placements=all_placements
        )
        
        # Phase 5: 検証
        validation = await self.validator.validate(unified)
        
        if not validation["is_valid"]:
            # エラーをログに記録
            for error in validation["errors"]:
                logger.error(f"検証エラー: {error['message']}")
        
        return ProcessingResult(
            unified_members=unified,
            validation=validation,
            statistics=validation["statistics"]
        )
```

---

## 実装ファイル一覧

| ファイル | 役割 | 状態 |
|---------|------|------|
| [placement_extractor_service.py](file:///c:/Users/syou/formwork_estimation_system/ai-quantity-takeoff/backend/app/services/placement_extractor_service.py) | Agent 3: 配置抽出 | ✅ 実装済み |
| [verified_json_generator.py](file:///c:/Users/syou/formwork_estimation_system/ai-quantity-takeoff/backend/scripts/verified_json_generator.py) | Agent 4: 統合 | ✅ 実装済み |
| [validate_verified_json.py](file:///c:/Users/syou/formwork_estimation_system/ai-quantity-takeoff/backend/scripts/validate_verified_json.py) | Agent 5: 検証 | ✅ 実装済み |
| `semantic_structure_classifier.py` | Agent 1: ページ分類 | ✅ 既存 |
| `dimension_extractor_service.py` | Agent 2: 仕様抽出 | ✅ 既存 |

---

## まとめ

### v1.0 → v2.0 の主な変更点

1. **2段階抽出の明確化**
   - Phase 2（仕様抽出）とPhase 3（配置抽出）を分離
   - 両方の結果を統合するPhase 4を追加

2. **検証エージェントの追加**
   - `locations` が空の部材を検出
   - グリッド範囲外の座標を検出
   - 統計情報で整合性を確認

3. **プロンプトの改善**
   - 「積算士の目」セクションで見落としやすいポイントを明記
   - 「よくあるミス」セクションで過去の失敗事例を記載
   - 符号を忠実に記録する指示を追加

4. **エラーハンドリング**
   - 検証に失敗した場合のログ出力
   - ユーザーへのエラー通知
