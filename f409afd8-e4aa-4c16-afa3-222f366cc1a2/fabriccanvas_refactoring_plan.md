# FabricCanvas リファクタリング計画

## 目標

FabricCanvas.tsx（2409行）を複数のカスタムフックに分割し、**最高品質のシステム**を実現する。

### 達成すべき品質指標

- ✅ 保守性: 各ファイル200-300行以内
- ✅ 拡張性: 新機能追加が容易
- ✅ テスト容易性: 単体テスト可能
- ✅ 可読性: 責務が明確

---

## 現状分析

### FabricCanvas.tsx の構造

```
Total: 2409行

1. State管理 (100行)
   - Canvas state
   - Tool state
   - Layer state
   - Zoom state

2. Canvas初期化 (200行)
   - Fabric.js setup
   - Image loading
   - Event listeners

3. ツール実装 (500行)
   - Select tool
   - Rectangle tool
   - Polygon tool
   - Measure tool
   - Line tool
   - Circle tool
   - Text tool

4. レイヤー管理 (300行)
   - Layer CRUD
   - Visibility toggle
   - Lock/Unlock

5. Undo/Redo (200行)
   - History management
   - State snapshots

6. スナップ機能 (300行)
   - Vertex snapping
   - Grid snapping

7. UI Components (800行)
   - Toolbar
   - Inspector
   - Context menu
   - Dialogs
```

---

## リファクタリング設計

### 新しいファイル構造

```
frontend/src/
├── components/
│   └── FabricCanvas.tsx (メインコンポーネント: 300行)
│
├── hooks/
│   ├── canvas/
│   │   ├── useFabricCanvas.ts (Canvas初期化: 200行)
│   │   ├── useFabricTools.ts (ツール管理: 300行)
│   │   ├── useFabricLayers.ts (レイヤー管理: 200行)
│   │   ├── useFabricHistory.ts (Undo/Redo: 150行)
│   │   ├── useFabricSnap.ts (スナップ機能: 200行)
│   │   └── useJwCadIntegration.ts (JW_CAD統合: 150行) ← 新規
│   │
│   └── useJwCadInput.ts (既存: 316行)
│
└── utils/
    ├── SnapEngine.ts (既存)
    └── GeometryEngine.ts (既存)
```

---

## 実装計画

### Phase 1: カスタムフック作成（優先度: 高）

#### 1.1 useFabricCanvas.ts

```typescript
/**
 * Canvas初期化とライフサイクル管理
 */
export function useFabricCanvas({
    canvasRef,
    imageUrl,
    width,
    height
}: UseFabricCanvasProps) {
    const [fabricCanvas, setFabricCanvas] = useState<Canvas | null>(null);
    const [isLoaded, setIsLoaded] = useState(false);
    
    // Canvas初期化
    useEffect(() => {
        // Fabric.js setup
        // Image loading
        // Event listeners
    }, [imageUrl]);
    
    return {
        fabricCanvas,
        isLoaded,
        zoom,
        setZoom,
        pan,
        setPan
    };
}
```

**責務**:

- Fabric.js Canvasの初期化
- 画像の読み込み
- ズーム/パン管理
- Canvas破棄

---

#### 1.2 useFabricTools.ts

```typescript
/**
 * ツール管理（Select, Rectangle, Polygon等）
 */
export function useFabricTools({
    fabricCanvas,
    activeLayerId
}: UseFabricToolsProps) {
    const [tool, setTool] = useState<ToolType>('select');
    const [isDrawing, setIsDrawing] = useState(false);
    
    // ツール切り替え
    const switchTool = useCallback((newTool: ToolType) => {
        // ツール固有の初期化
    }, [fabricCanvas]);
    
    // 描画イベント
    const handleMouseDown = useCallback((e) => {
        switch (tool) {
            case 'rectangle': /* ... */
            case 'polygon': /* ... */
            case 'measure': /* ... */
        }
    }, [tool, fabricCanvas]);
    
    return {
        tool,
        setTool: switchTool,
        isDrawing,
        handleMouseDown,
        handleMouseMove,
        handleMouseUp
    };
}
```

**責務**:

