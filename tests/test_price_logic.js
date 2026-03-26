
// Mock Logic from EstimationView.js
function calculateCost(obj, masterMaterials, calibration) {
    let val = 0;

    // 1. Geometry Calc
    if (obj.type === 'rect') {
        const params = obj;
        if (params.netAreaPx && params.netAreaPx > 0) {
            val = params.netAreaPx * (calibration * calibration);
        } else {
            const w = params.width * params.scaleX;
            const h = params.height * params.scaleY;
            val = (w * calibration) * (h * calibration);
        }
    }

    // 2. Cost Calc
    let unitPrice = 0;
    let materialName = '未設定';
    let reuseCount = 1;
    let material = null;

    if (obj.materialId) {
        material = masterMaterials.find(m => String(m.id) === String(obj.materialId));
    }
    if (!material) {
        material = masterMaterials.find(m => m.category === obj.category);
    }

    if (material) {
        unitPrice = parseFloat(material.unit_price || 0);
        materialName = material.name;
        reuseCount = parseInt(material.reuse_count || 1);
        if (reuseCount < 1) reuseCount = 1;
    } else {
        // Fallback defaults
        if (obj.category === 'slab') { unitPrice = 3800; reuseCount = 4; }
    }

    const actualUnitPrice = unitPrice / reuseCount;
    const cost = Math.round(val * actualUnitPrice);

    return { val, cost, materialName, reuseCount };
}

// TEST CASE
console.log("Running Price Logic Tests...");

const calibration = 0.01; // 1px = 1cm = 0.01m
const masterMaterials = [
    { id: 101, name: 'Plywood t12', category: 'slab', unit_price: 2000, reuse_count: 4 }
];

// Case 1: Deducted Area + Reuse Logic
const obj1 = {
    type: 'rect', category: 'slab', materialId: 101,
    width: 100, height: 100, scaleX: 1, scaleY: 1,
    netAreaPx: 8000 // 10000 - 2000(overlap)
};

// Expected Area: 8000 * (0.01 * 0.01) = 0.8 m2
// Expected Price: 2000 / 4 = 500 yen/m2
// Expected Cost: 0.8 * 500 = 400 yen

const res1 = calculateCost(obj1, masterMaterials, calibration);
console.log(`[Case 1] Area: ${res1.val.toFixed(2)}, Cost: ${res1.cost}, Reuse: ${res1.reuseCount}`);

if (Math.abs(res1.val - 0.8) < 0.001 && res1.cost === 400) {
    console.log("[PASS] Net Area and Reuse Cost logic correct.");
} else {
    console.error(`[FAIL] Expected Area 0.8, Cost 400. Got Area ${res1.val}, Cost ${res1.cost}`);
    process.exit(1);
}

// Case 2: No Deduction + Fallback
const obj2 = {
    type: 'rect', category: 'slab',
    width: 100, height: 100, scaleX: 1, scaleY: 1
    // No netAreaPx
};
// Expected Area: 10000 * 0.0001 = 1.0 m2
// Expected Price: Fallback Slab 3800 / 4 = 950 yen
// Expected Cost: 1.0 * 950 = 950 yen

const res2 = calculateCost(obj2, [], calibration);
console.log(`[Case 2] Area: ${res2.val.toFixed(2)}, Cost: ${res2.cost}, Reuse: ${res2.reuseCount}`);

if (res2.cost === 950) {
    console.log("[PASS] Fallback logic correct.");
} else {
    console.error(`[FAIL] Expected Cost 950. Got ${res2.cost}`);
    process.exit(1);
}

console.log("All tests passed.");
