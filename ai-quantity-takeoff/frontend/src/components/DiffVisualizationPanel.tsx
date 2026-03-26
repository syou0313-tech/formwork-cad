/**
 * DiffVisualizationPanel - 幾何学的差分の可視化パネル
 * PostGIS差分検出APIの結果を表示し、Canvas上にオーバーレイ
 */

'use client';

import React, { useState, useEffect } from 'react';

// シンプルなCardコンポーネント
function Card({ className = '', children }: { className?: string; children: React.ReactNode }) {
    return <div className={`rounded-lg border border-gray-200 bg-white shadow-sm ${className}`}>{children}</div>;
}

function CardHeader({ children }: { children: React.ReactNode }) {
    return <div className="p-4 border-b border-gray-200">{children}</div>;
}

function CardTitle({ className = '', children }: { className?: string; children: React.ReactNode }) {
    return <h3 className={`text-lg font-semibold ${className}`}>{children}</h3>;
}

function CardContent({ className = '', children }: { className?: string; children: React.ReactNode }) {
    return <div className={`p-4 ${className}`}>{children}</div>;
}

export interface GeometricDifference {
    drawing_id: string;
    tolerance_mm: number;
    missing: Array<{
        id: string;
        layer_name: string;
        vector_type: string;
        geometry: any;
        diff_geometry: any;
        original_length_mm: number;
        diff_length_mm: number;
    }>;
    extra: Array<{
        id: string;
        layer_name: string;
        vector_type: string;
        geometry: any;
    }>;
    misaligned: Array<{
        id: string;
        layer_name: string;
        vector_type: string;
        geometry: any;
        hausdorff_distance_mm: number;
    }>;
    matched: Array<{
        id: string;
        layer_name: string;
        vector_type: string;
        geometry: any;
        hausdorff_distance_mm: number;
    }>;
    statistics: {
        total_design_vectors: number;
        total_ai_predictions: number;
        missing_count: number;
        extra_count: number;
        misaligned_count: number;
        matched_count: number;
        accuracy_rate: number;
    };
}

interface DiffVisualizationPanelProps {
    drawingId: string;
    toleranceMm?: number;
    onDiffLoaded?: (diff: GeometricDifference) => void;
}

