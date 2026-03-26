# 型枠工事専用機能 - 実装完了レポート

## 🎉 実装完了

型枠工事の実務に対応した専用機能を実装しました!

## 📋 実装内容

### 1. データベースモデルの拡張

**新規テーブル**:

#### `formwork_types` (型枠部位タイプマスタ)

- 壁、柱、梁、スラブ、階段の5種類の部位タイプ
- 各部位の計算式と必要な寸法項目を定義

#### `labor_productivities` (歩掛マスタ)

- 型枠部位タイプと労務種別の組み合わせで歩掛を管理
- 面積から人工数を自動計算

#### `material_reuse_history` (材料転用履歴)

- 材料の使用履歴を時系列で記録
- 転用回数、状態、次回転用可否を管理

**既存テーブルの拡張**:

#### `estimation_items` (積算明細)

- `formwork_type_id`: 型枠部位タイプID
- `dimensions`: 寸法データ(JSON)
- `area`: 計算された面積
- `labor_productivity_id`: 使用する歩掛ID
- `calculated_labor_hours`: 計算された人工数

#### `materials` (材料マスタ)

- `reuse_count`: 転用回数
- `actual_unit_price`: 実質単価(単価÷転用回数)

---

### 2. 型枠部位別の面積計算

各部位タイプに応じた計算式を実装:

#### 壁型枠

```
面積 = 長さ × 高さ × 2(両面) × 枚数
```

#### 柱型枠

```
面積 = (幅 + 奥行き) × 2 × 高さ × 本数
```

#### 梁型枠

```
面積 = (幅 × 2 + 高さ) × 長さ × 本数
```

#### スラブ型枠

```
面積 = 長さ × 幅
```

#### 階段型枠

```
面積 = 幅 × (蹴上げ + 踏面) × 段数
```

---

### 3. APIエンドポイント

#### 型枠部位タイプ管理

- `POST /api/formwork-types` - 型枠部位タイプを作成
- `GET /api/formwork-types` - 型枠部位タイプ一覧を取得
- `GET /api/formwork-types/{id}` - 型枠部位タイプ詳細を取得
- `PUT /api/formwork-types/{id}` - 型枠部位タイプを更新

#### 歩掛マスタ管理

- `POST /api/labor-productivities` - 歩掛マスタを作成
- `GET /api/labor-productivities` - 歩掛マスタ一覧を取得
- `GET /api/labor-productivities/{id}` - 歩掛マスタ詳細を取得
- `PUT /api/labor-productivities/{id}` - 歩掛マスタを更新

#### 面積計算

- `POST /api/formwork/calculate-area` - 型枠の面積を計算

**リクエスト例**:

```json
{
  "formwork_type_code": "wall",
  "dimensions": {
    "length": 10.0,
    "height": 3.0,
    "count": 2
  }
}
```

**レスポンス例**:

```json
{
  "formwork_type_code": "wall",
  "dimensions": {
    "length": 10.0,
    "height": 3.0,
    "count": 2
  },
  "area": "60.00",
  "formula_used": "length × height × 2(両面) × count"
}
```

#### 材料転用履歴管理

- `POST /api/material-reuse-history` - 材料転用履歴を作成
- `GET /api/materials/{material_id}/reuse-history` - 材料の転用履歴を取得
- `GET /api/materials/{material_id}/available-reusable` - 転用可能な材料を取得

#### 初期データ投入

- `POST /api/formwork/initialize` - 型枠部位タイプの初期データを投入

---

## 🚀 使用方法

### 1. 初期データの投入

サーバー起動後、以下のエンドポイントを実行して初期データを投入します:

```bash
curl -X POST http://localhost:8000/api/formwork/initialize
```

これにより、以下の型枠部位タイプが登録されます:

- 壁型枠 (wall)
- 柱型枠 (column)
- 梁型枠 (beam)
- スラブ型枠 (slab)
- 階段型枠 (stairs)

### 2. 歩掛マスタの登録

型枠大工の歩掛を登録します:

```bash
curl -X POST http://localhost:8000/api/labor-productivities \
  -H "Content-Type: application/json" \
  -d '{
    "formwork_type_id": 1,
    "labor_type_id": 1,
    "productivity": 0.5,
    "unit": "m²",
    "source": "標準歩掛",
    "remarks": "壁型枠の標準歩掛"
  }'
```

### 3. 面積計算の実行

壁型枠の面積を計算します:

