/**
 * 🎮 useCanvasInputHandlers Hook
 * 
 * マウス・キーボード入力の統合管理
 * FabricCanvasから抽出された入力ハンドラー群
 * 
 * @module features/canvas-input/model/useCanvasInputHandlers
 * @description FSD Layer: Features
 * 
 * 移行元: FabricCanvas.tsx の以下の関数
 * - handleMouseDown (~180行)
 * - handleMouseMove (~100行)
 * - handleMouseUp (~90行)
 * - handleDblClick (~50行)
 * - handleKeyDown (~80行)
 * - handleMouseOver/Out (~20行)
 */

import { useCallback, useRef, useEffect } from 'react';
import { Canvas, Object as FabricObject, Point } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';
import { useLatest } from '@/shared/hooks/useLatest';

// ============================================================
// 型定義
// ============================================================

export type DrawingTool = 'select' | 'pan' | 'rectangle' | 'polygon' | 'measure' | 'eraser';

export interface DrawingState {
    isDrawing: boolean;
    startPoint: { x: number; y: number } | null;
    currentPoints: number[];
    tempShape: FabricObject | null;
}

export interface UseCanvasInputHandlersOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** 現在のツール */
    currentTool: DrawingTool;
    /** ツール変更コールバック */
    onToolChange?: (tool: DrawingTool) => void;
    /** オブジェクト選択コールバック */
    onSelect?: (id: string | null) => void;
    /** 矩形作成完了コールバック */
    onRectangleComplete?: (points: number[]) => void;
    /** ポリゴン作成完了コールバック */
    onPolygonComplete?: (points: number[]) => void;
    /** 測定完了コールバック */
    onMeasureComplete?: (distance: number) => void;
    /** キャンバスクリックコールバック */
    onCanvasClick?: (pos: { x: number; y: number }) => void;
    /** パン中かどうか */
    isPanning?: boolean;
    /** パン状態変更コールバック */
    onPanningChange?: (isPanning: boolean) => void;
}

export interface UseCanvasInputHandlersReturn {
    /** 描画状態 */
    drawingState: DrawingState;
    /** 描画をキャンセル */
    cancelDrawing: () => void;
    /** 描画を完了 */
    completeDrawing: () => void;
    /** マウス位置（Canvas座標） */
    mousePosition: { x: number; y: number } | null;
}

// ============================================================
// フック実装
// ============================================================

