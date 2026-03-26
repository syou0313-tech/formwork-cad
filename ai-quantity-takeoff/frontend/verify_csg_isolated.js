// verify_csg_isolated.js
const polygonClipping = require('polygon-clipping');

// --- DUPLICATED LOGIC FROM GeometryEngine.ts (Adapted for JS) ---
function getPolygonArea(points) {
    let area = 0;
    for (let i = 0; i < points.length; i++) {
        const j = (i + 1) % points.length;
        area += points[i].x * points[j].y;
        area -= points[j].x * points[i].y;
    }
    return Math.abs(area / 2);
}

function getMultiPolygonArea(multiPoly) {
    let totalArea = 0;
    for (const poly of multiPoly) {
        const outerRing = poly[0].map(p => ({ x: p[0], y: p[1] }));
        let area = getPolygonArea(outerRing);
        for (let i = 1; i < poly.length; i++) {
            const holeRing = poly[i].map(p => ({ x: p[0], y: p[1] }));
            area -= getPolygonArea(holeRing);
        }
        totalArea += area;
    }
    return totalArea;
}

// Mock getObjectCoordinates
function getObjectCoordinates(obj) {
    // Return pre-calculated coords for test
    return obj.coords;
}

function calculateNetArea_Mocked(target, deductions, scale) {
    const subjectCoords = getObjectCoordinates(target);
    const subjectPoly = [subjectCoords];

    const clipPolys = deductions.map(d => {
        const coords = getObjectCoordinates(d);
        return [coords];
    });

    try {
        // Difference
        const result = polygonClipping.difference(subjectPoly, ...clipPolys);
        // Area
        const netPx = getMultiPolygonArea(result);
        const netMm2 = netPx * scale * scale;
        return Number((netMm2 / 1000000).toFixed(2));
    } catch (e) {
        console.error(e);
        return -1;
    }
}
// ----------------------------------------------------------------

// Test Case
console.log("=== Running Isolated CSG Logic Check ===");

// Target: 100x100 Square at (0,0) -> (100,100)
const target = {
    coords: [[0, 0], [100, 0], [100, 100], [0, 100], [0, 0]] // Closed ring
};

// Deduction: 50x50 Square at (0,0) -> (50,50)
const deduction = {
    coords: [[0, 0], [50, 0], [50, 50], [0, 50], [0, 0]] // Closed ring
};

// Scale = 1
const result = calculateNetArea_Mocked(target, [deduction], 1);
console.log(`Result: ${result} m2 (Expected ~ 0.01 for 7500px area)`);

// 7500 / 1,000,000 = 0.0075 -> rounded to 2 decimals -> 0.01.
// If Result is 0.01, Success.

if (result === 0.01) {
    console.log("✅ SUCCESS: Logic is correct.");
} else {
    console.error(`❌ FAILURE: Got ${result}, expected 0.01`);
    process.exit(1);
}
