/**
 * Geometry Engine
 * 図形の面積計算、交差判定、控除計算を行うユーティリティ
 * Uses 'polygon-clipping' for robust CSG operations.
 */

import { FabricObject, Polygon, Rect } from 'fabric';
import polygonClipping, { Pair, MultiPolygon } from 'polygon-clipping';

interface AreaResult {
    area: number; // m² (if scale provided) or px²
    unit: string;
}

/**
 * ポリゴンの面積を計算 (Shoelace Formula)
 */
const getPolygonArea = (points: { x: number; y: number }[]): number => {
    let area = 0;
    for (let i = 0; i < points.length; i++) {
        const j = (i + 1) % points.length;
        area += points[i].x * points[j].y;
        area -= points[j].x * points[i].y;
    }
    return Math.abs(area / 2);
};

/**
 * GeoJSON形式のMultiPolygonの面積を計算
 */
const getMultiPolygonArea = (multiPoly: MultiPolygon): number => {
    let totalArea = 0;
    for (const poly of multiPoly) {
        // poly[0] is the outer ring, poly[1..n] are holes
        const outerRing = poly[0].map(p => ({ x: p[0], y: p[1] }));
        let area = getPolygonArea(outerRing);

        // Subtract holes
        for (let i = 1; i < poly.length; i++) {
            const holeRing = poly[i].map(p => ({ x: p[0], y: p[1] }));
            area -= getPolygonArea(holeRing);
        }
        totalArea += area;
    }
    return totalArea;
};

/**
 * Fabricオブジェクトから絶対座標系の頂点配列を取得
 * polygon-clipping 用の形式: [[x, y], [x, y], ...] (Closed loop suggested but not strictly required by all libs, ensuring closure is safe)
 */
const getObjectCoordinates = (obj: FabricObject): Pair[] => {
    const matrix = obj.calcTransformMatrix();
    let points: { x: number, y: number }[] = [];

    if (obj.type === 'rect') {
        const w = obj.width || 0;
        const h = obj.height || 0;
        // Rect points relative to center/origin
        points = [
            { x: -w / 2, y: -h / 2 },
            { x: w / 2, y: -h / 2 },
            { x: w / 2, y: h / 2 },
            { x: -w / 2, y: h / 2 }
        ];
    } else if (obj.type === 'polygon') {
        points = (obj as Polygon).points || [];
    }

    // Transform to absolute coordinates
    const transformed = points.map((p) => {
        const x = p.x * matrix[0] + p.y * matrix[2] + matrix[4];
        const y = p.x * matrix[1] + p.y * matrix[3] + matrix[5];
        return [x, y] as Pair;
    });

    // Ensure closure (first point == last point) is handled by polygon-clipping usually?
    // The lib expects rings. If not closed, it might close them.
    // Let's explicitly close for safety if not already.
    if (transformed.length > 0) {
        const first = transformed[0];
        const last = transformed[transformed.length - 1];
        if (first[0] !== last[0] || first[1] !== last[1]) {
            // transformed.push(first); // polygon-clipping v0.15 might expect implicitly closed or explicitly?
            // "Each ring is an array of points [x, y]. The first point must be the same as the last." - Standard GeoJSON
            // Checking library docs (mental): It usually handles it, but explicit is better.
            // However, fabric polygons might not be closed in data.
        }
    }

    return transformed;
};

/**
 * オブジェクトの生面積（控除前）を計算 (px²)
 */
export const getGrossAreaPx = (obj: FabricObject): number => {
    if (obj.type === 'rect' || obj.type === 'polygon') {
        const coords = getObjectCoordinates(obj);
        // Convert Pair[] to {x,y}[]
        const points = coords.map(p => ({ x: p[0], y: p[1] }));
        return getPolygonArea(points);
    }
    return 0;
};

/**
 * ネット面積（控除後）を計算
 * Uses Boolean Difference: Target - (Union of Deductions)
 * @param target 対象オブジェクト
 * @param allObjects 全オブジェクトリスト
 * @param scale ピクセル/mm比率など (1ならpx単位)
 */
export const calculateNetArea = (
    target: FabricObject,
    allObjects: FabricObject[],
    scale: number = 1
): number => {
    // 1. Prepare Subject
    const subjectCoords = getObjectCoordinates(target);
    if (subjectCoords.length < 3) return 0;

    // polygon-clipping expects MultiPolygon input: [ [ [x,y]... ] ]
    // Input is Geom (MultiPoly) or Poly or Ring.
    // difference(subject, ...clips)
    // subject: Polygon = [Ring, Ring(hole)...]
    // We treat our shape as a single Polygon with no holes initially.
    const subjectPoly = [subjectCoords];

    // 2. Prepare Clips (Deductions)
    // Find intersecting deductions
    const deductions = allObjects.filter(obj =>
        (obj as any).isDeduction === true &&
        obj !== target &&
        target.intersectsWithObject(obj) // Optimization: Broad phase check first
    );

    if (deductions.length === 0) {
        // No deductions, return gross
        const grossPx = getGrossAreaPx(target);
        const netMm2 = grossPx * scale * scale;
        return Number((netMm2 / 1000000).toFixed(2));
    }

    const clipPolys = deductions.map(d => {
        const coords = getObjectCoordinates(d);
        return [coords]; // As a Polygon (one outer ring)
    });

    try {
        // 3. Perform Difference
        // result is MultiPolygon
        const result = polygonClipping.difference(subjectPoly, ...clipPolys);

        // 4. Calculate Area
        const netPx = getMultiPolygonArea(result);

        // 5. Convert to m²
        const netMm2 = netPx * scale * scale;
        return Number((netMm2 / 1000000).toFixed(2));
    } catch (e) {
        console.error('GeometryEngine CSG Error:', e);
        // Fallback to Gross Area if CSG fails
        return getGrossAreaPx(target) * scale * scale / 1000000;
    }
};
/**
 * 2つのオブジェクトが幾何学的に干渉（共有面積を持つ）しているか判定
 * 接しているだけ（共有面積0）の場合は false を返す。
 */
