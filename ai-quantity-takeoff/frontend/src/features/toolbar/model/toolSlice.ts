/**
 * 🛠️ Tool Slice
 * 
 * アクティブなツールと部材タイプを管理するZustand Slice。
 * 
 * @module features/toolbar/model/toolSlice
 * @description FSD Layer: Features (機能部署)
 */

import { StateCreator } from 'zustand';

/**
 * 利用可能なツールタイプ
 */
export type ToolType =
    | 'select'
    | 'pan'
    | 'rectangle'
    | 'polygon'
    | 'measure'
    | 'line'
    | 'circle'
    | 'text';

/**
 * 部材タイプ
 */
export type MemberType = 'column' | 'beam' | 'wall' | 'slab';

/**
 * ツール関連の状態型定義
 */
export interface ToolSlice {
    // === Active Tool ===
    /** 現在アクティブなツール */
    activeTool: ToolType;
    /** アクティブなツールを設定 */
    setActiveTool: (tool: ToolType) => void;

    // === Member Type ===
    /** 現在選択されている部材タイプ */
    memberType: MemberType;
    /** 部材タイプを設定 */
    setMemberType: (type: MemberType) => void;

    // === Tool State ===
    /** スナップが有効か */
    snapEnabled: boolean;
    /** スナップの有効/無効を切り替え */
    setSnapEnabled: (enabled: boolean) => void;

    /** グリッド表示が有効か */
    gridVisible: boolean;
    /** グリッド表示を切り替え */
    setGridVisible: (visible: boolean) => void;
}

/**
 * Tool Slice Creator
 * 
 * @description
 * このSliceは「ツール部署」として、描画ツールの状態のみを管理。
 * Canvas自体の状態はCanvasSliceで管理する（関心の分離）。
 */
export const createToolSlice: StateCreator<ToolSlice> = (set) => ({
    // === Active Tool ===
    activeTool: 'select',
    setActiveTool: (tool) => set({ activeTool: tool }),

    // === Member Type ===
    memberType: 'column',
    setMemberType: (type) => set({ memberType: type }),

    // === Tool State ===
    snapEnabled: true,
    setSnapEnabled: (enabled) => set({ snapEnabled: enabled }),

    gridVisible: true,
    setGridVisible: (visible) => set({ gridVisible: visible }),
});

export default createToolSlice;
