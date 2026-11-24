/**
 * 図面の画像の解像度の段（1〜3）。サーバーは段ごとに描き直した画像を返す
 * （backend/src/services/drawing_service.py の VIEW_LEVELS と対）。
 * 細い線は 1 画素で描かれるので、細かい画像を縮めて見せると線が薄くなる。
 * 表示の大きさに合う段を選び、引き伸ばしと縮めすぎのどちらも避ける。
 */
export type DrawingLevel = 1 | 2 | 3;

/** 1 段目の長い辺。これより小さい画像は、どの段も同じ（元の図面が小さい） */
export const BASE_LONG_SIDE = 1800;
/** 1 段目をこの倍率まで引き伸ばして使う（これを超えたら 2 段目） */
export const LEVEL2_FROM = 1.1;
/** 2 段目は 1 段目の約 1.7 倍（A4）〜2 倍（A3）の大きさ。ここを超えたら 3 段目 */
export const LEVEL3_FROM = 2;

/** shown: 画面に出ている長い辺（CSS の画素）、base: 1 段目の画像の長い辺（画素） */
export function drawingLevel(shown: number, base: number, pixelRatio = 1): DrawingLevel {
    if (!(shown > 0) || !(base > 0) || base < BASE_LONG_SIDE - 1) return 1;
    const stretch = (shown * (pixelRatio > 0 ? pixelRatio : 1)) / base;
    return stretch <= LEVEL2_FROM ? 1 : stretch <= LEVEL3_FROM ? 2 : 3;
}

export function drawingLevelUrl(url: string, level: DrawingLevel): string {
    return level === 1 ? url : `${url}${url.includes('?') ? '&' : '?'}level=${level}`;
}
