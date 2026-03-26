/**
 * 座標変換ユーティリティ
 * 
 * Fabric.jsは「ピクセル（px）」で動作しますが、
 * 積算システムは「メートル（m）」で計算します。
 * 
 * このモジュールは、座標系の混同を防ぎ、
 * 3D連携や縮尺変更に対応するための「防波堤」を提供します。
 */

/**
 * ピクセルからメートルに変換
 * 
 * @param px ピクセル値
 * @param scale スケール（ピクセル/メートル）例: 100 = 100px = 1m
 * @returns メートル値
 * 
 * @example
 * toMetric(100, 100) // 1.0m
 * toMetric(250, 100) // 2.5m
 */
export function toMetric(px: number, scale: number): number {
    if (scale <= 0) {
        throw new Error('Scale must be greater than 0');
    }
    return px / scale;
}

/**
 * メートルからピクセルに変換
 * 
 * @param m メートル値
 * @param scale スケール（ピクセル/メートル）例: 100 = 100px = 1m
 * @returns ピクセル値
 * 
 * @example
 * toPixel(1.0, 100) // 100px
 * toPixel(2.5, 100) // 250px
 */
export function toPixel(m: number, scale: number): number {
    if (scale <= 0) {
        throw new Error('Scale must be greater than 0');
    }
    return m * scale;
}

/**
 * 2D座標をメートルに変換
 * 
 * @param point ピクセル座標 { x, y }
 * @param scale スケール
 * @returns メートル座標 { x, y }
 * 
 * @example
 * pointToMetric({ x: 100, y: 200 }, 100) // { x: 1.0, y: 2.0 }
 */
export function pointToMetric(
    point: { x: number; y: number },
    scale: number
): { x: number; y: number } {
    return {
        x: toMetric(point.x, scale),
        y: toMetric(point.y, scale),
    };
}

/**
 * 2D座標をピクセルに変換
 * 
 * @param point メートル座標 { x, y }
 * @param scale スケール
 * @returns ピクセル座標 { x, y }
 * 
 * @example
 * pointToPixel({ x: 1.0, y: 2.0 }, 100) // { x: 100, y: 200 }
 */
export function pointToPixel(
    point: { x: number; y: number },
    scale: number
): { x: number; y: number } {
    return {
        x: toPixel(point.x, scale),
        y: toPixel(point.y, scale),
    };
}

/**
 * 複数の2D座標をメートルに変換
 * 
 * @param points ピクセル座標の配列
 * @param scale スケール
 * @returns メートル座標の配列
 */
export function pointsToMetric(
    points: Array<{ x: number; y: number }>,
    scale: number
): Array<{ x: number; y: number }> {
    return points.map(point => pointToMetric(point, scale));
}

/**
 * 複数の2D座標をピクセルに変換
 * 
 * @param points メートル座標の配列
 * @param scale スケール
 * @returns ピクセル座標の配列
 */
export function pointsToPixel(
    points: Array<{ x: number; y: number }>,
    scale: number
): Array<{ x: number; y: number }> {
    return points.map(point => pointToPixel(point, scale));
}

/**
 * 面積をメートル²に変換
 * 
 * @param areaPx ピクセル²の面積
 * @param scale スケール
 * @returns メートル²の面積
 * 
 * @example
 * areaToMetric(10000, 100) // 1.0m² (100px × 100px = 10000px²)
 */
export function areaToMetric(areaPx: number, scale: number): number {
    if (scale <= 0) {
        throw new Error('Scale must be greater than 0');
    }
    return areaPx / (scale * scale);
}

/**
 * 面積をピクセル²に変換
 * 
 * @param areaM メートル²の面積
 * @param scale スケール
 * @returns ピクセル²の面積
 * 
 * @example
 * areaToPixel(1.0, 100) // 10000px² (1m² = 100px × 100px)
 */
export function areaToPixel(areaM: number, scale: number): number {
    if (scale <= 0) {
        throw new Error('Scale must be greater than 0');
    }
    return areaM * scale * scale;
}

/**
 * 3D座標をメートルに変換
 * 
 * @param point ピクセル座標 { x, y, z }
 * @param scale スケール
 * @returns メートル座標 { x, y, z }
 */
export function point3DToMetric(
    point: { x: number; y: number; z: number },
    scale: number
): { x: number; y: number; z: number } {
    return {
        x: toMetric(point.x, scale),
        y: toMetric(point.y, scale),
        z: toMetric(point.z, scale),
    };
}

/**
 * 3D座標をピクセルに変換
 * 
 * @param point メートル座標 { x, y, z }
 * @param scale スケール
 * @returns ピクセル座標 { x, y, z }
 */
export function point3DToPixel(
    point: { x: number; y: number; z: number },
    scale: number
): { x: number; y: number; z: number } {
    return {
        x: toPixel(point.x, scale),
        y: toPixel(point.y, scale),
        z: toPixel(point.z, scale),
    };
}

/**
 * デフォルトスケール
 * 100px = 1m
 */
export const DEFAULT_SCALE = 100;

/**
 * スケールの検証
 * 
 * @param scale スケール
 * @returns 有効な場合true
 */
export function isValidScale(scale: number): boolean {
    return scale > 0 && Number.isFinite(scale);
}
