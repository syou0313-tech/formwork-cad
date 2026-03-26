
import { Object as FabricObject, Rect, Polygon, Point, util } from 'fabric';
import { Vector3, Vector2 } from 'three';
import { coordinateSystem } from './CoordinateSystem';

// Type definitions to match Backend Expectations
interface GeoJSONPoint {
    type: 'Point';
    coordinates: [number, number, number]; // x, y, z
}

interface GeoJSONPolygon {
    type: 'Polygon';
    coordinates: number[][][]; // [ [x, y], [x, y], ... ]
}

export interface SpatialUpdatePayload {
    geometry?: GeoJSONPoint | GeoJSONPolygon;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
}

export class GeometryTransformer {
    /**
     * Convert a modified Fabric Object back to Spatial DB format (GeoJSON + Props)
     * @param fabricObject The modified Fabric.js object
     * @param originalType The type of the spatial element
     * @param baseHeight The floor height (Z in DB, Y in 3D) of the element. Default 0.
     * @returns Payload to send to API
     */
    public static fabricToSpatialPayload(
        fabricObject: FabricObject,
        originalType: 'column' | 'beam' | 'wall' | 'slab',
        baseHeight: number = 0
    ): SpatialUpdatePayload {
        const payload: SpatialUpdatePayload = {};
        const center = fabricObject.getCenterPoint();

        // 1. Calculate World Position (Metric)
        // Screen (Pixels) -> World (Meters)
        const worldPos = coordinateSystem.screenToWorld(new Vector2(center.x, center.y), baseHeight);

        // 2. Handle specific types
        if (originalType === 'column') {
            // Column: POINTZ geometry + Width/Depth properties
            // Fabric Rect Props: width, height (which is depth in 3D), scaleX, scaleY

            const scaledWidth = fabricObject.width * fabricObject.scaleX;
            const scaledDepth = fabricObject.height * fabricObject.scaleY; // Fabric height = 3D Depth

            // Convert Dimensions: Pixels -> Meters -> Millimeters
            const widthM = coordinateSystem.pixelsToMeters(scaledWidth);
            const depthM = coordinateSystem.pixelsToMeters(scaledDepth);

            payload.width_mm = Math.round(widthM * 1000);
            payload.depth_mm = Math.round(depthM * 1000);

            // Geometry: POINTZ (X, Y, Z)
            // Usage: GeoJSON X = World X, GeoJSON Y = World Z
            payload.geometry = {
                type: 'Point',
                coordinates: [worldPos.x, worldPos.z, baseHeight]
            };

        } else if (originalType === 'wall' || originalType === 'beam' || originalType === 'slab') {
            // Polygon Types: Update GEOMETRY directly

            // We need the Vertices in World Coordinates
            let points: Point[] = [];

            if (fabricObject instanceof Polygon) {
                // Fabric Polygon stores points relative to center.
                // We need absolute coordinates considering rotation/scale/translation.
                const matrix = fabricObject.calcTransformMatrix();
                const rawPoints = (fabricObject as Polygon).points || [];

                points = rawPoints.map(p => {
                    // Create Point instance and transform
                    const pointObj = new Point(p.x, p.y);
                    return util.transformPoint(pointObj, matrix);
                });

            } else if (fabricObject.type === 'rect' || fabricObject instanceof Rect) {
                // Wall might be a Rect in Fabric if it's simple
                // Get 4 corners from aCoords
                const aCoords = fabricObject.aCoords;
                if (aCoords) {
                    points = [aCoords.tl, aCoords.tr, aCoords.br, aCoords.bl];
                }
            } else {
                console.warn('GeometryTransformer: Unsupported shape for Polygon conversion', fabricObject.type);
            }

            if (points.length > 0) {
                // Convert Canvas Points -> World Points (Meters)
                const worldPoints = points.map(p => {
                    const wp = coordinateSystem.screenToWorld(new Vector2(p.x, p.y), baseHeight);
                    // Map to GeoJSON: [X, Y] = [WorldX, WorldZ]
                    return [wp.x, wp.z];
                });

                // Close the loop for GeoJSON Polygon
                if (worldPoints.length > 0) {
                    // Check if last point equals first point
                    const first = worldPoints[0];
                    const last = worldPoints[worldPoints.length - 1];
                    const dist = Math.hypot(first[0] - last[0], first[1] - last[1]);

                    if (dist > 0.001) { // float tolerance
                        worldPoints.push(worldPoints[0]);
                    }
                }

                payload.geometry = {
                    type: 'Polygon',
                    coordinates: [worldPoints] // Outer ring
                };
            }

            // For Walls/Beams, we DO NOT update width_mm/depth_mm from Canvas for now to preserve properties.
            // (e.g. Wall Thickness)
        }

        return payload;
    }
}
