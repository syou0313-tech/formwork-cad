/**
 * 🪝 useFabricCanvas Hook
 * 
 * Fabric.js Canvasのライフサイクルを管理するインフラフック。
 * 初期化、破棄、ゾンビ防止を一箇所に集約。
 * 
 * @module shared/lib/fabric/useFabricCanvas
 * @description FSD Layer: Shared (Infrastructure)
 */

import { useEffect, useRef, useState, useCallback } from 'react';
import { Canvas, CanvasOptions } from 'fabric';
import { isCanvasAlive } from './isCanvasAlive';

export interface UseFabricCanvasOptions extends Partial<CanvasOptions> {
    /** Canvas作成後に呼ばれるコールバック */
    onReady?: (canvas: Canvas) => void;
    /** Canvas破棄前に呼ばれるコールバック */
    onBeforeDispose?: (canvas: Canvas) => void;
}

export interface UseFabricCanvasReturn {
    /** Canvasインスタンス（nullの場合あり） */
    canvas: Canvas | null;
    /** Canvasが使用可能かどうか */
    isReady: boolean;
    /** Canvas要素への参照 */
    canvasRef: React.RefObject<HTMLCanvasElement>;
    /** Canvasが生きているかチェック */
    isAlive: () => boolean;
}

/**
 * Fabric.js Canvasのライフサイクルを管理するフック
 * 
 * @param options - Canvas初期化オプション
 * @returns Canvas操作に必要なオブジェクト群
 * 
 * @example
 * ```tsx
 * const { canvas, canvasRef, isReady } = useFabricCanvas({
 *   backgroundColor: '#1a1a1a',
 *   onReady: (c) => console.log('Canvas ready!', c),
 * });
 * 
 * return <canvas ref={canvasRef} />;
 * ```
 */
export const useFabricCanvas = (
    options: UseFabricCanvasOptions = {}
): UseFabricCanvasReturn => {
    const { onReady, onBeforeDispose, ...fabricOptions } = options;

    const canvasRef = useRef<HTMLCanvasElement>(null);
    const fabricRef = useRef<Canvas | null>(null);
    const [canvas, setCanvas] = useState<Canvas | null>(null);
    const [isReady, setIsReady] = useState(false);

    // Canvasが生きているかチェック
    const isAlive = useCallback(() => {
        return isCanvasAlive(fabricRef.current);
    }, []);

    // Canvas初期化・破棄
    useEffect(() => {
        let isMounted = true;

        const initCanvas = async () => {
            if (!canvasRef.current || fabricRef.current) return;

            // DOMの安定化を待つ
            await new Promise(resolve => requestAnimationFrame(resolve));

            if (!canvasRef.current || !isMounted) return;

            try {
                console.log('🎨 [useFabricCanvas] Initializing canvas...');

                const newCanvas = new Canvas(canvasRef.current, {
                    selection: true,
                    renderOnAddRemove: false,
                    ...fabricOptions,
                });

                // マウント確認後に状態更新
                if (!isMounted) {
                    await newCanvas.dispose();
                    return;
                }

                fabricRef.current = newCanvas;
                setCanvas(newCanvas);
                setIsReady(true);

                console.log('✅ [useFabricCanvas] Canvas initialized successfully');

                if (onReady) {
                    onReady(newCanvas);
                }
            } catch (error) {
                console.error('❌ [useFabricCanvas] Failed to initialize:', error);
            }
        };

        initCanvas();

        // クリーンアップ
        return () => {
            console.log('🧹 [useFabricCanvas] Cleanup starting...');
            isMounted = false;

            const canvasToDispose = fabricRef.current;

            // 1. まず状態をnullに（他のuseEffectが早期リターンするため）
            setCanvas(null);
            setIsReady(false);
            fabricRef.current = null;

            // 2. その後でdisposeを実行
            if (canvasToDispose) {
                if (onBeforeDispose) {
                    try {
                        onBeforeDispose(canvasToDispose);
                    } catch (e) {
                        console.warn('⚠️ onBeforeDispose error:', e);
                    }
                }

                canvasToDispose.dispose().then(() => {
                    console.log('✅ [useFabricCanvas] Canvas disposed safely');
                }).catch((err: unknown) => {
                    console.warn('⚠️ [useFabricCanvas] Dispose warning:', err);
                });
            }
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []); // 依存配列は空: 初期化は一度きり

    return {
        canvas,
        isReady,
        canvasRef,
        isAlive,
    };
};

export default useFabricCanvas;
