
// Use explicit extension for ESM
import { coordinateSystem } from './src/services/CoordinateSystem.ts';
import { Vector3, Vector2 } from 'three';

console.log("Testing CoordinateSystem...");

const cs = coordinateSystem;
const config = cs.getConfig();

console.log("Config:", config);

// Test 1: World Origin -> Screen Center (assuming offset 0,0 for now)
const world0 = new Vector3(0, 0, 0);
const screen0 = cs.worldToScreen(world0);
console.log(`World(0,0,0) -> Screen(${screen0.x}, ${screen0.y})`);

if (screen0.x !== 0 || screen0.y !== 0) {
    if (config.originOffset.x === 0 && config.originOffset.y === 0) {
        console.error("FAIL: Expected 0,0");
        process.exit(1);
    }
}

// Test 2: Scaling (1m = 100px)
const world1 = new Vector3(1, 0, 1); // x=1, z=1
const screen1 = cs.worldToScreen(world1);
console.log(`World(1,0,1) -> Screen(${screen1.x}, ${screen1.y})`);

if (screen1.x !== 100 || screen1.y !== 100) {
    console.error(`FAIL: Expected (100, 100) but got (${screen1.x}, ${screen1.y})`);
    process.exit(1);
}

// Test 3: Meters to Pixels
const meters = 1.5;
const pixels = cs.metersToPixels(meters);
if (pixels !== 150) {
    console.error(`FAIL: Expected 150px but got ${pixels}`);
    process.exit(1);
}

console.log("SUCCESS: All CoordinateSystem tests passed.");
