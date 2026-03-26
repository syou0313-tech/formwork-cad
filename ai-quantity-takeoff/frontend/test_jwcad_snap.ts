// JW_CAD Mouse Operation Fix - Temporary Test
// Testing snap point detection and mode separation

import { findNearestVertex } from '../utils/SnapEngine';

const testCanvas = {
    getPointer: (e: any) => ({ x: 100, y: 100 }),
    getObjects: () => [],
    add: (obj: any) => console.log('Added:', obj),
    remove: (obj: any) => console.log('Removed:', obj),
    renderAll: () => console.log('Rendered')
};

// Test snap point detection
const pointer = { x: 100, y: 100 };
const snapResult = findNearestVertex(pointer, testCanvas as any, 20);

if (snapResult) {
    console.log('✅ Snap point found:', snapResult);
} else {
    console.log('❌ No snap point found');
}

// Test mode separation
const isDrawingPolygon = false;
const isDrawingRect = false;

if (isDrawingPolygon || isDrawingRect) {
    console.log('⏸️ Drawing mode - skip zoom operations');
} else {
    console.log('✅ Normal mode - allow zoom operations');
}

console.log('Test completed');
