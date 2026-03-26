'use client';

/**
 * AI検出 PoC テストページ
 */

import { useState, useCallback } from 'react';
import { detectElements, summarizeDetection, DetectedElement } from '@/services/aiDetectionService';
import { useElementConfirmation } from '@/hooks/useElementConfirmation';
import { VectorData } from '@/utils/vectorRenderer';

// テスト用のモックベクターデータ
const MOCK_VECTORS: VectorData[] = [
    // 柱（正方形に近い矩形）
    {
        id: 'v1',
        layer_name: 'test',
        vector_type: 'polygon',
        stroke_width: 1,
        color: [0, 0, 0],
        geometry: {
            type: 'LineString',
            coordinates: [[0, 0], [600, 0], [600, 600], [0, 600], [0, 0]]
        }
    },
    // 壁（細長い矩形）
    {
        id: 'v2',
        layer_name: 'test',
        vector_type: 'polygon',
        stroke_width: 1,
        color: [0, 0, 0],
        geometry: {
            type: 'LineString',
            coordinates: [[1000, 0], [4000, 0], [4000, 200], [1000, 200], [1000, 0]]
        }
    },
    // 梁（長い直線）
    {
        id: 'v3',
        layer_name: 'test',
        vector_type: 'line',
        stroke_width: 2,
        color: [0, 0, 1],
        geometry: {
            type: 'LineString',
            coordinates: [[0, 1000], [3000, 1000]]
        }
    },
];

// 部材タイプ設定
const TYPE_CONFIG: Record<string, { label: string; color: string; icon: string }> = {
    column: { label: '柱', color: '#ef4444', icon: '🏛️' },
    beam: { label: '梁', color: '#3b82f6', icon: '🏗️' },
    wall: { label: '壁', color: '#10b981', icon: '🧱' },
    slab: { label: 'スラブ', color: '#8b5cf6', icon: '⬜' },
    unknown: { label: '不明', color: '#6b7280', icon: '❓' },
};

