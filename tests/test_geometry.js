
// Simple Test Runner for GeometryUtils (Node.js compatible)
// Run with: node tests/test_geometry.js

// Mocking the ES Import (Node doesn't support ES modules natively without setup in this env probably)
// So we will read the file and eval it, OR just copy the function for testing.
// Since we are in an unknown environment setup, let's try to import.
// If not, we will standard require or manually define.

// Actually, "type": "module" might not be in package.json.
// Safest way: Read the file content, strip 'export', and run it.

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

try {
    const utilsPath = path.resolve(__dirname, '../frontend/src/utils/GeometryUtils.js');
    console.log("Loading", utilsPath);

    // Quick and dirty manual import if strict ESM fails (just in case)
    // But let's try dynamic import first.
    const module = await import('file:///' + utilsPath.replace(/\\/g, '/'));
    const GeometryUtils = module.GeometryUtils;

    console.log(">>> Testing GeometryUtils");

    // 1. Test Area Overlap (Slab vs Opening)
    const rect1 = { left: 0, top: 0, width: 100, height: 100 }; // 100x100 = 10000
    const rect2 = { left: 10, top: 10, width: 20, height: 20 }; // 20x20 = 400. Full overlap.

    // Mock fabric properties
    const r1 = { ...rect1, right: 100, bottom: 100, scaleX: 1, scaleY: 1 };
    const r2 = { ...rect2, right: 30, bottom: 30, scaleX: 1, scaleY: 1 };

    const overlap = GeometryUtils.getOverlapArea(r1, r2);
    console.log(`Test 1 (Rect Overlap): Expected 400, Got ${overlap}`);
    if (Math.abs(overlap - 400) > 0.1) throw new Error("Overlap Area Failed");

    // 2. Test Line Cut (Wall vs Opening)
    // Line from (0, 50) to (100, 50).
    const line = { x1: 0, y1: 50, x2: 100, y2: 50 };
    // Opening at (40, 40) width 20, height 20. (x 40-60, y 40-60)
    const opRect = { left: 40, top: 40, right: 60, bottom: 60 };

    const cutLen = GeometryUtils.getLineRectOverlapLength(line, opRect);
    console.log(`Test 2 (Line Cut): Expected 20, Got ${cutLen}`);
    // Should be 20 (from x=40 to x=60)
    if (Math.abs(cutLen - 20) > 0.1) throw new Error("Line Cut Length Failed");

    // 3. Test No Overlap
    const noOpRect = { left: 200, top: 200, right: 220, bottom: 220 };
    const zeroLen = GeometryUtils.getLineRectOverlapLength(line, noOpRect);
    if (zeroLen !== 0) throw new Error("Expected 0 overlap");

    console.log("[PASS] GeometryUtils Verified");

} catch (e) {
    console.error("[FAIL]", e);
    process.exit(1);
}
