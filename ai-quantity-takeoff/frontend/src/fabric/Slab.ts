import { Polygon, classRegistry, TClassProperties, Point } from 'fabric';

/**
 * スラブ（Slab）クラス - Fabric.js v6完全準拠
 * 
 * 設計原則:
 * 1. toObjectメソッドをオーバーライドしない
 * 2. customPropertiesでシリアライズ対象を宣言
 * 3. Polygonコンストラクタの型シグネチャを厳守
 * 4. 型安全性を完全に維持
 */
export class Slab extends Polygon {
    static type = 'Slab';

    // Fabric.js v6のシリアライザが自動的に処理するプロパティリスト
    static customProperties = ['slabId', 'material', 'thickness_mm', 'confidence'];

    // 部材固有のプロパティ
    slabId?: string;
    material?: string;
    thickness_mm?: number;
    confidence?: number;

    constructor(points: Point[], options?: TClassProperties<Slab>) {
        // Polygonコンストラクタの型シグネチャに準拠
        super(points, options);

        // スラブ固有のUI制約
        this.set({
            hasControls: true,
            hasBorders: true,
            stroke: '#FFFF00',           // スラブは黄
            fill: 'rgba(255, 255, 0, 0.3)',
            strokeWidth: 2,
            cornerStyle: 'circle',
            cornerSize: 10,
            transparentCorners: false
        });
    }
}

// Fabric.js v6のclassRegistryに登録
classRegistry.setClass(Slab);
classRegistry.setSVGClass(Slab);
