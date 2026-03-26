/**
 * useElementConfirmation - AI検出部材の確定/却下操作フック
 * 
 * L12_AI_DETECTED → L13_CONFIRMED へのレイヤー移動を管理
 */

import { useState, useCallback } from 'react';
import { DetectedElement } from '@/services/aiDetectionService';

export type ElementStatus = 'detected' | 'confirmed' | 'rejected';

export interface UseElementConfirmationReturn {
    /** AI検出された部材リスト */
    detectedElements: DetectedElement[];
    /** 確定済み部材リスト */
    confirmedElements: DetectedElement[];
    /** 却下された部材リスト */
    rejectedElements: DetectedElement[];
    /** 部材を設定 */
    setElements: (elements: DetectedElement[]) => void;
    /** 単一部材を確定 */
    confirmElement: (id: string) => void;
    /** 単一部材を却下 */
    rejectElement: (id: string) => void;
    /** 全部材を確定 */
    confirmAll: () => void;
    /** 全部材を却下 */
    rejectAll: () => void;
    /** 確定をリセット（検出状態に戻す） */
    resetElement: (id: string) => void;
    /** 全てリセット */
    resetAll: () => void;
    /** 統計情報 */
    stats: {
        total: number;
        detected: number;
        confirmed: number;
        rejected: number;
    };
}

export function useElementConfirmation(): UseElementConfirmationReturn {
    const [elements, setElementsState] = useState<DetectedElement[]>([]);

    // 部材を設定
    const setElements = useCallback((newElements: DetectedElement[]) => {
        setElementsState(newElements.map(el => ({
            ...el,
            status: 'detected' as ElementStatus,
        })));
    }, []);

    // 単一部材を確定
    const confirmElement = useCallback((id: string) => {
        setElementsState(prev => prev.map(el =>
            el.id === id
                ? { ...el, status: 'confirmed' as ElementStatus, layerId: 'L13_CONFIRMED' as const }
                : el
        ));
    }, []);

    // 単一部材を却下
    const rejectElement = useCallback((id: string) => {
        setElementsState(prev => prev.map(el =>
            el.id === id
                ? { ...el, status: 'rejected' as ElementStatus }
                : el
        ));
    }, []);

    // 全部材を確定
    const confirmAll = useCallback(() => {
        setElementsState(prev => prev.map(el =>
            el.status === 'detected'
                ? { ...el, status: 'confirmed' as ElementStatus, layerId: 'L13_CONFIRMED' as const }
                : el
        ));
    }, []);

    // 全部材を却下
    const rejectAll = useCallback(() => {
        setElementsState(prev => prev.map(el =>
            el.status === 'detected'
                ? { ...el, status: 'rejected' as ElementStatus }
                : el
        ));
    }, []);

    // 確定をリセット
    const resetElement = useCallback((id: string) => {
        setElementsState(prev => prev.map(el =>
            el.id === id
                ? { ...el, status: 'detected' as ElementStatus, layerId: 'L12_AI_DETECTED' as const }
                : el
        ));
    }, []);

    // 全てリセット
    const resetAll = useCallback(() => {
        setElementsState(prev => prev.map(el => ({
            ...el,
            status: 'detected' as ElementStatus,
            layerId: 'L12_AI_DETECTED' as const,
        })));
    }, []);

    // フィルタリング
    const detectedElements = elements.filter(el => el.status === 'detected');
    const confirmedElements = elements.filter(el => el.status === 'confirmed');
    const rejectedElements = elements.filter(el => el.status === 'rejected');

    // 統計
    const stats = {
        total: elements.length,
        detected: detectedElements.length,
        confirmed: confirmedElements.length,
        rejected: rejectedElements.length,
    };

    return {
        detectedElements,
        confirmedElements,
        rejectedElements,
        setElements,
        confirmElement,
        rejectElement,
        confirmAll,
        rejectAll,
        resetElement,
        resetAll,
        stats,
    };
}

export default useElementConfirmation;
