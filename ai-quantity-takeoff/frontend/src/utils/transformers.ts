import { RenderableItem, RenderableType } from '@/types/Renderable';
import { Object3D, FinishType } from '@/types/3d';
import * as THREE from 'three';

// Color Definitions
const COLORS = {
    column: { default: '#ef4444', confirmed: '#22c55e' },
    beam: { default: '#eab308' },
    wall: { default: '#3b82f6' },
    slab: { default: '#9ca3af' },
    stair: { default: '#a855f7' },
    opening: { default: '#f97316', deductible: '#dc2626' }  // Orange for openings, Red for deductible
};

/**
 * Determines the color of an object based on its type, status, and finish settings.
 */
export const getMemberColor = (
    type: string,
    layer: string | undefined,
    finishType: FinishType = 'standard',
    isSelected: boolean
): string => {
    if (isSelected) return '#ffffff';

    // Finish Type Logic
    if (finishType === 'exposed') {
        switch (type) {
            case 'column': return '#9ca3af'; // Gray-400
            case 'beam': return '#d1d5db';   // Gray-300
            case 'wall': return '#e5e7eb';   // Gray-200
            case 'slab': return '#f3f4f6';   // Gray-100
            default: return '#9ca3af';
        }
    } else if (finishType === 'coated') {
        switch (type) {
            case 'column': return '#d97706'; // Amber-600
            case 'beam': return '#eab308';   // Yellow-500
            case 'wall': return '#fcd34d';   // Amber-300
            case 'slab': return '#fef3c7';   // Amber-100
            default: return '#d97706';
        }
    }

    // Standard Logic
    if (type === 'column') {
        return layer === 'L2_CONFIRMED' ? COLORS.column.confirmed : COLORS.column.default;
    }
    if (type === 'beam') return COLORS.beam.default;
    if (type === 'wall') return COLORS.wall.default;
    if (type === 'slab') return COLORS.slab.default;
    if (type === 'stair') return COLORS.stair.default;
    if (type === 'opening') return COLORS.opening.default;

    return '#888888';
};

/**
 * Transforms a business object (AppObject3D) into a display object (RenderableItem).
 */