export function DiffVisualizationPanel({
    drawingId,
    toleranceMm = 10.0,
    onDiffLoaded,
}: DiffVisualizationPanelProps) {
    const [diffData, setDiffData] = useState<GeometricDifference | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (!drawingId) return;

        const fetchDiff = async () => {
            setLoading(true);
            setError(null);

            try {
                const response = await fetch(
                    `/api/drawings/${drawingId}/diff?tolerance_mm=${toleranceMm}`
                );

                if (!response.ok) {
                    throw new Error(`差分検出APIエラー: ${response.statusText}`);
                }

                const data: GeometricDifference = await response.json();
                setDiffData(data);

                if (onDiffLoaded) {
                    onDiffLoaded(data);
                }
            } catch (err) {
                const errorMessage = err instanceof Error ? err.message : '不明なエラー';
                setError(errorMessage);
                console.error('差分検出エラー:', err);
            } finally {
                setLoading(false);
            }
        };

        fetchDiff();
    }, [drawingId, toleranceMm, onDiffLoaded]);

    if (loading) {
        return (
            <Card className="w-full">
                <CardHeader>
                    <CardTitle>幾何学的差分検出</CardTitle>
                </CardHeader>
                <CardContent>
                    <div className="flex items-center justify-center py-8">
                        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
                        <span className="ml-3 text-gray-600">差分を検出中...</span>
                    </div>
                </CardContent>
            </Card>
        );
    }

    if (error) {
        return (
            <Card className="w-full border-red-300">
                <CardHeader>
                    <CardTitle className="text-red-600">エラー</CardTitle>
                </CardHeader>
                <CardContent>
                    <p className="text-red-600">{error}</p>
                </CardContent>
            </Card>
        );
    }

    if (!diffData) {
        return null;
    }

    const { statistics } = diffData;

    return (
        <Card className="w-full">
            <CardHeader>
                <CardTitle>幾何学的差分検出</CardTitle>
                <p className="text-sm text-gray-500">許容誤差: {toleranceMm}mm</p>
            </CardHeader>
            <CardContent className="space-y-4">
                {/* 凡例 */}
                <div className="space-y-2">
                    <h3 className="font-semibold text-sm">凡例</h3>
                    <div className="grid grid-cols-2 gap-2 text-sm">
                        <div className="flex items-center space-x-2">
                            <div className="w-4 h-4 bg-red-500 rounded"></div>
                            <span>AI未検出（設計にあり）</span>
                        </div>
                        <div className="flex items-center space-x-2">
                            <div className="w-4 h-4 bg-blue-500 rounded"></div>
                            <span>AI過検出（設計になし）</span>
                        </div>
                        <div className="flex items-center space-x-2">
                            <div className="w-4 h-4 bg-yellow-500 rounded"></div>
                            <span>形状不一致</span>
                        </div>
                        <div className="flex items-center space-x-2">
                            <div className="w-4 h-4 bg-green-500 rounded"></div>
                            <span>一致</span>
                        </div>
                    </div>
                </div>

                {/* 統計情報 */}
                <div className="space-y-2">
                    <h3 className="font-semibold text-sm">統計情報</h3>
                    <div className="grid grid-cols-2 gap-2 text-sm">
                        <div className="bg-gray-50 p-2 rounded">
                            <div className="text-gray-600">設計ベクター数</div>
                            <div className="text-lg font-bold">{statistics.total_design_vectors}</div>
                        </div>
                        <div className="bg-gray-50 p-2 rounded">
                            <div className="text-gray-600">AI推論数</div>
                            <div className="text-lg font-bold">{statistics.total_ai_predictions}</div>
                        </div>
                        <div className="bg-red-50 p-2 rounded">
                            <div className="text-red-600">AI未検出</div>
                            <div className="text-lg font-bold text-red-600">{statistics.missing_count}件</div>
                        </div>
                        <div className="bg-blue-50 p-2 rounded">
                            <div className="text-blue-600">AI過検出</div>
                            <div className="text-lg font-bold text-blue-600">{statistics.extra_count}件</div>
                        </div>
                        <div className="bg-yellow-50 p-2 rounded">
                            <div className="text-yellow-600">形状不一致</div>
                            <div className="text-lg font-bold text-yellow-600">{statistics.misaligned_count}件</div>
                        </div>
                        <div className="bg-green-50 p-2 rounded">
                            <div className="text-green-600">一致</div>
                            <div className="text-lg font-bold text-green-600">{statistics.matched_count}件</div>
                        </div>
                    </div>
                </div>

                {/* 精度率 */}
                <div className="space-y-2">
                    <h3 className="font-semibold text-sm">精度</h3>
                    <div className="bg-gradient-to-r from-green-50 to-green-100 p-4 rounded-lg">
                        <div className="flex items-center justify-between">
                            <span className="text-gray-700">AI推論精度</span>
                            <span className="text-2xl font-bold text-green-600">
                                {statistics.accuracy_rate.toFixed(1)}%
                            </span>
                        </div>
                        <div className="mt-2 w-full bg-gray-200 rounded-full h-2">
                            <div
                                className="bg-green-600 h-2 rounded-full transition-all duration-500"
                                style={{ width: `${statistics.accuracy_rate}%` }}
                            ></div>
                        </div>
                    </div>
                </div>

                {/* 詳細リスト（オプション） */}
                {statistics.missing_count > 0 && (
                    <details className="text-sm">
                        <summary className="cursor-pointer font-semibold text-red-600">
                            AI未検出の詳細 ({statistics.missing_count}件)
                        </summary>
                        <div className="mt-2 space-y-1 max-h-40 overflow-y-auto">
                            {diffData.missing.map((item) => (
                                <div key={item.id} className="bg-red-50 p-2 rounded">
                                    <div className="font-mono text-xs text-gray-600">ID: {item.id}</div>
                                    <div>レイヤー: {item.layer_name}</div>
                                    <div>タイプ: {item.vector_type}</div>
                                    <div>差分長さ: {item.diff_length_mm.toFixed(2)}mm</div>
                                </div>
                            ))}
                        </div>
                    </details>
                )}

                {statistics.misaligned_count > 0 && (
                    <details className="text-sm">
                        <summary className="cursor-pointer font-semibold text-yellow-600">
                            形状不一致の詳細 ({statistics.misaligned_count}件)
                        </summary>
                        <div className="mt-2 space-y-1 max-h-40 overflow-y-auto">
                            {diffData.misaligned.map((item) => (
                                <div key={item.id} className="bg-yellow-50 p-2 rounded">
                                    <div className="font-mono text-xs text-gray-600">ID: {item.id}</div>
                                    <div>レイヤー: {item.layer_name}</div>
                                    <div>タイプ: {item.vector_type}</div>
                                    <div>ハウスドルフ距離: {item.hausdorff_distance_mm.toFixed(2)}mm</div>
                                </div>
                            ))}
                        </div>
                    </details>
                )}
            </CardContent>
        </Card>
    );
}
