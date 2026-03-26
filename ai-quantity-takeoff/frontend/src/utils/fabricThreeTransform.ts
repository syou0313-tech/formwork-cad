/**
 * Fabric.js ↔ Three.js 座標変換ユーティリティ
 * 2D Canvas（Fabric.js）と3D Scene（Three.js）の座標系を相互変換
 */

import { Vector3 } from 'three';

export interface Fabric2DPoint {
    x: number;
    y: number;
}

export interface Three3DPoint {
    x: number;
    y: number;
    z: number;
}

export interface CanvasOffset {
    x: number;
    y: number;
}

/**
 * Fabric.js → Three.js 座標変換
 * Fabric.js: 左上原点、Y軸下方向
 * Three.js: 中心原点、Z軸奥行き方向（床面 = XZ平面）
 */
export function fabricToThree(
    fabricPoint: Fabric2DPoint,
    canvasOffset: CanvasOffset,
    yPosition: number = 0
): Three3DPoint {
    const x = fabricPoint.x - canvasOffset.x;
    const z = -(fabricPoint.y - canvasOffset.y);  // Y軸反転
    return { x, y: yPosition, z };
}

/**
 * Three.js → Fabric.js 座標変換
 */
export function threeToFabric(
    threePoint: Three3DPoint,
    canvasOffset: CanvasOffset
): Fabric2DPoint {
    const x = threePoint.x + canvasOffset.x;
    const y = -threePoint.z + canvasOffset.y;  // Z軸反転
    return { x, y };
}

/**
 * Fabric.jsのズーム倍率を取得
 */
export function getFabricZoom(viewportTransform: number[]): number {
    return viewportTransform[0];  // scaleX
}

/**
 * Fabric.jsのパン移動量を取得（ワールド座標系）
 */
export function getFabricPan(
    viewportTransform: number[],
    zoom: number
): CanvasOffset {
    return {
        x: -viewportTransform[4] / zoom,  // transX
        y: viewportTransform[5] / zoom    // transY（Y軸反転）
    };
}

/**
 * マウス座標を正規化デバイス座標（NDC）に変換
 */
export function mouseToNDC(
    mouseX: number,
    mouseY: number,
    canvasWidth: number,
    canvasHeight: number
): { x: number; y: number } {
    const x = (mouseX / canvasWidth) * 2 - 1;
    const y = -(mouseY / canvasHeight) * 2 + 1;  // Y軸反転
    return { x, y };
}

/**
 * キャンバスの中心オフセットを計算
 */
export function getCanvasOffset(
    canvasWidth: number,
    canvasHeight: number
): CanvasOffset {
    return {
        x: canvasWidth / 2,
        y: canvasHeight / 2
    };
}

/**
 * ポリゴン頂点配列を変換（Fabric.js → Three.js）
 */
export function fabricPolygonToThree(
    fabricPoints: Fabric2DPoint[],
    canvasOffset: CanvasOffset,
    yPosition: number = 0
): Vector3[] {
    return fabricPoints.map(point => {
        const { x, y, z } = fabricToThree(point, canvasOffset, yPosition);
        return new Vector3(x, y, z);
    });
}

/**
 * ポリゴン頂点配列を変換（Three.js → Fabric.js）
 */
export function threePolygonToFabric(
    threePoints: Vector3[],
    canvasOffset: CanvasOffset
): Fabric2DPoint[] {
    return threePoints.map(point =>
        threeToFabric({ x: point.x, y: point.y, z: point.z }, canvasOffset)
    );
}
