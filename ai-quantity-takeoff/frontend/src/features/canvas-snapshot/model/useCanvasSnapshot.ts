/**
 * 📸 useCanvasSnapshot Hook
 * 
 * Canvas画像キャプチャ機能。
 * FabricCanvasから分離された独立機能。
 * 
 * @module features/canvas-snapshot/model/useCanvasSnapshot
 * @description FSD Layer: Features (ユーザーアクション)
 * 
 * 役割:
 * - Canvasの画像キャプチャ
 * - ダウンロード処理
 * - クリップボードコピー
 */

import { useCallback, useState } from 'react';
import { Canvas } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';

export interface SnapshotOptions {
    /** 出力形式 */
    format?: 'png' | 'jpeg' | 'webp';
    /** JPEG画質 (0-1) */
    quality?: number;
    /** ファイル名 */
    filename?: string;
    /** 背景を含めるか */
    includeBackground?: boolean;
}

export interface UseCanvasSnapshotOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** デフォルトのファイル名プレフィックス */
    defaultFilenamePrefix?: string;
}

export interface UseCanvasSnapshotReturn {
    /** 画像としてダウンロード */
    downloadSnapshot: (options?: SnapshotOptions) => void;
    /** クリップボードにコピー */
    copyToClipboard: () => Promise<boolean>;
    /** DataURLを取得 */
    getDataURL: (options?: SnapshotOptions) => string | null;
    /** 処理中かどうか */
    isProcessing: boolean;
}

/**
 * Canvasスナップショット管理フック
 * 
 * @example
 * ```tsx
 * const { downloadSnapshot, copyToClipboard } = useCanvasSnapshot({ fabricRef });
 * 
 * // PNG形式でダウンロード
 * downloadSnapshot({ format: 'png', filename: 'my-drawing' });
 * 
 * // クリップボードにコピー
 * await copyToClipboard();
 * ```
 */
export const useCanvasSnapshot = (
    options: UseCanvasSnapshotOptions
): UseCanvasSnapshotReturn => {
    const { fabricRef, defaultFilenamePrefix = 'canvas-snapshot' } = options;
    const [isProcessing, setIsProcessing] = useState(false);

    // DataURLを取得
    const getDataURL = useCallback((opts?: SnapshotOptions): string | null => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return null;

        const format = opts?.format || 'png';
        const quality = opts?.quality || 1;

        try {
            return canvas.toDataURL({
                format,
                quality,
                multiplier: 2, // 高解像度
            });
        } catch (e) {
            console.error('❌ [useCanvasSnapshot] getDataURL failed:', e);
            return null;
        }
    }, [fabricRef]);

    // 画像としてダウンロード
    const downloadSnapshot = useCallback((opts?: SnapshotOptions) => {
        setIsProcessing(true);
        try {
            const dataURL = getDataURL(opts);
            if (!dataURL) {
                console.warn('⚠️ [useCanvasSnapshot] No data to download');
                return;
            }

            const format = opts?.format || 'png';
            const filename = opts?.filename ||
                `${defaultFilenamePrefix}-${Date.now()}`;

            // ダウンロードリンクを作成
            const link = document.createElement('a');
            link.href = dataURL;
            link.download = `${filename}.${format}`;
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);

            console.log(`✅ [useCanvasSnapshot] Downloaded: ${filename}.${format}`);
        } finally {
            setIsProcessing(false);
        }
    }, [getDataURL, defaultFilenamePrefix]);

    // クリップボードにコピー
    const copyToClipboard = useCallback(async (): Promise<boolean> => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return false;

        setIsProcessing(true);
        try {
            const dataURL = getDataURL({ format: 'png' });
            if (!dataURL) return false;

            // DataURLからBlobに変換
            const response = await fetch(dataURL);
            const blob = await response.blob();

            // クリップボードにコピー
            await navigator.clipboard.write([
                new ClipboardItem({ 'image/png': blob })
            ]);

            console.log('✅ [useCanvasSnapshot] Copied to clipboard');
            return true;
        } catch (e) {
            console.error('❌ [useCanvasSnapshot] Clipboard copy failed:', e);
            return false;
        } finally {
            setIsProcessing(false);
        }
    }, [fabricRef, getDataURL]);

    return {
        downloadSnapshot,
        copyToClipboard,
        getDataURL,
        isProcessing,
    };
};

export default useCanvasSnapshot;
