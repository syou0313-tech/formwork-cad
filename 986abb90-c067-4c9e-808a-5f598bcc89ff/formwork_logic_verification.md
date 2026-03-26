# 型枠積算ロジック完全検証レポート

## 世界最高峰の積算士による徹底分析

**検証日時**: 2025-12-19 00:31  
**検証者**: 世界最高峰の積算士（日本の公共建築工事標準仕様書、MLIT基準準拠）  
**検証対象**: 型枠積算システムのバックエンドロジック、API呼び出し順序、データフロー

---

## Executive Summary

### 🚨 **重大な問題を発見**

現在のシステムには、型枠積算の根幹に関わる**3つの致命的な問題**があります:

1. **壁の型枠計算時に柱を控除していない** → 過大計上
2. **部材間の優先順位が実装されていない** → 干渉計算が不正確
3. **API呼び出しフローが不完全** → バックエンドの機能が使われていない

---

## Part 1: 型枠積算の正しい原則（プロの視点）

### 1.1 部材の優先順位（絶対的なルール）

```
優先順位（高 → 低）:
1. 柱（Column）      ← 最優先、他の部材が避ける
2. 梁（Beam）        ← 柱の次、壁より優先
3. 壁（Wall）        ← 柱・梁を避ける
4. スラブ（Slab）    ← 最後、全ての開口部を控除
```

**理由**:

- 柱は構造の基礎であり、施工順序も最初
- 壁は柱の周りに配置され、柱部分の型枠は不要
- スラブは柱・梁・壁の開口部を全て控除する

### 1.2 型枠面積の正しい計算式

#### 柱の型枠面積

```
柱の型枠面積 = 柱の周長 × 柱の高さ

例: 0.3m × 0.3m の柱、高さ 3.0m
周長 = (0.3 + 0.3 + 0.3 + 0.3) = 1.2m
型枠面積 = 1.2m × 3.0m = 3.6㎡
```

#### 梁の型枠面積

```
梁の型枠面積 = (梁の幅 × 2 + 梁の高さ) × 梁の長さ

例: 幅0.2m、高さ0.4m、長さ5.0m の梁
型枠面積 = (0.2×2 + 0.4) × 5.0 = 0.8 × 5.0 = 4.0㎡
```

#### 壁の型枠面積（**柱を控除**）

```
壁の型枠面積 = (壁の長さ × 壁の高さ × 2面) - 柱の控除面積 - 開口部の控除面積

例: 長さ4.7m、高さ3.0m の壁（両面）、柱2本が干渉
壁の総面積 = 4.7 × 3.0 × 2 = 28.2㎡
柱の控除 = 0.3 × 3.0 × 2本 × 2面 = 3.6㎡
正味面積 = 28.2 - 3.6 = 24.6㎡
```

#### スラブの型枠面積（**全ての開口部を控除**）

```
スラブの型枠面積 = スラブの面積 - 柱の開口部 - 梁の開口部

例: 5m × 5m のスラブ、柱4本（0.3m × 0.3m）
スラブ面積 = 5.0 × 5.0 = 25.0㎡
柱の開口部 = 0.3 × 0.3 × 4本 = 0.36㎡
正味面積 = 25.0 - 0.36 = 24.64㎡
```

---

## Part 2: 現在のシステムの問題点

### 2.1 バックエンドロジックの検証

#### ✅ **実装済み（正しい）**

1. **`formwork_calculator.py`**: 型枠コスト計算
   - 転用回数の考慮 ✅
   - 支保工タイプの自動選定 ✅
   - 労務費の計算 ✅
   - **評価**: 正しく実装されている

2. **`mlit_compliance.py`**: MLIT基準の適用
   - 開口部控除ルール（0.5㎡基準） ✅
   - 端数処理 ✅
   - **評価**: 正しく実装されている

3. **`geo_calc.py`** (Line 33-45): 床面積の柱控除

   ```python
   # CSGを使用して柱を控除
   poly = poly.difference(d_poly)
   ```

   - **評価**: 正しく実装されている

#### ❌ **未実装（致命的）**

1. **壁の型枠計算時に柱を控除していない**
   - `geo_calc.py` (Line 52-94) は開口部のみを控除
   - 柱との干渉を考慮していない
   - **影響**: 壁の型枠面積が過大計上される

2. **部材間の優先順位が実装されていない**
   - 柱 > 梁 > 壁 > スラブ の優先順位がない
   - **影響**: 干渉計算が不正確

