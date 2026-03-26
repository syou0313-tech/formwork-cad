/**
 * 🎯 Selection Slice
 * 
 * オブジェクト選択状態を管理するZustand Slice。
 * 
 * @module features/selection/model/selectionSlice
 * @description FSD Layer: Features (機能部署)
 */

import { StateCreator } from 'zustand';

/**
 * 選択関連の状態型定義
 */
export interface SelectionSlice {
    // === Selected Object ===
    /** 現在選択されているオブジェクトのID */
    selectedObjectId: string | null;
    /** 選択オブジェクトIDを設定 */
    setSelectedObjectId: (id: string | null) => void;

    // === Multi-Selection ===
    /** 複数選択されているオブジェクトのID配列 */
    selectedObjectIds: string[];
    /** 複数選択を設定 */
    setSelectedObjectIds: (ids: string[]) => void;
    /** 選択に追加 */
    addToSelection: (id: string) => void;
    /** 選択から除外 */
    removeFromSelection: (id: string) => void;
    /** 選択をクリア */
    clearSelection: () => void;

    // === Hover State ===
    /** ホバー中のオブジェクトID */
    hoveredObjectId: string | null;
    /** ホバー状態を設定 */
    setHoveredObjectId: (id: string | null) => void;
}

/**
 * Selection Slice Creator
 * 
 * @description
 * このSliceは「選択管理部署」として、オブジェクト選択の状態のみを管理。
 * 描画やCanvas操作は別のSliceで管理する（関心の分離）。
 */
export const createSelectionSlice: StateCreator<SelectionSlice> = (set) => ({
    // === Selected Object ===
    selectedObjectId: null,
    setSelectedObjectId: (id) => set({ selectedObjectId: id }),

    // === Multi-Selection ===
    selectedObjectIds: [],
    setSelectedObjectIds: (ids) => set({ selectedObjectIds: ids }),
    addToSelection: (id) => set((state) => ({
        selectedObjectIds: state.selectedObjectIds.includes(id)
            ? state.selectedObjectIds
            : [...state.selectedObjectIds, id]
    })),
    removeFromSelection: (id) => set((state) => ({
        selectedObjectIds: state.selectedObjectIds.filter(i => i !== id)
    })),
    clearSelection: () => set({
        selectedObjectId: null,
        selectedObjectIds: []
    }),

    // === Hover State ===
    hoveredObjectId: null,
    setHoveredObjectId: (id) => set({ hoveredObjectId: id }),
});

export default createSelectionSlice;