export const toRenderable = (
    obj: Object3D,
    isSelected: boolean,
    finishType: FinishType = 'standard'
): RenderableItem => {
    const color = getMemberColor(obj.type, obj.layer, finishType, isSelected);
    const opacity = (finishType === 'standard' && (obj.type === 'wall' || obj.type === 'slab')) ? 0.6 : 0.8;

    // Metadata extraction
    const mm = obj.member_master;
    const anyData = obj as any;
    const code = mm?.member_code || obj.name || anyData.symbol || 'No Code';
    // Reusing the logic from MemberInfoPopup
    const width = mm?.width_mm ?? anyData.width_mm ?? (obj.type === 'column' || obj.type === 'beam' ? (obj as any).width * 1000 : undefined);
    const depth = mm?.depth_mm ?? anyData.depth_mm ?? (obj.type === 'column' ? (obj as any).depth * 1000 : (obj.type === 'beam' ? (obj as any).height * 1000 : undefined)); // Note: Beam height in 3D is depth in section
    const height = anyData.height || anyData.thickness || 1.0;
    const thickness = mm?.thickness_mm ?? (obj.type === 'wall' || obj.type === 'slab' ? (obj as any).thickness * 1000 : undefined);

    const metadata = {
        code,
        typeLabel: mm?.member_type || obj.type,
        dimensions: { width, depth, height, thickness },
        rebar: mm?.rebar_spec,
        raw: obj
    };

    // Geometry & Transform
    let position: [number, number, number] = [obj.position[0], obj.position[1], obj.position[2]];
    let rotation: [number, number, number] = [0, 0, 0];
    let geometry: RenderableItem['geometry'] = { type: 'box' };

    if (obj.type === 'column') {
        // useSpatialData normalizes position to bottom-center (checked in implementation).
        // But Three.js Box is center-based. 
        // Previously ColumnMesh did: position={[data.position[0], data.height / 2 + data.position[1], data.position[2]]}
        const col = obj as any;
        position = [col.position[0], col.height / 2 + col.position[1], col.position[2]];
        geometry = {
            type: 'box',
            dimensions: [col.width, col.height, col.depth]
        };
    } else if (obj.type === 'beam') {
        // Previous BeamMesh logic:
        // const center = new THREE.Vector3().addVectors(start, end).multiplyScalar(0.5);
        // position = [center.x, data.height / 2 + start.y, center.z]
        const beam = obj as any;
        const start = new THREE.Vector3(...beam.start);
        const end = new THREE.Vector3(...beam.end);
        const direction = new THREE.Vector3().subVectors(end, start);
        const length = direction.length();
        const center = new THREE.Vector3().addVectors(start, end).multiplyScalar(0.5);
        const angleY = Math.atan2(direction.x, direction.z);

        position = [center.x, beam.height / 2 + start.y, center.z];
        rotation = [0, angleY, 0];
        geometry = {
            type: 'box',
            dimensions: [beam.width, beam.height, length]
        };
    } else if (obj.type === 'opening') {
        // 開口はBoxジオメトリで表示（親部材の中で透明な開口として表示）
        const opening = obj as any;
        const widthM = opening.width || 1;
        const heightM = opening.height || 2;
        const depthM = 0.3; // 開口の厚み（視覚的な表示用）

        // 控除対象の開口は赤色、それ以外はオレンジ
        // colorは既に計算済みだが、isDeductibleで上書き
        const openingColor = opening.isDeductible ? COLORS.opening.deductible : COLORS.opening.default;

        position = [obj.position[0], obj.position[1], obj.position[2]];
        geometry = {
            type: 'box',
            dimensions: [widthM, heightM, depthM]
        };

        // 開口専用のレンダリング結果を返す
        return {
            id: obj.id,
            type: 'opening' as RenderableType,
            position,
            rotation: [0, 0, 0],
            color: openingColor,
            opacity: 0.5,  // 半透明で親部材に重ねて表示
            selected: isSelected,
            geometry,
            metadata: {
                code: opening.symbol || 'OP',
                typeLabel: `開口(${opening.openingType})`,
                dimensions: { width: widthM * 1000, depth: depthM * 1000, height: heightM * 1000, thickness: undefined },
                rebar: undefined,
                raw: obj
            }
        };
    } else if (obj.type === 'wall' || obj.type === 'slab' || obj.type === 'stair') {
        const item = obj as any;
        // Previous WallMesh/SlabMesh:
        // rotation={[-Math.PI / 2, 0, 0]}
        // position={data.position}
        // Shape created from vertices (X, Z) -> (x, -z)
        // Wait, WallMesh logic was: shape.moveTo(v[0], -v[2]) ... rotation=[-PI/2, 0, 0]
        // This confirms the Shape is X(-Y). Rotate X -90 makes it XZ plane.

        rotation = [-Math.PI / 2, 0, 0];

        let shapeVertices: [number, number][] = [];
        if (item.vertices) {
            // Convert [x, y, z] to [x, -z] for Shape
            shapeVertices = item.vertices.map((v: number[]) => [v[0], -v[2]]);
        }

        let holes: [number, number][][] | undefined = undefined;
        if (item.holes) {
            holes = item.holes.map((h: number[][]) => h.map((v: number[]) => [v[0], -v[2]]));
        }

        const depth = item.height || item.thickness || (obj.type === 'stair' ? 3.0 : 1.0); // Extrusion depth

        geometry = {
            type: 'extrude',
            shapeVertices,
            holes,
            extrusionDepth: depth
        };
    } else {
        // Other (Fallback)
        const other = obj as any;
        if (other.vertices && other.vertices.length >= 3) {
            rotation = [-Math.PI / 2, 0, 0];
            const shapeVertices = other.vertices.map((v: number[]) => [v[0], -v[2]]);
            geometry = {
                type: 'extrude',
                shapeVertices,
                extrusionDepth: other.height || 1.0
            };
        } else {
            geometry = {
                type: 'box',
                dimensions: [other.width || 1, other.height || 1, other.depth || 1]
            };
            position = [other.position[0], (other.height || 1) / 2 + other.position[1], other.position[2]];
        }
    }

    return {
        id: obj.id,
        type: obj.type as RenderableType,
        position,
        rotation,
        color,
        opacity,
        selected: isSelected,
        geometry,
        metadata
    };
};
