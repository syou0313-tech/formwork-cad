
// Mock Deduction Logic extracted from CanvasController
function calculateDeductions(objs) {
    // 1. Identify Structural Members
    const cols = objs.filter(o => o.category === 'column');
    const beams = objs.filter(o => o.category === 'beam');
    const slabs = objs.filter(o => o.category === 'slab');

    // Helper: Get Bounding Box (Simulation)
    const getRect = (o) => ({
        left: o.left, top: o.top,
        right: o.left + o.width,
        bottom: o.top + o.height,
        width: o.width,
        height: o.height
    });

    // Helper: Intersection Area
    const getOverlapArea = (r1, r2) => {
        const x_overlap = Math.max(0, Math.min(r1.right, r2.right) - Math.max(r1.left, r2.left));
        const y_overlap = Math.max(0, Math.min(r1.bottom, r2.bottom) - Math.max(r1.top, r2.top));
        return x_overlap * y_overlap;
    };

    // A. Slab Deductions
    slabs.forEach(slab => {
        const slabRect = getRect(slab);
        let deductionPx = 0;

        // A-1. Slab vs Column
        cols.forEach(col => {
            const colRect = getRect(col);
            const overlap = getOverlapArea(slabRect, colRect);
            if (overlap > 0) {
                deductionPx += overlap;
            }
        });

        // A-2. Slab vs Beam
        beams.forEach(beam => {
            const beamRect = getRect(beam);
            const overlap = getOverlapArea(slabRect, beamRect);
            if (overlap > 0) {
                deductionPx += overlap;
            }
        });

        slab.deductedAreaPx = deductionPx;
        slab.netAreaPx = (slabRect.width * slabRect.height) - deductionPx;
    });
}

// TEST CASES
console.log("Running Deduction Logic Tests...");

// Case 1: Simple Overlap (Slab 100x100 containing 1 Column 10x10)
const slab1 = { id: 's1', category: 'slab', left: 0, top: 0, width: 100, height: 100 };
const col1 = { id: 'c1', category: 'column', left: 10, top: 10, width: 10, height: 10 };

calculateDeductions([slab1, col1]);

if (slab1.deductedAreaPx === 100) {
    console.log("[PASS] Slab vs Column overlap calculated correctly (100px).");
} else {
    console.error(`[FAIL] Slab vs Column overlap: Expected 100, got ${slab1.deductedAreaPx}`);
    process.exit(1);
}

// Case 2: Partial Overlap (Beam crossing edge)
// Slab: 0,0 100x100. Beam: 90,0 20x100 (Overlap width 10, height 100 = 1000)
const slab2 = { id: 's2', category: 'slab', left: 0, top: 0, width: 100, height: 100 };
const beam1 = { id: 'b1', category: 'beam', left: 90, top: 0, width: 20, height: 100 };

calculateDeductions([slab2, beam1]);

if (slab2.deductedAreaPx === 1000) {
    console.log("[PASS] Slab vs Beam partial overlap calculated correctly (1000px).");
} else {
    console.error(`[FAIL] Slab vs Beam partial overlap: Expected 1000, got ${slab2.deductedAreaPx}`);
    process.exit(1);
}

// Case 3: No Overlap
const slab3 = { id: 's3', category: 'slab', left: 0, top: 0, width: 50, height: 50 };
const col3 = { id: 'c3', category: 'column', left: 100, top: 100, width: 10, height: 10 };

calculateDeductions([slab3, col3]);

if (slab3.deductedAreaPx === 0) {
    console.log("[PASS] No overlap calculated correctly (0px).");
} else {
    console.error(`[FAIL] No overlap: Expected 0, got ${slab3.deductedAreaPx}`);
    process.exit(1);
}

console.log("All tests passed.");
