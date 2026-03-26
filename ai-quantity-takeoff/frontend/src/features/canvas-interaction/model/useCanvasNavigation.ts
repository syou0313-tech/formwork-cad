/**
 * 🧭 useCanvasNavigation Hook
 * 
 * Canvasのズーム・パン操作を管理。
 * 開発憲法2.2準拠: Transient Updates (Reactレンダリングバイパス)
 * 開発憲法3.2準拠: Ref Mirrorパターン (Stale Closure対策)
 * 
 * @module features/canvas-interaction/model/useCanvasNavigation
 * @description FSD Layer: Features (ユーザーアクション)
 */

import { useEffect, useCallback, useRef } from 'react';
import { Canvas, Point } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';
import { useLatest } from '@/shared/hooks';

export interface UseCanvasNavigationOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** 最小ズーム倍率 */
    minZoom?: number;
    /** 最大ズーム倍率 */
    maxZoom?: number;
    /** ズーム変更時のコールバック */
    onZoomChange?: (zoom: number) => void;
    /** パン変更時のコールバック */
    onPanChange?: (x: number, y: number) => void;
    /** ホイールズームを有効にするか */
    wheelZoomEnabled?: boolean;
}

export interface UseCanvasNavigationReturn {
    /** 現在のズーム値Ref */
    zoomRef: React.RefObject<number>;
    /** ズームイン */
    zoomIn: () => void;
    /** ズームアウト */
    zoomOut: () => void;
    /** ズームを設定 */
    setZoom: (zoom: number) => void;
    /** 全体表示 */
    fitToView: () => void;
    /** 中央にパン */
    panToCenter: () => void;
}

/**
 * Canvas ナビゲーション（ズーム・パン）管理フック
 * 
 * @description
 * - ホイールズーム
 * - ズームイン/アウト
 * - 全体表示（Fit to View）
 * - パン操作
 * 
 * @example
 * ```tsx
 * const { zoomIn, zoomOut, setZoom } = useCanvasNavigation({
 *   fabricRef,
 *   onZoomChange: (zoom) => console.log('Zoom:', zoom),
 * });
 * ```
 */
export const useCanvasNavigation = (
    options: UseCanvasNavigationOptions
): UseCanvasNavigationReturn => {
    const {
        fabricRef,
        minZoom = 0.1,
        maxZoom = 10,
        onZoomChange,
        onPanChange,
        wheelZoomEnabled = true,
    } = options;

    const zoomRef = useRef(1);

    // Ref Mirrorパターン: コールバックを最新に保つ
    const onZoomChangeRef = useLatest(onZoomChange);
    const onPanChangeRef = useLatest(onPanChange);

    // クランプ関数
    const clampZoom = useCallback((zoom: number) => {
        return Math.min(Math.max(zoom, minZoom), maxZoom);
    }, [minZoom, maxZoom]);

    // ズーム設定（Transient Update）
    const setZoom = useCallback((newZoom: number) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const clampedZoom = clampZoom(newZoom);
        const center = canvas.getCenter();

        canvas.zoomToPoint(new Point(center.left, center.top), clampedZoom);
        canvas.requestRenderAll();

        zoomRef.current = clampedZoom;

        // コールバック（Ref Mirror経由）
        if (onZoomChangeRef.current) {
            onZoomChangeRef.current(clampedZoom);
        }
    }, [fabricRef, clampZoom, onZoomChangeRef]);

    // ズームイン
    const zoomIn = useCallback(() => {
        setZoom(zoomRef.current * 1.2);
    }, [setZoom]);

    // ズームアウト
    const zoomOut = useCallback(() => {
        setZoom(zoomRef.current / 1.2);
    }, [setZoom]);

    // 全体表示
    const fitToView = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const objects = canvas.getObjects();
        if (objects.length === 0) {
            setZoom(1);
            return;
        }

        // 全オブジェクトのバウンディングボックスを計算
        let minX = Infinity, minY = Infinity;
        let maxX = -Infinity, maxY = -Infinity;

        objects.forEach(obj => {
            const bound = obj.getBoundingRect();
            minX = Math.min(minX, bound.left);
            minY = Math.min(minY, bound.top);
            maxX = Math.max(maxX, bound.left + bound.width);
            maxY = Math.max(maxY, bound.top + bound.height);
        });

        const contentWidth = maxX - minX;
        const contentHeight = maxY - minY;
        const canvasWidth = canvas.getWidth();
        const canvasHeight = canvas.getHeight();

        // 余白を考慮したズーム計算
        const padding = 50;
        const scaleX = (canvasWidth - padding * 2) / contentWidth;
        const scaleY = (canvasHeight - padding * 2) / contentHeight;
        const newZoom = clampZoom(Math.min(scaleX, scaleY));

        // 中心にパン
        const centerX = (minX + maxX) / 2;
        const centerY = (minY + maxY) / 2;

        canvas.setViewportTransform([1, 0, 0, 1, 0, 0]);
        canvas.zoomToPoint(new Point(canvasWidth / 2, canvasHeight / 2), newZoom);

        const vpt = canvas.viewportTransform!;
        vpt[4] = canvasWidth / 2 - centerX * newZoom;
        vpt[5] = canvasHeight / 2 - centerY * newZoom;

        canvas.setViewportTransform(vpt);
        canvas.requestRenderAll();

        zoomRef.current = newZoom;
        if (onZoomChangeRef.current) {
            onZoomChangeRef.current(newZoom);
        }
    }, [fabricRef, clampZoom, onZoomChangeRef, setZoom]);

    // 中央にパン
    const panToCenter = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const vpt = canvas.viewportTransform!;
        vpt[4] = 0;
        vpt[5] = 0;
        canvas.setViewportTransform(vpt);
        canvas.requestRenderAll();

        if (onPanChangeRef.current) {
            onPanChangeRef.current(0, 0);
        }
    }, [fabricRef, onPanChangeRef]);

    // ホイールズームイベント
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas) || !wheelZoomEnabled) return;

        const handleWheel = (opt: any) => {
            const e = opt.e as WheelEvent;
            e.preventDefault();
            e.stopPropagation();

            const delta = e.deltaY;
            const pointer = canvas.getPointer(e);
            const zoomFactor = delta > 0 ? 0.9 : 1.1;
            const newZoom = clampZoom(zoomRef.current * zoomFactor);

            canvas.zoomToPoint(new Point(pointer.x, pointer.y), newZoom);
            canvas.requestRenderAll();

            zoomRef.current = newZoom;
            if (onZoomChangeRef.current) {
                onZoomChangeRef.current(newZoom);
            }
        };

        canvas.on('mouse:wheel', handleWheel);
        return () => {
            if (isCanvasAlive(canvas)) {
                canvas.off('mouse:wheel', handleWheel);
            }
        };
    }, [fabricRef, wheelZoomEnabled, clampZoom, onZoomChangeRef]);

    return {
        zoomRef,
        zoomIn,
        zoomOut,
        setZoom,
        fitToView,
        panToCenter,
    };
};

export default useCanvasNavigation;
