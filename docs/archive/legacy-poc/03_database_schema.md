# 型枠工事積算ソフト - データベーススキーマ設計書

## 1. データベース概要

### 1.1 データベース選択

- **開発環境**: SQLite 3.x
- **本番環境**: PostgreSQL 14+ (将来移行)
- **ORM**: SQLAlchemy 2.0+

### 1.2 設計方針

- 正規化を適切に行い、データの整合性を保つ
- 外部キー制約により参照整合性を確保
- インデックスを適切に設定し、検索性能を最適化
- タイムスタンプ（作成日時・更新日時）を全テーブルに設定

## 2. ER図

```
┌─────────────────┐
│    projects     │ 1
│─────────────────│
│ id (PK)         │───┐
│ name            │   │
│ client_name     │   │
│ location        │   │
│ start_date      │   │
│ end_date        │   │
│ manager         │   │
│ created_at      │   │
│ updated_at      │   │
└─────────────────┘   │
                      │ N
                      │
                ┌─────────────────┐
                │  estimations    │ 1
                │─────────────────│
                │ id (PK)         │───┐
                │ project_id (FK) │   │
                │ name            │   │
                │ total_amount    │   │
                │ material_cost   │   │
                │ labor_cost      │   │
                │ overhead_cost   │   │
                │ tax_amount      │   │
                │ created_at      │   │
                │ updated_at      │   │
                └─────────────────┘   │
                                      │ N
                                      │
                        ┌─────────────────────┐
                        │ estimation_items    │
                        │─────────────────────│
                        │ id (PK)             │
                        │ estimation_id (FK)  │
                        │ item_type           │
                        │ name                │
                        │ quantity            │
                        │ unit                │
                        │ unit_price          │
                        │ amount              │
                        │ material_id (FK)    │
                        │ labor_type_id (FK)  │
                        │ created_at          │
                        │ updated_at          │
                        └─────────────────────┘
                                ↓ N
                        ┌─────────────────┐
                        │   materials     │
                        │─────────────────│
                        │ id (PK)         │
                        │ name            │
                        │ category        │
                        │ specification   │
                        │ unit            │
                        │ unit_price      │
                        │ is_active       │
                        │ created_at      │
                        │ updated_at      │
                        └─────────────────┘

                        ┌─────────────────┐
                        │  labor_types    │
                        │─────────────────│
                        │ id (PK)         │
                        │ name            │
                        │ daily_wage      │
                        │ is_active       │
                        │ created_at      │
                        │ updated_at      │
                        └─────────────────┘
```

## 3. テーブル定義

### 3.1 projects（プロジェクトテーブル）

工事案件の基本情報を管理するテーブル

| カラム名 | データ型 | NULL | デフォルト | 説明 |
|---------|---------|------|-----------|------|
| id | INTEGER | NO | AUTO_INCREMENT | プロジェクトID（主キー） |
| name | VARCHAR(200) | NO | - | プロジェクト名 |
| client_name | VARCHAR(200) | YES | NULL | 発注者名 |
| location | VARCHAR(300) | YES | NULL | 工事場所 |
| start_date | DATE | YES | NULL | 工期開始日 |
| end_date | DATE | YES | NULL | 工期終了日 |
| manager | VARCHAR(100) | YES | NULL | 担当者名 |
| description | TEXT | YES | NULL | 備考 |
| created_at | DATETIME | NO | CURRENT_TIMESTAMP | 作成日時 |
| updated_at | DATETIME | NO | CURRENT_TIMESTAMP | 更新日時 |

**インデックス**:

- PRIMARY KEY (id)
- INDEX idx_projects_name (name)
- INDEX idx_projects_created_at (created_at)

---

### 3.2 estimations（積算データテーブル）

積算の全体情報を管理するテーブル

| カラム名 | データ型 | NULL | デフォルト | 説明 |
|---------|---------|------|-----------|------|
| id | INTEGER | NO | AUTO_INCREMENT | 積算ID（主キー） |
| project_id | INTEGER | NO | - | プロジェクトID（外部キー） |
| name | VARCHAR(200) | NO | - | 積算名 |
| total_amount | DECIMAL(15,2) | YES | 0.00 | 合計金額（税込） |
| material_cost | DECIMAL(15,2) | YES | 0.00 | 材料費合計 |
| labor_cost | DECIMAL(15,2) | YES | 0.00 | 労務費合計 |
| overhead_cost | DECIMAL(15,2) | YES | 0.00 | 諸経費合計 |
| tax_amount | DECIMAL(15,2) | YES | 0.00 | 消費税額 |
| tax_rate | DECIMAL(5,2) | YES | 10.00 | 消費税率（%） |
| status | VARCHAR(20) | NO | 'draft' | ステータス（draft/confirmed/completed） |
| created_at | DATETIME | NO | CURRENT_TIMESTAMP | 作成日時 |
| updated_at | DATETIME | NO | CURRENT_TIMESTAMP | 更新日時 |

