/**
 * AIDetectionPanel - AI部材検出パネル
 * 
 * ベクターからAI検出を実行し、検出結果の確定/却下を行うUI
 */

'use client';

import React, { useState, useCallback } from 'react';
import { detectElements, summarizeDetection, DetectedElement } from '@/services/aiDetectionService';
import { useElementConfirmation } from '@/hooks/useElementConfirmation';
import { VectorData } from '@/utils/vectorRenderer';

interface AIDetectionPanelProps {
    /** 検出対象のベクターデータ */
    vectors: VectorData[];
    /** 検出結果をキャンバスに描画するコールバック */
    onDetectionComplete?: (elements: DetectedElement[]) => void;
    /** 部材確定時のコールバック */
    onElementConfirmed?: (element: DetectedElement) => void;
    /** 部材却下時のコールバック */
    onElementRejected?: (element: DetectedElement) => void;
    /** パネルを閉じるコールバック */
    onClose?: () => void;
}

// 部材タイプの日本語表示と色
const TYPE_CONFIG: Record<string, { label: string; color: string; icon: string }> = {
    column: { label: '柱', color: '#ef4444', icon: '🏛️' },
    beam: { label: '梁', color: '#3b82f6', icon: '🏗️' },
    wall: { label: '壁', color: '#10b981', icon: '🧱' },
    slab: { label: 'スラブ', color: '#8b5cf6', icon: '⬜' },
    unknown: { label: '不明', color: '#6b7280', icon: '❓' },
};

