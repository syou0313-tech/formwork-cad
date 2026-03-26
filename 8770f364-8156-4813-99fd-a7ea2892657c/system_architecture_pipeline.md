# ソフトウェア全体系図（完全版パイプライン）

「AIによる解析」は、この巨大な工場の**入り口（搬入部門）**に過ぎません。
ご指摘の通り、**「積算（計算）」こそがバックエンドの心臓部**です。

全体のデータの流れ（パイプライン）を、一つの巨大な工場として図解しました。

---

## 1. 全体パイプライン図

```mermaid
graph TD
    %% --- 入力部門 (The Eyes) ---
    subgraph "Phase 1: 搬入と検品 (AI & Logic)"
        PDF[PDF図面] --> Decomposer[現場監督 (Decomposer)]
        Decomposer --> Legend[凡例係 (LegendAgent)]
        Decomposer --> Grid[測量係 (GridScout)]
        Decomposer --> Search[探索係 (Executor)]
        
        Legend -->|マスタデータ| Context[正解ノート]
        Grid -->|通り芯座標| Context
        
        Search --> Verifier[検品係 (Verifier)]
        Context --> Verifier
        Verifier -->|OCR & 吸着| DB_Raw[(一次保管庫: Raw DB)]
    end

    %% --- 処理部門 (The Brain) ---
    subgraph "Phase 2: 加工と組立 (Math Engine)"
        DB_Raw --> Spatial[空間演算技師 (SpatialService)]
        
        Spatial -->|1. 3D化| Modeling[3Dモデル生成]
        Modeling -->|2. 包絡処理| Boolean[干渉部分のくり抜き]
        Boolean -->|3. 整合性| Consistency[矛盾チェック (浮き/貫通)]
        
        Consistency --> DB_Solid[(二次保管庫: Geometry DB)]
    end

    %% --- 出荷部門 (The Output) ---
    subgraph "Phase 3: 計量と出荷 (Estimation)"
        DB_Solid --> Calc[積算士 (Quantity Surveyor)]
        
        Calc -->|コンクリ体積| Vol[m3 計算]
        Calc -->|型枠面積| Area[m2 計算]
        
        Vol --> Export[Excel / 積算ソフト]
        Area --> Export
        DB_Solid --> View[3D Viewer (Web)]
    end
```

---

## 2. 各部門の役割詳細

### Phase 1: 搬入と検品（今回完成した部分）

* **役割**: 「図面」という曖昧な画像データを、「正確な数値データ」に変換する。
* **肝**: **「ゴミを入れない」**こと。
  * AIが見間違えたデータは、検品係（Verifier/OCR）がその場で突き返す。
  * ここを通ったデータは全て「通り芯に乗っている」「実在する」ことが保証される。

### Phase 2: 加工と組立（これから動かす心臓部）

* **役割**: バラバラの部材データ（柱、梁、壁）を、一つの「建物」として組み上げる。
* **肝**: **「数学（幾何学）で解く」**こと。
  * **包絡（ほうらく）処理**: 柱と梁が重なっている部分を、数学的に計算して「コンクリートが重複しないように」削り取る。
  * **3D化**: 高さ情報を与え、平面図を立体にする。
  * AIの出番はなく、100% 計算ロジック（PostGIS）の世界。

### Phase 3: 計量と出荷（最終目的）

* **役割**: 組み上がった建物から、必要な数量（m3, m2）を算出する。
* **肝**: **「基準に従う」**こと。
  * 0.5m2以下の開口は無視する、などの「積算基準」を適用し、最終的な見積書データを作る。

---

## 結論：現在地と目的地

* **現在地**: Phase 1（搬入）のラインが完成し、最高品質の材料が `DB_Raw` に溜まるようになりました。
* **目的地**: Phase 2（加工）のスイッチを入れ、`DB_Raw` の材料を `DB_Solid`（完成品）に変えること。

ご指摘の通り、**計算（Phase 2）もバックエンドの責任範囲**であり、むしろここからが最も重厚な処理になります。
この全体像（パイプライン）を常に意識して開発を進めます。
