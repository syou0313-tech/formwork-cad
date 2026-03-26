import { Polygon, classRegistry, TClassProperties, Point } from 'fabric';

/**
 * 壁（Wall）クラス - Fabric.js v6完全準拠
 * 
 * 設計原則:
 * 1. toObjectメソッドをオーバーライドしない
 * 2. customPropertiesでシリアライズ対象を宣言
 * 3. Polygonコンストラクタの型シグネチャを厳守
 * 4. 型安全性を完全に維持
 */
export class Wall extends Polygon {
    static type = 'Wall';

    // Fabric.js v6のシリアライザが自動的に処理するプロパティリスト
    static customProperties = ['wallId', 'material', 'thickness_mm', 'height_mm', 'confidence'];

    // 部材固有のプロパティ
    wallId?: string;
    material?: string;
    thickness_mm?: number;
    height_mm?: number;
    confidence?: number;

    constructor(points: Point[], options?: TClassProperties<Wall>) {
        // Polygonコンストラクタの型シグネチャに準拠
        super(points, options);

        // 壁固有のUI制約（自由変形OK）
        this.set({
            hasControls: true,
            hasBorders: true,
            stroke: '#0000FF',           // 壁は青
            fill: 'rgba(0, 0, 255, 0.3)',
            strokeWidth: 2,
            cornerStyle: 'circle',
            cornerSize: 10,
            transparentCorners: false
        });
    }
}

// Fabric.js v6のclassRegistryに登録
classRegistry.setClass(Wall);
classRegistry.setSVGClass(Wall);
