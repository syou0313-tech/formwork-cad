/**
 * Gesture Recognizer
 * マウスジェスチャー（クロックメニュー）の判定
 */

export type GestureType = 'ZOOM_ALL' | 'ZOOM_WIN' | 'ZOOM_OUT' | 'ZOOM_PREV' | 'NONE';

export interface Point {
    x: number;
    y: number;
}

/**
 * ドラッグの方向からジェスチャータイプを判定
 * JW_CAD仕様:
 * - 右上: 全体表示
 * - 右下: 範囲拡大
 * - 左上: 縮小
 * - 左下: 前倍率
 */
export const analyzeGesture = (start: Point, end: Point): GestureType => {
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const distance = Math.sqrt(dx * dx + dy * dy);

    if (distance < 20) return 'NONE'; // 移動量が小さすぎる場合は無視

    const angle = Math.atan2(dy, dx) * (180 / Math.PI);

    // 角度による判定 (JW_CAD仕様)
    // 右上 (-90 to 0) -> 全体表示
    // 右下 (0 to 90) -> 範囲拡大
    // 左上 (-180 to -90) -> 縮小
    // 左下 (90 to 180) -> 前倍率

    if (dx > 0 && dy < 0) return 'ZOOM_ALL';
    if (dx > 0 && dy > 0) return 'ZOOM_WIN';
    if (dx < 0 && dy < 0) return 'ZOOM_OUT';
    if (dx < 0 && dy > 0) return 'ZOOM_PREV';

    return 'NONE';
};

/**
 * ジェスチャーの説明を取得
 */
export const getGestureDescription = (type: GestureType): string => {
    switch (type) {
        case 'ZOOM_ALL':
            return '全体表示';
        case 'ZOOM_WIN':
            return '範囲拡大';
        case 'ZOOM_OUT':
            return '縮小';
        case 'ZOOM_PREV':
            return '前倍率';
        default:
            return '';
    }
};
