# 🏗️ Architecture Documentation

**Project**: AI Quantity Takeoff - Canvas Editor
**Architecture**: Feature-Sliced Design (FSD)
**Last Updated**: 2026-01-02

---

## Layer Structure

```
src/
├── app/              # 🏢 Application Layer
│   └── store/        #    - appStore.ts (Federated Zustand)
│
├── pages/            # 📄 Pages Layer (Thin)
│   └── editor/       #    - ルーティング対応画面
│
├── widgets/          # 🧩 Widgets Layer
│   ├── canvas-area/  #    - Canvasワークスペース
│   ├── toolbar/      #    - ツールバー
│   └── layer-panel/  #    - レイヤーパネル
│
├── features/         # ⚡ Features Layer (動詞)
│   ├── toolbar/      #    - ToolSlice (ツール選択)
│   ├── selection/    #    - SelectionSlice (オブジェクト選択)
│   ├── canvas-interaction/ # - 入力ハンドリング
│   ├── spatial-rendering/  # - 2D描画
│   ├── layer-manager/      # - レイヤー管理
│   └── history/            # - Undo/Redo
│
├── entities/         # 📦 Entities Layer (名詞)
│   ├── canvas/       #    - CanvasSlice (インスタンス管理)
│   └── shape/        #    - 図形データモデル
│
└── shared/           # 🔧 Shared Layer (インフラ)
    ├── lib/
    │   └── fabric/   #    - isCanvasAlive, useFabricCanvas
    ├── hooks/        #    - useLatest (Stale Closure対策)
    └── ui/           #    - 共通UIコンポーネント
```

---

## Slice Inventory

### Entities (ビジネスモデル)

| Slice | 責務 | Status |
|-------|------|--------|
| `canvas` | Canvasインスタンス、Zoom、Scale | ✅ 実装済 |
| `shape` | 図形データモデル | ⏳ 未実装 |

### Features (ユーザーアクション)

| Slice | 責務 | Status |
|-------|------|--------|
| `toolbar` | ツール選択、部材タイプ | ✅ 実装済 |
| `selection` | オブジェクト選択状態 | ✅ 実装済 |
| `canvas-interaction` | マウス/キーボード入力 | ⏳ 未実装 |
| `spatial-rendering` | 2D描画ロジック | ⏳ 未実装 |
| `layer-manager` | レイヤー管理 | ⏳ 未実装 |
| `history` | Undo/Redo | ⏳ 未実装 |

### Shared (インフラ)

| Module | 責務 | Status |
|--------|------|--------|
| `lib/fabric` | Canvas生存確認、ライフサイクル管理 | ✅ 実装済 |
| `hooks` | useLatest (Stale Closure対策) | ✅ 実装済 |

---

## Dependency Rules

```mermaid
graph TD
    App[app/] --> Pages[pages/]
    Pages --> Widgets[widgets/]
    Widgets --> Features[features/]
    Features --> Entities[entities/]
    Entities --> Shared[shared/]
    
    style App fill:#e74c3c
    style Pages fill:#e67e22
    style Widgets fill:#f1c40f
    style Features fill:#2ecc71
    style Entities fill:#3498db
    style Shared fill:#9b59b6
```

**Dependency Direction**: `app → pages → widgets → features → entities → shared`

**Forbidden**:

- 下位 → 上位へのimport
- 同一レイヤー内スライス間import
- index.ts以外からのディープインポート

---

## State Management

### Zustand Slices (Federated Store)

```typescript
// app/store/appStore.ts
export type AppState = CanvasSlice & ToolSlice & SelectionSlice;

export const useAppStore = create<AppState>()((...a) => ({
    ...createCanvasSlice(...a),    // entities/canvas
    ...createToolSlice(...a),       // features/toolbar
    ...createSelectionSlice(...a),  // features/selection
}));
```

### Performance Pattern: Transient Updates

```typescript
// ❌ React レンダリングを発生させる
const color = useAppStore(state => state.activeColor);

// ✅ Reactをバイパスして直接Canvas操作
useEffect(() => {
    const unsub = useAppStore.subscribe(
        state => state.activeColor,
        (color) => fabricRef.current?.set('fill', color)
    );
    return unsub;
}, []);
```

---

## Migration Progress

| Component | Lines | Target | Status |
|-----------|-------|--------|--------|
| FabricCanvas.tsx | 3,878 | 400-600 | 🔄 41行削減済 |
| useSpatialData.ts | 962 | 200-300 | ⏳ 未着手 |
