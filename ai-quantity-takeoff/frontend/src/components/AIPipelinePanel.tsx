/**
 * AI積算パイプラインパネル
 * 
 * PDF/画像から自動的に部材を検出し、型枠面積・コストを計算するUI
 */

'use client';

import React, { useState, useCallback } from 'react';

interface PipelineResult {
    project_id: string;
    drawing_id: string;
    status: string;
    pages_analyzed: number;
    members_detected: Record<string, number>;
    dimensions_extracted: number;
    db_records_created: number;
    execution_time_ms: number;
    errors: string[];
    formwork_estimation?: FormworkEstimation;
}

interface FormworkEstimation {
    project_id: string;
    generated_at: string;
    members: FormworkMember[];
    summary: Record<string, number>;
    total_formwork_area_sqm: number;
    total_cost: number;
}

interface FormworkMember {
    symbol: string;
    member_type: string;
    count: number;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    thickness_mm?: number;
    floor_height_m: number;
    floors: string[];
    formwork_area_sqm?: number;
    unit_cost?: number;
    total_cost?: number;
}

interface AIPipelinePanelProps {
    projectId: string;
    onClose?: () => void;
    onComplete?: (result: PipelineResult) => void;
}

// 部材タイプ表示設定
const MEMBER_TYPE_CONFIG: Record<string, { label: string; color: string; icon: string }> = {
    column: { label: '柱', color: '#ef4444', icon: '🏛️' },
    girder: { label: '大梁', color: '#3b82f6', icon: '🏗️' },
    beam: { label: '小梁', color: '#60a5fa', icon: '📏' },
    wall: { label: '壁', color: '#10b981', icon: '🧱' },
    slab: { label: '床', color: '#8b5cf6', icon: '⬜' },
};

