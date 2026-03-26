/**
 * 🔄 useRenderLoop Hook
 * 
 * requestAnimationFrameベースのレンダリングループ（レポート第6章 6.4準拠）
 * ReactのレンダリングサイクルとFabric.jsの描画ループを統合
 * 
 * @module shared/lib/fabric/useRenderLoop
 * @description FSD Layer: Shared
 * 
 * 【実装理由】
 * setIntervalやReactのuseEffect内のタイマーではなく、
 * requestAnimationFrameを使用してブラウザの描画サイクルに同期させる。
 * GPUへの描画命令が最適なタイミングでバッチ処理され、滑らかな描画体験が得られる。
 */

import { useCallback, useRef, useEffect } from 'react';
import { Canvas } from 'fabric';
import { isCanvasAlive } from './isCanvasAlive';

export interface UseRenderLoopOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** アニメーションループを有効にするか */
    enabled?: boolean;
    /** 毎フレーム実行するコールバック */
    onFrame?: (deltaTime: number, canvas: Canvas) => void;
    /** FPSキャップ（0で無制限） */
    fpsCap?: number;
}

export interface UseRenderLoopReturn {
    /** レンダリングをリクエスト（次フレームで描画） */
    requestRender: () => void;
    /** 即座にレンダリング */
    renderNow: () => void;
    /** アニメーションループを開始 */
    startLoop: () => void;
    /** アニメーションループを停止 */
    stopLoop: () => void;
    /** ループ実行中かどうか */
    isRunning: boolean;
}

/**
 * レンダリングループ管理フック
 * 
 * @example
 * ```tsx
 * const { requestRender, startLoop, stopLoop } = useRenderLoop({
 *   fabricRef,
 *   enabled: true,
 *   onFrame: (deltaTime, canvas) => {
 *     // アニメーションロジック
 *   },
 * });
 * 
 * // バッチ更新後にレンダリングをリクエスト
 * objects.forEach(obj => canvas.add(obj));
 * requestRender();
 * ```
 */
export const useRenderLoop = (options: UseRenderLoopOptions): UseRenderLoopReturn => {
    const { fabricRef, enabled = false, onFrame, fpsCap = 0 } = options;

    const rafIdRef = useRef<number | null>(null);
    const isRunningRef = useRef(false);
    const lastTimeRef = useRef<number>(0);
    const pendingRenderRef = useRef(false);
    const minFrameInterval = fpsCap > 0 ? 1000 / fpsCap : 0;

    // 単発レンダリングリクエスト
    const requestRender = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        if (pendingRenderRef.current) return;
        pendingRenderRef.current = true;

        requestAnimationFrame(() => {
            if (isCanvasAlive(fabricRef.current)) {
                fabricRef.current.requestRenderAll();
            }
            pendingRenderRef.current = false;
        });
    }, [fabricRef]);

    // 即時レンダリング
    const renderNow = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;
        canvas.renderAll();
    }, [fabricRef]);

    // アニメーションループ
    const animate = useCallback((currentTime: number) => {
        if (!isRunningRef.current) return;

        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) {
            isRunningRef.current = false;
            return;
        }

        // FPSキャップ制御
        const deltaTime = currentTime - lastTimeRef.current;
        if (minFrameInterval > 0 && deltaTime < minFrameInterval) {
            rafIdRef.current = requestAnimationFrame(animate);
            return;
        }

        lastTimeRef.current = currentTime;

        // ユーザー定義のフレームコールバック
        if (onFrame) {
            onFrame(deltaTime, canvas);
        }

        // レンダリング
        canvas.requestRenderAll();

        // 次フレームをスケジュール
        rafIdRef.current = requestAnimationFrame(animate);
    }, [fabricRef, onFrame, minFrameInterval]);

    // ループ開始
    const startLoop = useCallback(() => {
        if (isRunningRef.current) return;
        isRunningRef.current = true;
        lastTimeRef.current = performance.now();
        rafIdRef.current = requestAnimationFrame(animate);
    }, [animate]);

    // ループ停止
    const stopLoop = useCallback(() => {
        isRunningRef.current = false;
        if (rafIdRef.current) {
            cancelAnimationFrame(rafIdRef.current);
            rafIdRef.current = null;
        }
    }, []);

    // 自動開始/停止
    useEffect(() => {
        if (enabled) {
            startLoop();
        } else {
            stopLoop();
        }

        return () => {
            stopLoop();
        };
    }, [enabled, startLoop, stopLoop]);

    return {
        requestRender,
        renderNow,
        startLoop,
        stopLoop,
        isRunning: isRunningRef.current,
    };
};

export default useRenderLoop;