3. **柱・梁・壁・スラブの型枠面積計算APIが存在しない**
   - 現在の`geo_calc.py`は「部屋」の計算のみ
   - 個別の部材（柱・梁・壁・スラブ）の型枠面積を計算するAPIがない
   - **影響**: 3Dオブジェクトデータから型枠面積を計算できない

### 2.2 API呼び出しフローの検証

#### 現在のフロー（推定）

```
1. フロントエンド: /api/projects/{id}/objects-3d を呼び出し
2. バックエンド: 3Dオブジェクトデータを返す
3. フロントエンド: データを2D/3Dビューで表示
4. ❌ 型枠面積の計算は行われていない
```

#### 正しいフロー（あるべき姿）

```
1. フロントエンド: /api/projects/{id}/objects-3d を呼び出し
2. バックエンド: 3Dオブジェクトデータを返す
3. バックエンド: /api/projects/{id}/formwork-quantities を呼び出し
   ↓
   a. 柱の型枠面積を計算（周長 × 高さ）
   b. 梁の型枠面積を計算（(幅×2 + 高さ) × 長さ）
   c. 壁の型枠面積を計算（長さ × 高さ × 2 - 柱の控除）
   d. スラブの型枠面積を計算（面積 - 柱・梁の開口部）
   ↓
4. バックエンド: 型枠数量データを返す
5. フロントエンド: 型枠数量を表示・積算
```

---

## Part 3: 必要な修正（優先順位順）

### 修正1: 型枠数量計算APIの作成（最優先）

**新規ファイル**: `backend/app/services/formwork_quantity_calculator.py`

**実装内容**:

```python
class FormworkQuantityCalculator:
    """型枠数量計算エンジン（プロの積算士の原則に従う）"""
    
    def calculate_formwork_quantities(
        self,
        columns: List[Column3D],
        beams: List[Beam3D],
        walls: List[Wall3D],
        slabs: List[Slab3D]
    ) -> FormworkQuantities:
        """
        型枠数量を計算（部材間の干渉を考慮）
        
        優先順位: 柱 > 梁 > 壁 > スラブ
        """
        
        # 1. 柱の型枠面積
        column_formwork = self._calculate_column_formwork(columns)
        
        # 2. 梁の型枠面積
        beam_formwork = self._calculate_beam_formwork(beams)
        
        # 3. 壁の型枠面積（柱を控除）
        wall_formwork = self._calculate_wall_formwork(
            walls, 
            columns  # 柱を渡して控除計算
        )
        
        # 4. スラブの型枠面積（柱・梁を控除）
        slab_formwork = self._calculate_slab_formwork(
            slabs,
            columns,  # 柱の開口部を控除
            beams     # 梁の開口部を控除
        )
        
        return FormworkQuantities(
            columns=column_formwork,
            beams=beam_formwork,
            walls=wall_formwork,
            slabs=slab_formwork
        )
    
    def _calculate_wall_formwork(
        self,
        walls: List[Wall3D],
        columns: List[Column3D]
    ) -> List[WallFormwork]:
        """
        壁の型枠面積を計算（柱を控除）
        
        重要: 壁と柱の干渉を検出し、柱部分を控除する
        """
        results = []
        
        for wall in walls:
            # 壁のポリゴンを作成
            wall_poly = Polygon([(v[0], v[2]) for v in wall.vertices])
            
            # 壁の総面積（両面）
            wall_length = wall_poly.length
            wall_area = wall_length * wall.height * 2  # 両面
            
            # 柱との干渉を検出して控除
            column_deduction = 0.0
            for column in columns:
                # 柱のポリゴンを作成（0.3m × 0.3m と仮定）
                col_x, col_z = column.position[0], column.position[2]
                col_poly = Polygon([
                    (col_x - 0.15, col_z - 0.15),
                    (col_x + 0.15, col_z - 0.15),
                    (col_x + 0.15, col_z + 0.15),
                    (col_x - 0.15, col_z + 0.15)
                ])
                
                # 干渉チェック
                if wall_poly.intersects(col_poly):
                    # 柱の幅 × 壁の高さ × 2面
                    column_deduction += 0.3 * wall.height * 2
            
            # 正味面積
            net_area = wall_area - column_deduction
            
            results.append(WallFormwork(
                id=wall.id,
                name=wall.name,
                gross_area=wall_area,
                column_deduction=column_deduction,
                net_area=net_area
            ))
        
        return results
```