- ツール状態管理
- 描画イベント処理
- ツール固有のロジック

---

#### 1.3 useFabricLayers.ts

```typescript
/**
 * レイヤー管理
 */
export function useFabricLayers({
    fabricCanvas,
    initialLayers
}: UseFabricLayersProps) {
    const [layers, setLayers] = useState<Layer[]>(initialLayers);
    const [activeLayerId, setActiveLayerId] = useState<string>('manual-drawing');
    
    // レイヤー操作
    const addLayer = useCallback((layer: Layer) => {
        setLayers(prev => [...prev, layer]);
    }, []);
    
    const toggleVisibility = useCallback((layerId: string) => {
        // レイヤーの表示/非表示
    }, [fabricCanvas]);
    
    return {
        layers,
        activeLayerId,
        setActiveLayerId,
        addLayer,
        removeLayer,
        toggleVisibility,
        toggleLock
    };
}
```

**責務**:

- レイヤーCRUD
- 表示/非表示切り替え
- ロック/アンロック

---

#### 1.4 useFabricHistory.ts

```typescript
/**
 * Undo/Redo管理
 */
export function useFabricHistory({
    fabricCanvas
}: UseFabricHistoryProps) {
    const [history, setHistory] = useState<string[]>([]);
    const [historyStep, setHistoryStep] = useState(-1);
    
    const saveState = useCallback(() => {
        const json = fabricCanvas?.toJSON();
        // 履歴に追加
    }, [fabricCanvas]);
    
    const undo = useCallback(() => {
        // 1つ前の状態に戻る
    }, [history, historyStep]);
    
    const redo = useCallback(() => {
        // 1つ先の状態に進む
    }, [history, historyStep]);
    
    return {
        canUndo: historyStep > 0,
        canRedo: historyStep < history.length - 1,
        undo,
        redo,
        saveState
    };
}
```

**責務**:

- 履歴管理
- Undo/Redo実装
- 状態スナップショット

---

#### 1.5 useFabricSnap.ts

```typescript
/**
 * スナップ機能
 */
export function useFabricSnap({
    fabricCanvas,
    snapEnabled,
    snapThreshold
}: UseFabricSnapProps) {
    const [activeSnapPoint, setActiveSnapPoint] = useState<Point | null>(null);
    
    const findSnapPoint = useCallback((point: Point) => {
        if (!snapEnabled) return point;
        
        // 既存のSnapEngineを使用
        const snapped = findNearestVertex(point, fabricCanvas, snapThreshold);
        return snapped || point;
    }, [fabricCanvas, snapEnabled, snapThreshold]);
    
    return {
        activeSnapPoint,
        findSnapPoint,
        showSnapMarker,
        hideSnapMarker
    };
}
```

**責務**:

- スナップ点検出
- スナップマーカー表示
- グリッドスナップ

---

#### 1.6 useJwCadIntegration.ts（新規）

```typescript
/**
 * JW_CAD操作統合
 */
export function useJwCadIntegration({
    canvasRef,
    fabricCanvas,
    onZoom,
    onPan
}: UseJwCadIntegrationProps) {
    // 右クリックメニュー無効化
    useEffect(() => {
        const canvas = canvasRef.current;
        if (!canvas) return;
        
        const handleContextMenu = (e: MouseEvent) => {
            e.preventDefault();
        };
        
        canvas.addEventListener('contextmenu', handleContextMenu);
        return () => canvas.removeEventListener('contextmenu', handleContextMenu);
    }, [canvasRef]);
    
    // JW_CADジェスチャーイベント
    useEffect(() => {
        const handleGesture = (e: CustomEvent) => {
            const { type } = e.detail;
            
            switch (type) {
                case 'ZOOM_ALL':
                    // 全体表示
                    break;
                case 'ZOOM_OUT':
                    // ズームアウト
                    break;
            }
        };
        
        window.addEventListener('jwcad:gesture', handleGesture as EventListener);
        return () => window.removeEventListener('jwcad:gesture', handleGesture as EventListener);
    }, [fabricCanvas, onZoom]);
    
    return {
        isJwCadMode: true
    };
}
```

**責務**:

