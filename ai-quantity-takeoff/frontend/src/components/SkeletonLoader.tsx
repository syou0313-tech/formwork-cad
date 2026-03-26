import React from 'react';

/**
 * スケルトンカード - 単一のカードローディング状態
 */
export function SkeletonCard() {
    return (
        <div className="animate-pulse bg-gray-50 rounded-lg p-3 border border-gray-200 space-y-3">
            <div className="h-4 bg-gray-300 rounded w-3/4"></div>
            <div className="h-4 bg-gray-300 rounded w-1/2"></div>
            <div className="h-4 bg-gray-300 rounded w-2/3"></div>
        </div>
    );
}

/**
 * スケルトンパネル - 複数のカードを含むパネル
 */
export function SkeletonPanel() {
    return (
        <div className="space-y-4 p-4">
            <div className="h-6 bg-gray-300 rounded w-1/3 mb-4"></div>
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
        </div>
    );
}

/**
 * スケルトンサマリー - サマリーパネル用
 */
export function SkeletonSummary() {
    return (
        <div className="p-4 space-y-4">
            {/* ヘッダー */}
            <div className="animate-pulse">
                <div className="h-6 bg-gray-300 rounded w-1/2 mb-4"></div>
            </div>

            {/* AI検出結果 */}
            <div className="animate-pulse bg-blue-50 p-3 rounded-lg border border-blue-200 space-y-2">
                <div className="h-5 bg-blue-200 rounded w-1/3 mb-2"></div>
                <div className="grid grid-cols-2 gap-2">
                    <div className="h-4 bg-blue-200 rounded"></div>
                    <div className="h-4 bg-blue-200 rounded"></div>
                </div>
            </div>

            {/* 積算結果 */}
            <div className="animate-pulse bg-green-50 p-3 rounded-lg border border-green-200 space-y-2">
                <div className="h-5 bg-green-200 rounded w-1/3 mb-2"></div>
                <div className="space-y-2">
                    <div className="h-4 bg-green-200 rounded"></div>
                    <div className="h-4 bg-green-200 rounded"></div>
                    <div className="h-6 bg-green-300 rounded w-2/3"></div>
                </div>
            </div>

            {/* MLIT準拠 */}
            <div className="animate-pulse bg-purple-50 p-3 rounded-lg border border-purple-200 space-y-2">
                <div className="h-5 bg-purple-200 rounded w-1/3 mb-2"></div>
                <div className="space-y-2">
                    <div className="h-4 bg-purple-200 rounded"></div>
                    <div className="h-4 bg-purple-200 rounded"></div>
                    <div className="h-6 bg-purple-300 rounded w-2/3"></div>
                </div>
            </div>
        </div>
    );
}

/**
 * スケルトンコスト - コストパネル用
 */
export function SkeletonCost() {
    return (
        <div className="p-4 space-y-4">
            {/* ヘッダー */}
            <div className="animate-pulse">
                <div className="h-6 bg-gray-300 rounded w-1/2 mb-4"></div>
            </div>

            {/* 基本情報 */}
            <div className="animate-pulse bg-blue-50 p-3 rounded-lg border border-blue-200">
                <div className="h-5 bg-blue-200 rounded w-1/3 mb-3"></div>
                <div className="grid grid-cols-2 gap-3">
                    <div className="bg-white p-2 rounded space-y-2">
                        <div className="h-3 bg-gray-200 rounded w-1/2"></div>
                        <div className="h-6 bg-blue-200 rounded"></div>
                    </div>
                    <div className="bg-white p-2 rounded space-y-2">
                        <div className="h-3 bg-gray-200 rounded w-1/2"></div>
                        <div className="h-6 bg-blue-200 rounded"></div>
                    </div>
                </div>
            </div>

            {/* コスト内訳 */}
            <div className="animate-pulse bg-green-50 p-3 rounded-lg border border-green-200">
                <div className="h-5 bg-green-200 rounded w-1/3 mb-3"></div>
                <div className="space-y-2">
                    <div className="bg-white p-2 rounded h-8 bg-green-100"></div>
                    <div className="bg-white p-2 rounded h-8 bg-green-100"></div>
                </div>
            </div>

            {/* 総コスト */}
            <div className="animate-pulse bg-gradient-to-r from-orange-500 to-red-500 p-4 rounded-lg">
                <div className="bg-white bg-opacity-90 p-4 rounded space-y-2">
                    <div className="h-4 bg-gray-200 rounded w-1/2 mx-auto"></div>
                    <div className="h-10 bg-orange-200 rounded w-3/4 mx-auto"></div>
                </div>
            </div>
        </div>
    );
}
