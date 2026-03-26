/**
 * 図面縮尺設定コンフィグ
 * 
 * PDF図面の縮尺と2D/3D表示の縮尺を統一するための設定
 */

export interface DrawingScale {
    /** PDF上の縮尺（例: 100 = 1/100図面） */
    pdfScale: number;
    /** PDFレンダリング解像度（DPI） */
    pdfDpi: number;
    /** 実世界単位 */
    realWorldUnit: 'mm' | 'm';
    /** 計算済み: 1mあたりのピクセル数 */
    pixelPerMeter: number;
    /** 縮尺表記（例: "1:100"） */
    scaleLabel: string;
}

/** デフォルト縮尺設定 */
export const DEFAULT_SCALE: DrawingScale = {
    pdfScale: 100,      // 1/100
    pdfDpi: 150,        // 標準DPI
    realWorldUnit: 'mm',
    pixelPerMeter: 59,  // 計算結果
    scaleLabel: '1:100'
};

/** 一般的な建築図面縮尺プリセット */
export const SCALE_PRESETS: Record<string, DrawingScale> = {
    '1:50': {
        pdfScale: 50,
        pdfDpi: 150,
        realWorldUnit: 'mm',
        pixelPerMeter: 118,
        scaleLabel: '1:50'
    },
    '1:100': {
        pdfScale: 100,
        pdfDpi: 150,
        realWorldUnit: 'mm',
        pixelPerMeter: 59,
        scaleLabel: '1:100'
    },
    '1:200': {
        pdfScale: 200,
        pdfDpi: 150,
        realWorldUnit: 'mm',
        pixelPerMeter: 30,
        scaleLabel: '1:200'
    },
    '1:500': {
        pdfScale: 500,
        pdfDpi: 150,
        realWorldUnit: 'mm',
        pixelPerMeter: 12,
        scaleLabel: '1:500'
    }
};

/**
 * 縮尺からピクセル/メートルを計算
 * 
 * @param pdfScale - PDF図面の縮尺（例: 100 = 1/100）
 * @param pdfDpi - PDFレンダリング時のDPI設定
 * @returns 1mあたりのピクセル数
 */
export function calculatePixelPerMeter(
    pdfScale: number,
    pdfDpi: number = 150
): number {
    // 1/100 @ 150DPI の計算:
    // 実寸1m = 1000mm → 図面上 1000mm / 100 = 10mm
    // 10mm = (150 / 25.4) * 10 ≒ 59 pixels
    const MM_TO_INCH = 25.4;
    const realMmOnPdf = 1000 / pdfScale;  // 1000mm / scale
    const pixels = (pdfDpi / MM_TO_INCH) * realMmOnPdf;
    return Math.round(pixels);
}

/**
 * DrawingScale設定を作成
 * 
 * @param pdfScale - PDF図面の縮尺
 * @param pdfDpi - DPI設定（デフォルト150）
 */
export function createDrawingScale(
    pdfScale: number,
    pdfDpi: number = 150
): DrawingScale {
    return {
        pdfScale,
        pdfDpi,
        realWorldUnit: 'mm',
        pixelPerMeter: calculatePixelPerMeter(pdfScale, pdfDpi),
        scaleLabel: `1:${pdfScale}`
    };
}

/**
 * メートルからピクセルに変換
 */
export function metersToPixels(meters: number, scale: DrawingScale): number {
    return meters * scale.pixelPerMeter;
}

/**
 * ピクセルからメートルに変換
 */
export function pixelsToMeters(pixels: number, scale: DrawingScale): number {
    return pixels / scale.pixelPerMeter;
}

/**
 * ミリメートルからピクセルに変換
 */
export function mmToPixels(mm: number, scale: DrawingScale): number {
    return (mm / 1000) * scale.pixelPerMeter;
}

/**
 * ピクセルからミリメートルに変換
 */
export function pixelsToMm(pixels: number, scale: DrawingScale): number {
    return (pixels / scale.pixelPerMeter) * 1000;
}

/**
 * 2D/3D共通のスケールファクターを取得
 * 
 * 既存コードとの互換性のため、SCALE_FACTOR相当の値を返す
 * 
 * @param scale - 縮尺設定
 * @returns 1mあたりのピクセル数（既存のSCALE_FACTOR互換）
 */
export function getUnifiedScaleFactor(scale: DrawingScale = DEFAULT_SCALE): number {
    return scale.pixelPerMeter;
}

/**
 * 縮尺文字列からプリセットを取得
 */
export function getScaleFromLabel(label: string): DrawingScale | null {
    return SCALE_PRESETS[label] || null;
}

/**
 * 縮尺推定（図面サイズと実寸法から）
 * 
 * @param pdfWidthPx - PDF画像の幅（ピクセル）
 * @param realWidthMm - 実際の建物幅（ミリメートル）
 * @param pdfDpi - PDFレンダリング時のDPI
 */
export function estimateScale(
    pdfWidthPx: number,
    realWidthMm: number,
    pdfDpi: number = 150
): DrawingScale {
    // 逆算: pdfWidthPx = (pdfDpi / 25.4) * (realWidthMm / scale)
    // scale = realWidthMm * (pdfDpi / 25.4) / pdfWidthPx
    const MM_TO_INCH = 25.4;
    const estimatedScale = realWidthMm * (pdfDpi / MM_TO_INCH) / pdfWidthPx;

    // 近いプリセットを選択
    const presetScales = [50, 100, 200, 500];
    const closestScale = presetScales.reduce((prev, curr) =>
        Math.abs(curr - estimatedScale) < Math.abs(prev - estimatedScale) ? curr : prev
    );

    return createDrawingScale(closestScale, pdfDpi);
}
