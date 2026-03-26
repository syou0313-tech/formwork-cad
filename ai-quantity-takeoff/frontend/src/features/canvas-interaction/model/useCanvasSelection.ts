/**
 * 🎯 useCanvasSelection Hook
 * 
 * Canvasオブジェクトの選択操作を管理。
 * 開発憲法2.2準拠: Transient Updates
 * 開発憲法3.2準拠: Ref Mirrorパターン
 * 
 * @module features/canvas-interaction/model/useCanvasSelection
 * @description FSD Layer: Features (ユーザーアクション)
 */

import { useEffect, useCallback } from 'react';
import { Canvas, Object as FabricObject } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';
import { useLatest } from '@/shared/hooks';

export interface UseCanvasSelectionOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** 選択変更時のコールバック */
    onSelectionChange?: (selectedIds: string[]) => void;
    /** オブジェクトクリック時のコールバック */
    onObjectClick?: (obj: FabricObject) => void;
    /** 選択クリア時のコールバック */
    onSelectionClear?: () => void;
}

export interface UseCanvasSelectionReturn {
    /** IDで選択 */
    selectById: (id: string) => void;
    /** 複数IDで選択 */
    selectByIds: (ids: string[]) => void;
    /** 選択解除 */
    clearSelection: () => void;
    /** 全選択 */
    selectAll: () => void;
    /** 選択オブジェクト取得 */
    getSelectedObjects: () => FabricObject[];
}

/**
 * Canvas 選択操作管理フック
 * 
 * @example
 * ```tsx
 * const { selectById, clearSelection } = useCanvasSelection({
 *   fabricRef,
 *   onSelectionChange: (ids) => console.log('Selected:', ids),
 * });
 * ```
 */
export const useCanvasSelection = (
    options: UseCanvasSelectionOptions
): UseCanvasSelectionReturn => {
    const {
        fabricRef,
        onSelectionChange,
        onObjectClick,
        onSelectionClear,
    } = options;

    // Ref Mirrorパターン
    const onSelectionChangeRef = useLatest(onSelectionChange);
    const onObjectClickRef = useLatest(onObjectClick);
    const onSelectionClearRef = useLatest(onSelectionClear);

    // IDで選択
    const selectById = useCallback((id: string) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const obj = canvas.getObjects().find(o => (o as any).id === id);
        if (obj) {
            canvas.setActiveObject(obj);
            canvas.requestRenderAll();

            if (onSelectionChangeRef.current) {
                onSelectionChangeRef.current([id]);
            }
        }
    }, [fabricRef, onSelectionChangeRef]);

    // 複数IDで選択
    const selectByIds = useCallback((ids: string[]) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const objects = canvas.getObjects().filter(o =>
            ids.includes((o as any).id)
        );

        if (objects.length > 0) {
            canvas.discardActiveObject();
            const selection = new (canvas as any).constructor.ActiveSelection(objects, { canvas });
            canvas.setActiveObject(selection);
            canvas.requestRenderAll();

            if (onSelectionChangeRef.current) {
                onSelectionChangeRef.current(ids);
            }
        }
    }, [fabricRef, onSelectionChangeRef]);

    // 選択解除
    const clearSelection = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        canvas.discardActiveObject();
        canvas.requestRenderAll();

        if (onSelectionClearRef.current) {
            onSelectionClearRef.current();
        }
    }, [fabricRef, onSelectionClearRef]);

    // 全選択
    const selectAll = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const objects = canvas.getObjects().filter(o => o.selectable);
        if (objects.length > 0) {
            canvas.discardActiveObject();
            const selection = new (canvas as any).constructor.ActiveSelection(objects, { canvas });
            canvas.setActiveObject(selection);
            canvas.requestRenderAll();

            const ids = objects.map(o => (o as any).id).filter(Boolean);
            if (onSelectionChangeRef.current) {
                onSelectionChangeRef.current(ids);
            }
        }
    }, [fabricRef, onSelectionChangeRef]);

    // 選択オブジェクト取得
    const getSelectedObjects = useCallback((): FabricObject[] => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return [];

        const activeObject = canvas.getActiveObject();
        if (!activeObject) return [];

        if (activeObject.type === 'activeselection') {
            return (activeObject as any).getObjects();
        }
        return [activeObject];
    }, [fabricRef]);

    // 選択イベントリスナー
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const handleSelection = (e: any) => {
            const selected = e.selected || [];
            const ids = selected.map((o: any) => o.id).filter(Boolean);

            if (onSelectionChangeRef.current) {
                onSelectionChangeRef.current(ids);
            }

            if (selected.length === 1 && onObjectClickRef.current) {
                onObjectClickRef.current(selected[0]);
            }
        };

        const handleSelectionCleared = () => {
            if (onSelectionClearRef.current) {
                onSelectionClearRef.current();
            }
            if (onSelectionChangeRef.current) {
                onSelectionChangeRef.current([]);
            }
        };

        canvas.on('selection:created', handleSelection);
        canvas.on('selection:updated', handleSelection);
        canvas.on('selection:cleared', handleSelectionCleared);

        return () => {
            if (isCanvasAlive(canvas)) {
                canvas.off('selection:created', handleSelection);
                canvas.off('selection:updated', handleSelection);
                canvas.off('selection:cleared', handleSelectionCleared);
            }
        };
    }, [fabricRef, onSelectionChangeRef, onObjectClickRef, onSelectionClearRef]);

    return {
        selectById,
        selectByIds,
        clearSelection,
        selectAll,
        getSelectedObjects,
    };
};

export default useCanvasSelection;