export function AIPipelinePanel({
    projectId,
    onClose,
    onComplete,
}: AIPipelinePanelProps) {
    const [isRunning, setIsRunning] = useState(false);
    const [result, setResult] = useState<PipelineResult | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [currentPhase, setCurrentPhase] = useState<string>('');

    // パイプライン実行
    const runPipeline = useCallback(async () => {
        setIsRunning(true);
        setError(null);
        setResult(null);

        try {
            setCurrentPhase('Phase 1: ページ分類...');
            await new Promise(r => setTimeout(r, 300));

            setCurrentPhase('Phase 2: 部材検出...');
            await new Promise(r => setTimeout(r, 300));

            setCurrentPhase('Phase 3: 寸法抽出...');
            await new Promise(r => setTimeout(r, 300));

            setCurrentPhase('Phase 4: DB登録...');
            await new Promise(r => setTimeout(r, 300));

            setCurrentPhase('Phase 5: 型枠計算...');

            // API呼び出し
            const response = await fetch(`/api/ai-detection/pipeline/${projectId}`, {
                method: 'POST',
            });

            if (!response.ok) {
                throw new Error(`API error: ${response.status}`);
            }

            const data: PipelineResult = await response.json();
            setResult(data);
            setCurrentPhase('完了');
            onComplete?.(data);

        } catch (err) {
            console.error('Pipeline error:', err);
            setError(err instanceof Error ? err.message : 'パイプライン実行エラー');
            setCurrentPhase('エラー');
        } finally {
            setIsRunning(false);
        }
    }, [projectId, onComplete]);

    return (
        <div className="bg-gray-900 border-l border-gray-700 h-full flex flex-col w-96">
            {/* ヘッダー */}
            <div className="p-4 border-b border-gray-700 bg-gradient-to-r from-purple-900/50 to-blue-900/50">
                <div className="flex justify-between items-center">
                    <h2 className="text-lg font-bold text-white flex items-center gap-2">
                        🤖 AI積算パイプライン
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
                <p className="text-xs text-gray-400 mt-1">
                    PDF図面から自動的に部材を検出し、型枠積算を実行
                </p>
            </div>

            {/* 実行ボタン */}
            <div className="p-4 border-b border-gray-700">
                <button
                    onClick={runPipeline}
                    disabled={isRunning}
                    className="w-full px-4 py-4 rounded-lg bg-gradient-to-r from-purple-600 to-blue-600 hover:from-purple-700 hover:to-blue-700 text-white font-bold text-lg transition-all disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2 shadow-lg shadow-purple-500/20"
                >
                    {isRunning ? (
                        <>
                            <span className="animate-spin">⚡</span>
                            {currentPhase}
                        </>
                    ) : (
                        <>
                            <span>🚀</span>
                            積算パイプライン実行
                        </>
                    )}
                </button>

                {isRunning && (
                    <div className="mt-3 bg-gray-800 rounded-lg p-3">
                        <div className="flex items-center gap-2 text-sm text-blue-400">
                            <div className="w-2 h-2 bg-blue-400 rounded-full animate-pulse"></div>
                            {currentPhase}
                        </div>
                    </div>
                )}
            </div>

            {/* エラー表示 */}
            {error && (
                <div className="p-4 bg-red-900/30 border-b border-red-500/30">
                    <div className="text-red-400 text-sm">
                        ❌ {error}
                    </div>
                </div>
            )}

            {/* 結果表示 */}
            {result && (
                <div className="flex-1 overflow-y-auto">
                    {/* サマリー */}
                    <div className="p-4 border-b border-gray-700 bg-green-900/20">
                        <div className="flex items-center gap-2 mb-3">
                            <span className="text-green-400 text-xl">✓</span>
                            <span className="text-white font-bold">積算完了</span>
                            <span className="text-xs text-gray-400">
                                ({result.execution_time_ms}ms)
                            </span>
                        </div>
                        <div className="grid grid-cols-2 gap-2 text-sm">
                            <div className="bg-gray-800/50 rounded p-2">
                                <div className="text-gray-400 text-xs">ページ数</div>
                                <div className="text-white font-bold text-lg">{result.pages_analyzed}</div>
                            </div>
                            <div className="bg-gray-800/50 rounded p-2">
                                <div className="text-gray-400 text-xs">寸法抽出</div>
                                <div className="text-white font-bold text-lg">{result.dimensions_extracted}</div>
                            </div>
                        </div>
                    </div>

                    {/* 型枠計算結果 */}
                    {result.formwork_estimation && (
                        <>
                            {/* 合計 */}
                            <div className="p-4 border-b border-gray-700 bg-gradient-to-r from-yellow-900/30 to-orange-900/30">
                                <div className="text-yellow-400 text-sm mb-2">📊 型枠積算結果</div>
                                <div className="grid grid-cols-2 gap-3">
                                    <div className="bg-gray-800/50 rounded-lg p-3">
                                        <div className="text-gray-400 text-xs">総型枠面積</div>
                                        <div className="text-white font-bold text-2xl">
                                            {result.formwork_estimation.total_formwork_area_sqm.toFixed(1)}
                                            <span className="text-sm ml-1">㎡</span>
                                        </div>
                                    </div>
                                    <div className="bg-gray-800/50 rounded-lg p-3">
                                        <div className="text-gray-400 text-xs">総コスト</div>
                                        <div className="text-green-400 font-bold text-2xl">
                                            ¥{result.formwork_estimation.total_cost.toLocaleString()}
                                        </div>
                                    </div>
                                </div>
                            </div>

                            {/* 部材別内訳 */}
                            <div className="p-4 border-b border-gray-700">
                                <div className="text-gray-400 text-sm mb-3">📋 部材別内訳</div>
                                <div className="space-y-2">
                                    {result.formwork_estimation.members.map((member, idx) => (
                                        <div
                                            key={idx}
                                            className="bg-gray-800/50 rounded-lg p-3 flex items-center justify-between"
                                        >
                                            <div className="flex items-center gap-2">
                                                <span>{MEMBER_TYPE_CONFIG[member.member_type]?.icon || '📦'}</span>
                                                <div>
                                                    <div className="text-white font-bold">{member.symbol}</div>
                                                    <div className="text-xs text-gray-400">
                                                        {member.width_mm && member.depth_mm
                                                            ? `${member.width_mm}×${member.depth_mm}`
                                                            : member.width_mm && member.height_mm
                                                                ? `${member.width_mm}×${member.height_mm}`
                                                                : member.thickness_mm
                                                                    ? `t=${member.thickness_mm}`
                                                                    : '-'
                                                        }
                                                    </div>
                                                </div>
                                            </div>
                                            <div className="text-right">
                                                <div className="text-white font-bold">{member.count}本</div>
                                                <div className="text-xs text-gray-400">
                                                    {member.formwork_area_sqm?.toFixed(1)}㎡
                                                </div>
                                            </div>
                                            <div className="text-right text-green-400 font-mono">
                                                ¥{(member.total_cost || 0).toLocaleString()}
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            </div>

                            {/* 面積内訳 */}
                            <div className="p-4">
                                <div className="text-gray-400 text-sm mb-3">📐 種別内訳</div>
                                <div className="space-y-2">
                                    {Object.entries(result.formwork_estimation.summary).map(([type, area]) => (
                                        area > 0 && (
                                            <div key={type} className="flex items-center justify-between">
                                                <div className="flex items-center gap-2">
                                                    <span>{MEMBER_TYPE_CONFIG[type]?.icon || '📦'}</span>
                                                    <span className="text-white">
                                                        {MEMBER_TYPE_CONFIG[type]?.label || type}
                                                    </span>
                                                </div>
                                                <span className="text-white font-mono">
                                                    {area.toFixed(1)} ㎡
                                                </span>
                                            </div>
                                        )
                                    ))}
                                </div>
                            </div>
                        </>
                    )}
                </div>
            )}

            {/* 初期状態 */}
            {!result && !isRunning && !error && (
                <div className="flex-1 flex items-center justify-center p-8">
                    <div className="text-center text-gray-500">
                        <div className="text-4xl mb-4">📄</div>
                        <div>
                            「積算パイプライン実行」ボタンをクリックして
                            <br />
                            AI検出を開始してください
                        </div>
                    </div>
                </div>
            )}

            {/* フッター */}
            <div className="p-2 border-t border-gray-700 bg-gray-800/50 text-xs text-gray-500 text-center">
                Phase 1-5: 分類 → 検出 → 寸法 → DB → 型枠
            </div>
        </div>
    );
}

export default AIPipelinePanel;
