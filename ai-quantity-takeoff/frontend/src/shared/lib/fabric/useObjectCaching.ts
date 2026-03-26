/**
 * 🎨 useObjectCaching Hook
 * 
 * オブジェクトキャッシング最適化（レポート第6章 6.2準拠）
 * 
 * @module shared/lib/fabric/useObjectCaching
 * @description FSD Layer: Shared
 * 
 * 【実装理由】
 * - 頻繁に変更されない静的オブジェクトはキャッシュを有効化
 * - 多数のオブジェクトはグループ化して単一キャッシュに
 * - スケーリング中はキャッシュ再生成を抑制
 */

import { useCallback, useRef, useEffect } from 'react';
import { Canvas, Object as FabricObject, Group } from 'fabric';
import { isCanvasAlive } from './isCanvasAlive';

export interface CachingStrategy {
    /** 静的オブジェクトのキャッシュを有効化 */
    enableStaticCaching: boolean;
    /** 操作中のキャッシュ再生成を抑制 */
    suppressCacheOnInteraction: boolean;
    /** キャッシュサイズ上限（ピクセル） */
    maxCacheSizePixels?: number;
}

export interface UseObjectCachingOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** キャッシング戦略 */
    strategy?: CachingStrategy;
}

export interface UseObjectCachingReturn {
    /** オブジェクトのキャッシュを有効化 */
    enableCaching: (obj: FabricObject) => void;
    /** オブジェクトのキャッシュを無効化 */
    disableCaching: (obj: FabricObject) => void;
    /** 全オブジェクトに最適キャッシュ設定を適用 */
    optimizeAllCaching: () => void;
    /** 操作開始時に呼び出し（キャッシュ抑制） */
    onInteractionStart: () => void;
    /** 操作終了時に呼び出し（キャッシュ復元） */
    onInteractionEnd: () => void;
    /** 静的オブジェクトをグループ化してキャッシュ効率化 */
    groupStaticObjects: (objects: FabricObject[]) => Group | null;
}

/**
 * オブジェクトキャッシング最適化フック
 * 
 * @example
 * ```tsx
 * const { optimizeAllCaching, onInteractionStart, onInteractionEnd } = useObjectCaching({
 *   fabricRef,
 *   strategy: { enableStaticCaching: true, suppressCacheOnInteraction: true },
 * });
 * 
 * // 初期化後にキャッシュ最適化
 * optimizeAllCaching();
 * 
 * // ドラッグ開始時
 * canvas.on('object:moving', () => onInteractionStart());
 * canvas.on('object:modified', () => onInteractionEnd());
 * ```
 */
export const useObjectCaching = (options: UseObjectCachingOptions): UseObjectCachingReturn => {
    const { fabricRef, strategy = { enableStaticCaching: true, suppressCacheOnInteraction: true } } = options;
    const originalCacheSettingsRef = useRef<Map<FabricObject, boolean>>(new Map());
    const interactionInProgressRef = useRef(false);

    // オブジェクトのキャッシュを有効化
    const enableCaching = useCallback((obj: FabricObject) => {
        if (obj) {
            obj.objectCaching = true;
            obj.noScaleCache = false;
            obj.dirty = true;
        }
    }, []);

    // オブジェクトのキャッシュを無効化
    const disableCaching = useCallback((obj: FabricObject) => {
        if (obj) {
            obj.objectCaching = false;
            obj.dirty = true;
        }
    }, []);

    // 全オブジェクトに最適キャッシュ設定を適用
    const optimizeAllCaching = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        canvas.getObjects().forEach((obj: FabricObject) => {
            // 静的オブジェクト（選択不可）はキャッシュを強化
            if (!obj.selectable) {
                obj.objectCaching = true;
                obj.noScaleCache = true; // スケーリング時もキャッシュ再生成しない
            } else {
                obj.objectCaching = strategy.enableStaticCaching;
                obj.noScaleCache = false;
            }
            obj.dirty = true;
        });

        canvas.requestRenderAll();
        console.log('🎨 [useObjectCaching] Optimized caching for all objects');
    }, [fabricRef, strategy.enableStaticCaching]);

    // 操作開始時（キャッシュ再生成を抑制）
    const onInteractionStart = useCallback(() => {
        if (!strategy.suppressCacheOnInteraction) return;
        if (interactionInProgressRef.current) return;

        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        interactionInProgressRef.current = true;
        originalCacheSettingsRef.current.clear();

        // アクティブオブジェクトのキャッシュ設定を保存して無効化
        const activeObjects = canvas.getActiveObjects();
        activeObjects.forEach((obj: FabricObject) => {
            originalCacheSettingsRef.current.set(obj, obj.objectCaching ?? true);
            obj.objectCaching = false;
            obj.noScaleCache = true; // スケーリング中はキャッシュ再生成しない
        });
    }, [fabricRef, strategy.suppressCacheOnInteraction]);

    // 操作終了時（キャッシュ設定を復元）
    const onInteractionEnd = useCallback(() => {
        if (!strategy.suppressCacheOnInteraction) return;
        if (!interactionInProgressRef.current) return;

        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        interactionInProgressRef.current = false;

        // キャッシュ設定を復元
        originalCacheSettingsRef.current.forEach((wasEnabled, obj) => {
            obj.objectCaching = wasEnabled;
            obj.noScaleCache = false;
            obj.dirty = true;
        });
        originalCacheSettingsRef.current.clear();

        canvas.requestRenderAll();
    }, [fabricRef, strategy.suppressCacheOnInteraction]);

    // 静的オブジェクトをグループ化
    const groupStaticObjects = useCallback((objects: FabricObject[]): Group | null => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas) || objects.length === 0) return null;

        // オブジェクトをCanvasから削除
        objects.forEach(obj => canvas.remove(obj));

        // グループ化
        const group = new Group(objects, {
            selectable: false,
            evented: false,
            objectCaching: true,
            noScaleCache: true,
        });

        canvas.add(group);
        canvas.requestRenderAll();

        console.log(`🎨 [useObjectCaching] Grouped ${objects.length} objects into single cached group`);
        return group;
    }, [fabricRef]);

    // イベントリスナー設定
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        if (strategy.suppressCacheOnInteraction) {
            canvas.on('object:moving', onInteractionStart);
            canvas.on('object:scaling', onInteractionStart);
            canvas.on('object:rotating', onInteractionStart);
            canvas.on('object:modified', onInteractionEnd);
        }

        return () => {
            if (isCanvasAlive(canvas)) {
                canvas.off('object:moving', onInteractionStart);
                canvas.off('object:scaling', onInteractionStart);
                canvas.off('object:rotating', onInteractionStart);
                canvas.off('object:modified', onInteractionEnd);
            }
        };
    }, [fabricRef, strategy.suppressCacheOnInteraction, onInteractionStart, onInteractionEnd]);

    return {
        enableCaching,
        disableCaching,
        optimizeAllCaching,
        onInteractionStart,
        onInteractionEnd,
        groupStaticObjects,
    };
};

export default useObjectCaching;
