/**
 * 🧟 Canvas Alive Check Utility
 * 
 * Fabric.js Canvasが「生きている」かを安全に確認するユーティリティ。
 * Disposeされた後やSSR環境での呼び出しを防ぐ。
 * 
 * @module shared/lib/fabric/isCanvasAlive
 * @description FSD Layer: Shared (Infrastructure)
 */

import { Canvas } from 'fabric';

/**
 * Canvasインスタンスが操作可能な状態かを確認する型ガード関数
 * 
 * @param canvas - 確認対象のCanvasインスタンス（null許容）
 * @returns canvasが有効な場合true、null/undefined/disposed状態の場合false
 * 
 * @example
 * ```typescript
 * const canvas = fabricRef.current;
 * if (!isCanvasAlive(canvas)) {
 *   console.warn('Canvas is not available');
 *   return;
 * }
 * // ここでcanvasは安全に操作可能
 * canvas.renderAll();
 * ```
 */
export const isCanvasAlive = (canvas: Canvas | null): canvas is Canvas => {
    // Null/Undefinedチェック
    if (!canvas) return false;

    try {
        // メソッドの存在確認
        if (typeof canvas.getElement !== 'function') return false;

        // DOM要素の取得試行（disposedの場合はエラーをスロー）
        const el = canvas.getElement();

        // 要素が存在するか確認
        return el !== null && el !== undefined;
    } catch (e) {
        // disposed状態やその他のエラー時は安全にfalseを返す
        return false;
    }
};

/**
 * Canvas操作を安全に実行するラッパー関数
 * 
 * @param canvas - 操作対象のCanvasインスタンス
 * @param operation - 実行する操作（Canvasを引数として受け取る関数）
 * @param fallback - Canvasが無効な場合の代替値
 * @returns 操作の結果、またはfallback値
 * 
 * @example
 * ```typescript
 * const objectCount = safeCanvasOp(
 *   canvas,
 *   (c) => c.getObjects().length,
 *   0
 * );
 * ```
 */
export const safeCanvasOp = <T,>(
    canvas: Canvas | null,
    operation: (c: Canvas) => T,
    fallback?: T
): T | undefined => {
    if (!isCanvasAlive(canvas)) {
        return fallback;
    }

    try {
        return operation(canvas);
    } catch (e) {
        console.warn('⚠️ Canvas operation failed (likely disposed):', e);
        return fallback;
    }
};

export default isCanvasAlive;
