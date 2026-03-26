/**
 * 🔄 useCanvasLifecycle Hook
 * 
 * Fabric.js Canvasのライフサイクル（初期化・リサイズ・破棄）を管理。
 * 開発憲法3.1に準拠: Canvasインスタンスはstate格納禁止、useRefで保持。
 * 
 * @module entities/canvas/model/useCanvasLifecycle
 * @description FSD Layer: Entities (ビジネスモデル)
 */

import { useEffect, useRef, useCallback } from 'react';
import { Canvas } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';

export interface CanvasLifecycleOptions {
    /** Canvas幅（指定しない場合はwindow.innerWidth） */
    width?: number;
    /** Canvas高さ（指定しない場合はwindow.innerHeight） */
    height?: number;
    /** 背景色 */
    backgroundColor?: string;
    /** 選択モードが有効か */
    selectionEnabled?: boolean;
    /** Canvas準備完了時のコールバック */
    onReady?: (canvas: Canvas) => void;
    /** Canvas破棄前のコールバック */
    onBeforeDispose?: (canvas: Canvas) => void;
}

export interface CanvasLifecycleReturn {
    /** Canvas要素への参照 */
    canvasRef: React.RefObject<HTMLCanvasElement>;
    /** Canvasインスタンスへの参照（Refで保持） */
    fabricRef: React.RefObject<Canvas | null>;
    /** Canvasが生きているかチェック */
    isAlive: () => boolean;
    /** Canvasをリサイズ */
    resize: (width: number, height: number) => void;
}

/**
 * Canvasライフサイクル管理フック
 * 
 * @description
 * - 開発憲法3.1準拠: useRefでインスタンス管理
 * - 開発憲法3.2準拠: Strict Mode対応（二重マウント対策）
 * - 開発憲法3.3準拠: isCanvasAliveによるゾンビ防止
 * 
 * @example
 * ```tsx
 * const { canvasRef, fabricRef, isAlive } = useCanvasLifecycle({
 *   width: 800,
 *   height: 600,
 *   onReady: (canvas) => console.log('Canvas ready!'),
 * });
 * 
 * return <canvas ref={canvasRef} />;
 * ```
 */
export const useCanvasLifecycle = (
    options: CanvasLifecycleOptions = {}
): CanvasLifecycleReturn => {
    const {
        width,
        height,
        backgroundColor = '#1a1a1a',
        selectionEnabled = true,
        onReady,
        onBeforeDispose,
    } = options;

    const canvasRef = useRef<HTMLCanvasElement>(null);
    const fabricRef = useRef<Canvas | null>(null);
    const isMountedRef = useRef(true);

    // Canvasが生きているかチェック
    const isAlive = useCallback(() => {
        return isCanvasAlive(fabricRef.current);
    }, []);

    // リサイズ関数
    const resize = useCallback((newWidth: number, newHeight: number) => {
        if (!isCanvasAlive(fabricRef.current)) return;

        try {
            fabricRef.current.setDimensions({
                width: newWidth,
                height: newHeight,
            });
            fabricRef.current.renderAll();
        } catch (e) {
            console.warn('⚠️ Resize failed:', e);
        }
    }, []);

    // Canvas初期化・破棄
    useEffect(() => {
        isMountedRef.current = true;
        let canvasInstance: Canvas | null = null;
        let resizeHandler: (() => void) | null = null;

        const initFabric = async () => {
            if (!canvasRef.current) {
                console.log('⏸️ [useCanvasLifecycle] Skipping: canvasEl is null');
                return;
            }

            // DOM安定化待機（React 18 Strict Mode対策）
            await new Promise(resolve => requestAnimationFrame(resolve));

            if (!canvasRef.current || !isMountedRef.current) {
                console.warn('⚠️ [useCanvasLifecycle] Canvas element lost during delay');
                return;
            }

            // 二重初期化防止
            if (fabricRef.current) {
                console.log('⚠️ [useCanvasLifecycle] Already initialized, skipping');
                return;
            }

            try {
                // 初期サイズ（PropsまたはWindowサイズ）
                const canvasWidth = width || window.innerWidth;
                const canvasHeight = height || window.innerHeight;

                console.log('🎨 [useCanvasLifecycle] Initializing...', {
                    width: canvasWidth,
                    height: canvasHeight
                });

                // Canvas生成
                const canvas = new Canvas(canvasRef.current, {
                    width: canvasWidth,
                    height: canvasHeight,
                    backgroundColor,
                    selection: selectionEnabled,
                    renderOnAddRemove: false, // パフォーマンス最適化
                });

                // マウント確認
                if (!isMountedRef.current) {
                    console.warn('⚠️ [useCanvasLifecycle] Unmounted during init, disposing...');
                    await canvas.dispose();
                    return;
                }

                canvasInstance = canvas;
                fabricRef.current = canvas;

                console.log('✅ [useCanvasLifecycle] Canvas initialized');

                // コールバック
                if (onReady) {
                    onReady(canvas);
                }

                // リサイズハンドラー（width/height未指定時の自動リサイズモード）
                // 指定サイズモードの場合は、別途useEffectで制御する
                if (width === undefined || height === undefined) {
                    resizeHandler = () => {
                        if (!isMountedRef.current || !isCanvasAlive(canvasInstance)) return;

                        try {
                            canvasInstance!.setDimensions({
                                width: window.innerWidth,
                                height: window.innerHeight,
                            });
                            canvasInstance!.renderAll();
                        } catch (e: any) {
                            if (e instanceof TypeError &&
                                (e.message.includes('el') || e.message.includes('undefined'))) {
                                console.warn('⚠️ [useCanvasLifecycle] Zombie detected during resize');
                                return;
                            }
                            console.error('Resize error:', e);
                        }
                    };

                    window.addEventListener('resize', resizeHandler);
                }
            } catch (error) {
                console.error('❌ [useCanvasLifecycle] Critical error:', error);
            }
        };

        initFabric();

        // クリーンアップ
        return () => {
            console.log('🧹 [useCanvasLifecycle] Cleanup starting...');
            isMountedRef.current = false;

            // 1. まずRefをnullに（他のuseEffectが早期リターンするため）
            // fabricRef.current = null; // コメントアウト: 親コンポーネントのみが知るべきか？いや、nullにすべき。

            // 2. リサイズリスナー解除
            if (resizeHandler) {
                window.removeEventListener('resize', resizeHandler);
            }

            // 3. コールバック→dispose
            if (canvasInstance) {
                if (onBeforeDispose) {
                    try {
                        onBeforeDispose(canvasInstance);
                    } catch (e) {
                        console.warn('onBeforeDispose error:', e);
                    }
                }

                canvasInstance.dispose()
                    .then(() => {
                        console.log('✅ [useCanvasLifecycle] Disposed');
                        fabricRef.current = null; // Dispose後にnullにする
                    })
                    .catch((err: unknown) => console.warn('Dispose warning:', err));
            }
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [backgroundColor, selectionEnabled]); // width, height を削除！

    // サイズ変更の監視と反映
    useEffect(() => {
        if (!isCanvasAlive(fabricRef.current) || width === undefined || height === undefined) return;

        console.log(`📏 [useCanvasLifecycle] Resizing active canvas: ${width}x${height}`);
        resize(width, height);

    }, [width, height, resize]);

    return {
        canvasRef,
        fabricRef,
        isAlive,
        resize,
    };
};

export default useCanvasLifecycle;
