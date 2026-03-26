/**
 * 座標変換ユーティリティ
 * 3D座標を2D座標に変換するための関数群
 */

export interface Transform2DConfig {
    scale: number;  // 1px = scale mm
    offsetX: number;
    offsetY: number;
}

/**
 * 3D座標を2D座標に変換
 * @param position3D - 3D座標 [x, y, z] (単位: メートル)
 * @param config - 変換設定
 * @returns 2D座標 {x, y} (単位: ピクセル)
 */
export function transform3DTo2D(
    position3D: [number, number, number],
    config: Transform2DConfig
): { x: number; y: number } {
    // 3D座標 (X, Y, Z) → 2D座標 (X, Z)
    // 平面図: X-Z平面を表示
    // メートルをミリメートルに変換してからピクセルに変換
    const x2D = (position3D[0] * 1000) / config.scale + config.offsetX;
    const y2D = (position3D[2] * 1000) / config.scale + config.offsetY;
    return { x: x2D, y: y2D };
}

/**
 * 2D座標を3D座標に変換（逆変換）
 * @param position2D - 2D座標 {x, y} (単位: ピクセル)
 * @param config - 変換設定
 * @param yValue - 3DのY座標（高さ）デフォルト: 0
 * @returns 3D座標 [x, y, z] (単位: メートル)
 */
export function transform2DTo3D(
    position2D: { x: number; y: number },
    config: Transform2DConfig,
    yValue: number = 0
): [number, number, number] {
    // 2D座標 (X, Y) → 3D座標 (X, Y, Z)
    const x3D = ((position2D.x - config.offsetX) * config.scale) / 1000;
    const z3D = ((position2D.y - config.offsetY) * config.scale) / 1000;
    return [x3D, yValue, z3D];
}

/**
 * スケール値からピクセル/メートル比を計算
 * @param scaleRatio - 図面スケール（例: 100 for 1:100）
 * @param dpi - 画像解像度（デフォルト: 100）
 * @returns ピクセル/メートル比
 */
export function calculatePixelsPerMeter(scaleRatio: number, dpi: number = 100): number {
    // 例: 1:100スケール、100dpi
    // 1m = 1000mm → 図面上では 1000/100 = 10mm
    // 10mm = 10/25.4 inch = 0.3937 inch
    // 0.3937 inch × 100dpi = 39.37 px
    const mmOnPaper = 1000 / scaleRatio;
    const inchOnPaper = mmOnPaper / 25.4;
    return inchOnPaper * dpi;
}

/**
 * デフォルトの変換設定を取得
 * @param canvasWidth - キャンバス幅（ピクセル）
 * @param canvasHeight - キャンバス高さ（ピクセル）
 * @param scaleRatio - 図面スケール（デフォルト: 100 for 1:100）
 * @returns 変換設定
 */
export function getDefaultTransformConfig(
    canvasWidth: number,
    canvasHeight: number,
    scaleRatio: number = 100
): Transform2DConfig {
    const pixelsPerMeter = calculatePixelsPerMeter(scaleRatio);
    const scale = 1000 / pixelsPerMeter; // mm/px

    // 中央にオフセット
    const offsetX = canvasWidth / 2;
    const offsetY = canvasHeight / 2;

    return { scale, offsetX, offsetY };
}
