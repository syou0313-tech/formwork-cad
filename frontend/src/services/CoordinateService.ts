/**
 * 座標変換サービス
 * 
 * 建築座標系 (DB):
 * - X: 東西方向 (建物幅)
 * - Y: 南北方向 (建物奥行)
 * - Z: 鉛直方向 (高さ)
 * 
 * 2D平面図 (Fabric.js):
 * - X: 東→右
 * - Y: 北→上 (スクリーン座標系では-Y方向)
 * (真上からの俯瞰視点、Zは無視)
 * 
 * 3D表示 (Three.js):
 * - X: 東→右
 * - Y: 高さ (建築座標系のZ)
 * - Z: 北→奥 (建築座標系の-Y)
 */

export interface Vec2 {
  x: number;
  y: number;
}

export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export class CoordinateService {
  private scale: number;      // px/m
  private originX: number;    // Canvas原点X
  private originY: number;    // Canvas原点Y

  constructor(scale = 50, originX = 500, originY = 500) {
    this.scale = scale;
    this.originX = originX;
    this.originY = originY;
  }

  /**
   * スケールを取得
   */
  getScale(): number {
    return this.scale;
  }

  /**
   * スケールを設定
   */
  setScale(scale: number): void {
    this.scale = scale;
  }

  /**
   * 原点を設定
   */
  setOrigin(x: number, y: number): void {
    this.originX = x;
    this.originY = y;
  }

  /**
   * 原点を取得
   */
  getOrigin(): Vec2 {
    return { x: this.originX, y: this.originY };
  }

  /**
   * 建築座標(3D) → Fabric.js座標(2D)
   * 平面図として表示: X-Y平面を上から見下ろす
   * - 建築X → スクリーンX (右が正)
   * - 建築Y → スクリーンY (北を上に表示するため-Y)
   * - 建築Z (高さ) は無視
   */
  worldToScreen(point: Vec3): Vec2 {
    return {
      x: point.x * this.scale + this.originX,
      y: -point.y * this.scale + this.originY  // 北を上に表示
    };
  }

  /**
   * Fabric.js座標(2D) → 建築座標(3D)
   * - スクリーンX → 建築X
   * - スクリーンY → 建築-Y (反転)
   * - 建築Z (高さ) は指定値か0
   */
  screenToWorld(point: Vec2, height = 0): Vec3 {
    return {
      x: (point.x - this.originX) / this.scale,
      y: -(point.y - this.originY) / this.scale,  // 反転
      z: height
    };
  }

  /**
   * 建築座標(3D) → Three.js座標(3D)
   * Three.jsはY-up座標系なので:
   * - 建築X → Three.js X
   * - 建築Y → Three.js -Z (奥行)
   * - 建築Z → Three.js Y (高さ)
   */
  worldToThree(point: Vec3): Vec3 {
    return {
      x: point.x,
      y: point.z,    // 建築の高さ(Z) → Three.jsのY
      z: -point.y    // 建築の奥行(Y) → Three.jsの-Z
    };
  }

  /**
   * Three.js座標(3D) → 建築座標(3D)
   */
  threeToWorld(point: Vec3): Vec3 {
    return {
      x: point.x,
      y: -point.z,   // Three.jsの-Z → 建築のY
      z: point.y     // Three.jsのY → 建築のZ
    };
  }

  /**
   * メートル → ピクセル
   */
  metersToPixels(meters: number): number {
    return meters * this.scale;
  }

  /**
   * ピクセル → メートル
   */
  pixelsToMeters(pixels: number): number {
    return pixels / this.scale;
  }
}

// シングルトンインスタンス
export const coordinateService = new CoordinateService();
