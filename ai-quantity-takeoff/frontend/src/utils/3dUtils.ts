/**
 * 3D CAD ユーティリティ関数
 * 2D ↔ 3D データ変換、Confidence Score処理など
 */

import type { Object3D, Column3D, Beam3D, Wall3D, Slab3D, Annotation2D } from '@/types/3d';

/**
 * 2Dアノテーションから3Dオブジェクトへの変換
 * @param annotation2D 2Dアノテーション
 * @param defaultHeight デフォルトの高さ (メートル)
 * @returns 3Dオブジェクト
 */
export function convert2DTo3D(annotation2D: Annotation2D, defaultHeight: number = 3.0): Object3D | null {
    // 実装は後で追加
    // 現時点ではnullを返す
    return null;
}

/**
 * 3Dオブジェクトから2Dアノテーションへの変換
 * @param object3D 3Dオブジェクト
 * @returns 2Dアノテーション
 */
export function convert3DTo2D(object3D: Object3D): Annotation2D | null {
    // 実装は後で追加
    // 現時点ではnullを返す
    return null;
}

/**
 * Confidence Scoreに基づく色を取得
 * @param confidence 信頼度 (0.0-1.0)
 * @returns 色コード
 */
export function getConfidenceColor(confidence: number): string {
    if (confidence >= 0.8) {
        return '#00ff00'; // 緑 (高信頼度)
    } else if (confidence >= 0.5) {
        return '#ffa500'; // 橙 (中信頼度)
    } else {
        return '#ff0000'; // 赤 (低信頼度)
    }
}

/**
 * Confidence Scoreに基づく透明度を取得
 * @param confidence 信頼度 (0.0-1.0)
 * @returns 透明度 (0.0-1.0)
 */
export function getConfidenceOpacity(confidence: number): number {
    if (confidence >= 0.8) {
        return 0.8;
    } else if (confidence >= 0.5) {
        return 0.6;
    } else {
        return 0.4;
    }
}

/**
 * ミリメートルからメートルへの変換
 * @param mm ミリメートル
 * @returns メートル
 */
export function mmToM(mm: number): number {
    return mm / 1000;
}

/**
 * メートルからミリメートルへの変換
 * @param m メートル
 * @returns ミリメートル
 */
export function mToMm(m: number): number {
    return m * 1000;
}

/**
 * 柱の型枠面積を計算
 * @param column 柱オブジェクト
 * @returns 型枠面積 (m²)
 */
export function calculateColumnFormworkArea(column: Column3D): number {
    // 型枠面積 = (幅×2 + 奥行×2) × 高さ
    return (column.width * 2 + column.depth * 2) * column.height;
}

/**
 * 梁の型枠面積を計算
 * @param beam 梁オブジェクト
 * @returns 型枠面積 (m²)
 */
export function calculateBeamFormworkArea(beam: Beam3D): number {
    // 梁の長さを計算
    const dx = beam.end[0] - beam.start[0];
    const dy = beam.end[1] - beam.start[1];
    const dz = beam.end[2] - beam.start[2];
    const length = Math.sqrt(dx * dx + dy * dy + dz * dz);

    // 型枠面積 = (幅×2 + 高さ×2) × 長さ
    return (beam.width * 2 + beam.height * 2) * length;
}

/**
 * 壁の型枠面積を計算
 * @param wall 壁オブジェクト
 * @returns 型枠面積 (m²)
 */
export function calculateWallFormworkArea(wall: Wall3D): number {
    // ポリゴンの周長を計算
    let perimeter = 0;
    for (let i = 0; i < wall.vertices.length; i++) {
        const current = wall.vertices[i];
        const next = wall.vertices[(i + 1) % wall.vertices.length];
        const dx = next[0] - current[0];
        const dy = next[1] - current[1];
        const dz = next[2] - current[2];
        perimeter += Math.sqrt(dx * dx + dy * dy + dz * dz);
    }

    // 型枠面積 = 周長 × 高さ
    return perimeter * wall.height;
}

/**
 * スラブの型枠面積を計算
 * @param slab スラブオブジェクト
 * @returns 型枠面積 (m²)
 */
export function calculateSlabFormworkArea(slab: Slab3D): number {
    // Shoelace公式でポリゴンの面積を計算
    let area = 0;
    for (let i = 0; i < slab.vertices.length; i++) {
        const current = slab.vertices[i];
        const next = slab.vertices[(i + 1) % slab.vertices.length];
        area += current[0] * next[1] - next[0] * current[1];
    }

    return Math.abs(area) / 2;
}

/**
 * 3Dオブジェクトの型枠面積を計算
 * @param object3D 3Dオブジェクト
 * @returns 型枠面積 (m²)
 */
export function calculateFormworkArea(object3D: Object3D): number {
    switch (object3D.type) {
        case 'column':
            return calculateColumnFormworkArea(object3D);
        case 'beam':
            return calculateBeamFormworkArea(object3D);
        case 'wall':
            return calculateWallFormworkArea(object3D);
        case 'slab':
            return calculateSlabFormworkArea(object3D);
        default:
            return 0;
    }
}
