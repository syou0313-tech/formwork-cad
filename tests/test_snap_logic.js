
// Mock Snapping Logic
function snapObject(target, others, snapDist = 10) {
    let snapX = null;
    let snapY = null;

    // Simulation of Shift Key (Ortho)
    if (target.shiftKey) {
        target.left = Math.round(target.left / snapDist) * snapDist;
        target.top = Math.round(target.top / snapDist) * snapDist;
        return { x: target.left, y: target.top };
    }

    // Corner Snap Logic
    for (let o of others) {
        const points = [
            { x: o.left, y: o.top }, // TL
            { x: o.left + o.width, y: o.top }, // TR
            { x: o.left, y: o.top + o.height }, // BL
            { x: o.left + o.width, y: o.top + o.height } // BR
        ];

        for (let p of points) {
            if (Math.abs(target.left - p.x) < snapDist) snapX = p.x;
            if (Math.abs(target.top - p.y) < snapDist) snapY = p.y;
        }
    }

    if (snapX !== null) target.left = snapX;
    if (snapY !== null) target.top = snapY;

    return { x: target.left, y: target.top };
}

// TEST CASES
console.log("Running Snap Logic Tests...");

const others = [
    { left: 100, top: 100, width: 50, height: 50 } // Rect from 100,100 to 150,150
];

// Case 1: Snap to Top-Left (100, 100)
const t1 = { left: 105, top: 95, width: 10, height: 10 }; // Close to 100,100
const res1 = snapObject(t1, others);
if (res1.x === 100 && res1.y === 100) {
    console.log("[PASS] Snap to Corner (TL) successful.");
} else {
    console.error(`[FAIL] Expected 100,100. Got ${res1.x},${res1.y}`);
    process.exit(1);
}

// Case 2: Snap to Bottom-Right (150, 150)
const t2 = { left: 148, top: 152, width: 10, height: 10 }; // Close to 150,150
const res2 = snapObject(t2, others);
if (res2.x === 150 && res2.y === 150) {
    console.log("[PASS] Snap to Corner (BR) successful.");
} else {
    console.error(`[FAIL] Expected 150,150. Got ${res2.x},${res2.y}`);
    process.exit(1);
}

// Case 3: No Snap (Too far)
const t3 = { left: 200, top: 200, width: 10, height: 10 };
const res3 = snapObject(t3, others);
if (res3.x === 200 && res3.y === 200) {
    console.log("[PASS] No snap (distance check) successful.");
} else {
    console.error(`[FAIL] Expected 200,200. Got ${res3.x},${res3.y}`);
    process.exit(1);
}

// Case 4: Ortho Snap (Grid)
const t4 = { left: 103, top: 208, width: 10, height: 10, shiftKey: true };
const res4 = snapObject(t4, others);
// 103 -> 100, 208 -> 210
if (res4.x === 100 && res4.y === 210) {
    console.log("[PASS] Ortho/Grid snap successful.");
} else {
    console.error(`[FAIL] Expected 100,210. Got ${res4.x},${res4.y}`);
    process.exit(1);
}

console.log("All tests passed.");
