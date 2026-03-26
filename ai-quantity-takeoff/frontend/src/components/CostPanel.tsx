import React from 'react';
import { SkeletonCost } from './SkeletonLoader';

interface CostPanelProps {
    formworkCost: any | null;
    isLoading?: boolean;  // ← 追加
}

export default function CostPanel({ formworkCost, isLoading = false }: CostPanelProps) {
    // ← 追加: ローディング中はスケルトンを表示
    if (isLoading) {
        return <SkeletonCost />;
    }

    if (!formworkCost) {
        return (
            <div className="p-4 h-full flex items-center justify-center">
                <div className="bg-gray-50 p-6 rounded-lg border border-gray-200 text-center">
                    <p className="text-gray-500">コストデータがありません</p>
                    <p className="text-sm text-gray-400 mt-1">
                        積算を実行してコスト計算を開始してください
                    </p>
                </div>
            </div>
        );
    }

    const {
        area_sqm = 0,
        reuse_count = 3,
        depreciation_cost = 0,
        support_premium = 0,
        final_unit_cost = 0,
        total_cost = 0,
        support_type = 'pipe'
    } = formworkCost;

    const supportTypeNames: Record<string, string> = {
        pipe: 'パイプサポート',
        frame: '枠組足場',
        system: 'システム支保工'
    };

    return (
        <div className="p-4 space-y-4 overflow-y-auto h-full">
            <h2 className="text-lg font-bold text-gray-800 border-b pb-2">💰 コスト詳細</h2>

            {/* Basic Info */}
            <div className="bg-blue-50 p-3 rounded-lg border border-blue-200">
                <h3 className="font-semibold text-blue-900 mb-3">基本情報</h3>
                <div className="grid grid-cols-2 gap-3 text-sm">
                    <div className="bg-white p-2 rounded">
                        <div className="text-gray-600 text-xs mb-1">型枠面積</div>
                        <div className="font-semibold text-blue-700 text-lg">
                            {area_sqm.toFixed(2)} m²
                        </div>
                    </div>
                    <div className="bg-white p-2 rounded">
                        <div className="text-gray-600 text-xs mb-1">転用回数</div>
                        <div className="font-semibold text-blue-700 text-lg">
                            {reuse_count}回
                        </div>
                    </div>
                </div>
            </div>

            {/* Cost Breakdown */}
            <div className="bg-green-50 p-3 rounded-lg border border-green-200">
                <h3 className="font-semibold text-green-900 mb-3">コスト内訳</h3>
                <div className="space-y-2 text-sm">
                    <div className="flex justify-between items-center bg-white p-2 rounded">
                        <span className="text-gray-600">材料費単価（減価償却後）</span>
                        <span className="font-semibold text-green-700">
                            ¥{depreciation_cost.toLocaleString()}/m²
                        </span>
                    </div>
                    <div className="flex justify-between items-center bg-white p-2 rounded">
                        <span className="text-gray-600">支保工費</span>
                        <span className="font-semibold text-green-700">
                            ¥{support_premium.toLocaleString()}/m²
                        </span>
                    </div>
                    <div className="text-xs text-gray-500 px-2">
                        支保工タイプ: {supportTypeNames[support_type] || support_type}
                    </div>
                </div>
            </div>

            {/* Final Unit Cost */}
            <div className="bg-purple-50 p-3 rounded-lg border border-purple-200">
                <h3 className="font-semibold text-purple-900 mb-3">最終単価</h3>
                <div className="bg-white p-3 rounded text-center">
                    <div className="text-gray-600 text-sm mb-1">単価（材料費 + 支保工費）</div>
                    <div className="text-3xl font-bold text-purple-700">
                        ¥{final_unit_cost.toLocaleString()}
                    </div>
                    <div className="text-gray-500 text-sm mt-1">/m²</div>
                </div>
            </div>

            {/* Total Cost - Highlighted */}
            <div className="bg-gradient-to-r from-orange-500 to-red-500 p-4 rounded-lg shadow-lg">
                <h3 className="font-semibold text-white mb-3 text-center">総コスト</h3>
                <div className="bg-white bg-opacity-90 p-4 rounded text-center">
                    <div className="text-gray-600 text-sm mb-2">
                        {area_sqm.toFixed(2)} m² × ¥{final_unit_cost.toLocaleString()}/m²
                    </div>
                    <div className="text-4xl font-bold text-transparent bg-clip-text bg-gradient-to-r from-orange-600 to-red-600">
                        ¥{total_cost.toLocaleString()}
                    </div>
                </div>
            </div>

            {/* Cost Calculation Formula */}
            <div className="bg-gray-50 p-3 rounded border border-gray-200">
                <h4 className="font-semibold text-gray-700 text-sm mb-2">💡 計算式</h4>
                <div className="text-xs text-gray-600 space-y-1">
                    <div>• 材料費単価 = 基本単価 ÷ 転用回数</div>
                    <div>• 支保工費 = 階高に応じた追加費用</div>
                    <div>• 最終単価 = 材料費単価 + 支保工費</div>
                    <div>• 総コスト = 型枠面積 × 最終単価</div>
                </div>
            </div>
        </div>
    );
}
