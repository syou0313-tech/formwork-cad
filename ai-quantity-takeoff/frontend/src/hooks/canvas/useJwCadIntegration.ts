/**
 * useJwCadIntegration - JW_CAD操作統合フック
 * 
 * FabricCanvasにJW_CAD風の操作を統合するカスタムフック
 * - 右クリックメニュー無効化
 * - ジェスチャー認識（ズーム/パン）
 * - クリックイベント（任意点/スナップ点）
 */

import { useEffect, useCallback, RefObject } from 'react';
import { Canvas, Point, Rect } from 'fabric';

interface UseJwCadIntegrationProps {
    canvasRef: RefObject<HTMLCanvasElement>;
    fabricCanvas: Canvas | null;
    onZoom?: (zoom: number) => void;
    onPan?: (x: number, y: number) => void;
    enabled?: boolean;
}

export function useJwCadIntegration({
    canvasRef,
    fabricCanvas,
    onZoom,
    onPan,
    enabled = true
}: UseJwCadIntegrationProps) {

    /**
     * 右クリックメニューの無効化
     * JW_CAD風の操作感を実現
     */
    useEffect(() => {
        if (!enabled) return;

        const canvas = canvasRef.current;
        if (!canvas) return;

        const handleContextMenu = (e: MouseEvent) => {
            e.preventDefault();
            return false;
        };

        canvas.addEventListener('contextmenu', handleContextMenu);

        return () => {
            canvas.removeEventListener('contextmenu', handleContextMenu);
        };
    }, [canvasRef, enabled]);

    /**
     * JW_CADジェスチャーイベントのハンドラー
     * Z+A: 全体表示
     * Z+W: 窓拡大
     * Z+P: 前の倍率
     * Z+O: ズームアウト
     */
    const handleJwCadGesture = useCallback((e: CustomEvent) => {
        if (!fabricCanvas || !enabled) return;

        const { type, start, end } = e.detail;

        switch (type) {
            case 'ZOOM_ALL': {
                // 全体表示
                fabricCanvas.setViewportTransform([1, 0, 0, 1, 0, 0]);
                if (onZoom) onZoom(1);
                fabricCanvas.requestRenderAll();
                break;
            }

            case 'ZOOM_OUT': {
                // ズームアウト
                const currentZoom = fabricCanvas.getZoom();
                const newZoom = Math.max(0.1, currentZoom * 0.8);
                const center = fabricCanvas.getCenter();
                fabricCanvas.zoomToPoint(new Point(center.left, center.top), newZoom);
                if (onZoom) onZoom(newZoom);
                fabricCanvas.requestRenderAll();
                break;
            }

            case 'ZOOM_PREV': {
                // 前の倍率（1.0に戻す）
                fabricCanvas.setViewportTransform([1, 0, 0, 1, 0, 0]);
                if (onZoom) onZoom(1);
                fabricCanvas.requestRenderAll();
                break;
            }

            case 'ZOOM_WIN': {
                // 窓拡大（範囲選択でズーム）
                if (start && end) {
                    const rect = {
                        left: Math.min(start.x, end.x),
                        top: Math.min(start.y, end.y),
                        width: Math.abs(end.x - start.x),
                        height: Math.abs(end.y - start.y)
                    };

                    if (rect.width > 10 && rect.height > 10) {
                        const canvasWidth = fabricCanvas.getWidth();
                        const canvasHeight = fabricCanvas.getHeight();
                        const zoomX = canvasWidth / rect.width;
                        const zoomY = canvasHeight / rect.height;
                        const newZoom = Math.min(zoomX, zoomY) * 0.9;

                        fabricCanvas.setViewportTransform([
                            newZoom, 0, 0, newZoom,
                            -rect.left * newZoom,
                            -rect.top * newZoom
                        ]);

                        if (onZoom) onZoom(newZoom);
                        fabricCanvas.requestRenderAll();
                    }
                }
                break;
            }

            default:
                break;
        }
    }, [fabricCanvas, onZoom, enabled]);

    /**
     * JW_CADクリックイベントのハンドラー
     * 左クリック: 任意点
     * 右クリック: スナップ点（赤い□マーカー表示）
     */
    const handleJwCadClick = useCallback((e: CustomEvent) => {
        if (!fabricCanvas || !enabled) return;

        const { type, position, snapPoint } = e.detail;

        // スナップ点の視覚的フィードバック
        if (type === 'RIGHT_SNAP' && snapPoint) {
            // 赤い□マーカーを表示（JW_CAD風）
            const marker = new Rect({
                left: snapPoint.x - 5,
                top: snapPoint.y - 5,
                width: 10,
                height: 10,
                fill: 'transparent',
                stroke: 'red',
                strokeWidth: 2,
                selectable: false,
                evented: false
            });

            fabricCanvas.add(marker);
            fabricCanvas.requestRenderAll();

            // 0.5秒後にマーカーを削除
            setTimeout(() => {
                fabricCanvas.remove(marker);
                fabricCanvas.requestRenderAll();
            }, 500);
        }
    }, [fabricCanvas, enabled]);

    /**
     * イベントリスナーの登録
     */
    useEffect(() => {
        if (!enabled) return;

        window.addEventListener('jwcad:gesture', handleJwCadGesture as EventListener);
        window.addEventListener('jwcad:click', handleJwCadClick as EventListener);

        return () => {
            window.removeEventListener('jwcad:gesture', handleJwCadGesture as EventListener);
            window.removeEventListener('jwcad:click', handleJwCadClick as EventListener);
        };
    }, [handleJwCadGesture, handleJwCadClick, enabled]);

    return {
        isJwCadMode: enabled
    };
}
