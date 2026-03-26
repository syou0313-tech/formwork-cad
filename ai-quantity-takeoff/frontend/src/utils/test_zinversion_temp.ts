
// Temporary test script to verify Z-inversion logic for ExtrudeGeometry + Rotation X(-90)

// Standard Rotation Matrix for X(-90):
// [ 1  0  0 ]
// [ 0  0  1 ]
// [ 0 -1  0 ]
//
// Input Point (x, y, z)
// Rotated Point (x', y', z')
// x' = x
// y' = z
// z' = -y

// Case 1: Original Logic (Broken)
// GeoJSON Vertex: (10, 20) -> X=10, Z=20
// Shape Point: (10, 20) -> x=10, y=20 (Shape Y is used as y in formula)
// Extruded Point (Height=3): (10, 20, 3) -> x=10, y=20, z=3 (z is extrusion depth)
// Wait, ExtrudeGeometry works like this:
// Base Shape is on XY plane (z=0). Extrusion is along Z axis.
// So a point on the top face is (x, y, h).
// Rotating using Three.js rotation X(-90).
// Input Vector: (10, 20, 3)
// x' = 10
// y' = 3  (Height becomes World Y / UP). Correct.
// z' = -20 (Shape Y becomes World -Z). FLIPPED!
// Original Z was 20. Result is -20. This is the Mirroring Issue.

// Case 2: New Logic (Z negated)
// GeoJSON Vertex: (10, 20) -> X=10, Z=20
// Shape Point: (10, -20) -> x=10, y=-20
// Extruded Point (Height=3): (10, -20, 3)
// Rotating X(-90).
// Input Vector: (10, -20, 3)
// x' = 10
// y' = 3 (Height becomes World Y). Correct.
// z' = -(-20) = 20 (Shape Y becomes World -Z).
// Original Z was 20. Result is 20. MATCH!

console.log("--- Z-Inversion Logic Verification ---");

function rotateXMinus90(x: number, y: number, z: number) {
    // x' = x, y' = z, z' = -y
    return { x: x, y: z, z: -y };
}

const geoJsonZ = 20;
const height = 3;

// Scenario A: Naive
// Shape Y = geoJsonZ
const resA = rotateXMinus90(10, geoJsonZ, height);
console.log(`Naive: ${geoJsonZ} -> ${resA.z} (Expected 20) -> ${resA.z === 20 ? 'OK' : 'FAIL (Mirrored)'}`);

// Scenario B: Negated Z
// Shape Y = -geoJsonZ
const resB = rotateXMinus90(10, -geoJsonZ, height);
console.log(`Fix: ${geoJsonZ} -> ${resB.z} (Expected 20) -> ${resB.z === 20 ? 'OK' : 'FAIL'}`);

if (resB.z === 20) {
    console.log("✅ Math Verified: Negating Z in Shape fixes the coordinate mirroring.");
} else {
    console.error("❌ Math Failed");
    process.exit(1);
}
