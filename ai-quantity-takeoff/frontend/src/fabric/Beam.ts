import { Rect, classRegistry, TClassProperties } from 'fabric';

/**
 * 梁（Beam）クラス - Fabric.js v6完全準拠
 * 
 * 設計原則:
 * 1. toObjectメソッドをオーバーライドしない
 * 2. customPropertiesでシリアライズ対象を宣言
 * 3. 型安全性を完全に維持
 */
export class Beam extends Rect {
    static type = 'Beam';

    // Fabric.js v6のシリアライザが自動的に処理するプロパティリスト
    static customProperties = ['beamId', 'material', 'width_mm', 'height_mm', 'length_mm', 'confidence'];

    // 部材固有のプロパティ
    beamId?: string;
    material?: string;
    width_mm?: number;
    height_mm?: number;
    length_mm?: number;
    confidence?: number;

    constructor(options?: TClassProperties<Beam>) {
        super(options);

        // 梁固有のUI制約
        this.set({
            lockScalingFlip: true,      // 反転禁止
            hasControls: true,
            hasBorders: true,
            stroke: '#FF6B00',           // 梁はオレンジ（視認性向上）
            fill: 'rgba(255, 107, 0, 0.5)', // オレンジ塗りつぶし（透明度50%）
            strokeWidth: 2,
            cornerStyle: 'circle',
            cornerSize: 10,
            transparentCorners: false
        });
    }
}

// Fabric.js v6のclassRegistryに登録
classRegistry.setClass(Beam);
classRegistry.setSVGClass(Beam);
