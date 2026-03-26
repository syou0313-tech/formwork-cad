/**
 * 🏢 App Store (Federated)
 * 
 * FSD準拠の連邦化されたZustandストア。
 * 各Sliceを統合して単一のストアとして提供。
 * 
 * @module app/store
 * @description FSD Layer: App
 * 
 * ## 組織図イメージ
 * 
 * ```
 * AppStore (経営会議)
 * ├── CanvasSlice (インフラ部署) - Canvasインスタンス管理
 * ├── ToolSlice (ツール部署) - 描画ツール管理
 * └── SelectionSlice (選択部署) - オブジェクト選択管理
 * ```
 * 
 * ## 使用方法
 * 
 * ```typescript
 * // 必要な状態のみを購読（パフォーマンス最適化）
 * const activeTool = useAppStore((state) => state.activeTool);
 * const zoom = useAppStore((state) => state.zoom);
 * 
 * // 複数の値が必要な場合はshallow比較を使用
 * const { activeTool, memberType } = useAppStore(
 *   (state) => ({ activeTool: state.activeTool, memberType: state.memberType }),
 *   shallow
 * );
 * ```
 */

import { create } from 'zustand';

// Entity Slices
import { createCanvasSlice, CanvasSlice } from '@/entities/canvas';

// Feature Slices
import { createToolSlice, ToolSlice } from '@/features/toolbar';
import { createSelectionSlice, SelectionSlice } from '@/features/selection';

/**
 * アプリケーション全体の状態型
 * 全てのSliceを統合
 */
export type AppState = CanvasSlice & ToolSlice & SelectionSlice;

/**
 * 連邦化されたアプリストア
 * 
 * @description
 * 各部署（Slice）の状態を統合して単一のストアとして提供。
 * 各Sliceは独立して管理され、互いに依存しない。
 */
export const useAppStore = create<AppState>()((...a) => ({
    // インフラ部署：Canvasインスタンス管理
    ...createCanvasSlice(...a),

    // ツール部署：描画ツール管理
    ...createToolSlice(...a),

    // 選択部署：オブジェクト選択管理
    ...createSelectionSlice(...a),
}));

/**
 * 既存のuseCanvasStoreとの互換性のためのエイリアス
 * 
 * @deprecated 将来的にはuseAppStoreに統一予定
 */
export const useCanvasStore = useAppStore;

export default useAppStore;