**インデックス**:

- PRIMARY KEY (id)
- FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
- INDEX idx_estimations_project_id (project_id)
- INDEX idx_estimations_status (status)

---

### 3.3 estimation_items（積算明細テーブル）

積算の明細項目を管理するテーブル

| カラム名 | データ型 | NULL | デフォルト | 説明 |
|---------|---------|------|-----------|------|
| id | INTEGER | NO | AUTO_INCREMENT | 明細ID（主キー） |
| estimation_id | INTEGER | NO | - | 積算ID（外部キー） |
| item_type | VARCHAR(20) | NO | - | 項目種別（material/labor/overhead） |
| name | VARCHAR(200) | NO | - | 項目名 |
| quantity | DECIMAL(10,2) | NO | 0.00 | 数量 |
| unit | VARCHAR(20) | YES | NULL | 単位（m2, m3, 人工等） |
| unit_price | DECIMAL(10,2) | NO | 0.00 | 単価 |
| amount | DECIMAL(15,2) | NO | 0.00 | 金額（数量×単価） |
| material_id | INTEGER | YES | NULL | 材料マスタID（外部キー） |
| labor_type_id | INTEGER | YES | NULL | 労務種別ID（外部キー） |
| remarks | TEXT | YES | NULL | 備考 |
| created_at | DATETIME | NO | CURRENT_TIMESTAMP | 作成日時 |
| updated_at | DATETIME | NO | CURRENT_TIMESTAMP | 更新日時 |

**インデックス**:

- PRIMARY KEY (id)
- FOREIGN KEY (estimation_id) REFERENCES estimations(id) ON DELETE CASCADE
- FOREIGN KEY (material_id) REFERENCES materials(id) ON DELETE SET NULL
- FOREIGN KEY (labor_type_id) REFERENCES labor_types(id) ON DELETE SET NULL
- INDEX idx_estimation_items_estimation_id (estimation_id)
- INDEX idx_estimation_items_item_type (item_type)

---

### 3.4 materials（材料マスタテーブル）

型枠工事で使用する材料のマスタデータ

| カラム名 | データ型 | NULL | デフォルト | 説明 |
|---------|---------|------|-----------|------|
| id | INTEGER | NO | AUTO_INCREMENT | 材料ID（主キー） |
| name | VARCHAR(200) | NO | - | 材料名 |
| category | VARCHAR(50) | NO | - | カテゴリ（合板/角材/セパレーター等） |
| specification | VARCHAR(200) | YES | NULL | 規格・仕様 |
| unit | VARCHAR(20) | NO | - | 単位（枚, 本, m等） |
| unit_price | DECIMAL(10,2) | NO | 0.00 | 単価 |
| is_active | BOOLEAN | NO | TRUE | 有効フラグ |
| created_at | DATETIME | NO | CURRENT_TIMESTAMP | 作成日時 |
| updated_at | DATETIME | NO | CURRENT_TIMESTAMP | 更新日時 |

**インデックス**:

- PRIMARY KEY (id)
- INDEX idx_materials_category (category)
- INDEX idx_materials_is_active (is_active)

**初期データ例**:

```sql
INSERT INTO materials (name, category, specification, unit, unit_price) VALUES
('コンパネ', '合板', '12mm×900×1800', '枚', 1200.00),
('角材', '木材', '45×45×4000', '本', 450.00),
('セパレーター', '金物', 'φ9×300', '本', 80.00);
```

---

### 3.5 labor_types（労務種別マスタテーブル）

作業員の職種と労務単価のマスタデータ

| カラム名 | データ型 | NULL | デフォルト | 説明 |
|---------|---------|------|-----------|------|
| id | INTEGER | NO | AUTO_INCREMENT | 労務種別ID（主キー） |
| name | VARCHAR(100) | NO | - | 職種名 |
| daily_wage | DECIMAL(10,2) | NO | 0.00 | 日当（1人工あたり） |
| skill_level | VARCHAR(20) | YES | NULL | 技能レベル（特級/1級/2級等） |
| is_active | BOOLEAN | NO | TRUE | 有効フラグ |
| created_at | DATETIME | NO | CURRENT_TIMESTAMP | 作成日時 |
| updated_at | DATETIME | NO | CURRENT_TIMESTAMP | 更新日時 |

**インデックス**:

