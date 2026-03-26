/**
 * 🚀 useThrottledEvent Hook
 * 
 * イベントスロットリングフック（レポート第5章 5.2準拠）
 * requestAnimationFrameベースでイベントを間引き、React再レンダリングを抑制
 * 
 * @module shared/lib/fabric/useThrottledEvent
 * @description FSD Layer: Shared
 * 
 * 【実装理由】
 * object:movingイベントは1秒間に60回以上発火する可能性がある。
 * 直接setStateを呼び出すとReact再レンダリングが頻発しUIがフリーズする。
 * requestAnimationFrameを用いたスロットリングで最適化。
 */

import { useCallback, useRef, useEffect } from 'react';
import { Canvas } from 'fabric';
import { isCanvasAlive } from './isCanvasAlive';

export interface ThrottledEventOptions {
    /** イベント名 (例: 'object:moving') */
    eventName: string;
    /** イベントハンドラ */
    handler: (e: any) => void;
    /** スロットリング方式 */
    throttleType?: 'raf' | 'trailing' | 'leading';
}

export interface UseThrottledEventOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** イベント設定リスト */
    events: ThrottledEventOptions[];
}

/**
 * イベントスロットリングフック
 * 
 * @example
 * ```tsx
 * useThrottledEvent({
 *   fabricRef,
 *   events: [
 *     { eventName: 'object:moving', handler: handleMoving, throttleType: 'raf' },
 *     { eventName: 'object:scaling', handler: handleScaling, throttleType: 'raf' },
 *   ],
 * });
 * ```
 */
export const useThrottledEvent = (options: UseThrottledEventOptions): void => {
    const { fabricRef, events } = options;
    const rafIdRef = useRef<{ [key: string]: number | null }>({});
    const pendingEventRef = useRef<{ [key: string]: any }>({});

    // RAF スロットラー
    const createRafThrottler = useCallback((eventName: string, handler: (e: any) => void) => {
        return (e: any) => {
            // 最新のイベントを保存
            pendingEventRef.current[eventName] = e;

            // 既にRAFがスケジュールされていればスキップ
            if (rafIdRef.current[eventName]) return;

            rafIdRef.current[eventName] = requestAnimationFrame(() => {
                const pendingEvent = pendingEventRef.current[eventName];
                if (pendingEvent) {
                    handler(pendingEvent);
                    pendingEventRef.current[eventName] = null;
                }
                rafIdRef.current[eventName] = null;
            });
        };
    }, []);

    // Trailing スロットラー（最後のイベントを処理）
    const createTrailingThrottler = useCallback((eventName: string, handler: (e: any) => void, delay: number = 16) => {
        let timeoutId: NodeJS.Timeout | null = null;
        return (e: any) => {
            if (timeoutId) clearTimeout(timeoutId);
            timeoutId = setTimeout(() => {
                handler(e);
                timeoutId = null;
            }, delay);
        };
    }, []);

    // Leading スロットラー（最初のイベントを処理）
    const createLeadingThrottler = useCallback((eventName: string, handler: (e: any) => void, delay: number = 16) => {
        let lastTime = 0;
        return (e: any) => {
            const now = Date.now();
            if (now - lastTime >= delay) {
                handler(e);
                lastTime = now;
            }
        };
    }, []);

    useEffect(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const cleanupFns: (() => void)[] = [];

        events.forEach(({ eventName, handler, throttleType = 'raf' }) => {
            let throttledHandler: (e: any) => void;

            switch (throttleType) {
                case 'trailing':
                    throttledHandler = createTrailingThrottler(eventName, handler);
                    break;
                case 'leading':
                    throttledHandler = createLeadingThrottler(eventName, handler);
                    break;
                case 'raf':
                default:
                    throttledHandler = createRafThrottler(eventName, handler);
                    break;
            }

            (canvas as any).on(eventName, throttledHandler);
            cleanupFns.push(() => (canvas as any).off(eventName, throttledHandler));
        });

        return () => {
            // RAFをキャンセル
            Object.values(rafIdRef.current).forEach(id => {
                if (id) cancelAnimationFrame(id);
            });
            rafIdRef.current = {};
            pendingEventRef.current = {};

            // イベントリスナー解除
            cleanupFns.forEach(fn => fn());
        };
    }, [fabricRef, events, createRafThrottler, createTrailingThrottler, createLeadingThrottler]);
};

export default useThrottledEvent;
