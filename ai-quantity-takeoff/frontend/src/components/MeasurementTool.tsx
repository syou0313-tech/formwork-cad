/**
 * MeasurementTool - 測定ツール
 * 
 * 機能:
 * - 距離測定: 2点間の距離を測定
 * - 面積測定: 多角形の面積を測定
 * - 測定結果の表示と保存
 */

'use client';

import React, { useState } from 'react';
import { Ruler, Square, Trash2, Save } from 'lucide-react';

interface Point {
    x: number;
    y: number;
}

interface Measurement {
    id: string;
    type: 'distance' | 'area';
    points: Point[];
    value: number;
    unit: string;
    label?: string;
}

interface MeasurementToolProps {
    /** 現在の縮尺 (pixels per meter) */
    pixelsPerMeter: number;
    /** 測定完了時のコールバック */
    onMeasurementComplete?: (measurement: Measurement) => void;
    /** ツールを閉じる時のコールバック */
    onClose?: () => void;
}

export interface MeasurementToolHandle {
    addPoint: (x: number, y: number) => void;
}

export const MeasurementTool = React.forwardRef<MeasurementToolHandle, MeasurementToolProps>(({
    pixelsPerMeter,
    onMeasurementComplete,
    onClose,
}, ref) => {
    const [mode, setMode] = useState<'distance' | 'area' | null>(null);
    const [points, setPoints] = useState<Point[]>([]);
    const [measurements, setMeasurements] = useState<Measurement[]>([]);
    const [label, setLabel] = useState('');

    React.useImperativeHandle(ref, () => ({
        addPoint: (x: number, y: number) => {
            // Only add if mode is active
            if (mode) {
                addPoint(x, y);
            }
        }
    }));

    // 距離計算 (2点間)
    const calculateDistance = (p1: Point, p2: Point): number => {
        const pixelDistance = Math.sqrt(
            Math.pow(p2.x - p1.x, 2) + Math.pow(p2.y - p1.y, 2)
        );
        // ピクセル距離を実距離(m)に変換
        return pixelDistance / pixelsPerMeter;
    };

    // 面積計算 (多角形)
    const calculateArea = (points: Point[]): number => {
        if (points.length < 3) return 0;

        // Shoelace formula
        let area = 0;
        for (let i = 0; i < points.length; i++) {
            const j = (i + 1) % points.length;
            area += points[i].x * points[j].y;
            area -= points[j].x * points[i].y;
        }
        area = Math.abs(area) / 2;

        // ピクセル面積を実面積(m²)に変換
        return area / (pixelsPerMeter * pixelsPerMeter);
    };

    // ポイント追加
    const addPoint = (x: number, y: number) => {
        const newPoint = { x, y };
        const newPoints = [...points, newPoint];
        setPoints(newPoints);

        // 距離測定モードで2点目が追加されたら完了
        if (mode === 'distance' && newPoints.length === 2) {
            completeMeasurement(newPoints);
        }
    };

    // 測定完了
    const completeMeasurement = (finalPoints: Point[] = points) => {
        if (!mode) return;

        let value = 0;
        let unit = '';

        if (mode === 'distance' && finalPoints.length === 2) {
            value = calculateDistance(finalPoints[0], finalPoints[1]);
            unit = 'm';
        } else if (mode === 'area' && finalPoints.length >= 3) {
            value = calculateArea(finalPoints);
            unit = 'm²';
        } else {
            return;
        }

        const measurement: Measurement = {
            id: `${mode}_${Date.now()}`,
            type: mode,
            points: finalPoints,
            value,
            unit,
            label: label || `${mode === 'distance' ? '距離' : '面積'}測定 ${measurements.length + 1}`,
        };

        setMeasurements([...measurements, measurement]);
        onMeasurementComplete?.(measurement);

        // リセット
        setPoints([]);
        setLabel('');
        setMode(null);
    };

    // 測定キャンセル
    const cancelMeasurement = () => {
        setPoints([]);
        setMode(null);
    };

    // 測定削除
    const deleteMeasurement = (id: string) => {
        setMeasurements(measurements.filter(m => m.id !== id));
    };

    return (
        <div className="absolute top-20 left-4 z-20 bg-white rounded-lg shadow-xl border border-gray-200 w-80 flex flex-col max-h-[600px]">
            {/* ヘッダー */}
            <div className="p-3 border-b border-gray-200 flex justify-between items-center bg-gray-50 rounded-t-lg">
                <div className="flex items-center gap-2 font-semibold text-gray-700">
                    <Ruler className="w-4 h-4" />
                    <span>測定ツール</span>
                </div>
                {onClose && (
                    <button
                        onClick={onClose}
                        className="text-gray-400 hover:text-red-500 text-lg"
                        title="閉じる"
                    >
                        ×
                    </button>
                )}
            </div>

            {/* モード選択 */}
            {!mode && (
                <div className="p-4 space-y-3">
                    <p className="text-sm text-gray-600">測定モードを選択してください</p>
                    <div className="grid grid-cols-2 gap-2">
                        <button
                            onClick={() => setMode('distance')}
                            className="p-3 bg-blue-50 border border-blue-200 rounded hover:bg-blue-100 transition-colors"
                        >
                            <Ruler className="w-6 h-6 text-blue-600 mx-auto mb-1" />
                            <span className="text-sm font-medium text-blue-700">距離測定</span>
                        </button>
                        <button
                            onClick={() => setMode('area')}
                            className="p-3 bg-green-50 border border-green-200 rounded hover:bg-green-100 transition-colors"
                        >
                            <Square className="w-6 h-6 text-green-600 mx-auto mb-1" />
                            <span className="text-sm font-medium text-green-700">面積測定</span>
                        </button>
                    </div>
                </div>
            )}

            {/* 測定中 */}
            {mode && (
                <div className="p-4 space-y-3">
                    <div className={`p-3 rounded border ${mode === 'distance'
                        ? 'bg-blue-50 border-blue-200'
                        : 'bg-green-50 border-green-200'
                        }`}>
                        <p className={`text-sm font-medium ${mode === 'distance' ? 'text-blue-700' : 'text-green-700'
                            }`}>
                            {mode === 'distance' ? '📏 距離測定モード' : '📐 面積測定モード'}
                        </p>
                        <p className="text-xs text-gray-600 mt-1">
                            {mode === 'distance'
                                ? '2点をクリックしてください'
                                : '3点以上をクリックして、完了ボタンを押してください'}
                        </p>
                    </div>

                    {/* ポイント数表示 */}
                    <div className="text-sm text-gray-600">
                        選択済みポイント: {points.length}個
                    </div>

                    {/* ラベル入力 */}
                    <div>
                        <label className="block text-xs text-gray-600 mb-1">ラベル (任意)</label>
                        <input
                            type="text"
                            value={label}
                            onChange={(e) => setLabel(e.target.value)}
                            placeholder="例: 柱間距離"
                            className="w-full px-3 py-2 text-sm border border-gray-300 rounded focus:outline-none focus:border-blue-500"
                        />
                    </div>

                    {/* デモ用: 手動ポイント追加 */}
                    <div className="border-t border-gray-200 pt-3">
                        <p className="text-xs text-gray-600 mb-2">デモ用: 手動入力</p>
                        <div className="flex gap-2">
                            <input
                                type="number"
                                placeholder="X"
                                id="demo-x"
                                className="flex-1 px-2 py-1 text-sm border border-gray-300 rounded"
                            />
                            <input
                                type="number"
                                placeholder="Y"
                                id="demo-y"
                                className="flex-1 px-2 py-1 text-sm border border-gray-300 rounded"
                            />
                            <button
                                onClick={() => {
                                    const xInput = document.getElementById('demo-x') as HTMLInputElement;
                                    const yInput = document.getElementById('demo-y') as HTMLInputElement;
                                    const x = parseFloat(xInput.value) || 0;
                                    const y = parseFloat(yInput.value) || 0;
                                    addPoint(x, y);
                                    xInput.value = '';
                                    yInput.value = '';
                                }}
                                className="px-3 py-1 bg-blue-600 text-white text-sm rounded hover:bg-blue-700"
                            >
                                追加
                            </button>
                        </div>
                    </div>

                    {/* アクションボタン */}
                    <div className="flex gap-2">
                        <button
                            onClick={cancelMeasurement}
                            className="flex-1 px-3 py-2 bg-gray-200 text-gray-700 rounded hover:bg-gray-300 text-sm"
                        >
                            キャンセル
                        </button>
                        {mode === 'area' && points.length >= 3 && (
                            <button
                                onClick={() => completeMeasurement()}
                                className="flex-1 px-3 py-2 bg-green-600 text-white rounded hover:bg-green-700 text-sm"
                            >
                                完了
                            </button>
                        )}
                    </div>
                </div>
            )}

            {/* 測定結果リスト */}
            {measurements.length > 0 && (
                <div className="flex-1 overflow-y-auto border-t border-gray-200">
                    <div className="p-3">
                        <h4 className="text-sm font-semibold text-gray-700 mb-2">測定結果</h4>
                        <div className="space-y-2">
                            {measurements.map((m) => (
                                <div
                                    key={m.id}
                                    className="p-2 bg-gray-50 rounded border border-gray-200"
                                >
                                    <div className="flex justify-between items-start mb-1">
                                        <span className="text-xs font-medium text-gray-700">
                                            {m.label}
                                        </span>
                                        <button
                                            onClick={() => deleteMeasurement(m.id)}
                                            className="text-gray-400 hover:text-red-500"
                                            title="削除"
                                        >
                                            <Trash2 className="w-3 h-3" />
                                        </button>
                                    </div>
                                    <div className="text-sm font-bold text-gray-900">
                                        {m.value.toFixed(2)} {m.unit}
                                    </div>
                                    <div className="text-xs text-gray-500">
                                        {m.type === 'distance' ? '距離' : '面積'} ({m.points.length}点)
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>
                </div>
            )}

            {/* ヒント */}
            <div className="p-3 bg-gray-50 border-t border-gray-200 rounded-b-lg">
                <p className="text-xs text-gray-500">
                    💡 図面上をクリックして測定を開始してください
                </p>
            </div>
        </div>
    );
});

MeasurementTool.displayName = 'MeasurementTool';

export default MeasurementTool;
