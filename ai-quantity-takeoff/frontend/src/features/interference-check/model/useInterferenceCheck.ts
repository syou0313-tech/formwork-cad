/**
 * 🔍 useInterferenceCheck Hook
 * 
 * 空間オブジェクト間の干渉チェック機能。
 * FabricCanvasから分離された独立機能。
 * 
 * @module features/interference-check/model/useInterferenceCheck
 * @description FSD Layer: Features (ユーザーアクション)
 * 
 * 役割:
 * - 空間オブジェクト間の干渉検出
 * - 干渉部分のハイライト表示
 * - 検出結果の通知
 */

import { useCallback, useRef, useState } from 'react';
import { Canvas, Rect, Group, Object as FabricObject } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';
import { checkIntersection } from '@/utils/GeometryEngine';

export interface InterferenceResult {
    /** 干渉ペア */
    pairs: Array<{
        obj1Id: string;
        obj2Id: string;
    }>;
    /** 干渉オブジェクト数 */
    count: number;
}

export interface UseInterferenceCheckOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** 干渉検出時のコールバック */
    onInterferenceDetected?: (result: InterferenceResult) => void;
}

export interface UseInterferenceCheckReturn {
    /** 干渉チェック実行 */
    checkInterference: () => Promise<InterferenceResult>;
    /** ハイライトをクリア */
    clearHighlights: () => void;
    /** チェック中かどうか */
    isChecking: boolean;
    /** 最後の結果 */
    lastResult: InterferenceResult | null;
}

/**
 * 干渉チェック管理フック
 * 
 * @example
 * ```tsx
 * const { checkInterference, clearHighlights, isChecking } = useInterferenceCheck({
 *   fabricRef,
 *   onInterferenceDetected: (result) => alert(`${result.count} interferences found`),
 * });
 * 
 * // ボタンクリック時に実行
 * <button onClick={checkInterference}>Check Interference</button>
 * ```
 */
export const useInterferenceCheck = (
    options: UseInterferenceCheckOptions
): UseInterferenceCheckReturn => {
    const { fabricRef, onInterferenceDetected } = options;

    const [isChecking, setIsChecking] = useState(false);
    const [lastResult, setLastResult] = useState<InterferenceResult | null>(null);
    const highlightGroupRef = useRef<Group | null>(null);

    // ハイライトをクリア
    const clearHighlights = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        if (highlightGroupRef.current) {
            canvas.remove(highlightGroupRef.current);
            highlightGroupRef.current = null;
        }
        canvas.requestRenderAll();
    }, [fabricRef]);

    // 干渉チェック実行
    const checkInterference = useCallback(async (): Promise<InterferenceResult> => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) {
            return { pairs: [], count: 0 };
        }

        setIsChecking(true);
        console.log('🔍 [useInterferenceCheck] Starting interference check...');

        // 既存ハイライトをクリア
        clearHighlights();

        try {
            // 空間オブジェクトを取得
            const spatialObjs = canvas.getObjects().filter(
                (obj: any) => obj.isSpatialObject === true
            );

            const pairs: Array<{ obj1Id: string; obj2Id: string }> = [];
            const interferingObjects: FabricObject[] = [];

            // N^2 干渉チェック
            for (let i = 0; i < spatialObjs.length; i++) {
                for (let j = i + 1; j < spatialObjs.length; j++) {
                    const obj1 = spatialObjs[i];
                    const obj2 = spatialObjs[j];

                    if (checkIntersection(obj1, obj2)) {
                        const obj1Id = (obj1 as any).spatialObjectId || `obj-${i}`;
                        const obj2Id = (obj2 as any).spatialObjectId || `obj-${j}`;

                        pairs.push({ obj1Id, obj2Id });
                        console.warn(`⚠️ Interference: ${obj1Id} <-> ${obj2Id}`);

                        if (!interferingObjects.includes(obj1)) {
                            interferingObjects.push(obj1);
                        }
                        if (!interferingObjects.includes(obj2)) {
                            interferingObjects.push(obj2);
                        }
                    }
                }
            }

            const result: InterferenceResult = {
                pairs,
                count: interferingObjects.length,
            };

            // ハイライト描画
            if (interferingObjects.length > 0) {
                const highlights: Rect[] = [];

                interferingObjects.forEach((obj: any) => {
                    const bound = obj.getBoundingRect();
                    const highlight = new Rect({
                        left: bound.left,
                        top: bound.top,
                        width: bound.width,
                        height: bound.height,
                        fill: 'rgba(255, 0, 0, 0.3)',
                        stroke: 'red',
                        strokeWidth: 3,
                        selectable: false,
                        evented: false,
                        rx: 5,
                        ry: 5,
                    });
                    canvas.add(highlight);
                    highlights.push(highlight);
                });

                const group = new Group(highlights, {
                    selectable: false,
                    evented: false,
                });
                canvas.add(group);
                highlightGroupRef.current = group;
            }

            canvas.requestRenderAll();
            setLastResult(result);

            if (onInterferenceDetected) {
                onInterferenceDetected(result);
            }

            console.log(`✅ [useInterferenceCheck] Complete: ${result.count} interferences`);
            return result;

        } finally {
            setIsChecking(false);
        }
    }, [fabricRef, clearHighlights, onInterferenceDetected]);

    return {
        checkInterference,
        clearHighlights,
        isChecking,
        lastResult,
    };
};

export default useInterferenceCheck;
