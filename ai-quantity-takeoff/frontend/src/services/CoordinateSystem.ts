import { Vector3, Vector2 } from 'three';

/**
 * CoordinateSystem Configuration Interface
 * Defines how the World (3D) maps to the Screen/Canvas (2D).
 */
export interface CoordinateConfig {
    /** Scale factor: How many pixels represent 1 meter. Default: 100 */
    pixelsPerMeter: number;

    /** Global offset in pixels applied to the origin (0,0,0) */
    originOffset: Vector2;

    /** 
     * If true, the Screen Y axis increases UPWARDS (Cartesian). 
     * If false (default for HTML Canvas/Fabric), Screen Y increases DOWNWARDS.
     * This affects how World Z is mapped to Screen Y.
     */
    screenYAxisUp: boolean;
}

/**
 * CoordinateSystem (Singleton)
 * 
 * The Single Source of Truth for all coordinate transformations in the application.
 * Replaces ad-hoc `* 50` or `* 100` calculations scattered across components.
 * 
 * Standard Mapping (unless configured otherwise):
 * - World X (East)  --> Screen X (Right)
 * - World Z (South) --> Screen Y (Down)
 * - World Y (Height) --> Ignored in 2D projection (handled separately)
 */
class CoordinateSystem {
    private static instance: CoordinateSystem;
    private config: CoordinateConfig;

    private constructor() {
        // Default Configuration
        // Aligning with the observed logic in FabricCanvas.tsx (Line 518: 1m = 100px)
        this.config = {
            pixelsPerMeter: 100,
            originOffset: new Vector2(0, 0),
            screenYAxisUp: false
        };
    }

    public static getInstance(): CoordinateSystem {
        if (!CoordinateSystem.instance) {
            CoordinateSystem.instance = new CoordinateSystem();
        }
        return CoordinateSystem.instance;
    }

    /**
     * Update the global coordinate configuration.
     * Should be called when Zoom/Pan changes in the implementation.
     */
    public setConfig(config: Partial<CoordinateConfig>) {
        this.config = { ...this.config, ...config };
    }

    public getConfig(): CoordinateConfig {
        return { ...this.config };
    }

    /**
     * Convert World 3D Coordinate (Meters) to Screen 2D Coordinate (Pixels)
     * @param worldPos 3D Position in meters (Three.js standard: Y-up)
     * @returns 2D Position in pixels (Fabric.js standard)
     */
    public worldToScreen(worldPos: Vector3): Vector2 {
        const { pixelsPerMeter, originOffset, screenYAxisUp } = this.config;

        // X Transformation: Direct scaling + Offset
        const screenX = worldPos.x * pixelsPerMeter + originOffset.x;

        // Y Transformation: Mapping World Z to Screen Y
        // If screen Y is down (false), World Z (South) maps directly to Screen Y
        let screenY = worldPos.z * pixelsPerMeter;

        if (screenYAxisUp) {
            screenY = -screenY; // Invert if screen Y is up
        }

        screenY += originOffset.y;

        return new Vector2(screenX, screenY);
    }

    /**
     * Convert Screen 2D Coordinate (Pixels) to World 3D Coordinate (Meters)
     * @param screenPos 2D Position in pixels
     * @param floorHeight World Y coordinate (Height) to assign to the result. Default 0.
     * @returns 3D Position in meters
     */
    public screenToWorld(screenPos: Vector2, floorHeight: number = 0): Vector3 {
        const { pixelsPerMeter, originOffset, screenYAxisUp } = this.config;

        // X Transformation
        const worldX = (screenPos.x - originOffset.x) / pixelsPerMeter;

        // Z Transformation
        let worldZ = (screenPos.y - originOffset.y);

        if (screenYAxisUp) {
            worldZ = -worldZ;
        }

        worldZ = worldZ / pixelsPerMeter;

        return new Vector3(worldX, floorHeight, worldZ);
    }

    /**
     * Get the scalar length in pixels for a given physical length in meters.
     */
    public metersToPixels(meters: number): number {
        return meters * this.config.pixelsPerMeter;
    }

    /**
     * Get the physical length in meters for a given scalar length in pixels.
     */
    public pixelsToMeters(pixels: number): number {
        return pixels / this.config.pixelsPerMeter;
    }
}

export const coordinateSystem = CoordinateSystem.getInstance();
