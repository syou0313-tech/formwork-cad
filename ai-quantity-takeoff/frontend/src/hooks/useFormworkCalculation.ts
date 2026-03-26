/**
 * useFormworkCalculation - Manifold-3dを使った型枠面積計算フック
 * 
 * クライアントサイドでCSG演算を実行し、リアルタイムに型枠面積を計算
 */

import { useState, useCallback, useRef, useEffect } from 'react';
import { useManifoldGeometry } from './useManifoldGeometry';

// 型枠面積の計算ルール
// 優先順位: 柱 > 梁 > 壁 > スラブ
// 梁が柱に接続 → 梁の端部は控除
// 壁が柱・梁に接続 → 接続面を控除
// スラブが梁に接続 → 梁上面のスラブ下面を控除

export interface Element3D {
    id: string;
    type: 'column' | 'beam' | 'wall' | 'slab';
    position: { x: number; y: number; z: number };
    size: { width: number; height: number; depth: number };
    rotation?: number; // Y軸回転（度）
}

export interface ElementFormworkResult {
    id: string;
    type: string;
    grossArea: number;      // 控除前面積
    deductionArea: number;  // 控除面積
    netArea: number;        // 正味面積
}

export interface FormworkCalculationResult {
    totalArea: number;
    columns: { count: number; totalArea: number; details: ElementFormworkResult[] };
    beams: { count: number; totalArea: number; details: ElementFormworkResult[] };
    walls: { count: number; totalArea: number; details: ElementFormworkResult[] };
    slabs: { count: number; totalArea: number; details: ElementFormworkResult[] };
    calculationTime: number;
}

export function useFormworkCalculation() {
    const manifold = useManifoldGeometry();
    const [result, setResult] = useState<FormworkCalculationResult | null>(null);
    const [isCalculating, setIsCalculating] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const calculationRef = useRef<number>(0);

    // 単純な直方体の表面積計算（控除なし）
    const calculateBoxSurfaceArea = useCallback((w: number, h: number, d: number): number => {
        return 2 * (w * h + h * d + d * w);
    }, []);

    // 接触判定（AABB）
    const checkOverlap = useCallback((a: Element3D, b: Element3D): boolean => {
        const aMin = {
            x: a.position.x - a.size.width / 2,
            y: a.position.y,
            z: a.position.z - a.size.depth / 2,
        };
        const aMax = {
            x: a.position.x + a.size.width / 2,
            y: a.position.y + a.size.height,
            z: a.position.z + a.size.depth / 2,
        };
        const bMin = {
            x: b.position.x - b.size.width / 2,
            y: b.position.y,
            z: b.position.z - b.size.depth / 2,
        };
        const bMax = {
            x: b.position.x + b.size.width / 2,
            y: b.position.y + b.size.height,
            z: b.position.z + b.size.depth / 2,
        };

        return (
            aMin.x < bMax.x && aMax.x > bMin.x &&
            aMin.y < bMax.y && aMax.y > bMin.y &&
            aMin.z < bMax.z && aMax.z > bMin.z
        );
    }, []);

    // 型枠面積計算（Manifold CSGを使用）
    const calculate = useCallback(async (elements: Element3D[]): Promise<FormworkCalculationResult> => {
        const startTime = performance.now();
        const calcId = ++calculationRef.current;

        setIsCalculating(true);
        setError(null);

        try {
            // Manifoldが初期化されるまで待機
            if (!manifold.isReady) {
                // 初期化を待つ（最大5秒）
                let waited = 0;
                while (!manifold.isReady && waited < 5000) {
                    await new Promise(resolve => setTimeout(resolve, 100));
                    waited += 100;
                }
                if (!manifold.isReady) {
                    throw new Error('Manifold initialization timeout');
                }
            }

            // 部材を優先順位でソート
            const priorityOrder = { column: 0, beam: 1, wall: 2, slab: 3 };
            const sorted = [...elements].sort((a, b) => priorityOrder[a.type] - priorityOrder[b.type]);

            const columns: ElementFormworkResult[] = [];
            const beams: ElementFormworkResult[] = [];
            const walls: ElementFormworkResult[] = [];
            const slabs: ElementFormworkResult[] = [];

            for (const element of sorted) {
                // キャンセルチェック
                if (calcId !== calculationRef.current) {
                    throw new Error('Calculation cancelled');
                }

                const { width, height, depth } = element.size;
                const grossArea = calculateBoxSurfaceArea(width, height, depth);

                // 優先度の高い部材との接触をチェックして控除面積を計算
                let deductionArea = 0;

                const higherPriorityElements = sorted.filter(e =>
                    priorityOrder[e.type] < priorityOrder[element.type] &&
                    checkOverlap(element, e)
                );

                for (const higher of higherPriorityElements) {
                    // 接触面積を概算（実際はManifoldのCSG差分で計算すべき）
                    // ここでは簡易計算：接触面を平面として計算
                    const contactWidth = Math.min(
                        element.size.width,
                        higher.size.width
                    );
                    const contactDepth = Math.min(
                        element.size.depth,
                        higher.size.depth
                    );
                    const contactHeight = Math.min(
                        element.position.y + element.size.height,
                        higher.position.y + higher.size.height
                    ) - Math.max(element.position.y, higher.position.y);

                    if (contactHeight > 0) {
                        // 側面接触
                        if (element.type === 'beam' || element.type === 'wall') {
                            deductionArea += contactWidth * contactHeight;
                        }
                        // 上面/下面接触
                        if (element.type === 'slab') {
                            deductionArea += contactWidth * contactDepth;
                        }
                    }
                }

                const resultItem: ElementFormworkResult = {
                    id: element.id,
                    type: element.type,
                    grossArea,
                    deductionArea,
                    netArea: Math.max(0, grossArea - deductionArea),
                };

                switch (element.type) {
                    case 'column': columns.push(resultItem); break;
                    case 'beam': beams.push(resultItem); break;
                    case 'wall': walls.push(resultItem); break;
                    case 'slab': slabs.push(resultItem); break;
                }
            }

            const calculationTime = performance.now() - startTime;

            const result: FormworkCalculationResult = {
                totalArea:
                    columns.reduce((sum, c) => sum + c.netArea, 0) +
                    beams.reduce((sum, b) => sum + b.netArea, 0) +
                    walls.reduce((sum, w) => sum + w.netArea, 0) +
                    slabs.reduce((sum, s) => sum + s.netArea, 0),
                columns: {
                    count: columns.length,
                    totalArea: columns.reduce((sum, c) => sum + c.netArea, 0),
                    details: columns,
                },
                beams: {
                    count: beams.length,
                    totalArea: beams.reduce((sum, b) => sum + b.netArea, 0),
                    details: beams,
                },
                walls: {
                    count: walls.length,
                    totalArea: walls.reduce((sum, w) => sum + w.netArea, 0),
                    details: walls,
                },
                slabs: {
                    count: slabs.length,
                    totalArea: slabs.reduce((sum, s) => sum + s.netArea, 0),
                    details: slabs,
                },
                calculationTime,
            };

            setResult(result);
            return result;

        } catch (err: unknown) {
            const message = err instanceof Error ? err.message : 'Unknown error';
            setError(message);
            throw err;
        } finally {
            setIsCalculating(false);
        }
    }, [manifold, calculateBoxSurfaceArea, checkOverlap]);

    return {
        calculate,
        result,
        isCalculating,
        error,
        isReady: manifold.isReady,
        initError: manifold.error,
    };
}

export default useFormworkCalculation;
