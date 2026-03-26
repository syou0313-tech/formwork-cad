/**
 * 境界線描画フック
 * 
 * EXP.J線（伸縮目地）を描画し、バックエンドに送信して
 * 部材を区画別に分割する機能を提供
 */

import { useState, useCallback } from 'react';
import { Canvas, Line, Point } from 'fabric';

interface BoundaryLineData {
    x1: number;
    y1: number;
    x2: number;
    y2: number;
    zone_a: string;
    zone_b: string;
}

interface UseBoundaryLineProps {
    canvas: Canvas | null;
    projectId: string;
    onSplitComplete?: () => void;
}

export const useBoundaryLine = ({
    canvas,
    projectId,
    onSplitComplete
}: UseBoundaryLineProps) => {
    const [isDrawing, setIsDrawing] = useState(false);
    const [startPoint, setStartPoint] = useState<{ x: number; y: number } | null>(null);
    const [tempLine, setTempLine] = useState<Line | null>(null);

    /**
     * 境界線描画を開始
     */
    const startDrawing = useCallback((point: { x: number; y: number }) => {
        if (!canvas) return;

        setIsDrawing(true);
        setStartPoint(point);

        // 一時的な線を作成（マウス移動で更新）
        const line = new Line([point.x, point.y, point.x, point.y], {
            stroke: 'red',
            strokeWidth: 3,
            strokeDashArray: [5, 5],
            selectable: false,
            evented: false
        });

        canvas.add(line);
        setTempLine(line);
    }, [canvas]);

    /**
     * マウス移動時に一時線を更新
     */
    const updateDrawing = useCallback((point: { x: number; y: number }) => {
        if (!isDrawing || !tempLine || !startPoint) return;

        tempLine.set({
            x2: point.x,
            y2: point.y
        });

        canvas?.renderAll();
    }, [isDrawing, tempLine, startPoint, canvas]);

    /**
     * 境界線描画を完了し、バックエンドに送信
     */
    const finishDrawing = useCallback(async (
        endPoint: { x: number; y: number },
        zoneA: string = 'A区画',
        zoneB: string = 'B区画'
    ) => {
        if (!startPoint || !canvas || !tempLine) return;

        // 一時線を削除
        canvas.remove(tempLine);
        setTempLine(null);

        // 確定した境界線を作成
        const line = new Line(
            [startPoint.x, startPoint.y, endPoint.x, endPoint.y],
            {
                stroke: 'red',
                strokeWidth: 3,
                selectable: true,
                hasControls: false,
                hasBorders: true,
                lockMovementX: false,
                lockMovementY: false,
                data: {
                    type: 'boundary_line',
                    zone_a: zoneA,
                    zone_b: zoneB
                }
            }
        );

        canvas.add(line);
        canvas.renderAll();

        // バックエンドに送信して分割実行
        try {
            const boundaryData: BoundaryLineData = {
                x1: startPoint.x,
                y1: startPoint.y,
                x2: endPoint.x,
                y2: endPoint.y,
                zone_a: zoneA,
                zone_b: zoneB
            };

            const response = await fetch(`/api/zones/split/${projectId}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(boundaryData)
            });

            if (!response.ok) {
                throw new Error('Failed to split zones');
            }

            const result = await response.json();
            console.log('✅ Zone split complete:', result);

            // 完了コールバック
            if (onSplitComplete) {
                onSplitComplete();
            }

            alert(`区画分割が完了しました\n${result.stats.zone_a}: ${result.stats.split_counts.project_walls || 0}件\n${result.stats.zone_b}: ${result.stats.split_counts.project_walls || 0}件`);

        } catch (error) {
            console.error('❌ Error splitting zones:', error);
            alert('区画分割に失敗しました');

            // エラー時は線を削除
            canvas.remove(line);
            canvas.renderAll();
        }

        setIsDrawing(false);
        setStartPoint(null);
    }, [startPoint, canvas, tempLine, projectId, onSplitComplete]);

    /**
     * 描画をキャンセル
     */
    const cancelDrawing = useCallback(() => {
        if (tempLine && canvas) {
            canvas.remove(tempLine);
            canvas.renderAll();
        }

        setIsDrawing(false);
        setStartPoint(null);
        setTempLine(null);
    }, [tempLine, canvas]);

    /**
     * 全ての境界線を削除
     */
    const clearBoundaryLines = useCallback(() => {
        if (!canvas) return;

        const objects = canvas.getObjects();
        const boundaryLines = objects.filter(
            (obj: any) => obj.data?.type === 'boundary_line'
        );

        boundaryLines.forEach((line: any) => {
            canvas.remove(line);
        });

        canvas.renderAll();
    }, [canvas]);

    return {
        isDrawing,
        startDrawing,
        updateDrawing,
        finishDrawing,
        cancelDrawing,
        clearBoundaryLines
    };
};
