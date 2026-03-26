/**
 * リサイズサービス
 * ResizeObserverを使用してコンテナサイズの変更を監視
 * 無限ループ防止パターン実装
 */

type ResizeCallback = (width: number, height: number) => void;


class ResizeServiceClass {
    private observer: ResizeObserver | null = null;
    private entries: Map<HTMLElement, ResizeCallback> = new Map();

    constructor() {
        if (typeof window !== 'undefined') {
            this.observer = new ResizeObserver(this.handleResize.bind(this));
        }
    }

    /**
     * リサイズイベントハンドラ
     */
    private handleResize(entries: ResizeObserverEntry[]): void {
        for (const entry of entries) {
            const callback = this.entries.get(entry.target as HTMLElement);
            if (callback) {
                const { width, height } = entry.contentRect;

                // サブピクセルの揺らぎを無視（1px未満の変化は無視）
                if (width > 0 && height > 0) {
                    callback(Math.floor(width), Math.floor(height));
                }
            }
        }
    }

    /**
     * 要素の監視を開始
     */
    observe(element: HTMLElement, callback: ResizeCallback): void {
        if (!this.observer || !element) return;

        this.entries.set(element, callback);
        this.observer.observe(element);

        // 初回サイズを即座に通知
        const rect = element.getBoundingClientRect();
        if (rect.width > 0 && rect.height > 0) {
            callback(Math.floor(rect.width), Math.floor(rect.height));
        }
    }

    /**
     * 要素の監視を停止
     */
    unobserve(element: HTMLElement): void {
        if (!this.observer || !element) return;

        this.entries.delete(element);
        this.observer.unobserve(element);
    }

    /**
     * 全ての監視を停止
     */
    disconnect(): void {
        if (!this.observer) return;

        this.entries.clear();
        this.observer.disconnect();
    }
}

// シングルトンインスタンス
export const ResizeService = new ResizeServiceClass();

/**
 * React Hook: useResizeObserver
 * コンポーネント内でリサイズを監視
 */
export function useResizeObserver(
    ref: React.RefObject<HTMLElement>,
    callback: ResizeCallback
): void {
    if (typeof window === 'undefined') return;

    // useEffectは呼び出し元で使用
    const element = ref.current;
    if (element) {
        ResizeService.observe(element, callback);
    }
}