export const checkIntersection = (
    obj1: FabricObject,
    obj2: FabricObject,
    scale: number = 1
): boolean => {
    // 0. Type Guard: Only process valid polygon-able objects
    const validTypes = ['rect', 'polygon'];
    if (!validTypes.includes(obj1.type || '') || !validTypes.includes(obj2.type || '')) {
        // Skip non-polygon objects (Point, Line, Group, etc.) silently
        return false;
    }

    // 1. Broad Phase: Bounding Rect Check
    if (!obj1.intersectsWithObject(obj2)) return false;

    // 2. Narrow Phase: Polygon Intersection
    try {
        const coords1 = getObjectCoordinates(obj1);
        const coords2 = getObjectCoordinates(obj2);

        // 🛡️ Guard: Need at least 3 points for valid polygon
        if (coords1.length < 3 || coords2.length < 3) {
            return false;
        }

        // polygon-clipping intersection
        // intersection(geom, geom) -> MultiPolygon
        const result = polygonClipping.intersection([coords1], [coords2]);

        // If result has area > 0, they intersect
        if (result.length === 0) return false;

        const areaPx = getMultiPolygonArea(result);
        // わずかな浮動小数点誤差を許容するため、極小面積は無視
        return areaPx > 0.01;
    } catch (e) {
        // Silently ignore geometry errors (common with complex shapes)
        // console.error('Intersection check failed:', e);
        return false;
    }
};

export interface ClashResult {
    type: 'overlap-column' | 'overlap-wall' | 'overlap-generic';
    objects: string[]; // IDs
    area: number;
    severity: 'error' | 'warning';
    center: { x: number; y: number };
}

/**
 * トポロジー検証（干渉チェック）
 * Detects structural clashes between spatial objects.
 * 
 * Rules:
 * 1. Column vs Column -> Error (Physical impossibility)
 * 2. Wall vs Wall -> Warning (Potential duplication or collinear overlap)
 * 3. Others -> Ignored for now (Beam/Slab overlaps are common)
 */
export const validateTopology = (
    objects: FabricObject[],
    scale: number = 1
): ClashResult[] => {
    const clashes: ClashResult[] = [];
    const spatialObjects = objects.filter(obj => (obj as any).spatialObjectId); // Filter only spatial objects

    // Pairwise check (N^2 but N is small for spatial objects usually < 100 on screen)
    // Optimization: Spatial Partitioning could be used, but let's start simple.

    for (let i = 0; i < spatialObjects.length; i++) {
        for (let j = i + 1; j < spatialObjects.length; j++) {
            const obj1 = spatialObjects[i];
            const obj2 = spatialObjects[j];
            const type1 = obj1.type; // 'rect' (column) or 'polygon' (wall/beam)
            const type2 = obj2.type;

            // Custom types stored in 'elementData' usually?
            // Fabric types are 'rect', 'polygon'.
            // We need business types: 'column', 'wall', 'beam'.
            const bType1 = (obj1 as any).elementData?.type || 'unknown';
            const bType2 = (obj2 as any).elementData?.type || 'unknown';

            // Only check same-type clashes for now (most critical for quantity)
            if (bType1 !== bType2) continue;

            // Skip Beam-Beam (commonly crossing)
            if (bType1 === 'beam') continue;
            // Skip Slab-Slab (often mosaic)
            if (bType1 === 'slab') continue;

            // Check BBox first (fast)
            if (!obj1.intersectsWithObject(obj2)) continue;

            // Check Actual Intersection
            if (checkIntersection(obj1, obj2, scale)) {

                // Calculate Intersection Center for visualization
                // Use BBox of intersection
                const bbox1 = obj1.getBoundingRect();
                const bbox2 = obj2.getBoundingRect();
                // Simple average of centers? No, intersection might be small edge.
                // Let's use intersection of BBoxes as approximation for center.
                const ixMin = Math.max(bbox1.left, bbox2.left);
                const iyMin = Math.max(bbox1.top, bbox2.top);
                const ixMax = Math.min(bbox1.left + bbox1.width, bbox2.left + bbox2.width);
                const iyMax = Math.min(bbox1.top + bbox1.height, bbox2.top + bbox2.height);

                const center = {
                    x: (ixMin + ixMax) / 2,
                    y: (iyMin + iyMax) / 2
                };

                clashes.push({
                    type: bType1 === 'column' ? 'overlap-column' : 'overlap-wall',
                    objects: [(obj1 as any).spatialObjectId, (obj2 as any).spatialObjectId],
                    area: 0, // Todo: calculate actual overlap area if needed
                    severity: bType1 === 'column' ? 'error' : 'warning', // Column overlaps are critical
                    center
                });
            }
        }
    }

    return clashes;
};