- PRIMARY KEY (id)
- INDEX idx_labor_types_is_active (is_active)

**初期データ例**:

```sql
INSERT INTO labor_types (name, daily_wage, skill_level) VALUES
('型枠大工', 25000.00, '1級'),
('普通作業員', 18000.00, NULL),
('世話役', 28000.00, NULL);
```

## 4. リレーションシップ

### 4.1 1対多のリレーション

1. **projects ← estimations**
   - 1つのプロジェクトに複数の積算データが紐づく
   - CASCADE DELETE: プロジェクト削除時、関連する積算データも削除

2. **estimations ← estimation_items**
   - 1つの積算に複数の明細項目が紐づく
   - CASCADE DELETE: 積算削除時、関連する明細も削除

3. **materials ← estimation_items**
   - 1つの材料マスタを複数の明細が参照
   - SET NULL: 材料マスタ削除時、明細のmaterial_idをNULLに設定

4. **labor_types ← estimation_items**
   - 1つの労務種別を複数の明細が参照
   - SET NULL: 労務種別削除時、明細のlabor_type_idをNULLに設定

## 5. データ整合性制約

### 5.1 CHECK制約

```sql
-- 積算データの金額は0以上
ALTER TABLE estimations ADD CONSTRAINT chk_estimations_amounts 
CHECK (total_amount >= 0 AND material_cost >= 0 AND labor_cost >= 0);

-- 明細の数量・単価・金額は0以上
ALTER TABLE estimation_items ADD CONSTRAINT chk_items_amounts
CHECK (quantity >= 0 AND unit_price >= 0 AND amount >= 0);

-- 材料の単価は0以上
ALTER TABLE materials ADD CONSTRAINT chk_materials_unit_price
CHECK (unit_price >= 0);

-- 労務単価は0以上
ALTER TABLE labor_types ADD CONSTRAINT chk_labor_daily_wage
CHECK (daily_wage >= 0);
```

### 5.2 UNIQUE制約

```sql
-- プロジェクト内で積算名は一意
CREATE UNIQUE INDEX idx_unique_estimation_name 
ON estimations(project_id, name);
```

## 6. インデックス戦略

### 6.1 パフォーマンス最適化のためのインデックス

```sql
-- プロジェクト検索用
CREATE INDEX idx_projects_name ON projects(name);
CREATE INDEX idx_projects_created_at ON projects(created_at DESC);

-- 積算データ検索用
CREATE INDEX idx_estimations_project_status ON estimations(project_id, status);

-- 明細検索用（複合インデックス）
CREATE INDEX idx_items_estimation_type ON estimation_items(estimation_id, item_type);

-- マスタデータ検索用
CREATE INDEX idx_materials_category_active ON materials(category, is_active);
```

## 7. サンプルクエリ

### 7.1 プロジェクトと積算データの取得

```sql
SELECT 
    p.id,
    p.name AS project_name,
    e.name AS estimation_name,
    e.total_amount,
    e.status
FROM projects p
LEFT JOIN estimations e ON p.id = e.project_id
WHERE p.id = ?;
```

### 7.2 積算明細の集計

```sql
SELECT 
    item_type,
    SUM(amount) AS total
FROM estimation_items
WHERE estimation_id = ?
GROUP BY item_type;
```

### 7.3 材料別の使用状況

```sql
SELECT 
    m.name,
    m.category,
    SUM(ei.quantity) AS total_quantity,
    SUM(ei.amount) AS total_amount
FROM estimation_items ei
JOIN materials m ON ei.material_id = m.id
WHERE ei.estimation_id = ?
GROUP BY m.id, m.name, m.category;
```

## 8. マイグレーション戦略

### 8.1 SQLiteからPostgreSQLへの移行

将来的にPostgreSQLへ移行する際の考慮事項:

1. **データ型の違い**
   - SQLite: INTEGER → PostgreSQL: SERIAL
   - SQLite: DATETIME → PostgreSQL: TIMESTAMP

2. **AUTO_INCREMENT**
   - PostgreSQL では SERIAL または IDENTITY を使用

3. **移行ツール**
   - Alembic を使用したマイグレーション管理
   - pgloader を使用したデータ移行

## 9. バックアップ戦略

### 9.1 SQLite（開発環境）

- 定期的なファイルコピー
- `.db` ファイルのバージョン管理（Gitには含めない）

### 9.2 PostgreSQL（本番環境・将来）

- pg_dump による定期バックアップ
- ポイントインタイムリカバリ（PITR）の設定

---

**作成日**: 2025-12-04  
**作成者**: Google Antigravity  
**バージョン**: 1.0

**変更履歴**:

- 2025-12-04: 初版作成
