/**
 * 計算結果比較パネル
 * 
 * PostGISとManifold-3dの計算結果を比較し、差分を可視化します。
 */

'use client';

import React, { useState, useEffect } from 'react';
import { X, AlertTriangle, CheckCircle, Info } from 'lucide-react';

interface DifferenceDetail {
    value_a: number;
    value_b: number;
    diff: number;
    percent: number;
    is_significant: boolean;
}

interface ComparisonResult {
    result_a: {
        method: string;
        total_formwork_sqm: number;
        columns_sqm: number;
        beams_sqm: number;
        walls_sqm: number;
        slabs_sqm: number;
        execution_time_ms: number;
    };
    result_b: {
        method: string;
        total_formwork_sqm: number;
        columns_sqm: number;
        beams_sqm: number;
        walls_sqm: number;
        slabs_sqm: number;
        execution_time_ms: number;
    };
    differences: {
        total: DifferenceDetail;
        columns: DifferenceDetail;
        beams: DifferenceDetail;
        walls: DifferenceDetail;
        slabs: DifferenceDetail;
    };
    has_significant_diff: boolean;
    tolerance_percent: number;
    max_diff_category: string;
    max_diff_percent: number;
    recommendation: string;
    alert_level: 'info' | 'warning' | 'error';
}

interface CalculationComparisonPanelProps {
    projectId: string;
    onClose: () => void;
}

