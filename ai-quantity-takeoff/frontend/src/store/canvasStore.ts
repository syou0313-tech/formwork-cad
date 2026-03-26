import { create } from 'zustand';

// Layer型定義（FabricCanvas.tsxから移動）
export interface Layer {
    id: string;
    name: string;
    visible: boolean;
    locked: boolean;
    color: string;
}

interface CanvasStore {
    // 選択中のオブジェクト
    selectedObjectId: string | null;
    setSelectedObjectId: (id: string | null) => void;

    // アクティブなツール
    activeTool: 'select' | 'pan' | 'rectangle' | 'polygon' | 'measure' | 'line' | 'circle' | 'text';
    setActiveTool: (tool: CanvasStore['activeTool']) => void;

    // 部材タイプ（柱/梁/壁/スラブ）
    memberType: 'column' | 'beam' | 'wall' | 'slab';
    setMemberType: (type: CanvasStore['memberType']) => void;

    // ズーム
    zoom: number;
    setZoom: (zoom: number) => void;

    // レイヤー
    layers: Layer[];
    activeLayerId: string;
    setLayers: (layers: Layer[]) => void;
    setActiveLayerId: (id: string) => void;
    addLayer: (layer: Layer) => void;
    removeLayer: (id: string) => void;
    updateLayer: (id: string, updates: Partial<Layer>) => void;

    // レイヤーパネルの表示状態
    showLayerPanel: boolean;
    setShowLayerPanel: (show: boolean) => void;

    // Undo/Redoスタック
    undoStack: string[];
    redoStack: string[];
    historyStep: number;
    pushHistory: (json: string) => void;
    undo: () => string | null;
    redo: () => string | null;
    clearHistory: () => void;

    // 2D/3D同期の基盤
    scale: number; // ピクセル/メートル変換係数
    setScale: (scale: number) => void;
    viewportTransform: number[]; // Fabric.jsのviewportTransform [a, b, c, d, e, f]
    setViewportTransform: (transform: number[]) => void;

    // AI表示制御
    aiOpacity: number;
    setAiOpacity: (opacity: number) => void;
}

export const useCanvasStore = create<CanvasStore>((set, get) => ({
    // 選択中のオブジェクト
    selectedObjectId: null,
    setSelectedObjectId: (id) => set({ selectedObjectId: id }),

    // アクティブなツール
    activeTool: 'select',
    setActiveTool: (tool) => set({ activeTool: tool }),

    // 部材タイプ
    memberType: 'column',
    setMemberType: (type) => set({ memberType: type }),

    // ズーム
    zoom: 1,
    setZoom: (zoom) => set({ zoom: zoom }),

    // レイヤー（初期値）
    layers: [
        { id: 'ai-detection', name: 'AI自動認識', visible: true, locked: false, color: '#FF0000' },
        { id: 'manual-drawing', name: '手動作図', visible: true, locked: false, color: '#000000' },
        { id: 'dimensions', name: '寸法線', visible: true, locked: false, color: '#0000FF' },
        { id: 'annotations', name: '注釈', visible: true, locked: false, color: '#00AA00' },
        { id: 'default', name: 'デフォルト', visible: true, locked: false, color: '#666666' }
    ],
    activeLayerId: 'manual-drawing',
    setLayers: (layers) => set({ layers }),
    setActiveLayerId: (id) => set({ activeLayerId: id }),
    addLayer: (layer) => set((state) => ({ layers: [...state.layers, layer] })),
    removeLayer: (id) => set((state) => ({
        layers: state.layers.filter(l => l.id !== id)
    })),
    updateLayer: (id, updates) => set((state) => ({
        layers: state.layers.map(l => l.id === id ? { ...l, ...updates } : l)
    })),

    // レイヤーパネルの表示状態
    showLayerPanel: false,
    setShowLayerPanel: (show) => set({ showLayerPanel: show }),

    // Undo/Redoスタック
    undoStack: [],
    redoStack: [],
    historyStep: -1,

    pushHistory: (json) => set((state) => {
        const newStack = state.undoStack.slice(0, state.historyStep + 1);
        newStack.push(json);
        // 履歴を20件に制限
        if (newStack.length > 20) {
            newStack.shift();
            return {
                undoStack: newStack,
                redoStack: [],
                historyStep: newStack.length - 1
            };
        }
        return {
            undoStack: newStack,
            redoStack: [],
            historyStep: newStack.length - 1
        };
    }),

    undo: () => {
        const state = get();
        if (state.historyStep <= 0) return null;

        const prevStep = state.historyStep - 1;
        const json = state.undoStack[prevStep];

        set({
            historyStep: prevStep,
            redoStack: [...state.redoStack, state.undoStack[state.historyStep]]
        });

        return json;
    },

    redo: () => {
        const state = get();
        if (state.redoStack.length === 0) return null;

        const json = state.redoStack[state.redoStack.length - 1];
        const newRedoStack = state.redoStack.slice(0, -1);

        set({
            historyStep: state.historyStep + 1,
            redoStack: newRedoStack
        });

        return json;
    },

    clearHistory: () => set({
        undoStack: [],
        redoStack: [],
        historyStep: -1
    }),

    // 2D/3D同期の基盤
    scale: 100, // デフォルト: 100ピクセル = 1メートル
    setScale: (scale) => set({ scale }),

    viewportTransform: [1, 0, 0, 1, 0, 0], // 初期値: 単位行列
    setViewportTransform: (transform) => set({ viewportTransform: transform }),

    // AI表示制御
    aiOpacity: 0.5,
    setAiOpacity: (opacity: number) => set({ aiOpacity: opacity }),
}));
