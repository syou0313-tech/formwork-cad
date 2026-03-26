# 型枠工事積算システム - API仕様書

## 概要

型枠工事の積算業務を支援するWebアプリケーション

**ベースURL**: `http://localhost:8000`

---

## 補正計算API

### 歩掛補正計算

**エンドポイント**: `POST /api/calculation/productivity/calculate-adjustment`

**説明**: 作業条件に応じて歩掛を自動補正

**リクエスト**:

```json
{
  "base_productivity": "0.20",
  "is_high_place": true,
  "height_meters": 10,
  "is_narrow_space": true,
  "is_winter": false
}
```

**レスポンス**:

```json
{
  "base_productivity": "0.20",
  "adjusted_productivity": "0.39",
  "applied_factors": {
    "height_factor": "1.5",
    "narrow_space_factor": "1.3"
  }
}
```

---

## 在庫管理API

### 材料引当

**エンドポイント**: `POST /api/inventory/reserve`

**説明**: 材料を引き当てる

**リクエスト**:

```json
{
  "material_id": 1,
  "quantity": "20",
  "estimation_id": 1
}
```

---

## 実績データ分析API

### 歩掛統計情報

**エンドポイント**: `GET /api/analysis/productivity-statistics`

**説明**: 歩掛の統計情報を取得

**レスポンス**:

```json
{
  "count": 1,
  "average": "0.5000",
  "min": "0.5000",
  "max": "0.5000",
  "std_dev": "0.0000"
}
```

---

**最終更新**: 2025-12-07
