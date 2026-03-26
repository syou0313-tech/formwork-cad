/* eslint-disable */
// verify_csg.ts
// Run with: npx ts-node verify_csg.ts

import { calculateNetArea } from './src/utils/GeometryEngine';
import { FabricObject } from 'fabric';

// Mock minimal Fabric-like interfaces to satisfy the engine
const mockRect = (id: string, x: number, y: number, w: number, h: number, isDeduction: boolean) => {
    return {
        type: 'rect',
        width: w,
        height: h,
        scaleX: 1,
        scaleY: 1,
        left: x,
        top: y,
        // Mock Matrix: [1, 0, 0, 1, centerX, centerY]
        // Fabric objects usually have origin at TopLeft by default, but internal transform might be center?
        // My code utilizes Matrix [4] and [5] as Translation.
        // Let's assume standard behavior: translate is Center of object.
        calcTransformMatrix: () => [1, 0, 0, 1, x + w / 2, y + h / 2],
        getBoundingRect: () => ({ left: x, top: y, width: w, height: h }),
        intersectsWithObject: (other: any) => {
            // Simple AABB overlap check for test harness
            const r1 = { left: x, top: y, width: w, height: h };
            const r2 = { left: other.left, top: other.top, width: other.width, height: other.height };
            return !(r2.left > r1.left + r1.width ||
                r2.left + r2.width < r1.left ||
                r2.top > r1.top + r1.height ||
                r2.top + r2.height < r1.top);
        },
        isDeduction: isDeduction
    } as unknown as FabricObject;
};

async function runTest() {
    console.log("=== Running CSG Verification ===");

    // Case 1: Simple Overlap
    // Target: 100x100 at (0,0). Area = 10,000 px2.
    // Deduction: 50x50 at (0,0). Area = 2,500 px2. (Top-Left corner overlap?)
    // Wait, my mock sets Center at x + w/2.
    // Rect 1: (0,0) to (100,100). Center (50,50).
    // Rect 2: (0,0) to (50,50). Center (25,25).
    // Intersection: Exact match of Rect 2.
    // Net should be 10,000 - 2,500 = 7,500.

    // Scale = 1 (px) for simplicity.
    const target = mockRect('target', 0, 0, 100, 100, false);
    const deduction = mockRect('hole', 0, 0, 50, 50, true);

    // Result is in m2 (divide by 1,000,000). 
    // Let's pass Scale = 1000 (1000 px = 1m? No, scale is mm/px. 1 means 1px = 1mm).
    // result = areaPx * scale * scale / 1,000,000.
    // if scale = 1, result = 7500 / 1,000,000 = 0.0075.

    const netArea = calculateNetArea(target, [deduction], 1);
    const expected = 0.01; // 7500 / 1M = 0.0075 -> rounded to 0.01?

    console.log(`Test 1 (Corner Deduction):`);
    console.log(`  Target: 100x100, Deduction: 50x50 (Inside)`);
    console.log(`  Raw Net Px: 7500`);
    console.log(`  Calc (m2): ${netArea}`);

    // Gross Area Check
    // 10000 / 1M = 0.01.
    // 7500 / 1M = 0.0075.
    // My code does Math.round(areaM2 * 100) / 100.
    // 0.0075 * 100 = 0.75 -> round -> 1 -> /100 -> 0.01.

    // Wait, floating point precision is small here.
    // Let's use bigger scale to see digits.
    // Scale = 10 (1px = 10mm).
    // AreaMM2 = 7500 * 100 = 750,000.
    // AreaM2 = 0.75.

    const netAreaBig = calculateNetArea(target, [deduction], 10);
    console.log(`  Calc (Scale=10): ${netAreaBig} m2 (Expected 0.75)`);

    if (netAreaBig === 0.75) console.log("  ✅ SUCCESS");
    else console.error("  ❌ FAILURE");

    // Case 2: Complex (Diagonal) - Hard to mock matrix with simple mock without logic.
    // But polygon-clipping doesn't care about "Diagonal", it cares about coordinates.
    // My mock provides standard axis-aligned coords.
    // So this confirms the *integration* of library works for basic inputs.

    console.log("=== Verification Complete ===");
}

runTest();
