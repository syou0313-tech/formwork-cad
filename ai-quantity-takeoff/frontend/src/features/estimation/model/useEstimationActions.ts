/**
 * 📊 useEstimationActions Hook
 * 
 * 積算アクション管理
 * FabricCanvasから抽出された積算機能群
 * 
 * @module features/estimation/model/useEstimationActions
 * @description FSD Layer: Features
 * 
 * 移行元: FabricCanvas.tsx の以下の関数
 * - handleAddToEstimation
 * - handleToggleDeduction
 * - handleEstimationConfirm
 */

import { useCallback, useState } from 'react';
import { Canvas, Object as FabricObject } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';
import { createEstimationItem } from '@/api/estimation';
import { getShapeMeasurements } from '@/services/measurementService';

// ============================================================
// 型定義
// ============================================================

export interface EstimationItemData {
    name: string;
    unit: string;
    unitPrice: number;
}

export interface UseEstimationActionsOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** プロジェクトID */
    projectId: string | null;
    /** スケール（mm/px） */
    scale: number;
    /** 積算追加完了コールバック */
    onEstimationAdded?: () => void;
}

export interface UseEstimationActionsReturn {
    /** 選択中のシェイプを積算に追加 */
    addToEstimation: (object: FabricObject) => void;
    /** 減算トグル */
    toggleDeduction: (object: FabricObject) => void;
    /** 積算確認 */
    confirmEstimation: (data: EstimationItemData) => Promise<void>;
    /** 積算ダイアログ表示フラグ */
    showEstimationDialog: boolean;
    /** 積算ダイアログを閉じる */
    closeEstimationDialog: () => void;
    /** 選択中のシェイプ */
    selectedShape: FabricObject | null;
    /** 処理中フラグ */
    isProcessing: boolean;
}

// ============================================================
// フック実装
// ============================================================

export const useEstimationActions = (options: UseEstimationActionsOptions): UseEstimationActionsReturn => {
    const { fabricRef, projectId, scale, onEstimationAdded } = options;

    const [showEstimationDialog, setShowEstimationDialog] = useState(false);
    const [selectedShape, setSelectedShape] = useState<FabricObject | null>(null);
    const [isProcessing, setIsProcessing] = useState(false);

    // ============================================================
    // 積算に追加
    // ============================================================
    const addToEstimation = useCallback((object: FabricObject) => {
        setSelectedShape(object);
        setShowEstimationDialog(true);
        console.log('📊 [useEstimationActions] Opening estimation dialog');
    }, []);

    // ============================================================
    // 減算トグル
    // ============================================================
    const toggleDeduction = useCallback((object: FabricObject) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const obj = object as any;
        const isDeduction = !(obj.isDeduction);
        obj.isDeduction = isDeduction;

        // ビジュアル更新
        const color = isDeduction ? '#ff0000' : (obj.originalColor || obj.stroke || '#007bff');
        obj.set({
            stroke: color,
            fill: isDeduction ? 'rgba(255, 0, 0, 0.3)' : 'rgba(0, 123, 255, 0.3)'
        });

        canvas.renderAll();
        console.log(`📊 [useEstimationActions] Toggled deduction: ${isDeduction}`);
    }, [fabricRef]);

    // ============================================================
    // 積算確認
    // ============================================================
    const confirmEstimation = useCallback(async (data: EstimationItemData) => {
        if (!selectedShape || !projectId) return;

        setIsProcessing(true);
        try {
            const measurements = getShapeMeasurements(selectedShape, scale);

            // シェイプデータ準備
            let shapeData: any = { category: 'other' };

            if ((selectedShape as any).type === 'polygon') {
                const rawPoints = (selectedShape as any).points || [];
                shapeData.polygon_vertices = rawPoints.map((p: any) => ({ x: p.x, y: p.y }));
            } else {
                const left = selectedShape.left || 0;
                const top = selectedShape.top || 0;
                const width = (selectedShape.width || 0) * (selectedShape.scaleX || 1);
                const height = (selectedShape.height || 0) * (selectedShape.scaleY || 1);

                shapeData.polygon_vertices = [
                    { x: left, y: top },
                    { x: left + width, y: top },
                    { x: left + width, y: top + height },
                    { x: left, y: top + height }
                ];
            }

            // データベースに保存
            const result = await createEstimationItem({
                project_id: projectId,
                name: data.name,
                quantity: (selectedShape as any).isDeduction ? -measurements.area : measurements.area,
                unit: data.unit,
                unit_price: data.unitPrice,
                shape_type: measurements.type || undefined,
                shape_data: shapeData
            });

            // シェイプと積算項目をリンク
            const canvas = fabricRef.current;
            if (result && result.id && selectedShape && isCanvasAlive(canvas)) {
                selectedShape.set('estimationItemId' as any, result.id);
                canvas.renderAll();
            }

            // ダイアログを閉じる
            setShowEstimationDialog(false);
            setSelectedShape(null);

            // 積算パネルをリフレッシュ
            if (onEstimationAdded) {
                onEstimationAdded();
            }

            console.log(`📊 [useEstimationActions] Estimation item added: ${data.name}`);
        } catch (error) {
            console.error('📊 [useEstimationActions] Failed to add estimation item:', error);
            throw error;
        } finally {
            setIsProcessing(false);
        }
    }, [fabricRef, projectId, scale, selectedShape, onEstimationAdded]);

    // ============================================================
    // ダイアログを閉じる
    // ============================================================
    const closeEstimationDialog = useCallback(() => {
        setShowEstimationDialog(false);
        setSelectedShape(null);
    }, []);

    return {
        addToEstimation,
        toggleDeduction,
        confirmEstimation,
        showEstimationDialog,
        closeEstimationDialog,
        selectedShape,
        isProcessing,
    };
};

export default useEstimationActions;
