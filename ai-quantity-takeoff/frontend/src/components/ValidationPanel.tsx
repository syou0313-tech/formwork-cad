/**
 * 検証パネル
 * 
 * 幾何学的矛盾の表示とAI自動修正
 */

import React, { useEffect, useState } from 'react';
import { AlertCircle, CheckCircle, RefreshCw, Wrench, AlertTriangle } from 'lucide-react';
import { useValidation } from '../hooks/useValidation';

interface ValidationPanelProps {
    projectId: string;
    onHighlightElement?: (elementId: string) => void;
}

export default function ValidationPanel({ projectId, onHighlightElement }: ValidationPanelProps) {
    const { validationResult, loading, error, runValidation, runAutoFix, getSummary } = useValidation({ projectId });
    const [summary, setSummary] = useState<any>(null);

    useEffect(() => {
        // 初回ロード時に検証を実行
        runValidation();
    }, [projectId]);

    useEffect(() => {
        // サマリーを取得
        const fetchSummary = async () => {
            const data = await getSummary();
            setSummary(data);
        };
        fetchSummary();
    }, [validationResult]);

    const getSeverityColor = (severity: string) => {
        switch (severity) {
            case 'high':
                return 'text-red-600 bg-red-50 border-red-200';
            case 'medium':
                return 'text-orange-600 bg-orange-50 border-orange-200';
            case 'low':
                return 'text-yellow-600 bg-yellow-50 border-yellow-200';
            default:
                return 'text-gray-600 bg-gray-50 border-gray-200';
        }
    };

    const getSeverityIcon = (severity: string) => {
        switch (severity) {
            case 'high':
                return <AlertCircle className="w-5 h-5 text-red-600" />;
            case 'medium':
                return <AlertTriangle className="w-5 h-5 text-orange-600" />;
            case 'low':
                return <AlertCircle className="w-5 h-5 text-yellow-600" />;
            default:
                return <AlertCircle className="w-5 h-5 text-gray-600" />;
        }
    };

    return (
        <div className="bg-white rounded-lg shadow p-4">
            <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-2">
                    <AlertCircle className="w-5 h-5 text-blue-600" />
                    <h3 className="text-lg font-semibold">幾何学的検証</h3>
                </div>
                <div className="flex gap-2">
                    <button
                        onClick={runValidation}
                        disabled={loading}
                        className="p-2 hover:bg-gray-100 rounded-lg transition-colors"
                        title="再検証"
                    >
                        <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
                    </button>
                    {validationResult && validationResult.contradictions.length > 0 && (
                        <button
                            onClick={runAutoFix}
                            disabled={loading}
                            className="px-3 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors flex items-center gap-2"
                            title="AI自動修正"
                        >
                            <Wrench className="w-4 h-4" />
                            AI自動修正
                        </button>
                    )}
                </div>
            </div>

            {error && (
                <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-lg text-red-700 text-sm">
                    {error}
                </div>
            )}

            {loading && (
                <div className="text-center py-8">
                    <RefreshCw className="w-8 h-8 mx-auto mb-2 animate-spin text-blue-600" />
                    <p className="text-gray-600">検証中...</p>
                </div>
            )}

            {!loading && validationResult && (
                <>
                    {validationResult.is_valid ? (
                        <div className="flex items-center gap-3 p-4 bg-green-50 border border-green-200 rounded-lg">
                            <CheckCircle className="w-6 h-6 text-green-600" />
                            <div>
                                <p className="font-semibold text-green-900">検証成功</p>
                                <p className="text-sm text-green-700">
                                    矛盾は検出されませんでした（{validationResult.total_members}部材）
                                </p>
                            </div>
                        </div>
                    ) : (
                        <>
                            <div className="mb-4 p-3 bg-orange-50 border border-orange-200 rounded-lg">
                                <p className="font-semibold text-orange-900">
                                    {validationResult.contradictions.length}件の矛盾を検出
                                </p>
                                <p className="text-sm text-orange-700">
                                    {validationResult.total_members}部材中
                                </p>
                            </div>

                            {summary && (
                                <div className="mb-4 grid grid-cols-3 gap-2 text-sm">
                                    <div className="p-2 bg-red-50 border border-red-200 rounded">
                                        <div className="font-semibold text-red-900">高</div>
                                        <div className="text-red-700">{summary.severity_breakdown.high}件</div>
                                    </div>
                                    <div className="p-2 bg-orange-50 border border-orange-200 rounded">
                                        <div className="font-semibold text-orange-900">中</div>
                                        <div className="text-orange-700">{summary.severity_breakdown.medium}件</div>
                                    </div>
                                    <div className="p-2 bg-yellow-50 border border-yellow-200 rounded">
                                        <div className="font-semibold text-yellow-900">低</div>
                                        <div className="text-yellow-700">{summary.severity_breakdown.low}件</div>
                                    </div>
                                </div>
                            )}

                            <div className="space-y-2 max-h-96 overflow-y-auto">
                                {validationResult.contradictions.map((contradiction, index) => (
                                    <div
                                        key={index}
                                        className={`p-3 border rounded-lg ${getSeverityColor(contradiction.severity)}`}
                                    >
                                        <div className="flex items-start gap-2">
                                            {getSeverityIcon(contradiction.severity)}
                                            <div className="flex-1">
                                                <p className="font-semibold text-sm mb-1">
                                                    {contradiction.message}
                                                </p>
                                                <p className="text-xs opacity-75 mb-2">
                                                    ID: {contradiction.element_id}
                                                </p>
                                                {contradiction.suggestion && (
                                                    <p className="text-xs bg-white bg-opacity-50 p-2 rounded">
                                                        💡 {contradiction.suggestion}
                                                    </p>
                                                )}
                                                {onHighlightElement && (
                                                    <button
                                                        onClick={() => onHighlightElement(contradiction.element_id)}
                                                        className="mt-2 text-xs px-2 py-1 bg-white bg-opacity-50 rounded hover:bg-opacity-75 transition-colors"
                                                    >
                                                        表示
                                                    </button>
                                                )}
                                            </div>
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </>
                    )}
                </>
            )}
        </div>
    );
}