export default function AIDetectionPocPage() {
    const [log, setLog] = useState<string[]>([]);
    const [isDetecting, setIsDetecting] = useState(false);
    const [detectedResult, setDetectedResult] = useState<DetectedElement[]>([]);

    const {
        detectedElements,
        confirmedElements,
        setElements,
        confirmElement,
        rejectElement,
        confirmAll,
        resetAll,
        stats,
    } = useElementConfirmation();

    const addLog = (msg: string) => {
        setLog(prev => [...prev.slice(-29), `[${new Date().toLocaleTimeString()}] ${msg}`]);
    };

    // AI検出実行
    const handleDetect = useCallback(() => {
        setIsDetecting(true);
        addLog('🔍 AI検出を開始...');

        setTimeout(() => {
            const elements = detectElements(MOCK_VECTORS);
            const summary = summarizeDetection(elements);

            setElements(elements);
            setDetectedResult(elements);

            addLog(`✅ 検出完了: 柱=${summary.column}, 梁=${summary.beam}, 壁=${summary.wall}, スラブ=${summary.slab}`);
            setIsDetecting(false);
        }, 500);
    }, [setElements]);

    // 確定
    const handleConfirm = useCallback((element: DetectedElement) => {
        confirmElement(element.id);
        addLog(`✓ 確定: ${TYPE_CONFIG[element.type].label} (${element.id})`);
    }, [confirmElement]);

    // 却下
    const handleReject = useCallback((element: DetectedElement) => {
        rejectElement(element.id);
        addLog(`✕ 却下: ${TYPE_CONFIG[element.type].label} (${element.id})`);
    }, [rejectElement]);

    // 全確定
    const handleConfirmAll = useCallback(() => {
        confirmAll();
        addLog(`✓✓ 全部材を確定 (${stats.detected}件)`);
    }, [confirmAll, stats.detected]);

    // リセット
    const handleReset = useCallback(() => {
        resetAll();
        addLog('↺ リセット完了');
    }, [resetAll]);

    return (
        <div className="min-h-screen bg-gray-900 text-white p-8">
            <div className="max-w-6xl mx-auto">
                <h1 className="text-3xl font-bold mb-2">🤖 AI部材検出 PoC</h1>
                <p className="text-gray-400 mb-6">
                    ルールベースの部材検出（矩形→柱/壁、直線→梁）のテスト
                </p>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                    {/* 左: コントロール */}
                    <div>
                        <div className="bg-gray-800 rounded-lg p-4 mb-4">
                            <h3 className="text-lg font-semibold mb-4">📋 テストデータ</h3>
                            <p className="text-sm text-gray-400 mb-4">
                                {MOCK_VECTORS.length} 件のモックベクターを使用
                            </p>
                            <ul className="text-sm space-y-1 text-gray-300">
                                <li>• 600×600mm 矩形（柱候補）</li>
                                <li>• 3000×200mm 矩形（壁候補）</li>
                                <li>• 3000mm 直線（梁候補）</li>
                            </ul>
                        </div>

                        <div className="bg-gray-800 rounded-lg p-4 mb-4">
                            <h3 className="text-lg font-semibold mb-4">⚡ アクション</h3>
                            <button
                                onClick={handleDetect}
                                disabled={isDetecting}
                                className="w-full px-4 py-3 rounded-lg bg-gradient-to-r from-purple-600 to-blue-600 hover:from-purple-700 hover:to-blue-700 text-white font-bold mb-4 disabled:opacity-50"
                            >
                                {isDetecting ? '検出中...' : '🔍 AI検出を実行'}
                            </button>

                            <div className="grid grid-cols-2 gap-2">
                                <button
                                    onClick={handleConfirmAll}
                                    disabled={stats.detected === 0}
                                    className="px-3 py-2 rounded bg-green-600 hover:bg-green-700 disabled:opacity-50"
                                >
                                    全て確定
                                </button>
                                <button
                                    onClick={handleReset}
                                    className="px-3 py-2 rounded bg-gray-600 hover:bg-gray-700"
                                >
                                    リセット
                                </button>
                            </div>
                        </div>

                        {/* 検出結果 */}
                        <div className="bg-gray-800 rounded-lg p-4">
                            <h3 className="text-lg font-semibold mb-4">📊 検出結果</h3>

                            {detectedElements.length === 0 && confirmedElements.length === 0 ? (
                                <p className="text-gray-500 text-center py-4">
                                    検出を実行してください
                                </p>
                            ) : (
                                <div className="space-y-2">
                                    {/* 未確定 */}
                                    {detectedElements.map(el => (
                                        <div key={el.id} className="p-3 rounded border-2 border-yellow-500/50 bg-yellow-900/20">
                                            <div className="flex items-center justify-between mb-2">
                                                <span>
                                                    {TYPE_CONFIG[el.type].icon} {TYPE_CONFIG[el.type].label}
                                                </span>
                                                <span className="text-xs text-yellow-400">
                                                    {Math.round(el.confidence * 100)}%
                                                </span>
                                            </div>
                                            <div className="flex gap-2">
                                                <button
                                                    onClick={() => handleConfirm(el)}
                                                    className="flex-1 px-2 py-1 rounded bg-green-600 text-sm"
                                                >
                                                    確定
                                                </button>
                                                <button
                                                    onClick={() => handleReject(el)}
                                                    className="flex-1 px-2 py-1 rounded bg-red-600 text-sm"
                                                >
                                                    却下
                                                </button>
                                            </div>
                                        </div>
                                    ))}

                                    {/* 確定済み */}
                                    {confirmedElements.map(el => (
                                        <div key={el.id} className="p-3 rounded border-2 border-green-500/50 bg-green-900/20">
                                            <span className="text-green-400">
                                                ✓ {TYPE_CONFIG[el.type].icon} {TYPE_CONFIG[el.type].label}（確定）
                                            </span>
                                        </div>
                                    ))}
                                </div>
                            )}

                            <div className="mt-4 pt-4 border-t border-gray-700 text-sm text-gray-400">
                                確定: {stats.confirmed} / 却下: {stats.rejected} / 未処理: {stats.detected}
                            </div>
                        </div>
                    </div>

                    {/* 右: ログ */}
                    <div className="bg-gray-800 rounded-lg p-4">
                        <h3 className="text-lg font-semibold mb-4">📝 ログ</h3>
                        <div className="bg-gray-900 rounded p-4 h-96 overflow-y-auto font-mono text-sm">
                            {log.length === 0 ? (
                                <p className="text-gray-500">アクションを実行するとログが表示されます</p>
                            ) : (
                                log.map((entry, i) => (
                                    <div key={i} className="text-green-400">{entry}</div>
                                ))
                            )}
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );
}
