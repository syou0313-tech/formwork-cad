/**
 * レンダーループサービス v2.0
 * RequestAnimationFrameを使用した描画ループ
 * 入力処理と描画を分離（Game Loopパターン）
 *
 * UX戦略: レンダリング最適化
 * - フレームバジェット保護 (16ms/frame @ 60fps)
 * - パフォーマンスメトリクス計測
 * - 優先度ベースのレンダリング
 */

type RenderCallback = () => void;

interface PerformanceMetrics {
    fps: number;
    frameTime: number;
    droppedFrames: number;
    lastUpdate: number;
}

interface RegisteredCallback {
    callback: RenderCallback;
    priority: number; // Higher = more important, rendered first
}

class RenderLoopClass {
    private callbacks: Map<string, RegisteredCallback> = new Map();
    private dirtyFlags: Map<string, boolean> = new Map();
    private animationFrameId: number | null = null;
    private isRunning = false;

    // Frame timing
    private lastFrameTime = 0;
    private frameTimes: number[] = [];
    private readonly FRAME_BUDGET_MS = 16.67; // 60fps target
    private readonly MAX_FRAME_SAMPLES = 60;

    // Performance metrics
    private metrics: PerformanceMetrics = {
        fps: 60,
        frameTime: 0,
        droppedFrames: 0,
        lastUpdate: 0
    };

    // Transient state for mouse/input (no React re-render)
    private transientState: Map<string, unknown> = new Map();

    /**
     * レンダーループを開始
     */
    start(): void {
        if (this.isRunning) return;
        this.isRunning = true;
        this.lastFrameTime = performance.now();
        this.loop();
    }

    /**
     * レンダーループを停止
     */
    stop(): void {
        this.isRunning = false;
        if (this.animationFrameId !== null) {
            cancelAnimationFrame(this.animationFrameId);
            this.animationFrameId = null;
        }
    }

    /**
     * コールバックを登録
     * @param id 一意のID
     * @param callback re描画コールバック
     * @param priority 優先度 (高いほど先に実行)
     */
    register(id: string, callback: RenderCallback, priority = 0): void {
        this.callbacks.set(id, { callback, priority });
        this.dirtyFlags.set(id, false);

        // 最初の登録時にループを開始
        if (this.callbacks.size === 1) {
            this.start();
        }
    }

    /**
     * コールバックを解除
     */
    unregister(id: string): void {
        this.callbacks.delete(id);
        this.dirtyFlags.delete(id);

        // 全てのコールバックがなくなったらループを停止
        if (this.callbacks.size === 0) {
            this.stop();
        }
    }

    /**
     * 再描画フラグを立てる
     * マウスイベントなどから呼び出す
     */
    markDirty(id: string): void {
        this.dirtyFlags.set(id, true);
    }

    /**
     * 全てのキャンバスを再描画対象にする
     */
    markAllDirty(): void {
        this.dirtyFlags.forEach((_, key) => {
            this.dirtyFlags.set(key, true);
        });
    }

    /**
     * 一時的な状態を設定 (Reactのレンダリングをトリガーしない)
     * マウス座標など高頻度更新用
     */
    setTransientState<T>(key: string, value: T): void {
        this.transientState.set(key, value);
    }

    /**
     * 一時的な状態を取得
     */
    getTransientState<T>(key: string): T | undefined {
        return this.transientState.get(key) as T | undefined;
    }

    /**
     * パフォーマンスメトリクスを取得
     */
    getMetrics(): Readonly<PerformanceMetrics> {
        return { ...this.metrics };
    }

    /**
     * メインループ
     */
    private loop = (): void => {
        if (!this.isRunning) return;

        const now = performance.now();
        const deltaTime = now - this.lastFrameTime;
        this.lastFrameTime = now;

        // Track frame timing
        this.frameTimes.push(deltaTime);
        if (this.frameTimes.length > this.MAX_FRAME_SAMPLES) {
            this.frameTimes.shift();
        }

        // Update metrics every second
        if (now - this.metrics.lastUpdate > 1000) {
            this.updateMetrics(now);
        }

        // Sort callbacks by priority (highest first)
        const sortedCallbacks = Array.from(this.callbacks.entries())
            .sort((a, b) => b[1].priority - a[1].priority);

        // Execute dirty callbacks with frame budget protection
        let frameTimeUsed = 0;
        for (const [id, { callback }] of sortedCallbacks) {
            if (!this.dirtyFlags.get(id)) continue;

            // Check if we're over budget (skip low priority items if lagging)
            if (frameTimeUsed > this.FRAME_BUDGET_MS * 0.8) {
                // Still mark as dirty for next frame
                continue;
            }

            const callbackStart = performance.now();
            try {
                callback();
            } catch (e) {
                console.error(`RenderLoop error for ${id}:`, e);
            }
            frameTimeUsed += performance.now() - callbackStart;
            this.dirtyFlags.set(id, false);
        }

        this.animationFrameId = requestAnimationFrame(this.loop);
    };

    /**
     * メトリクスを更新
     */
    private updateMetrics(now: number): void {
        if (this.frameTimes.length === 0) return;

        const avgFrameTime = this.frameTimes.reduce((a, b) => a + b, 0) / this.frameTimes.length;
        const fps = 1000 / avgFrameTime;
        const droppedFrames = this.frameTimes.filter(t => t > this.FRAME_BUDGET_MS * 1.5).length;

        this.metrics = {
            fps: Math.round(fps),
            frameTime: Math.round(avgFrameTime * 100) / 100,
            droppedFrames,
            lastUpdate: now
        };
    }

    /**
     * 状態確認
     */
    isActive(): boolean {
        return this.isRunning;
    }

    /**
     * 登録数確認
     */
    getRegisteredCount(): number {
        return this.callbacks.size;
    }
}

// シングルトンインスタンス
export const RenderLoop = new RenderLoopClass();