export function AIDetectionPanel({
    vectors,
    onDetectionComplete,
    onElementConfirmed,
    onElementRejected,
    onClose,
}: AIDetectionPanelProps) {
    const [isDetecting, setIsDetecting] = useState(false);
    const [hasDetected, setHasDetected] = useState(false);

    const {
        detectedElements,
        confirmedElements,
        rejectedElements,
        setElements,
        confirmElement,
        rejectElement,
        confirmAll,
        resetAll,
        stats,
    } = useElementConfirmation();

    // AI検出を実行
    const handleDetect = useCallback(async () => {
        setIsDetecting(true);
        try {
            // 少し待機してUIを更新
            await new Promise(resolve => setTimeout(resolve, 100));

            const elements = detectElements(vectors);
            setElements(elements);
            setHasDetected(true);
            onDetectionComplete?.(elements);
        } finally {
            setIsDetecting(false);
        }
    }, [vectors, setElements, onDetectionComplete]);

    // 単一確定
    const handleConfirm = useCallback((element: DetectedElement) => {
        confirmElement(element.id);
        onElementConfirmed?.({ ...element, status: 'confirmed' });
    }, [confirmElement, onElementConfirmed]);

    // 単一却下
    const handleReject = useCallback((element: DetectedElement) => {
        rejectElement(element.id);
        onElementRejected?.({ ...element, status: 'rejected' });
    }, [rejectElement, onElementRejected]);

    // 全確定
    const handleConfirmAll = useCallback(() => {
        confirmAll();
        detectedElements.forEach(el => onElementConfirmed?.({ ...el, status: 'confirmed' }));
    }, [confirmAll, detectedElements, onElementConfirmed]);

    // 集計情報
    const summary = hasDetected ? summarizeDetection([...detectedElements, ...confirmedElements]) : null;

    return (
        <div className="bg-gray-900 border-l border-gray-700 h-full flex flex-col w-80">
            {/* ヘッダー */}
            <div className="p-4 border-b border-gray-700 bg-gray-800/50">
                <div className="flex justify-between items-center">
                    <h2 className="text-lg font-bold text-white flex items-center gap-2">
                        🤖 AI検出
                    </h2>
                    {onClose && (
                        <button
                            onClick={onClose}
                            className="text-gray-400 hover:text-white"
                            title="閉じる"
                        >
                            ✕
                        </button>
                    )}
                </div>
            </div>

            {/* 検出ボタン */}
            <div className="p-4 border-b border-gray-700">
                <button
                    onClick={handleDetect}
                    disabled={isDetecting || vectors.length === 0}
                    className="w-full px-4 py-3 rounded-lg bg-gradient-to-r from-purple-600 to-blue-600 hover:from-purple-700 hover:to-blue-700 text-white font-bold transition-all disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                >
                    {isDetecting ? (
                        <>
                            <span className="animate-spin">⚡</span>
                            検出中...
                        </>
                    ) : (
                        <>
                            <span>🔍</span>
                            部材を検出
                        </>
                    )}
                </button>
                <p className="text-xs text-gray-500 mt-2 text-center">
                    {vectors.length} ベクターから検出
                </p>
            </div>

            {/* 検出結果サマリー */}
            {hasDetected && summary && (
                <div className="p-4 border-b border-gray-700 bg-gray-800/30">
                    <div className="grid grid-cols-4 gap-2 text-center">
                        {Object.entries(TYPE_CONFIG).map(([type, config]) => (
                            type !== 'unknown' && (
                                <div key={type} className="p-2 rounded bg-gray-700/50">
                                    <div className="text-lg">{config.icon}</div>
                                    <div className="text-xl font-bold text-white">{summary[type] || 0}</div>
                                    <div className="text-xs text-gray-400">{config.label}</div>
                                </div>
                            )
                        ))}
                    </div>
                </div>
            )}

            {/* 検出リスト */}
            <div className="flex-1 overflow-y-auto p-4 space-y-2">
                {!hasDetected && (
                    <div className="text-gray-500 text-center py-8">
                        「部材を検出」ボタンをクリックして開始
                    </div>
                )}

                {hasDetected && detectedElements.length === 0 && confirmedElements.length === 0 && (
                    <div className="text-gray-500 text-center py-8">
                        検出された部材はありません
                    </div>
                )}

                {/* 検出済み（未確定） */}
                {detectedElements.map(element => (
                    <div
                        key={element.id}
                        className="p-3 rounded-lg border-2 border-yellow-500/50 bg-yellow-900/20"
                    >
                        <div className="flex items-center justify-between mb-2">
                            <div className="flex items-center gap-2">
                                <span>{TYPE_CONFIG[element.type]?.icon || '❓'}</span>
                                <span className="font-bold text-white">
                                    {TYPE_CONFIG[element.type]?.label || element.type}
                                </span>
                            </div>
                            <span className="text-xs text-yellow-400">
                                {Math.round(element.confidence * 100)}%
                            </span>
                        </div>
                        <div className="text-xs text-gray-400 mb-2">
                            {element.boundingBox.width.toFixed(0)} × {element.boundingBox.height.toFixed(0)} mm
                        </div>
                        <div className="flex gap-2">
                            <button
                                onClick={() => handleConfirm(element)}
                                className="flex-1 px-2 py-1 rounded bg-green-600 hover:bg-green-700 text-white text-sm"
                            >
                                ✓ 確定
                            </button>
                            <button
                                onClick={() => handleReject(element)}
                                className="flex-1 px-2 py-1 rounded bg-red-600 hover:bg-red-700 text-white text-sm"
                            >
                                ✕ 却下
                            </button>
                        </div>
                    </div>
                ))}

                {/* 確定済み */}
                {confirmedElements.map(element => (
                    <div
                        key={element.id}
                        className="p-3 rounded-lg border-2 border-green-500/50 bg-green-900/20"
                    >
                        <div className="flex items-center gap-2">
                            <span>✓</span>
                            <span>{TYPE_CONFIG[element.type]?.icon}</span>
                            <span className="text-green-400">
                                {TYPE_CONFIG[element.type]?.label}（確定）
                            </span>
                        </div>
                    </div>
                ))}
            </div>

            {/* フッター */}
            {hasDetected && stats.detected > 0 && (
                <div className="p-4 border-t border-gray-700 bg-gray-800/30">
                    <div className="flex gap-2">
                        <button
                            onClick={handleConfirmAll}
                            className="flex-1 px-3 py-2 rounded bg-green-600 hover:bg-green-700 text-white font-medium"
                        >
                            全て確定 ({stats.detected})
                        </button>
                        <button
                            onClick={resetAll}
                            className="px-3 py-2 rounded bg-gray-600 hover:bg-gray-700 text-white"
                            title="リセット"
                        >
                            ↺
                        </button>
                    </div>
                </div>
            )}

            {/* ステータスバー */}
            <div className="p-2 border-t border-gray-700 bg-gray-800/50 text-xs text-gray-500 text-center">
                確定: {stats.confirmed} / 却下: {stats.rejected} / 未処理: {stats.detected}
            </div>
        </div>
    );
}

export default AIDetectionPanel;