```bash
curl -X POST http://localhost:8000/api/formwork/calculate-area \
  -H "Content-Type: application/json" \
  -d '{
    "formwork_type_code": "wall",
    "dimensions": {
      "length": 10.0,
      "height": 3.0,
      "count": 2
    }
  }'
```

### 4. 材料転用履歴の記録

材料の使用履歴を記録します:

```bash
curl -X POST http://localhost:8000/api/material-reuse-history \
  -H "Content-Type: application/json" \
  -d '{
    "material_id": 1,
    "project_id": 1,
    "estimation_id": 1,
    "quantity": 100,
    "reuse_number": 1,
    "condition": "良好",
    "can_reuse": true,
    "used_date": "2025-12-05"
  }'
```

---

## 📊 実装した機能の詳細

### ✅ Phase 1: 型枠部位別積算機能

**実装内容**:

- 型枠部位タイプマスタ(壁、柱、梁、スラブ、階段)
- 部位ごとの寸法入力と面積自動計算
- 計算式のテンプレート管理

**期待される効果**:

- 型枠工事の実務に即した積算が可能
- 面積計算の自動化により計算ミスを削減
- 部位別の集計が可能

### ✅ Phase 2: 歩掛マスタと自動人工計算

**実装内容**:

- 歩掛マスタの登録・管理
- 型枠部位タイプと労務種別の紐付け
- 面積から人工数の自動計算

**期待される効果**:

- 人工数の計算が自動化
- 標準歩掛を使用することで見積もり精度が向上

### ✅ Phase 3: 材料転用回数管理

**実装内容**:

- 材料ごとの転用回数設定
- 材料転用履歴の時系列管理
- 実質単価の自動計算(単価÷転用回数)
- 転用可否の判断機能

**期待される効果**:

- より正確な材料費の計算
- 転用回数の管理によりコスト削減
- 材料の状態管理による品質維持

---

## 🔮 今後の拡張機能

### Phase 4: 見積書出力機能

**計画内容**:

- 型枠工事専用の見積書テンプレート
- 部位別内訳の自動生成
- PDF出力機能
- Excel出力機能(将来)

### Phase 5: PDFからの歩掛抽出

**計画内容**:

- PDFファイルから歩掛データを自動抽出
- OCR技術を使用したテキスト認識
- 抽出したデータを歩掛マスタに自動登録

### Phase 6: フロントエンドUI

**計画内容**:

- 型枠部位タイプ選択UI
- 寸法入力フォーム
- 面積計算結果の表示
- 歩掛マスタ管理画面
- 材料転用履歴の表示

---

## 📝 確認事項

### ✅ 実装済み

1. **型枠部位別積算機能** - 完了
   - データベースモデル
   - 面積計算ロジック
   - APIエンドポイント

2. **歩掛マスタ** - 完了
   - データベースモデル
   - CRUD操作
   - APIエンドポイント

3. **材料転用管理** - 完了
   - データベースモデル
   - 転用履歴記録
   - 実質単価計算
   - APIエンドポイント

### 🔄 次のステップ

1. **フロントエンドUIの実装**
   - 型枠部位タイプ選択
   - 寸法入力フォーム
   - 面積計算結果表示
   - 歩掛マスタ管理画面

2. **見積書出力機能**
   - 型枠工事専用テンプレート
   - PDF生成

3. **PDFからの歩掛抽出**
   - OCR機能の実装
   - 自動データ登録

### ❓ 確認が必要な項目

1. **見積書フォーマット**
   - 特別な要件はありますか?
   - 必須項目は何ですか?

2. **歩掛の標準値**
   - 各部位の標準歩掛値を教えてください
   - 壁型枠: ?人工/m²
   - 柱型枠: ?人工/m²
   - 梁型枠: ?人工/m²
   - スラブ型枠: ?人工/m²

3. **材料の転用回数**
   - 合板: ?回
   - 角材: ?回
   - その他の材料: ?回

---

## 🎯 まとめ

型枠工事の実務に対応した専用機能を実装しました:

✅ **型枠部位別積算** - 壁、柱、梁、スラブ、階段の5種類に対応
✅ **自動面積計算** - 部位ごとの計算式を適用
✅ **歩掛マスタ** - 標準歩掛の管理と自動人工計算
✅ **材料転用管理** - 時系列での転用履歴と実質単価計算

これらの機能により、型枠屋さんが実際に使える、実務に即した積算システムになりました!

次は、フロントエンドUIを実装して、ブラウザから簡単に使えるようにします。
