/**
 * Snap Engine
 * 図形の頂点・端点へのスナップ機能
 */

import { Canvas, FabricObject, Point, Polygon, Rect, Line, util } from 'fabric';

export interface SnapResult {
    point: Point;
    type: 'vertex' | 'endpoint' | 'midpoint' | 'intersection';
    distance: number;
}

/**
 * 線分と点の距離を計算
 */
const getDistToSegment = (p: Point, v: Point, w: Point): number => {
    const l2 = v.distanceFrom(w) ** 2;
    if (l2 === 0) return p.distanceFrom(v);
    let t = ((p.x - v.x) * (w.x - v.x) + (p.y - v.y) * (w.y - v.y)) / l2;
    t = Math.max(0, Math.min(1, t));
    const projection = new Point(v.x + t * (w.x - v.x), v.y + t * (w.y - v.y));
    return p.distanceFrom(projection);
};

/**
 * 2つの線分の交点を計算
 */
const getIntersection = (p1: Point, p2: Point, p3: Point, p4: Point): Point | null => {
    const d = (p2.x - p1.x) * (p4.y - p3.y) - (p2.y - p1.y) * (p4.x - p3.x);
    if (d === 0) return null; // Parallel

    const u = ((p3.x - p1.x) * (p4.y - p3.y) - (p3.y - p1.y) * (p4.x - p3.x)) / d;
    const v = ((p3.x - p1.x) * (p2.y - p1.y) - (p3.y - p1.y) * (p2.x - p1.x)) / d;

    if (u < 0 || u > 1 || v < 0 || v > 1) return null;

    return new Point(
        p1.x + u * (p2.x - p1.x),
        p1.y + u * (p2.y - p1.y)
    );
};
export const findNearestVertex = (
    pointer: Point,
    objects: FabricObject[],
    zoom: number
): SnapResult | null => {
    const aperture = 10 / zoom; // 画面上で10px相当の範囲
    let nearestSnap: SnapResult | null = null;
    let minDist = Infinity;

    objects.forEach(obj => {
        // ポリゴンの場合
        if (obj instanceof Polygon && (obj as any).points) {
            const matrix = obj.calcTransformMatrix();
            const points = (obj as any).points || [];

            points.forEach((p: any) => {
                // ローカル座標 → ワールド座標変換
                const localPoint = new Point(p.x, p.y);
                const worldP = util.transformPoint(localPoint, matrix);
                const dist = pointer.distanceFrom(worldP);

                if (dist < aperture && dist < minDist) {
                    minDist = dist;
                    nearestSnap = {
                        point: worldP,
                        type: 'vertex',
                        distance: dist,
                    };
                }
            });
        }

        // 矩形の場合
        if (obj instanceof Rect) {
            const matrix = obj.calcTransformMatrix();
            const width = (obj.width || 0) * (obj.scaleX || 1);
            const height = (obj.height || 0) * (obj.scaleY || 1);

            // 4つの角
            const corners = [
                new Point(0, 0),
                new Point(width, 0),
                new Point(width, height),
                new Point(0, height),
            ];

            corners.forEach(corner => {
                const worldP = util.transformPoint(corner, matrix);
                const dist = pointer.distanceFrom(worldP);

                if (dist < aperture && dist < minDist) {
                    minDist = dist;
                    nearestSnap = {
                        point: worldP,
                        type: 'vertex',
                        distance: dist,
                    };
                }
            });
        }

        // 線分の場合
        if (obj instanceof Line) {
            const matrix = obj.calcTransformMatrix();
            const x1 = (obj as any).x1 || 0;
            const y1 = (obj as any).y1 || 0;
            const x2 = (obj as any).x2 || 0;
            const y2 = (obj as any).y2 || 0;

            const endpoints = [
                new Point(x1, y1),
                new Point(x2, y2),
            ];

            endpoints.forEach(ep => {
                const worldP = util.transformPoint(ep, matrix);
                const dist = pointer.distanceFrom(worldP);

                if (dist < aperture && dist < minDist) {
                    minDist = dist;
                    nearestSnap = {
                        point: worldP,
                        type: 'endpoint',
                        distance: dist,
                    };
                }
            });
        }
    });

    // Check Intersections among nearby segments
    const candidateSegments: { p1: Point, p2: Point }[] = [];

    // 1. Collect all segments near pointer
    objects.forEach(obj => {
        let matrix = obj.calcTransformMatrix();
        let points: Point[] = [];

        if (obj instanceof Polygon && (obj as any).points) {
            const polyPoints = (obj as any).points || [];
            points = polyPoints.map((p: any) => util.transformPoint(new Point(p.x, p.y), matrix));
            // Close loop
            if (points.length > 2) points.push(points[0]);
        } else if (obj instanceof Rect) {
            const w = (obj.width || 0) * (obj.scaleX || 1);
            const h = (obj.height || 0) * (obj.scaleY || 1);
            points = [
                new Point(0, 0), new Point(w, 0), new Point(w, h), new Point(0, h), new Point(0, 0)
            ].map(p => util.transformPoint(p, matrix));
        } else if (obj instanceof Line) {
            const x1 = (obj as any).x1 || 0;
            const y1 = (obj as any).y1 || 0;
            const x2 = (obj as any).x2 || 0;
            const y2 = (obj as any).y2 || 0;
            points = [new Point(x1, y1), new Point(x2, y2)].map(p => util.transformPoint(p, matrix));
        }

        for (let i = 0; i < points.length - 1; i++) {
            const p1 = points[i];
            const p2 = points[i + 1];
            if (getDistToSegment(pointer, p1, p2) < aperture) {
                candidateSegments.push({ p1, p2 });
            }
        }
    });

    // 2. Check intersections between candidates
    for (let i = 0; i < candidateSegments.length; i++) {
        for (let j = i + 1; j < candidateSegments.length; j++) {
            const seg1 = candidateSegments[i];
            const seg2 = candidateSegments[j];
            const intersection = getIntersection(seg1.p1, seg1.p2, seg2.p1, seg2.p2);

            if (intersection) {
                const dist = pointer.distanceFrom(intersection);
                if (dist < aperture && dist < minDist) {
                    minDist = dist;
                    nearestSnap = {
                        point: intersection,
                        type: 'intersection',
                        distance: dist
                    };
                }
            }
        }
    }

    return nearestSnap;
};

/**
 * スナップマーカーを描画
 */
export const drawSnapMarker = (ctx: CanvasRenderingContext2D, point: Point, zoom: number) => {
    ctx.save();
    ctx.strokeStyle = 'red';
    ctx.lineWidth = 2 / zoom;
    const size = 5 / zoom;

    ctx.strokeRect(point.x - size, point.y - size, size * 2, size * 2);
    ctx.restore();
};