- 右クリックメニュー無効化
- JW_CADジェスチャー処理
- JW_CADクリックイベント処理

---

### Phase 2: FabricCanvas.tsx のリファクタリング

#### 2.1 新しいFabricCanvas.tsx

```typescript
export default function FabricCanvas(props: FabricCanvasProps) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    
    // カスタムフックの使用
    const canvas = useFabricCanvas({
        canvasRef,
        imageUrl: props.imageUrl,
        width: props.width,
        height: props.height
    });
    
    const tools = useFabricTools({
        fabricCanvas: canvas.fabricCanvas,
        activeLayerId: layers.activeLayerId
    });
    
    const layers = useFabricLayers({
        fabricCanvas: canvas.fabricCanvas,
        initialLayers: DEFAULT_LAYERS
    });
    
    const history = useFabricHistory({
        fabricCanvas: canvas.fabricCanvas
    });
    
    const snap = useFabricSnap({
        fabricCanvas: canvas.fabricCanvas,
        snapEnabled: true,
        snapThreshold: 10
    });
    
    const jwCad = useJwCadIntegration({
        canvasRef,
        fabricCanvas: canvas.fabricCanvas,
        onZoom: canvas.setZoom,
        onPan: canvas.setPan
    });
    
    // UIレンダリング
    return (
        <div>
            <Toolbar tool={tools.tool} onToolChange={tools.setTool} />
            <canvas ref={canvasRef} />
            <LayerPanel layers={layers.layers} />
            <InspectorPanel />
        </div>
    );
}
```

**メリット**:

- メインコンポーネントが300行以下
- 責務が明確
- テスト容易
- 拡張が容易

---

## 実装順序

### Step 1: カスタムフック作成（1時間）

1. ✅ useFabricCanvas.ts
2. ✅ useFabricTools.ts
3. ✅ useFabricLayers.ts
4. ✅ useFabricHistory.ts
5. ✅ useFabricSnap.ts
6. ✅ useJwCadIntegration.ts

### Step 2: FabricCanvas.tsx リファクタリング（30分）

1. ✅ カスタムフックのインポート
2. ✅ 既存コードの移行
3. ✅ UIレンダリングの整理

### Step 3: テスト・検証（30分）

1. ✅ ビルド検証
2. ✅ 動作確認
3. ✅ E2Eテスト

---

## リスク管理

### リスク1: 既存機能の破壊

**対策**: 段階的移行

- 1つのフックずつ作成
- 各ステップでビルド検証
- 動作確認

### リスク2: パフォーマンス低下

**対策**: useCallbackとuseMemoの活用

- 不要な再レンダリングを防止
- メモ化を適切に使用

### リスク3: 時間超過

**対策**: 優先順位付け

- 最重要: useJwCadIntegration
- 重要: useFabricCanvas, useFabricTools
- 中: useFabricLayers, useFabricHistory

---

## 期待される効果

### 保守性

- ✅ 各ファイル200-300行
- ✅ 責務が明確
- ✅ 変更箇所の特定が容易

### 拡張性

- ✅ 新機能追加が容易
- ✅ フック単位で機能追加
- ✅ 既存コードへの影響最小

### テスト容易性

- ✅ フック単位でテスト可能
- ✅ モック化が容易
- ✅ 単体テストの作成が簡単

### 可読性

- ✅ コードの意図が明確
- ✅ 新規メンバーの理解が容易
- ✅ ドキュメント化が容易

---

## 成功基準

1. ✅ ビルド成功（Exit code: 0）
2. ✅ TypeScriptエラー: 0件
3. ✅ 既存機能が全て動作
4. ✅ JW_CAD操作が統合
5. ✅ パフォーマンス低下なし

---

## 次のステップ

実装を開始しますか？

**推奨アプローチ**:

1. useJwCadIntegration.ts から開始（最重要）
2. useFabricCanvas.ts（基盤）
3. useFabricTools.ts（コア機能）
4. 残りのフック
5. FabricCanvas.tsx リファクタリング

時間: 約2-3時間
リスク: 中（段階的実装で管理）
効果: 最大（最高品質のシステム）

実装を開始しますか？
