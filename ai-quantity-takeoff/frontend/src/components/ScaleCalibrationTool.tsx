/**
 * 縮尺キャリブレーションツール
 * 
 * 図面上で2点をクリックして距離を測定し、実寸法を入力することで
 * 正確な縮尺を計算するツール
 */

'use client';

import React, { useState, useCallback, useEffect } from 'react';
import { createDrawingScale, type DrawingScale, SCALE_PRESETS } from '@/config/DrawingScaleConfig';

interface Point {
    x: number;
    y: number;
}

interface ScaleCalibrationToolProps {
    /** 現在の縮尺設定 */
    currentScale?: DrawingScale;
    /** キャリブレーション完了時のコールバック */
    onCalibrationComplete?: (scale: DrawingScale) => void;
    /** ツールを閉じる時のコールバック */
    onClose?: () => void;
    /** キャンバス上でポイントが選択された時のコールバック */
    onPointSelect?: (point: Point, index: 1 | 2) => void;
    /** PDFのDPI設定 */
    pdfDpi?: number;
}

type CalibrationStep = 'intro' | 'point1' | 'point2' | 'input' | 'complete';

export default function ScaleCalibrationTool({
    currentScale,
    onCalibrationComplete,
    onClose,
    onPointSelect,
    pdfDpi = 150
}: ScaleCalibrationToolProps) {
    const [step, setStep] = useState<CalibrationStep>('intro');
    const [point1, setPoint1] = useState<Point | null>(null);
    const [point2, setPoint2] = useState<Point | null>(null);
    const [realDistance, setRealDistance] = useState<string>('');
    const [unit, setUnit] = useState<'mm' | 'm'>('mm');
    const [calculatedScale, setCalculatedScale] = useState<DrawingScale | null>(null);
    const [usePreset, setUsePreset] = useState(false);
    const [selectedPreset, setSelectedPreset] = useState<string>('1:100');

    // 2点間の距離（ピクセル）
    const pixelDistance = point1 && point2
        ? Math.sqrt(Math.pow(point2.x - point1.x, 2) + Math.pow(point2.y - point1.y, 2))
        : 0;

    // 縮尺計算
    const calculateScale = useCallback(() => {
        if (!point1 || !point2 || !realDistance) return;

        const distanceNum = parseFloat(realDistance);
        if (isNaN(distanceNum) || distanceNum <= 0) return;

        // 実距離（mm単位に統一）
        const realDistanceMm = unit === 'm' ? distanceNum * 1000 : distanceNum;

        // ピクセル/mm を計算
        const pixelPerMm = pixelDistance / realDistanceMm;
        const pixelPerMeter = pixelPerMm * 1000;

        // 縮尺を推定（1:X の X を計算）
        // pdfDpi から実際の縮尺を逆算
        const MM_TO_INCH = 25.4;
        const estimatedScale = realDistanceMm * (pdfDpi / MM_TO_INCH) / pixelDistance;

        // 近い標準縮尺を選択
        const standardScales = [50, 100, 200, 500];
        const closestScale = standardScales.reduce((prev, curr) =>
            Math.abs(curr - estimatedScale) < Math.abs(prev - estimatedScale) ? curr : prev
        );

        const scale: DrawingScale = {
            pdfScale: closestScale,
            pdfDpi: pdfDpi,
            realWorldUnit: 'mm',
            pixelPerMeter: Math.round(pixelPerMeter),
            scaleLabel: `1:${closestScale}`
        };

        setCalculatedScale(scale);
    }, [point1, point2, realDistance, unit, pixelDistance, pdfDpi]);

    // 入力値変更時に再計算
    useEffect(() => {
        if (step === 'input' && realDistance) {
            calculateScale();
        }
    }, [realDistance, unit, calculateScale, step]);

    // ポイント1選択
    const handlePoint1Click = () => {
        setStep('point1');
        onPointSelect?.({ x: 0, y: 0 }, 1);  // キャンバスへ通知
    };

    // ポイント2選択
    const handlePoint2Click = () => {
        setStep('point2');
        onPointSelect?.({ x: 0, y: 0 }, 2);  // キャンバスへ通知
    };

    // 外部からポイント設定
    const setPointFromCanvas = useCallback((point: Point, index: 1 | 2) => {
        if (index === 1) {
            setPoint1(point);
            setStep('point2');
        } else {
            setPoint2(point);
            setStep('input');
        }
    }, []);

    // キャリブレーション適用
    const applyCalibration = () => {
        let scaleToApply: DrawingScale;

        if (usePreset) {
            scaleToApply = SCALE_PRESETS[selectedPreset] || SCALE_PRESETS['1:100'];
        } else if (calculatedScale) {
            scaleToApply = calculatedScale;
        } else {
            return;
        }

        onCalibrationComplete?.(scaleToApply);
        setStep('complete');
    };

    // リセット
    const reset = () => {
        setPoint1(null);
        setPoint2(null);
        setRealDistance('');
        setCalculatedScale(null);
        setStep('intro');
    };

    // setPointFromCanvas を外部に公開
    React.useImperativeHandle(
        React.useRef({ setPointFromCanvas }),
        () => ({ setPointFromCanvas }),
        [setPointFromCanvas]
    );

    return (
        <div className="bg-gray-800 rounded-lg shadow-lg p-4 w-80">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-4">
                <h3 className="text-white font-semibold flex items-center gap-2">
                    <span>📏</span>
                    縮尺キャリブレーション
                </h3>
                {onClose && (
                    <button
                        onClick={onClose}
                        className="text-gray-400 hover:text-red-400 text-lg"
                    >
                        ×
                    </button>
                )}
            </div>

            {/* 現在の設定 */}
            {currentScale && (
                <div className="bg-gray-700 rounded p-2 mb-4 text-sm text-gray-300">
                    <div className="flex justify-between">
                        <span>現在の縮尺:</span>
                        <span className="text-white">{currentScale.scaleLabel}</span>
                    </div>
                    <div className="flex justify-between">
                        <span>1m =</span>
                        <span className="text-white">{currentScale.pixelPerMeter}px</span>
                    </div>
                </div>
            )}

            {/* ステップ: イントロ */}
            {step === 'intro' && (
                <div className="space-y-4">
                    <p className="text-gray-300 text-sm">
                        図面上の2点をクリックして寸法を入力することで、正確な縮尺を設定できます。
                    </p>

                    {/* プリセット選択モード */}
                    <div className="flex items-center gap-2 mb-3">
                        <input
                            type="checkbox"
                            id="usePreset"
                            checked={usePreset}
                            onChange={(e) => setUsePreset(e.target.checked)}
                            className="w-4 h-4"
                        />
                        <label htmlFor="usePreset" className="text-gray-300 text-sm">
                            プリセットを使用
                        </label>
                    </div>

                    {usePreset ? (
                        <div className="space-y-2">
                            <label className="text-gray-400 text-sm">縮尺を選択:</label>
                            <div className="grid grid-cols-2 gap-2">
                                {Object.keys(SCALE_PRESETS).map((preset) => (
                                    <button
                                        key={preset}
                                        onClick={() => setSelectedPreset(preset)}
                                        className={`py-2 rounded text-sm ${selectedPreset === preset
                                                ? 'bg-blue-600 text-white'
                                                : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                                            }`}
                                    >
                                        {preset}
                                    </button>
                                ))}
                            </div>
                            <button
                                onClick={applyCalibration}
                                className="w-full py-2 bg-green-600 text-white rounded hover:bg-green-500 mt-4"
                            >
                                適用
                            </button>
                        </div>
                    ) : (
                        <button
                            onClick={handlePoint1Click}
                            className="w-full py-2 bg-blue-600 text-white rounded hover:bg-blue-500"
                        >
                            キャリブレーション開始
                        </button>
                    )}
                </div>
            )}

            {/* ステップ: ポイント1選択 */}
            {step === 'point1' && (
                <div className="space-y-4">
                    <div className="bg-blue-900/30 border border-blue-500 rounded p-3 text-center">
                        <p className="text-blue-300">
                            📍 <strong>1点目</strong>をクリックしてください
                        </p>
                    </div>

                    <p className="text-gray-400 text-sm">
                        寸法線の端点など、既知の距離の始点をクリックしてください。
                    </p>

                    {/* デモ用: 手動入力 */}
                    <div className="flex gap-2">
                        <input
                            type="number"
                            placeholder="X"
                            className="flex-1 bg-gray-700 text-white rounded px-2 py-1 text-sm"
                            onChange={(e) => {
                                const x = parseFloat(e.target.value) || 0;
                                if (point1) setPoint1({ ...point1, x });
                                else setPoint1({ x, y: 0 });
                            }}
                        />
                        <input
                            type="number"
                            placeholder="Y"
                            className="flex-1 bg-gray-700 text-white rounded px-2 py-1 text-sm"
                            onChange={(e) => {
                                const y = parseFloat(e.target.value) || 0;
                                if (point1) setPoint1({ ...point1, y });
                                else setPoint1({ x: 0, y });
                            }}
                        />
                        <button
                            onClick={() => point1 && setStep('point2')}
                            className="bg-blue-600 text-white px-3 rounded text-sm"
                        >
                            次へ
                        </button>
                    </div>

                    <button
                        onClick={reset}
                        className="w-full py-1 text-gray-400 hover:text-white text-sm"
                    >
                        キャンセル
                    </button>
                </div>
            )}

            {/* ステップ: ポイント2選択 */}
            {step === 'point2' && (
                <div className="space-y-4">
                    <div className="bg-green-900/30 border border-green-500 rounded p-3 text-center">
                        <p className="text-green-300">
                            📍 <strong>2点目</strong>をクリックしてください
                        </p>
                    </div>

                    {point1 && (
                        <div className="text-gray-400 text-sm">
                            1点目: ({point1.x.toFixed(0)}, {point1.y.toFixed(0)})
                        </div>
                    )}

                    {/* デモ用: 手動入力 */}
                    <div className="flex gap-2">
                        <input
                            type="number"
                            placeholder="X"
                            className="flex-1 bg-gray-700 text-white rounded px-2 py-1 text-sm"
                            onChange={(e) => {
                                const x = parseFloat(e.target.value) || 0;
                                if (point2) setPoint2({ ...point2, x });
                                else setPoint2({ x, y: 0 });
                            }}
                        />
                        <input
                            type="number"
                            placeholder="Y"
                            className="flex-1 bg-gray-700 text-white rounded px-2 py-1 text-sm"
                            onChange={(e) => {
                                const y = parseFloat(e.target.value) || 0;
                                if (point2) setPoint2({ ...point2, y });
                                else setPoint2({ x: 0, y });
                            }}
                        />
                        <button
                            onClick={() => point2 && setStep('input')}
                            className="bg-blue-600 text-white px-3 rounded text-sm"
                        >
                            次へ
                        </button>
                    </div>

                    <button
                        onClick={reset}
                        className="w-full py-1 text-gray-400 hover:text-white text-sm"
                    >
                        キャンセル
                    </button>
                </div>
            )}

            {/* ステップ: 距離入力 */}
            {step === 'input' && (
                <div className="space-y-4">
                    <div className="bg-gray-700 rounded p-3">
                        <div className="flex justify-between text-gray-300 text-sm mb-2">
                            <span>画面上の距離:</span>
                            <span className="text-white font-mono">{pixelDistance.toFixed(1)} px</span>
                        </div>
                        {point1 && point2 && (
                            <div className="text-gray-500 text-xs">
                                ({point1.x.toFixed(0)}, {point1.y.toFixed(0)}) → ({point2.x.toFixed(0)}, {point2.y.toFixed(0)})
                            </div>
                        )}
                    </div>

                    <div>
                        <label className="text-gray-400 text-sm block mb-1">
                            実際の距離を入力:
                        </label>
                        <div className="flex gap-2">
                            <input
                                type="number"
                                value={realDistance}
                                onChange={(e) => setRealDistance(e.target.value)}
                                placeholder="例: 5000"
                                className="flex-1 bg-gray-700 text-white rounded px-3 py-2"
                            />
                            <select
                                value={unit}
                                onChange={(e) => setUnit(e.target.value as 'mm' | 'm')}
                                className="bg-gray-700 text-white rounded px-3 py-2"
                            >
                                <option value="mm">mm</option>
                                <option value="m">m</option>
                            </select>
                        </div>
                    </div>

                    {calculatedScale && (
                        <div className="bg-green-900/30 border border-green-500 rounded p-3">
                            <div className="flex justify-between text-green-300 text-sm">
                                <span>推定縮尺:</span>
                                <span className="text-white font-bold">{calculatedScale.scaleLabel}</span>
                            </div>
                            <div className="flex justify-between text-green-300 text-sm">
                                <span>1m =</span>
                                <span className="text-white">{calculatedScale.pixelPerMeter} px</span>
                            </div>
                        </div>
                    )}

                    <div className="flex gap-2">
                        <button
                            onClick={reset}
                            className="flex-1 py-2 bg-gray-600 text-white rounded hover:bg-gray-500"
                        >
                            やり直す
                        </button>
                        <button
                            onClick={applyCalibration}
                            disabled={!calculatedScale}
                            className="flex-1 py-2 bg-green-600 text-white rounded hover:bg-green-500 disabled:bg-gray-600 disabled:cursor-not-allowed"
                        >
                            適用
                        </button>
                    </div>
                </div>
            )}

            {/* ステップ: 完了 */}
            {step === 'complete' && (
                <div className="space-y-4 text-center">
                    <div className="text-4xl mb-2">✅</div>
                    <p className="text-white font-semibold">キャリブレーション完了</p>
                    {calculatedScale && (
                        <p className="text-gray-400">
                            縮尺: <span className="text-white">{calculatedScale.scaleLabel}</span>
                        </p>
                    )}
                    <button
                        onClick={onClose}
                        className="w-full py-2 bg-blue-600 text-white rounded hover:bg-blue-500"
                    >
                        閉じる
                    </button>
                </div>
            )}
        </div>
    );
}

// 外部から呼び出すためのref型
export interface ScaleCalibrationToolRef {
    setPointFromCanvas: (point: Point, index: 1 | 2) => void;
}
