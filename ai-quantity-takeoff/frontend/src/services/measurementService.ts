/**
 * 📏 Measurement Service
 * 
 * 幾何計算ロジックのコレクション
 * FabricCanvasから分離
 */

/**
 * Calculate rectangle area in m²
 * @param width - Width in pixels
 * @param height - Height in pixels
 * @param scale - Scale factor (1px = scale mm)
 * @returns Area in m²
 */
export const calculateRectangleArea = (width: number, height: number, scale: number): number => {
    // Convert px to mm, then to m²
    const widthMm = width * scale;
    const heightMm = height * scale;
    const areaM2 = (widthMm * heightMm) / 1000000; // mm² to m²
    return Math.round(areaM2 * 100) / 100; // Round to 2 decimal places
};

/**
 * Calculate polygon area using Shoelace formula
 * @param points - Array of {x, y} points
 * @param scale - Scale factor (1px = scale mm)
 * @returns Area in m²
 */
export const calculatePolygonArea = (points: { x: number, y: number }[], scale: number): number => {
    if (points.length < 3) return 0;

    // Shoelace formula
    let area = 0;
    for (let i = 0; i < points.length; i++) {
        const j = (i + 1) % points.length;
        area += points[i].x * points[j].y;
        area -= points[j].x * points[i].y;
    }
    area = Math.abs(area) / 2;

    // Convert px² to mm² to m²
    const areaMm2 = area * scale * scale;
    const areaM2 = areaMm2 / 1000000;
    return Math.round(areaM2 * 100) / 100; // Round to 2 decimal places
};

/**
 * Get shape measurements
 * @param obj - Fabric object
 * @param scale - Scale factor
 * @returns Object with area and type
 */
export const getShapeMeasurements = (obj: any, scale: number): { area: number; type: 'rectangle' | 'polygon' | null } => {
    if (!obj) return { area: 0, type: null };

    if (obj.type === 'rect') {
        const width = obj.width * (obj.scaleX || 1);
        const height = obj.height * (obj.scaleY || 1);
        return {
            area: calculateRectangleArea(width, height, scale),
            type: 'rectangle'
        };
    } else if (obj.type === 'polygon') {
        const points = obj.points as { x: number, y: number }[];
        return {
            area: calculatePolygonArea(points, scale),
            type: 'polygon'
        };
    }

    return { area: 0, type: null };
};
