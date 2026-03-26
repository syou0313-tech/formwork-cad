/**
 * Temporary test script to verify 3D object rendering logic
 */

// Test data matching create_test_3d_simple.py
const testObjects3D = [
    // Columns
    {
        id: 'col-1',
        type: 'column',
        position: [0, 0, 0],
        width: 0.3,
        height: 3.0,
        depth: 0.3,
        confidence: 0.95,
        created_by: 'AI'
    },
    {
        id: 'col-2',
        type: 'column',
        position: [5, 0, 0],
        width: 0.3,
        height: 3.0,
        depth: 0.3,
        confidence: 0.85,
        created_by: 'AI'
    },
    // Beams
    {
        id: 'beam-1',
        type: 'beam',
        start: [0, 3, 0],
        end: [5, 3, 0],
        width: 0.2,
        height: 0.4,
        confidence: 0.90,
        created_by: 'AI'
    }
];

// Test coordinate transform
import { transform3DTo2D, getDefaultTransformConfig } from '../utils/coordinateTransform';

const canvasWidth = 1654;
const canvasHeight = 1169;
const config = getDefaultTransformConfig(canvasWidth, canvasHeight, 100);

console.log('Transform Config:', config);

testObjects3D.forEach(obj => {
    if (obj.type === 'column') {
        const pos2D = transform3DTo2D(obj.position, config);
        console.log(`Column ${obj.id}:`, {
            position3D: obj.position,
            position2D: pos2D,
            width2D: (obj.width * 1000) / config.scale,
            depth2D: (obj.depth * 1000) / config.scale
        });
    } else if (obj.type === 'beam') {
        const start2D = transform3DTo2D(obj.start, config);
        const end2D = transform3DTo2D(obj.end, config);
        console.log(`Beam ${obj.id}:`, {
            start3D: obj.start,
            end3D: obj.end,
            start2D,
            end2D
        });
    }
});

console.log('[PASS] Coordinate transform test completed');