export default function CalculationComparisonPanel({
    projectId,
    onClose
}: CalculationComparisonPanelProps) {
    const [comparison, setComparison] = useState<ComparisonResult | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        fetchComparison();
    }, [projectId]);

    const fetchComparison = async () => {
        setLoading(true);
        setError(null);

        try {
            // 1. 部材データを取得
            const spatialDataResponse = await fetch(`/api/spatial/data/${projectId}`);
            if (!spatialDataResponse.ok) {
                throw new Error('部材データの取得に失敗しました');
            }
            const spatialData = await spatialDataResponse.json();

            // 2. Manifold-3d計算エンジンを動的インポート
            const { getManifoldCalculator } = await import('@/utils/manifoldCalculator');
            const manifoldCalculator = getManifoldCalculator();
            await manifoldCalculator.initialize();

            // 3. 並列実行: PostGIS vs Manifold-3d
            const [postgisResponse, manifoldResult] = await Promise.all([
                // PostGIS計算（バックエンド）
                fetch(`/api/spatial/calculate/${projectId}`).then(r => r.json()),

                // Manifold-3d計算（ブラウザ）
                manifoldCalculator.calculateProject(
                    spatialData.columns || [],
                    spatialData.beams || [],
                    spatialData.walls || [],
                    spatialData.slabs || []
                )
            ]);

            // 4. バックエンドに両方の結果を送信して比較
            const comparisonResponse = await fetch(
                `/api/validation/compare-calculations/${projectId}?tolerance_percent=1.0`,
                {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({
                        postgis_result: postgisResponse,
                        manifold_result: manifoldResult
                    })
                }
            );

            if (!comparisonResponse.ok) {
                throw new Error('計算結果の比較に失敗しました');
            }

            const data = await comparisonResponse.json();
            setComparison(data.comparison);
        } catch (err) {
            console.error('Comparison error:', err);
            setError(err instanceof Error ? err.message : '不明なエラー');
        } finally {
            setLoading(false);
        }
    };

    const getAlertIcon = (level: string) => {
        switch (level) {
            case 'error':
                return <AlertTriangle className="w-5 h-5 text-red-500" />;
            case 'warning':
                return <AlertTriangle className="w-5 h-5 text-yellow-500" />;
            default:
                return <CheckCircle className="w-5 h-5 text-green-500" />;
        }
    };

    const getAlertBg = (level: string) => {
        switch (level) {
            case 'error':
                return 'bg-red-50 border-red-200';
            case 'warning':
                return 'bg-yellow-50 border-yellow-200';
            default:
                return 'bg-green-50 border-green-200';
        }
    };

    const formatNumber = (num: number) => {
        return num.toFixed(2);
    };

    const categoryNames: Record<string, string> = {
        total: '合計',
        columns: '柱',
        beams: '梁',
        walls: '壁',
        slabs: 'スラブ'
    };

    return (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
            <div className="bg-white rounded-lg shadow-xl w-full max-w-4xl max-h-[90vh] overflow-hidden">
                {/* ヘッダー */}
                <div className="flex items-center justify-between p-4 border-b">
                    <h2 className="text-xl font-bold text-gray-800">計算結果比較</h2>
                    <button
                        onClick={onClose}
                        className="p-2 hover:bg-gray-100 rounded-full transition-colors"
                    >
                        <X className="w-5 h-5" />
                    </button>
                </div>

                {/* コンテンツ */}
                <div className="p-6 overflow-y-auto max-h-[calc(90vh-80px)]">
                    {loading && (
                        <div className="flex items-center justify-center py-12">
                            <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-500"></div>
                        </div>
                    )}

                    {error && (
                        <div className="bg-red-50 border border-red-200 rounded-lg p-4">
                            <p className="text-red-800">{error}</p>
                        </div>
                    )}

                    {comparison && !loading && !error && (
                        <div className="space-y-6">
                            {/* アラート */}
                            <div className={`border rounded-lg p-4 ${getAlertBg(comparison.alert_level)}`}>
                                <div className="flex items-start gap-3">
                                    {getAlertIcon(comparison.alert_level)}
                                    <div className="flex-1">
                                        <h3 className="font-semibold mb-2">
                                            {comparison.has_significant_diff
                                                ? '差分が検出されました'
                                                : '計算結果は一致しています'}
                                        </h3>
                                        <p className="text-sm whitespace-pre-line">
                                            {comparison.recommendation}
                                        </p>
                                    </div>
                                </div>
                            </div>

                            {/* 計算方法の比較 */}
                            <div className="grid grid-cols-2 gap-4">
                                {/* 方法A (PostGIS) */}
                                <div className="border rounded-lg p-4">
                                    <h3 className="font-semibold mb-3 text-blue-600">
                                        {comparison.result_a.method.toUpperCase()}
                                    </h3>
                                    <div className="space-y-2 text-sm">
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">合計:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_a.total_formwork_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">柱:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_a.columns_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">梁:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_a.beams_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">壁:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_a.walls_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">スラブ:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_a.slabs_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between pt-2 border-t">
                                            <span className="text-gray-600">実行時間:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_a.execution_time_ms)} ms
                                            </span>
                                        </div>
                                    </div>
                                </div>

                                {/* 方法B (Manifold-3d) */}
                                <div className="border rounded-lg p-4">
                                    <h3 className="font-semibold mb-3 text-green-600">
                                        {comparison.result_b.method.toUpperCase()}
                                    </h3>
                                    <div className="space-y-2 text-sm">
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">合計:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_b.total_formwork_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">柱:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_b.columns_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">梁:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_b.beams_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">壁:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_b.walls_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between">
                                            <span className="text-gray-600">スラブ:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_b.slabs_sqm)} m²
                                            </span>
                                        </div>
                                        <div className="flex justify-between pt-2 border-t">
                                            <span className="text-gray-600">実行時間:</span>
                                            <span className="font-mono">
                                                {formatNumber(comparison.result_b.execution_time_ms)} ms
                                            </span>
                                        </div>
                                    </div>
                                </div>
                            </div>

                            {/* 差分詳細 */}
                            <div className="border rounded-lg overflow-hidden">
                                <table className="w-full text-sm">
                                    <thead className="bg-gray-50">
                                        <tr>
                                            <th className="px-4 py-2 text-left">カテゴリ</th>
                                            <th className="px-4 py-2 text-right">差分 (m²)</th>
                                            <th className="px-4 py-2 text-right">差分 (%)</th>
                                            <th className="px-4 py-2 text-center">状態</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {Object.entries(comparison.differences).map(([key, diff]) => (
                                            <tr key={key} className="border-t">
                                                <td className="px-4 py-2 font-medium">
                                                    {categoryNames[key] || key}
                                                </td>
                                                <td className="px-4 py-2 text-right font-mono">
                                                    {formatNumber(diff.diff)}
                                                </td>
                                                <td className="px-4 py-2 text-right font-mono">
                                                    {formatNumber(diff.percent)}%
                                                </td>
                                                <td className="px-4 py-2 text-center">
                                                    {diff.is_significant ? (
                                                        <span className="inline-flex items-center px-2 py-1 rounded-full text-xs bg-red-100 text-red-800">
                                                            要確認
                                                        </span>
                                                    ) : (
                                                        <span className="inline-flex items-center px-2 py-1 rounded-full text-xs bg-green-100 text-green-800">
                                                            OK
                                                        </span>
                                                    )}
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>

                            {/* 情報 */}
                            <div className="bg-blue-50 border border-blue-200 rounded-lg p-4">
                                <div className="flex items-start gap-3">
                                    <Info className="w-5 h-5 text-blue-500 flex-shrink-0 mt-0.5" />
                                    <div className="text-sm text-blue-800">
                                        <p className="font-semibold mb-1">許容誤差: {comparison.tolerance_percent}%</p>
                                        <p>
                                            現在はPostGISのみ実装されています。Manifold-3dは将来実装予定です。
                                        </p>
                                    </div>
                                </div>
                            </div>
                        </div>
                    )}
                </div>

                {/* フッター */}
                <div className="flex items-center justify-end gap-3 p-4 border-t bg-gray-50">
                    <button
                        onClick={fetchComparison}
                        className="px-4 py-2 text-blue-600 hover:bg-blue-50 rounded-lg transition-colors"
                    >
                        再計算
                    </button>
                    <button
                        onClick={onClose}
                        className="px-4 py-2 bg-gray-200 hover:bg-gray-300 rounded-lg transition-colors"
                    >
                        閉じる
                    </button>
                </div>
            </div>
        </div>
    );
}
