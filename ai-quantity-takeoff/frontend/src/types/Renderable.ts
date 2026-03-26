/**
 * Renderable Item Interface
 * Purely presentational data structure for ThreeCanvas.
 * Decouples rendering from business logic.
 */

export type RenderableType = 'column' | 'beam' | 'wall' | 'slab' | 'stair' | 'opening' | 'other';

export interface RenderableItem {
    id: string;
    type: RenderableType;

    // Transform
    position: [number, number, number];
    rotation: [number, number, number];

    // Appearance
    color: string;
    opacity: number;
    selected: boolean;

    // Geometry Definition
    geometry: {
        type: 'box' | 'extrude' | 'custom';
        // Box args: [width, height, depth]
        // Extrude args: Not used directly, use shapeVertices
        dimensions?: [number, number, number];

        // Extrusion Data (for Wall, Slab, Stair)
        shapeVertices?: [number, number][]; // 2D points (X, Z usually)
        holes?: [number, number][][];      // 2D holes
        extrusionDepth?: number;           // Height/Thickness
    };

    // Metadata for interaction (Popup)
    metadata: {
        code: string;
        typeLabel: string;
        dimensions?: {
            width?: number;
            depth?: number;
            height?: number;
            thickness?: number;
            length?: number;
        };
        rebar?: any;
        raw: any; // Fallback to raw object if needed
    };
}
