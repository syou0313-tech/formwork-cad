/**
 * 幾何演算ユーティリティ
 * 
 * BBox（バウンディングボックス）先行フィルタリングによる
 * 高速な干渉チェックを提供します。
 */

import { FabricObject } from 'fabric';

/**
 * バウンディングボックス
 */
export interface BoundingBox {
    minX: number;
    minY: number;
    maxX: number;
    maxY: number;
}

/**
 * Fabric.jsオブジェクトのバウンディングボックスを取得
 * 
 * @param obj Fabric.jsオブジェクト
 * @returns バウンディングボックス
 */
export function getBoundingBox(obj: FabricObject): BoundingBox {
    const coords = obj.aCoords;

    if (!coords) {
        // aCoordsが未初期化の場合、getBoundingRect()を使用
        const rect = obj.getBoundingRect();
        return {
            minX: rect.left,
            minY: rect.top,
            maxX: rect.left + rect.width,
            maxY: rect.top + rect.height,
        };
    }

    return {
        minX: Math.min(coords.tl.x, coords.tr.x, coords.bl.x, coords.br.x),
        minY: Math.min(coords.tl.y, coords.tr.y, coords.bl.y, coords.br.y),
        maxX: Math.max(coords.tl.x, coords.tr.x, coords.bl.x, coords.br.x),
        maxY: Math.max(coords.tl.y, coords.tr.y, coords.bl.y, coords.br.y),
    };
}

/**
 * 2つのバウンディングボックスが交差しているか判定
 * 
 * @param bbox1 バウンディングボックス1
 * @param bbox2 バウンディングボックス2
 * @returns 交差している場合true
 */
export function bboxIntersects(bbox1: BoundingBox, bbox2: BoundingBox): boolean {
    return !(
        bbox1.maxX < bbox2.minX ||
        bbox1.minX > bbox2.maxX ||
        bbox1.maxY < bbox2.minY ||
        bbox1.minY > bbox2.maxY
    );
}

/**
 * 対象オブジェクトと交差する可能性のあるオブジェクトを検索
 * 
 * BBox先行フィルタリングにより、実際の幾何演算を行う前に
 * 候補を絞り込むことで、パフォーマンスを大幅に向上させます。
 * 
 * @param targetObject 対象オブジェクト
 * @param allObjects 全オブジェクト
 * @returns 交差する可能性のあるオブジェクトのリスト
 */
export function findIntersectingObjects(
    targetObject: FabricObject,
    allObjects: FabricObject[]
): FabricObject[] {
    const targetBBox = getBoundingBox(targetObject);

    return allObjects.filter(obj => {
        // 自分自身は除外
        if (obj === targetObject) return false;

        const objBBox = getBoundingBox(obj);
        return bboxIntersects(targetBBox, objBBox);
    });
}

/**
 * バウンディングボックスの面積を計算
 * 
 * @param bbox バウンディングボックス
 * @returns 面積
 */
export function bboxArea(bbox: BoundingBox): number {
    return (bbox.maxX - bbox.minX) * (bbox.maxY - bbox.minY);
}

/**
 * 2つのバウンディングボックスの交差領域を計算
 * 
 * @param bbox1 バウンディングボックス1
 * @param bbox2 バウンディングボックス2
 * @returns 交差領域のバウンディングボックス（交差しない場合null）
 */
export function bboxIntersection(
    bbox1: BoundingBox,
    bbox2: BoundingBox
): BoundingBox | null {
    if (!bboxIntersects(bbox1, bbox2)) {
        return null;
    }

    return {
        minX: Math.max(bbox1.minX, bbox2.minX),
        minY: Math.max(bbox1.minY, bbox2.minY),
        maxX: Math.min(bbox1.maxX, bbox2.maxX),
        maxY: Math.min(bbox1.maxY, bbox2.maxY),
    };
}
