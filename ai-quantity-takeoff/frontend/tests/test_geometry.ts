
import { Rect, Canvas } from 'fabric';
import { calculateNetArea } from '../src/utils/GeometryEngine';

async function testGeometry() {
    console.log('Starting Geometry Engine Tests...');

    // Mock Canvas not needed for object creation usually, but let's see.
    // 1. Target Rect (100x100) at 0,0
    const target = new Rect({ left: 0, top: 0, width: 100, height: 100 });

    // 2. Deduction Rect (50x50) fully inside at 0,0
    const deductionInside = new Rect({ left: 0, top: 0, width: 50, height: 50 });
    (deductionInside as any).isDeduction = true;

    // 3. Deduction Rect (50x50) half overlap at 75,0
    // Target covers x=0..100. Deduction at x=75 covers 75..125. Overlap x=75..100 (Width 25).
    // y=0..50. Overlap y=0..50.
    // Area = 25 * 50 = 1250.
    const deductionOverlap = new Rect({ left: 75, top: 0, width: 50, height: 50 });
    (deductionOverlap as any).isDeduction = true;

    // 4. Deduction Rect Outside
    const deductionOutside = new Rect({ left: 200, top: 200, width: 50, height: 50 });
    (deductionOutside as any).isDeduction = true;

    // Test 1: Net Area with Inside Deduction
    // Gross: 100*100 = 10000
    // Deduction: 50*50 = 2500
    // Expected: 7500
    // Scale 1 (return m2/1000000? No, verify calculateNetArea logic.
    // Logic: netMm2 = netPx * scale * scale / 1000000.
    // If scale = 1, calculateNetArea returns netPx / 1000000.
    // Let's pass scale = 1000 (1000mm/px? No scale is mm/px).
    // If use scale=1, result is 7500 / 1000000 = 0.0075.

    // Let's use scale=1 and check raw value logic if possible?
    // Or just check result.
    const net1 = calculateNetArea(target, [deductionInside], 1);
    const expected1 = 7500 / 1000000;
    console.log(`Test 1 (Inside): Got ${net1}, Expected ${expected1}`);
    if (Math.abs(net1 - expected1) < 0.000001) console.log('PASS'); else console.error('FAIL');

    // Test 2: Net Area with Overlap Deduction
    // Intersection Area: 25 * 50 = 1250.
    // Net: 10000 - 1250 = 8750.
    const net2 = calculateNetArea(target, [deductionOverlap], 1);
    const expected2 = 8750 / 1000000;
    console.log(`Test 2 (Overlap): Got ${net2}, Expected ${expected2}`);
    if (Math.abs(net2 - expected2) < 0.000001) console.log('PASS'); else console.error('FAIL');

    // Test 3: Net Area with Outside Deduction
    const net3 = calculateNetArea(target, [deductionOutside], 1);
    const expected0 = 10000 / 1000000;
    console.log(`Test 3 (Outside): Got ${net3}, Expected ${expected0}`);
    if (Math.abs(net3 - expected0) < 0.000001) console.log('PASS'); else console.error('FAIL');

}

testGeometry().catch(e => console.error(e));
