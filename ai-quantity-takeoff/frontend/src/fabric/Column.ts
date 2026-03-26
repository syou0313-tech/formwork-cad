import { Rect, classRegistry, TClassProperties, Point } from 'fabric';

/**
 * 柱（Column）クラス - Fabric.js v6完全準拠
 * 
 * 設計原則:
 * 1. toObjectメソッドをオーバーライドしない
 * 2. customPropertiesでシリアライズ対象を宣言
 * 3. 型安全性を完全に維持
 */
export class Column extends Rect {
    static type = 'Column';

    // Fabric.js v6のシリアライザが自動的に処理するプロパティリスト
    static customProperties = ['columnId', 'material', 'width_mm', 'depth_mm', 'height_mm', 'confidence'];

    // 部材固有のプロパティ
    columnId?: string;
    material?: string;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    confidence?: number;

    constructor(options?: TClassProperties<Column>) {
        super(options);

        // 柱固有のUI制約
        this.set({
            lockScalingFlip: true,      // 反転禁止
            snapAngle: 90,               // 90度スナップ
            hasControls: true,
            hasBorders: true,
            stroke: '#FF0000',           // 柱は赤
            fill: 'rgba(255, 0, 0, 0.3)',
            strokeWidth: 2,
            cornerStyle: 'circle',
            cornerSize: 10,
            transparentCorners: false
        });
    }
}

// Fabric.js v6のclassRegistryに登録
classRegistry.setClass(Column);
classRegistry.setSVGClass(Column);
