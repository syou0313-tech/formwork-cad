---
description: AI検出パイプラインの完全実行手順
---

# AI検出パイプライン実行ワークフロー

## 概要

図面アップロード → AI検出 → DB保存 → 型枠計算の全工程を自動実行

## 前提条件

- Dockerコンテナが起動している
- プロジェクトが作成済み
- モックモード: `USE_MOCK_AI=true`

---

## ステップ1: 図面アップロード

**エンドポイント**: `POST /api/projects/{project_id}/drawings/batch-upload`

**入力**:

- PDF/画像ファイル（複数可）

**処理**:

1. ファイルを`/uploads`に保存
2. PDFの場合、全ページをPNGに変換
3. `drawings`テーブルに登録

**出力**:

- `drawing_id`リスト
- 保存されたファイルパス

**意思決定ポイント**: なし（機械的処理）

---

## ステップ2: ページ分類（スキャナー・エージェント）

**サービス**: `SemanticStructurePageClassifier`

**入力**:

- 図面画像パス

**処理**:

1. Gemini Vision API呼び出し（モック: `_generate_mock_ai_response`）
2. 図面種別を判定
   - `PLAN_FLOOR`: 伏図（本数カウント用）
   - `SECTION`: 断面図（階高・開口寸法用）
   - `MEMBER_LIST`: 部材リスト（寸法抽出用）
   - `OTHER`: 積算対象外

**出力**:

```json
{
  "page_type": "PLAN_FLOOR",
  "confidence": 0.95,
  "reasoning": "柱・梁の配置図が確認できる"
}
```

**意思決定ポイント**:

- ✅ **AI判断**: 図面種別の分類
- 📝 **記録**: `ai_decision_log`テーブルに保存

---

## ステップ3: 部材検出（スキャナー・エージェント）

**サービス**: `MemberDetectionService`

**入力**:

- 伏図画像
- ページ番号

**処理**:

1. Gemini Vision API呼び出し（モック: モックデータ使用）
2. 部材の位置と符号を検出
   - 柱: C1, C2, ...
   - 梁: G1, G2, ...

**出力**:

```json
{
  "columns": [
    {"symbol": "C1", "count": 12, "position": "グリッド交点"}
  ],
  "beams": [
    {"symbol": "G1", "count": 8}
  ]
}
```

**意思決定ポイント**:

- ✅ **AI判断**: 部材の位置と符号の認識
- 📝 **記録**: `ai_decision_log`テーブルに保存

---

## ステップ4: 寸法抽出（スキャナー・エージェント）

**サービス**: `DimensionExtractorService`

**入力**:

- 部材リスト画像

**処理**:

1. Gemini Vision API呼び出し（モック: `_generate_mock_extraction`）
2. 符号と寸法の対応を抽出
   - C1 → 500×500
   - G1 → 300×600

**出力**:

```json
{
  "C1": {"width_mm": 500, "depth_mm": 500, "height_mm": 2800},
  "G1": {"width_mm": 300, "height_mm": 600, "length_mm": 6000}
}
```

**意思決定ポイント**:

- ✅ **AI判断**: 寸法値の読み取り
- 📝 **記録**: `ai_decision_log`テーブルに保存

---

## ステップ5: データ統合（ロジック・エージェント）

**サービス**: `AIDetectionPipeline._merge_data`

**入力**:

- 部材検出結果（本数）
- 寸法抽出結果（寸法）

**処理**:

1. 符号をキーに統合
2. 座標変換（pixels_per_meter）
3. PostGIS用のPOLYGONを生成

**出力**:

```json
{
  "C1": {
    "count": 12,
    "width_mm": 500,
    "depth_mm": 500,
    "height_mm": 2800,
    "geometry": "POLYGON(...)"
  }
}
```

**意思決定ポイント**:

- ✅ **ロジック判断**: 座標変換の精度
- ✅ **ロジック判断**: POLYGONの生成方法
- 📝 **記録**: `ai_decision_log`テーブルに保存

---

## ステップ6: DB登録

**サービス**: `AIDetectionPipeline._register_to_db`

**入力**:

- 統合データ

**処理**:

1. `spatial_columns`テーブルに挿入
2. `spatial_beams`テーブルに挿入
3. `spatial_walls`テーブルに挿入
4. `spatial_slabs`テーブルに挿入

**出力**:

- 登録レコード数

**意思決定ポイント**: なし（機械的処理）

---

## ステップ7: 幾何検証（バリデーター・エージェント）

**サービス**: `GeometryValidator`

**入力**:

- `project_id`

**処理**:

1. PostGIS空間演算で矛盾を検出
   - 浮遊壁（柱と接続していない壁）
   - 浮遊梁（柱と接続していない梁）
   - 重複部材（同じ位置に複数の部材）
   - 面積異常（異常に大きい/小さい面積）

**出力**:

```json
{
  "contradictions": [
    {
      "type": "floating_wall",
      "member_id": 123,
      "message": "壁#123は柱と接続していません",
      "severity": "warning"
    }
  ]
}
```

**意思決定ポイント**:

- ✅ **バリデーター判断**: 矛盾の重要度（warning/error）
- 📝 **記録**: `ai_decision_log`テーブルに保存

---

## ステップ8: 型枠計算

**サービス**: `SpatialCalculator`

**入力**:

- `project_id`

**処理**:

1. PostGIS空間演算（ST_Difference）で控除計算
2. 優先順位: 柱 > 梁 > 壁 > スラブ
3. 型枠面積を計算

**出力**:

```json
{
  "total_formwork_area_sqm": 9.28,
  "columns": 48,
  "beams": 36,
  "walls": 24,
  "slabs": 12
}
```

**意思決定ポイント**: なし（PostGISの数学的計算）

---

## 実行方法

```bash
# モックモードで実行
curl -X POST http://localhost:8085/api/projects/{project_id}/drawings/batch-upload \
  -F "files=@新栄1丁目　構造図.pdf"
```

---

## 意思決定の記録

すべてのAI判断は`ai_decision_log`テーブルに記録されます：

```sql
SELECT * FROM ai_decision_log 
WHERE project_id = '{project_id}' 
ORDER BY created_at DESC;
```

---

## トラブルシューティング

### 問題: AI判断が記録されない

→ `ai_decision_log`テーブルが存在するか確認

### 問題: モックデータが使われない

→ 環境変数 `USE_MOCK_AI=true` を確認

### 問題: 型枠計算結果が0

→ ステップ6のDB登録が成功しているか確認
