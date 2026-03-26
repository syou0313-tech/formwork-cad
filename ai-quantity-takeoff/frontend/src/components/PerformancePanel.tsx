'use client';

import { useState, useEffect } from 'react';
import { performanceMonitor } from '@/utils/performanceMonitor';
import type { PerformanceMetrics } from '@/utils/performanceMonitor';
import { Activity, TrendingDown, Clock, Database, Zap } from 'lucide-react';

export default function PerformancePanel() {
    const [metrics, setMetrics] = useState<PerformanceMetrics | null>(null);
    const [stats, setStats] = useState<ReturnType<typeof performanceMonitor.getStats> | null>(null);
    const [isExpanded, setIsExpanded] = useState(false);

    useEffect(() => {
        // 1秒ごとに最新のメトリクスを取得
        const interval = setInterval(() => {
            const latest = performanceMonitor.getLatest();
            const currentStats = performanceMonitor.getStats();

            if (latest) {
                setMetrics(latest);
            }

            if (currentStats.totalRecords > 0) {
                setStats(currentStats);
            }
        }, 1000);

        return () => clearInterval(interval);
    }, []);

    if (!metrics && !stats) {
        return null;  // データがない場合は表示しない
    }

    const formatDuration = (ms: number) => `${ms.toFixed(0)}ms`;
    const formatPercent = (value: number) => `${(value * 100).toFixed(1)}%`;

    return (
        <div className="fixed bottom-4 right-4 bg-gray-900 text-white rounded-lg shadow-2xl border border-gray-700 z-50">
            {/* ヘッダー */}
            <div
                className="flex items-center justify-between p-3 cursor-pointer hover:bg-gray-800 transition-colors"
                onClick={() => setIsExpanded(!isExpanded)}
            >
                <div className="flex items-center gap-2">
                    <Activity className="w-5 h-5 text-green-400" />
                    <span className="font-semibold text-sm">パフォーマンス</span>
                </div>

                {metrics && (
                    <div className="flex items-center gap-3 text-xs">
                        <div className="flex items-center gap-1">
                            <TrendingDown className="w-4 h-4 text-blue-400" />
                            <span>{formatPercent(metrics.reductionRate)}</span>
                        </div>
                        <div className="flex items-center gap-1">
                            <Clock className="w-4 h-4 text-yellow-400" />
                            <span>{formatDuration(metrics.totalDuration)}</span>
                        </div>
                        <div className="flex items-center gap-1">
                            <Database className="w-4 h-4 text-purple-400" />
                            <span>{metrics.fetchedObjects}</span>
                        </div>
                    </div>
                )}
            </div>

            {/* 詳細パネル */}
            {isExpanded && (
                <div className="border-t border-gray-700 p-4 space-y-4">
                    {/* 最新の測定 */}
                    {metrics && (
                        <div>
                            <h3 className="text-xs font-semibold text-gray-400 mb-2">最新の測定</h3>
                            <div className="grid grid-cols-2 gap-3 text-xs">
                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">データ削減率</div>
                                    <div className="text-lg font-bold text-blue-400">
                                        {formatPercent(metrics.reductionRate)}
                                    </div>
                                    <div className="text-gray-500 text-xs">
                                        {metrics.fetchedObjects} / {metrics.totalObjects}
                                    </div>
                                </div>

                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">応答時間</div>
                                    <div className="text-lg font-bold text-yellow-400">
                                        {formatDuration(metrics.totalDuration)}
                                    </div>
                                    <div className="text-gray-500 text-xs">
                                        フェッチ: {formatDuration(metrics.fetchDuration)}
                                    </div>
                                </div>

                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">キャッシュ</div>
                                    <div className="text-lg font-bold text-purple-400">
                                        {metrics.cacheHit ? '✅ ヒット' : '❌ ミス'}
                                    </div>
                                    <div className="text-gray-500 text-xs">
                                        サイズ: {metrics.cacheSize}
                                    </div>
                                </div>

                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">バッファ</div>
                                    <div className="text-lg font-bold text-green-400">
                                        {metrics.bufferMultiplier}x
                                    </div>
                                    <div className="text-gray-500 text-xs">
                                        ビューポート拡張
                                    </div>
                                </div>
                            </div>
                        </div>
                    )}

                    {/* 統計情報 */}
                    {stats && stats.totalRecords > 0 && (
                        <div>
                            <h3 className="text-xs font-semibold text-gray-400 mb-2">
                                統計情報 ({stats.totalRecords}回の測定)
                            </h3>
                            <div className="grid grid-cols-2 gap-3 text-xs">
                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">平均削減率</div>
                                    <div className="text-lg font-bold text-blue-400">
                                        {formatPercent(stats.avgReductionRate)}
                                    </div>
                                </div>

                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">平均応答時間</div>
                                    <div className="text-lg font-bold text-yellow-400">
                                        {formatDuration(stats.avgTotalDuration)}
                                    </div>
                                </div>

                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">キャッシュヒット率</div>
                                    <div className="text-lg font-bold text-purple-400">
                                        {formatPercent(stats.cacheHitRate)}
                                    </div>
                                </div>

                                <div className="bg-gray-800 p-2 rounded">
                                    <div className="text-gray-400">平均フェッチ時間</div>
                                    <div className="text-lg font-bold text-green-400">
                                        {formatDuration(stats.avgFetchDuration)}
                                    </div>
                                </div>
                            </div>
                        </div>
                    )}

                    {/* レポート生成ボタン */}
                    <button
                        onClick={() => {
                            const report = performanceMonitor.generateReport();
                            console.log(report);
                            alert('レポートをコンソールに出力しました');
                        }}
                        className="w-full bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold py-2 px-4 rounded transition-colors flex items-center justify-center gap-2"
                    >
                        <Zap className="w-4 h-4" />
                        レポート生成
                    </button>
                </div>
            )}
        </div>
    );
}
