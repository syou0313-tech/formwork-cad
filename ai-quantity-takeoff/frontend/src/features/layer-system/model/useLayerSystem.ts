/**
 * 📚 useLayerSystem Hook
 * 
 * レイヤー管理システム
 * FabricCanvasから抽出されたレイヤー操作群
 * 
 * @module features/layer-system/model/useLayerSystem
 * @description FSD Layer: Features
 * 
 * 移行元: FabricCanvas.tsx の以下の関数
 * - handleAddLayer
 * - handleDeleteLayer
 * - handleToggleLayerVisible
 * - handleToggleLayerLock
 * - handleUpdateLayerColor
 */

import { useCallback, useEffect } from 'react';
import { Canvas, Object as FabricObject } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';

// ============================================================
// 型定義
// ============================================================

export interface Layer {
    id: string;
    name: string;
    visible: boolean;
    locked: boolean;
    color: string;
}

export interface UseLayerSystemOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** 現在のレイヤー一覧 */
    layers: Layer[];
    /** レイヤー追加コールバック */
    onAddLayer: (layer: Layer) => void;
    /** レイヤー削除コールバック */
    onRemoveLayer: (id: string) => void;
    /** レイヤー更新コールバック */
    onUpdateLayer: (id: string, updates: Partial<Layer>) => void;
    /** アノテーション削除コールバック（レイヤー削除時） */
    onAnnotationDelete?: (id: string) => void;
    /** アノテーション一覧 */
    annotations?: Array<{ id: string; layerId?: string }>;
}

export interface UseLayerSystemReturn {
    /** レイヤーを追加 */
    addLayer: (name: string) => void;
    /** レイヤーを削除 */
    deleteLayer: (id: string) => void;
    /** レイヤーの可視性を切り替え */
    toggleVisibility: (id: string) => void;
    /** レイヤーのロック状態を切り替え */
    toggleLock: (id: string) => void;
    /** レイヤーの色を更新 */
    updateColor: (id: string, color: string) => void;
    /** レイヤーにオブジェクトを追加 */
    addObjectToLayer: (obj: FabricObject, layerId: string) => void;
    /** 特定レイヤーのオブジェクトを取得 */
    getObjectsInLayer: (layerId: string) => FabricObject[];
}

// ============================================================
// フック実装
// ============================================================

export const useLayerSystem = (options: UseLayerSystemOptions): UseLayerSystemReturn => {
    const {
        fabricRef,
        layers,
        onAddLayer,
        onRemoveLayer,
        onUpdateLayer,
        onAnnotationDelete,
        annotations = [],
    } = options;

    // ============================================================
    // レイヤー追加
    // ============================================================
    const addLayer = useCallback((name: string) => {
        const newLayer: Layer = {
            id: `layer-${Date.now()}`,
            name,
            visible: true,
            locked: false,
            color: '#000000',
        };
        onAddLayer(newLayer);
        console.log(`📚 [useLayerSystem] Layer added: ${name}`);
    }, [onAddLayer]);

    // ============================================================
    // レイヤー削除
    // ============================================================
    const deleteLayer = useCallback((id: string) => {
        // デフォルトレイヤーは削除不可
        if (id === 'default') {
            console.warn('📚 [useLayerSystem] Cannot delete default layer');
            return;
        }

        // レイヤー内のアノテーションを削除
        if (onAnnotationDelete) {
            annotations.forEach(ann => {
                if (ann.layerId === id) {
                    onAnnotationDelete(ann.id);
                }
            });
        }

        // Canvas内の対象オブジェクトを削除
        const canvas = fabricRef.current;
        if (isCanvasAlive(canvas)) {
            const objectsToRemove = canvas.getObjects().filter(
                (obj: any) => obj.layerId === id
            );
            objectsToRemove.forEach(obj => canvas.remove(obj));
            canvas.requestRenderAll();
        }

        onRemoveLayer(id);
        console.log(`📚 [useLayerSystem] Layer deleted: ${id}`);
    }, [fabricRef, annotations, onAnnotationDelete, onRemoveLayer]);

    // ============================================================
    // 可視性切り替え
    // ============================================================
    const toggleVisibility = useCallback((id: string) => {
        const layer = layers.find(l => l.id === id);
        if (!layer) return;

        const newVisible = !layer.visible;
        onUpdateLayer(id, { visible: newVisible });

        // Canvas内のオブジェクトの可視性を更新
        const canvas = fabricRef.current;
        if (isCanvasAlive(canvas)) {
            canvas.getObjects().forEach((obj: any) => {
                if (obj.layerId === id) {
                    obj.visible = newVisible;
                }
            });
            canvas.requestRenderAll();
        }

        console.log(`📚 [useLayerSystem] Layer visibility toggled: ${id} -> ${newVisible}`);
    }, [fabricRef, layers, onUpdateLayer]);

    // ============================================================
    // ロック切り替え
    // ============================================================
    const toggleLock = useCallback((id: string) => {
        const layer = layers.find(l => l.id === id);
        if (!layer) return;

        const newLocked = !layer.locked;
        onUpdateLayer(id, { locked: newLocked });

        // Canvas内のオブジェクトのロック状態を更新
        const canvas = fabricRef.current;
        if (isCanvasAlive(canvas)) {
            canvas.getObjects().forEach((obj: any) => {
                if (obj.layerId === id) {
                    obj.selectable = !newLocked;
                    obj.evented = !newLocked;
                }
            });
            canvas.requestRenderAll();
        }

        console.log(`📚 [useLayerSystem] Layer lock toggled: ${id} -> ${newLocked}`);
    }, [fabricRef, layers, onUpdateLayer]);

    // ============================================================
    // 色更新
    // ============================================================
    const updateColor = useCallback((id: string, color: string) => {
        onUpdateLayer(id, { color });
        console.log(`📚 [useLayerSystem] Layer color updated: ${id} -> ${color}`);
    }, [onUpdateLayer]);

    // ============================================================
    // オブジェクトをレイヤーに追加
    // ============================================================
    const addObjectToLayer = useCallback((obj: FabricObject, layerId: string) => {
        (obj as any).layerId = layerId;

        const layer = layers.find(l => l.id === layerId);
        if (layer) {
            obj.visible = layer.visible;
            obj.selectable = !layer.locked;
            obj.evented = !layer.locked;
        }
    }, [layers]);

    // ============================================================
    // レイヤー内のオブジェクトを取得
    // ============================================================
    const getObjectsInLayer = useCallback((layerId: string): FabricObject[] => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return [];

        return canvas.getObjects().filter((obj: any) => obj.layerId === layerId);
    }, [fabricRef]);

    return {
        addLayer,
        deleteLayer,
        toggleVisibility,
        toggleLock,
        updateColor,
        addObjectToLayer,
        getObjectsInLayer,
    };
};

export default useLayerSystem;