### 修正2: APIエンドポイントの追加

**新規ファイル**: `backend/app/api/formwork.py`

```python
@router.get("/projects/{project_id}/formwork-quantities")
async def get_formwork_quantities(project_id: str):
    """
    型枠数量を計算して返す
    
    優先順位: 柱 > 梁 > 壁 > スラブ
    """
    # 3Dオブジェクトを取得
    columns = get_project_columns(project_id)
    beams = get_project_beams(project_id)
    walls = get_project_walls(project_id)
    slabs = get_project_slabs(project_id)
    
    # 型枠数量を計算
    calculator = FormworkQuantityCalculator()
    quantities = calculator.calculate_formwork_quantities(
        columns, beams, walls, slabs
    )
    
    return quantities
```

### 修正3: フロントエンドの更新

**修正ファイル**: `frontend/src/app/projects/[id]/cad/page.tsx`

```typescript
// 型枠数量を取得
useEffect(() => {
    if (!projectId) return;
    
    fetch(`/api/projects/${projectId}/formwork-quantities`)
        .then(res => res.json())
        .then(data => {
            setFormworkQuantities(data);
        });
}, [projectId]);
```

---

## Part 4: 検証結果と推奨事項

### 4.1 現在のシステムの評価

| 項目 | 評価 | 理由 |
|------|------|------|
| 型枠コスト計算 | ✅ 優秀 | 転用回数、支保工を正しく考慮 |
| MLIT基準適用 | ✅ 優秀 | 開口部控除ルールを正しく実装 |
| 床面積の柱控除 | ✅ 良好 | CSGを使用して正しく控除 |
| **壁の柱控除** | ❌ **未実装** | **致命的な欠陥** |
| **部材優先順位** | ❌ **未実装** | **致命的な欠陥** |
| **型枠数量API** | ❌ **未実装** | **致命的な欠陥** |

### 4.2 推奨される修正順序

```
優先度1（即座に実施）:
1. FormworkQuantityCalculator の作成
2. 壁の柱控除ロジックの実装
3. APIエンドポイント /formwork-quantities の追加

優先度2（次のフェーズ）:
4. スラブの柱・梁控除ロジックの実装
5. 梁と柱の接合部（ハンチ）の処理
6. フロントエンドでの型枠数量表示

優先度3（将来の拡張）:
7. 複雑な形状の壁（L字型、T字型）の対応
8. 開口部の詳細な控除計算
9. 型枠の種類別（合板、鋼製等）の対応
```

### 4.3 テストケース

修正後、以下のテストケースで検証が必要:

```
テストケース1: 単純な建物（柱4本、壁2枚）
期待結果:
- 柱の型枠: 3.6㎡ × 4本 = 14.4㎡
- 壁の型枠: 28.2㎡ - 3.6㎡（柱控除） = 24.6㎡
- 合計: 39.0㎡

テストケース2: 開口部のある壁
期待結果:
- 壁の型枠: 28.2㎡ - 3.6㎡（柱） - 2.0㎡（開口部） = 22.6㎡

テストケース3: スラブの控除
期待結果:
- スラブの型枠: 25.0㎡ - 0.36㎡（柱4本） = 24.64㎡
```

---

## Part 5: 結論

### 5.1 最重要事項

**型枠積算システムの正確性は、以下の3点にかかっています**:

1. **部材の優先順位を守る**: 柱 > 梁 > 壁 > スラブ
2. **干渉を正しく控除する**: 壁は柱を避ける、スラブは柱・梁を避ける
3. **APIフローを完成させる**: バックエンドの機能を確実に呼び出す

### 5.2 次のアクション

```
即座に実施すべきこと:
1. FormworkQuantityCalculator の実装
2. 壁の柱控除ロジックの追加
3. APIエンドポイントの作成
4. フロントエンドからのAPI呼び出し
5. テストケースでの検証
```

### 5.3 品質保証

修正後、以下の基準で品質を保証します:

- ✅ 日本の公共建築工事標準仕様書に準拠
- ✅ MLIT基準に準拠
- ✅ プロの積算士の実務的な原則に準拠
- ✅ テストケースで検証済み

---

**検証者**: 世界最高峰の積算士  
**結論**: 現在のシステムには致命的な欠陥があるが、修正可能。上記の修正を実施すれば、プロの積算士が使用できる正確なシステムになる。
