/**
 * ビューポート計算ユーティリティ
 * Fabric.jsのビューポート情報からbbox文字列を計算
 */

import { Canvas } from 'fabric';

/**
 * Fabric.jsのビューポートからbbox文字列を計算
 * @param fabricCanvas Fabric.jsキャンバス
 * @param buffer バッファ（ビューポート外のデータも取得する範囲）
 * @returns bbox文字列 "xmin,ymin,xmax,ymax" または null
 */
export function calculateBBox(
    fabricCanvas: Canvas | null,
    buffer: number = 0.2  // 20%のバッファ
): string | null {
    if (!fabricCanvas) return null;

    const vpt = fabricCanvas.viewportTransform;
    if (!vpt) return null;

    const zoom = vpt[0];  // ズーム係数
    const panX = vpt[4];  // パンX
    const panY = vpt[5];  // パンY

    // キャンバスのサイズ
    const width = fabricCanvas.getWidth();
    const height = fabricCanvas.getHeight();

    // ビューポートの座標（ワールド座標系）
    const viewportLeft = -panX / zoom;
    const viewportTop = -panY / zoom;
    const viewportRight = viewportLeft + width / zoom;
    const viewportBottom = viewportTop + height / zoom;

    // バッファを追加（ビューポート外のデータも取得）
    const bufferX = (viewportRight - viewportLeft) * buffer;
    const bufferY = (viewportBottom - viewportTop) * buffer;

    const xmin = viewportLeft - bufferX;
    const ymin = viewportTop - bufferY;
    const xmax = viewportRight + bufferX;
    const ymax = viewportBottom + bufferY;

    return `${xmin},${ymin},${xmax},${ymax}`;
}

/**
 * bbox文字列をパース
 * @param bbox bbox文字列 "xmin,ymin,xmax,ymax"
 * @returns パースされたbboxオブジェクト または null
 */
export function parseBBox(bbox: string): {
    xmin: number;
    ymin: number;
    xmax: number;
    ymax: number;
} | null {
    try {
        const [xmin, ymin, xmax, ymax] = bbox.split(',').map(Number);
        if ([xmin, ymin, xmax, ymax].some(isNaN)) return null;
        return { xmin, ymin, xmax, ymax };
    } catch {
        return null;
    }
}

/**
 * 2つのbboxが等しいかチェック（許容誤差あり）
 * @param bbox1 bbox文字列1
 * @param bbox2 bbox文字列2
 * @param tolerance 許容誤差（デフォルト: 1.0）
 * @returns 等しい場合true
 */
export function isBBoxEqual(
    bbox1: string | null,
    bbox2: string | null,
    tolerance: number = 1.0
): boolean {
    if (bbox1 === bbox2) return true;
    if (!bbox1 || !bbox2) return false;

    const parsed1 = parseBBox(bbox1);
    const parsed2 = parseBBox(bbox2);

    if (!parsed1 || !parsed2) return false;

    return (
        Math.abs(parsed1.xmin - parsed2.xmin) < tolerance &&
        Math.abs(parsed1.ymin - parsed2.ymin) < tolerance &&
        Math.abs(parsed1.xmax - parsed2.xmax) < tolerance &&
        Math.abs(parsed1.ymax - parsed2.ymax) < tolerance
    );
}
