/**
 * CalculationComparisonAlert - 計算結果の差分警告表示
 * 
 * 機能:
 * - PostGISとManifold-3dの計算結果を比較
 * - 許容誤差(1%)を超えた場合に警告を表示
 * - 差分の詳細を表形式で表示
 * - どの部材で差分が大きいかを強調表示
 */

'use client';

import React, { useState, useEffect } from 'react';
import { AlertTriangle, CheckCircle, TrendingUp, TrendingDown } from 'lucide-react';

// 型定義
export interface CalculationResult {
    method: string;
    total_formwork_sqm: number;
    columns_sqm: number;
    beams_sqm: number;
    walls_sqm: number;
    slabs_sqm: number;
    execution_time_ms: number;
}

interface MemberDifference {
    postgis: number;
    manifold: number;
    difference_sqm: number;
    difference_percent: number;
}

interface ComparisonResult {
    is_within_tolerance: boolean;
    total_difference_sqm: number;
    total_difference_percent: number;
    differences: {
        columns: MemberDifference;
        beams: MemberDifference;
        walls: MemberDifference;
        slabs: MemberDifference;
    };
}

interface CalculationComparisonAlertProps {
    postgisResult: CalculationResult | null;
    manifoldResult: CalculationResult | null;
    tolerancePercent?: number;
    projectId: string;
}

export const CalculationComparisonAlert: React.FC<CalculationComparisonAlertProps> = ({
    postgisResult,
    manifoldResult,
    tolerancePercent = 1.0,
    projectId,
}) => {
    const [comparison, setComparison] = useState<ComparisonResult | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    // 計算結果を比較
    useEffect(() => {
        const compareResults = async () => {
            if (!postgisResult || !manifoldResult) {
                setComparison(null);
                return;
            }

            setLoading(true);
            setError(null);

            try {
                const response = await fetch(`/api/validation/compare/${projectId}`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify({
                        postgis_result: postgisResult,
                        manifold_result: manifoldResult,
                    }),
                });

                if (!response.ok) {
                    throw new Error(`API Error: ${response.status}`);
                }

                const data = await response.json();
                setComparison(data.comparison);
            } catch (err) {
                console.error('❌ Error comparing calculations:', err);
                setError(err instanceof Error ? err.message : '計算比較に失敗しました');
            } finally {
                setLoading(false);
            }
        };

        compareResults();
    }, [postgisResult, manifoldResult, projectId]);

    // 差分のパーセンテージに応じた色を返す
    const getDifferenceColor = (percent: number): string => {
        const abs = Math.abs(percent);
        if (abs < tolerancePercent) return 'text-green-600';
        if (abs < tolerancePercent * 2) return 'text-yellow-600';
        return 'text-red-600';
    };

    // 差分のアイコンを返す
    const getDifferenceIcon = (percent: number) => {
        const abs = Math.abs(percent);
        if (abs < tolerancePercent) {
            return <CheckCircle className="w-4 h-4 text-green-600" />;
        }
        return <AlertTriangle className="w-4 h-4 text-red-600" />;
    };

    if (loading) {
        return (
            <div className="p-4 bg-blue-50 border border-blue-200 rounded">
                <div className="flex items-center gap-2">
                    <div className="w-4 h-4 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
                    <span className="text-sm text-blue-800">計算結果を比較中...</span>
                </div>
            </div>
        );
    }

    if (error) {
        return (
            <div className="p-4 bg-red-50 border border-red-200 rounded">
                <div className="flex items-center gap-2 text-red-600">
                    <AlertTriangle className="w-4 h-4" />
                    <span className="text-sm">{error}</span>
                </div>
            </div>
        );
    }

    if (!comparison) return null;

    const isWithinTolerance = comparison.is_within_tolerance;

    return (
        <div className={`p-4 rounded border ${isWithinTolerance
                ? 'bg-green-50 border-green-200'
                : 'bg-yellow-50 border-yellow-200'
            }`}>
            {/* ヘッダー */}
            <div className="flex items-center gap-2 mb-3">
                {isWithinTolerance ? (
                    <CheckCircle className="w-5 h-5 text-green-600" />
                ) : (
                    <AlertTriangle className="w-5 h-5 text-yellow-600" />
                )}
                <h3 className="text-sm font-semibold text-gray-800">
                    {isWithinTolerance ? '計算結果が一致しています' : '計算結果に差分があります'}
                </h3>
            </div>

            {/* 総差分 */}
            <div className="mb-3 p-3 bg-white rounded border border-gray-200">
                <div className="flex justify-between items-center mb-1">
                    <span className="text-xs text-gray-600">総差分:</span>
                    <span className={`text-sm font-semibold ${getDifferenceColor(comparison.total_difference_percent)}`}>
                        {comparison.total_difference_sqm.toFixed(2)} m² ({comparison.total_difference_percent.toFixed(2)}%)
                    </span>
                </div>
                <div className="text-xs text-gray-500">
                    許容誤差: {tolerancePercent}%
                </div>
            </div>

            {/* 部材別の差分 */}
            <div className="space-y-2">
                <h4 className="text-xs font-semibold text-gray-700">部材別の差分</h4>

                {Object.entries(comparison.differences).map(([memberType, diff]) => {
                    const memberLabels: Record<string, string> = {
                        columns: '柱',
                        beams: '梁',
                        walls: '壁',
                        slabs: 'スラブ'
                    };

                    return (
                        <div key={memberType} className="p-2 bg-white rounded border border-gray-200">
                            <div className="flex items-center justify-between mb-1">
                                <div className="flex items-center gap-2">
                                    {getDifferenceIcon(diff.difference_percent)}
                                    <span className="text-xs font-medium text-gray-700">
                                        {memberLabels[memberType]}
                                    </span>
                                </div>
                                <span className={`text-xs font-semibold ${getDifferenceColor(diff.difference_percent)}`}>
                                    {diff.difference_percent >= 0 ? '+' : ''}{diff.difference_percent.toFixed(2)}%
                                </span>
                            </div>
                            <div className="grid grid-cols-2 gap-2 text-xs">
                                <div>
                                    <span className="text-gray-500">PostGIS:</span>
                                    <span className="ml-1 font-medium">{diff.postgis.toFixed(2)} m²</span>
                                </div>
                                <div>
                                    <span className="text-gray-500">Manifold:</span>
                                    <span className="ml-1 font-medium">{diff.manifold.toFixed(2)} m²</span>
                                </div>
                            </div>
                        </div>
                    );
                })}
            </div>

            {/* 推奨アクション */}
            {!isWithinTolerance && (
                <div className="mt-3 p-2 bg-yellow-100 border border-yellow-300 rounded text-xs text-yellow-900">
                    💡 <strong>推奨:</strong> 差分が大きい部材を確認し、寸法や配置を再確認してください。
                </div>
            )}
        </div>
    );
};

export default CalculationComparisonAlert;