export const useCanvasInputHandlers = (
    options: UseCanvasInputHandlersOptions
): UseCanvasInputHandlersReturn => {
    const {
        fabricRef,
        currentTool,
        onToolChange,
        onSelect,
        onRectangleComplete,
        onPolygonComplete,
        onMeasureComplete,
        onCanvasClick,
        isPanning = false,
        onPanningChange,
    } = options;

    // 状態管理
    const drawingStateRef = useRef<DrawingState>({
        isDrawing: false,
        startPoint: null,
        currentPoints: [],
        tempShape: null,
    });
    const mousePositionRef = useRef<{ x: number; y: number } | null>(null);
    const lastPanPointRef = useRef<{ x: number; y: number } | null>(null);

    // 最新のコールバック参照
    const onSelectRef = useLatest(onSelect);
    const onRectangleCompleteRef = useLatest(onRectangleComplete);
    const onPolygonCompleteRef = useLatest(onPolygonComplete);
    const onCanvasClickRef = useLatest(onCanvasClick);

    // ============================================================
    // マウスダウンハンドラー
    // ============================================================
    const handleMouseDown = useCallback((opt: any) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const pointer = canvas.getScenePoint(opt.e);
        mousePositionRef.current = { x: pointer.x, y: pointer.y };

        // キャンバスクリックコールバック
        if (onCanvasClickRef.current) {
            onCanvasClickRef.current({ x: pointer.x, y: pointer.y });
        }

        // ツール別処理
        switch (currentTool) {
            case 'pan':
                lastPanPointRef.current = { x: opt.e.clientX, y: opt.e.clientY };
                if (onPanningChange) onPanningChange(true);
                break;

            case 'rectangle':
                drawingStateRef.current = {
                    isDrawing: true,
                    startPoint: { x: pointer.x, y: pointer.y },
                    currentPoints: [],
                    tempShape: null,
                };
                break;

            case 'polygon':
                const state = drawingStateRef.current;
                if (!state.isDrawing) {
                    drawingStateRef.current = {
                        isDrawing: true,
                        startPoint: { x: pointer.x, y: pointer.y },
                        currentPoints: [pointer.x, pointer.y],
                        tempShape: null,
                    };
                } else {
                    state.currentPoints.push(pointer.x, pointer.y);
                }
                break;

            case 'select':
            default:
                // デフォルトの選択動作
                break;
        }
    }, [fabricRef, currentTool, onPanningChange, onCanvasClickRef]);

    // ============================================================
    // マウスムーブハンドラー
    // ============================================================
    const handleMouseMove = useCallback((opt: any) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const pointer = canvas.getScenePoint(opt.e);
        mousePositionRef.current = { x: pointer.x, y: pointer.y };

        // パン処理
        if (isPanning && lastPanPointRef.current) {
            const vpt = canvas.viewportTransform;
            if (vpt) {
                const dx = opt.e.clientX - lastPanPointRef.current.x;
                const dy = opt.e.clientY - lastPanPointRef.current.y;
                vpt[4] += dx;
                vpt[5] += dy;
                canvas.requestRenderAll();
                lastPanPointRef.current = { x: opt.e.clientX, y: opt.e.clientY };
            }
        }

        // 矩形描画中のプレビュー
        if (currentTool === 'rectangle' && drawingStateRef.current.isDrawing) {
            // プレビュー描画ロジック（必要に応じて実装）
        }
    }, [fabricRef, currentTool, isPanning]);

    // ============================================================
    // マウスアップハンドラー
    // ============================================================
    const handleMouseUp = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        // パン終了
        if (isPanning) {
            lastPanPointRef.current = null;
            if (onPanningChange) onPanningChange(false);
        }

        // 矩形完了
        if (currentTool === 'rectangle' && drawingStateRef.current.isDrawing) {
            const state = drawingStateRef.current;
            if (state.startPoint && mousePositionRef.current) {
                const points = [
                    state.startPoint.x, state.startPoint.y,
                    mousePositionRef.current.x, state.startPoint.y,
                    mousePositionRef.current.x, mousePositionRef.current.y,
                    state.startPoint.x, mousePositionRef.current.y,
                ];
                if (onRectangleCompleteRef.current) {
                    onRectangleCompleteRef.current(points);
                }
            }
            drawingStateRef.current = {
                isDrawing: false,
                startPoint: null,
                currentPoints: [],
                tempShape: null,
            };
        }
    }, [fabricRef, currentTool, isPanning, onPanningChange, onRectangleCompleteRef]);

    // ============================================================
    // ダブルクリックハンドラー（ポリゴン完了）
    // ============================================================
    const handleDblClick = useCallback(() => {
        if (currentTool === 'polygon' && drawingStateRef.current.isDrawing) {
            const state = drawingStateRef.current;
            if (state.currentPoints.length >= 6 && onPolygonCompleteRef.current) {
                onPolygonCompleteRef.current(state.currentPoints);
            }
            drawingStateRef.current = {
                isDrawing: false,
                startPoint: null,
                currentPoints: [],
                tempShape: null,
            };
        }
    }, [currentTool, onPolygonCompleteRef]);

    // ============================================================
    // キーボードハンドラー
    // ============================================================
    const handleKeyDown = useCallback((e: KeyboardEvent) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        // Escape: 描画キャンセル
        if (e.key === 'Escape') {
            if (drawingStateRef.current.isDrawing) {
                drawingStateRef.current = {
                    isDrawing: false,
                    startPoint: null,
                    currentPoints: [],
                    tempShape: null,
                };
                canvas.requestRenderAll();
            }
        }

        // Delete: 選択オブジェクト削除
        if (e.key === 'Delete' || e.key === 'Backspace') {
            const activeObjects = canvas.getActiveObjects();
            if (activeObjects.length > 0) {
                activeObjects.forEach(obj => {
                    if ((obj as any).selectable !== false) {
                        canvas.remove(obj);
                    }
                });
                canvas.discardActiveObject();
                canvas.requestRenderAll();
            }
        }

        // Space: 一時的にパンツールに切り替え
        if (e.key === ' ' && !e.repeat) {
            e.preventDefault();
            if (onToolChange && currentTool !== 'pan') {
                onToolChange('pan');
            }
        }
    }, [fabricRef, currentTool, onToolChange]);

    // ============================================================
    // イベントリスナー登録
    // ============================================================
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        canvas.on('mouse:down', handleMouseDown);
        canvas.on('mouse:move', handleMouseMove);
        canvas.on('mouse:up', handleMouseUp);
        canvas.on('mouse:dblclick', handleDblClick);

        // キーボードイベント
        window.addEventListener('keydown', handleKeyDown);

        return () => {
            if (isCanvasAlive(canvas)) {
                canvas.off('mouse:down', handleMouseDown);
                canvas.off('mouse:move', handleMouseMove);
                canvas.off('mouse:up', handleMouseUp);
                canvas.off('mouse:dblclick', handleDblClick);
            }
            window.removeEventListener('keydown', handleKeyDown);
        };
    }, [fabricRef, handleMouseDown, handleMouseMove, handleMouseUp, handleDblClick, handleKeyDown]);

    // ============================================================
    // 公開API
    // ============================================================
    const cancelDrawing = useCallback(() => {
        drawingStateRef.current = {
            isDrawing: false,
            startPoint: null,
            currentPoints: [],
            tempShape: null,
        };
        const canvas = fabricRef.current;
        if (isCanvasAlive(canvas)) {
            canvas.requestRenderAll();
        }
    }, [fabricRef]);

    const completeDrawing = useCallback(() => {
        if (currentTool === 'polygon') {
            handleDblClick();
        }
    }, [currentTool, handleDblClick]);

    return {
        drawingState: drawingStateRef.current,
        cancelDrawing,
        completeDrawing,
        mousePosition: mousePositionRef.current,
    };
};

export default useCanvasInputHandlers;
