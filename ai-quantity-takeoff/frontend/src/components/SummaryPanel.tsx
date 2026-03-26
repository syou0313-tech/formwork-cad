import React from 'react';
import { SkeletonSummary } from './SkeletonLoader';

interface SummaryPanelProps {
    projectId: string;
    takeoffResult: any | null;
    estimationItems: any[];
    isLoading?: boolean;  // ← 追加
}

export default function SummaryPanel({
    projectId,
    takeoffResult,
    estimationItems,
    isLoading = false  // ← 追加
}: SummaryPanelProps) {
    // Calculate totals
    const totalRooms = takeoffResult?.rooms?.length || 0;
    const totalFeatures = takeoffResult?.features?.length || 0;

    // Calculate total area and cost from estimation items
    const totalArea = estimationItems.reduce((sum, item) => sum + (item.quantity || 0), 0);
    const totalCost = estimationItems.reduce((sum, item) => {
        const quantity = item.quantity || 0;
        const unitPrice = item.unit_price || 0;
        return sum + (quantity * unitPrice);
    }, 0);

    // MLIT compliance data (from takeoffResult if available)
    const mlitCompliantArea = takeoffResult?.mlit_compliant_area || totalArea;
    const geometricArea = takeoffResult?.geometric_area || totalArea;
    const deductedArea = geometricArea - mlitCompliantArea;

    // Formwork cost data (from takeoffResult if available)
    const formworkCost = takeoffResult?.formwork_cost;

    // ← 追加: ローディング中はスケルトンを表示
    if (isLoading) {
        return <SkeletonSummary />;
    }

    return (
        <div className="p-4 space-y-4 overflow-y-auto h-full">
            <h2 className="text-lg font-bold text-gray-800 border-b pb-2">📊 総合サマリー</h2>

            {/* AI Detection Results */}
            <div className="bg-blue-50 p-3 rounded-lg border border-blue-200">
                <h3 className="font-semibold text-blue-900 mb-2 flex items-center gap-2">
                    <span>🤖</span>
                    <span>AI自動認識</span>
                </h3>
                <div className="grid grid-cols-2 gap-2 text-sm">
                    <div>
                        <span className="text-gray-600">部屋数:</span>
                        <span className="ml-2 font-semibold text-blue-700">{totalRooms}室</span>
                    </div>
                    <div>
                        <span className="text-gray-600">開口部:</span>
                        <span className="ml-2 font-semibold text-blue-700">{totalFeatures}箇所</span>
                    </div>
                </div>
            </div>

            {/* Estimation Results */}
            <div className="bg-green-50 p-3 rounded-lg border border-green-200">
                <h3 className="font-semibold text-green-900 mb-2 flex items-center gap-2">
                    <span>📐</span>
                    <span>積算結果</span>
                </h3>
                <div className="space-y-2 text-sm">
                    <div className="flex justify-between">
                        <span className="text-gray-600">積算項目数:</span>
                        <span className="font-semibold text-green-700">{estimationItems.length}件</span>
                    </div>
                    <div className="flex justify-between">
                        <span className="text-gray-600">総面積:</span>
                        <span className="font-semibold text-green-700">{totalArea.toFixed(2)} m²</span>
                    </div>
                    <div className="flex justify-between border-t pt-2">
                        <span className="font-bold text-gray-800">総金額:</span>
                        <span className="text-lg font-bold text-green-700">
                            ¥{totalCost.toLocaleString()}
                        </span>
                    </div>
                </div>
            </div>

            {/* MLIT Compliance */}
            {takeoffResult && (
                <div className="bg-purple-50 p-3 rounded-lg border border-purple-200">
                    <h3 className="font-semibold text-purple-900 mb-2 flex items-center gap-2">
                        <span>📋</span>
                        <span>MLIT基準準拠</span>
                    </h3>
                    <div className="space-y-2 text-sm">
                        <div className="flex justify-between">
                            <span className="text-gray-600">幾何学的面積:</span>
                            <span className="font-semibold text-purple-700">{geometricArea.toFixed(2)} m²</span>
                        </div>
                        <div className="flex justify-between">
                            <span className="text-gray-600">控除面積:</span>
                            <span className="font-semibold text-purple-700">{deductedArea.toFixed(2)} m²</span>
                        </div>
                        <div className="flex justify-between border-t pt-2">
                            <span className="font-bold text-gray-800">MLIT準拠面積:</span>
                            <span className="text-lg font-bold text-purple-700">
                                {mlitCompliantArea.toFixed(2)} m²
                            </span>
                        </div>
                        <div className="text-xs text-gray-500 mt-1">
                            ※ 0.5㎡以下の開口部は控除されません
                        </div>
                    </div>
                </div>
            )}

            {/* Formwork Cost */}
            {formworkCost && (
                <div className="bg-orange-50 p-3 rounded-lg border border-orange-200">
                    <h3 className="font-semibold text-orange-900 mb-2 flex items-center gap-2">
                        <span>🏗️</span>
                        <span>型枠コスト</span>
                    </h3>
                    <div className="space-y-2 text-sm">
                        <div className="flex justify-between">
                            <span className="text-gray-600">型枠面積:</span>
                            <span className="font-semibold text-orange-700">
                                {formworkCost.area_sqm?.toFixed(2) || '0.00'} m²
                            </span>
                        </div>
                        <div className="flex justify-between">
                            <span className="text-gray-600">転用回数:</span>
                            <span className="font-semibold text-orange-700">
                                {formworkCost.reuse_count || 3}回
                            </span>
                        </div>
                        <div className="flex justify-between">
                            <span className="text-gray-600">最終単価:</span>
                            <span className="font-semibold text-orange-700">
                                ¥{(formworkCost.final_unit_cost || 0).toLocaleString()}/m²
                            </span>
                        </div>
                        <div className="flex justify-between border-t pt-2">
                            <span className="font-bold text-gray-800">型枠総コスト:</span>
                            <span className="text-lg font-bold text-orange-700">
                                ¥{(formworkCost.total_cost || 0).toLocaleString()}
                            </span>
                        </div>
                    </div>
                </div>
            )}

            {/* No Data Message */}
            {!takeoffResult && estimationItems.length === 0 && (
                <div className="bg-gray-50 p-6 rounded-lg border border-gray-200 text-center">
                    <p className="text-gray-500">データがありません</p>
                    <p className="text-sm text-gray-400 mt-1">
                        図面をアップロードして積算を開始してください
                    </p>
                </div>
            )}
        </div>
    );
}
