/**
 * 🌐 useCanvasVirtualization Hook
 * 
 * Canvas仮想化（レポート第6章 6.3準拠）
 * ビューポート外のオブジェクトを非表示にしてレンダリング負荷を軽減
 * 
 * @module shared/lib/fabric/useCanvasVirtualization
 * @description FSD Layer: Shared
 * 
 * 【実装理由】
 * Reactのリスト仮想化と同様に「ビューポート外のオブジェクトを描画しない」。
 * 可視性チェックで描画コマンドの発行をスキップし、レンダリング負荷を削減。
 */

import { useCallback, useRef, useEffect } from 'react';
import { Canvas, Object as FabricObject, Point } from 'fabric';
import { isCanvasAlive } from './isCanvasAlive';

export interface VirtualizationConfig {
    /** 有効化 */
    enabled: boolean;
    /** ビューポート外マージン（ピクセル） */
    margin?: number;
    /** 更新頻度（ms） */
    updateIntervalMs?: number;
}

export interface UseCanvasVirtualizationOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** 仮想化設定 */
    config?: VirtualizationConfig;
}

export interface UseCanvasVirtualizationReturn {
    /** 可視性を更新 */
    updateVisibility: () => void;
    /** 全オブジェクトを表示 */
    showAll: () => void;
    /** 可視オブジェクト数 */
    visibleCount: number;
    /** 非表示オブジェクト数 */
    hiddenCount: number;
}

/**
 * Canvas仮想化フック
 * 
 * @example
 * ```tsx
 * const { visibleCount, hiddenCount } = useCanvasVirtualization({
 *   fabricRef,
 *   config: { enabled: true, margin: 100 },
 * });
 * 
 * console.log(`Visible: ${visibleCount}, Hidden: ${hiddenCount}`);
 * ```
 */
export const useCanvasVirtualization = (
    options: UseCanvasVirtualizationOptions
): UseCanvasVirtualizationReturn => {
    const { fabricRef, config = { enabled: false, margin: 50, updateIntervalMs: 100 } } = options;
    const visibleCountRef = useRef(0);
    const hiddenCountRef = useRef(0);
    const updateThrottleRef = useRef<number | null>(null);
    const originalVisibilityRef = useRef<Map<FabricObject, boolean>>(new Map());

    // オブジェクトがビューポート内にあるか判定
    const isInViewport = useCallback((obj: FabricObject, canvas: Canvas): boolean => {
        const margin = config.margin ?? 50;
        const vpt = canvas.viewportTransform;
        if (!vpt) return true;

        const zoom = vpt[0];
        const panX = vpt[4];
        const panY = vpt[5];

        const canvasWidth = canvas.width ?? 0;
        const canvasHeight = canvas.height ?? 0;

        // ビューポート境界（Canvas座標系）
        const viewportLeft = -panX / zoom - margin;
        const viewportTop = -panY / zoom - margin;
        const viewportRight = (canvasWidth - panX) / zoom + margin;
        const viewportBottom = (canvasHeight - panY) / zoom + margin;

        // オブジェクトのバウンディングボックス
        const bound = obj.getBoundingRect();
        const objLeft = bound.left;
        const objTop = bound.top;
        const objRight = bound.left + bound.width;
        const objBottom = bound.top + bound.height;

        // 交差判定
        return !(
            objRight < viewportLeft ||
            objLeft > viewportRight ||
            objBottom < viewportTop ||
            objTop > viewportBottom
        );
    }, [config.margin]);

    // 可視性を更新
    const updateVisibility = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas) || !config.enabled) return;

        let visible = 0;
        let hidden = 0;

        canvas.getObjects().forEach((obj: FabricObject) => {
            // 制御用オブジェクト（グリッド等）はスキップ
            if ((obj as any).isControl || (obj as any).isGridLine) return;

            // 元の可視性を保存
            if (!originalVisibilityRef.current.has(obj)) {
                originalVisibilityRef.current.set(obj, obj.visible ?? true);
            }

            const wasVisible = obj.visible;
            const shouldBeVisible = isInViewport(obj, canvas);

            if (shouldBeVisible) {
                obj.visible = true;
                visible++;
            } else {
                obj.visible = false;
                hidden++;
            }

            // 変更があった場合のみdirtyフラグを設定
            if (wasVisible !== obj.visible) {
                obj.dirty = true;
            }
        });

        visibleCountRef.current = visible;
        hiddenCountRef.current = hidden;

        // レンダリング（変更があった場合のみ）
        if (visible > 0 || hidden > 0) {
            canvas.requestRenderAll();
        }
    }, [fabricRef, config.enabled, isInViewport]);

    // 全オブジェクトを表示
    const showAll = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        canvas.getObjects().forEach((obj: FabricObject) => {
            const originalVisible = originalVisibilityRef.current.get(obj) ?? true;
            obj.visible = originalVisible;
            obj.dirty = true;
        });

        originalVisibilityRef.current.clear();
        visibleCountRef.current = canvas.getObjects().length;
        hiddenCountRef.current = 0;

        canvas.requestRenderAll();
    }, [fabricRef]);

    // スロットル付き更新
    const throttledUpdate = useCallback(() => {
        if (updateThrottleRef.current) return;

        updateThrottleRef.current = window.setTimeout(() => {
            updateVisibility();
            updateThrottleRef.current = null;
        }, config.updateIntervalMs ?? 100);
    }, [updateVisibility, config.updateIntervalMs]);

    // イベントリスナー設定
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas) || !config.enabled) return;

        // ビューポート変更時に更新
        const handleViewportChange = () => throttledUpdate();

        canvas.on('after:render', handleViewportChange);

        return () => {
            if (updateThrottleRef.current) {
                clearTimeout(updateThrottleRef.current);
            }
            if (isCanvasAlive(canvas)) {
                canvas.off('after:render', handleViewportChange);
                // 仮想化解除時は全オブジェクトを表示
                showAll();
            }
        };
    }, [fabricRef, config.enabled, throttledUpdate, showAll]);

    return {
        updateVisibility,
        showAll,
        visibleCount: visibleCountRef.current,
        hiddenCount: hiddenCountRef.current,
    };
};

export default useCanvasVirtualization;
