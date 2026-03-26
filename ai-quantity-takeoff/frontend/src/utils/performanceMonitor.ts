/**
 * パフォーマンスモニター
 * 
 * CADエディタのパフォーマンスメトリクスを収集・分析します。
 */

export interface PerformanceMetrics {
    reductionRate: number;
    totalDuration: number;
    fetchedObjects: number;
    totalObjects: number;
    fetchDuration: number;
    cacheHit: boolean;
    cacheSize: number;
    bufferMultiplier: number;
    timestamp?: number;
}

export interface PerformanceStats {
    totalRecords: number;
    avgReductionRate: number;
    avgTotalDuration: number;
    cacheHitRate: number;
    avgFetchDuration: number;
}

export interface PerformanceMetric {
    label: string;
    count: number;
    totalTime: number;
    averageTime: number;
    minTime: number;
    maxTime: number;
}

/**
 * パフォーマンス監視クラス
 */
export class PerformanceMonitor {
    private metrics: Map<string, number[]> = new Map();
    private history: PerformanceMetrics[] = [];
    private enabled: boolean = true;
    private latestData: PerformanceMetrics | null = null;

    /**
     * パフォーマンス監視を有効化/無効化
     * 
     * @param enabled 有効化する場合true
     */
    setEnabled(enabled: boolean): void {
        this.enabled = enabled;
    }

    /**
     * パフォーマンス測定を開始
     * 
     * @param label 測定ラベル
     * @returns 測定終了関数
     */
    startMeasure(label: string): () => void {
        if (!this.enabled) {
            return () => { }; // 無効化時は何もしない
        }

        const startTime = performance.now();

        return () => {
            const endTime = performance.now();
            const duration = endTime - startTime;

            if (!this.metrics.has(label)) {
                this.metrics.set(label, []);
            }
            this.metrics.get(label)!.push(duration);

            // 開発環境でのみログ出力
            if (process.env.NODE_ENV === 'development') {
                console.log(`⏱️ ${label}: ${duration.toFixed(2)}ms`);
            }
        };
    }

    /**
     * 平均実行時間を取得
     */
    getAverageTime(label: string): number {
        const times = this.metrics.get(label) || [];
        if (times.length === 0) return 0;
        return times.reduce((a, b) => a + b, 0) / times.length;
    }

    /**
     * 全てのメトリクスを取得（詳細分析用）
     */
    getAllMetrics(): PerformanceMetric[] {
        const metrics: PerformanceMetric[] = [];

        this.metrics.forEach((times, label) => {
            if (times.length === 0) return;

            const totalTime = times.reduce((a, b) => a + b, 0);
            const averageTime = totalTime / times.length;
            const minTime = Math.min(...times);
            const maxTime = Math.max(...times);

            metrics.push({
                label,
                count: times.length,
                totalTime,
                averageTime,
                minTime,
                maxTime,
            });
        });

        return metrics.sort((a, b) => b.totalTime - a.totalTime);
    }

    /**
     * 単一の測定結果を直接記録（詳細データ付き）
     * useSpatialDataなどで使用
     */
    record(data: PerformanceMetrics): void {
        if (!this.enabled) return;

        this.latestData = {
            ...data,
            timestamp: Date.now()
        };
        this.history.push(this.latestData);

        // 履歴制限 (最大100件)
        if (this.history.length > 100) {
            this.history.shift();
        }

        // 従来のmetricsにも記録 (後方互換性)
        if (data.totalDuration) {
            if (!this.metrics.has('fetch_spatial_data')) {
                this.metrics.set('fetch_spatial_data', []);
            }
            this.metrics.get('fetch_spatial_data')!.push(data.totalDuration);
        }

        if (process.env.NODE_ENV === 'development') {
            console.log('⏱️ Performance Record:', data);
        }
    }

    /**
     * 最新のパフォーマンスデータを取得
     */
    getLatest(): PerformanceMetrics | null {
        return this.latestData;
    }

    /**
     * 統計情報を計算して返す
     */
    getStats(): PerformanceStats {
        if (this.history.length === 0) {
            return {
                totalRecords: 0,
                avgReductionRate: 0,
                avgTotalDuration: 0,
                cacheHitRate: 0,
                avgFetchDuration: 0
            };
        }

        const totalRecords = this.history.length;
        const sumReductionRate = this.history.reduce((sum, item) => sum + item.reductionRate, 0);
        const sumTotalDuration = this.history.reduce((sum, item) => sum + item.totalDuration, 0);
        const sumFetchDuration = this.history.reduce((sum, item) => sum + item.fetchDuration, 0);
        const cacheHits = this.history.filter(item => item.cacheHit).length;

        return {
            totalRecords,
            avgReductionRate: sumReductionRate / totalRecords,
            avgTotalDuration: sumTotalDuration / totalRecords,
            avgFetchDuration: sumFetchDuration / totalRecords,
            cacheHitRate: cacheHits / totalRecords
        };
    }

    /**
     * レポート生成
     */
    generateReport(): string {
        const stats = this.getStats();
        const metrics = this.getAllMetrics();

        return JSON.stringify({
            summary: stats,
            detailed_metrics: metrics,
            latest: this.latestData,
            generated_at: new Date().toISOString()
        }, null, 2);
    }

    /**
     * メトリクスをコンソールに出力
     */
    printMetrics(): void {
        const metrics = this.getAllMetrics();

        if (metrics.length === 0) {
            console.log('📊 No performance metrics collected');
            return;
        }

        console.log('📊 Performance Metrics:');
        console.table(
            metrics.map(m => ({
                Label: m.label,
                Count: m.count,
                'Avg (ms)': m.averageTime.toFixed(2),
                'Min (ms)': m.minTime.toFixed(2),
                'Max (ms)': m.maxTime.toFixed(2),
                'Total (ms)': m.totalTime.toFixed(2),
            }))
        );
    }

    /**
     * 全てのメトリクスをリセット
     */
    reset(): void {
        this.metrics.clear();
        this.history = [];
        this.latestData = null;
    }

    /**
     * 特定のラベルのメトリクスをリセット
     */
    resetLabel(label: string): void {
        this.metrics.delete(label);
    }
}

// グローバルインスタンス
export const performanceMonitor = new PerformanceMonitor();

// 開発環境でのみ有効化
if (process.env.NODE_ENV !== 'development') {
    performanceMonitor.setEnabled(false);
}
