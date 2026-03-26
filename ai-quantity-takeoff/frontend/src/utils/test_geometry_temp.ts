
// Temporary test script for geometry3d.ts
import { applyConcretePriority } from './geometry3d';
// Assuming checking relative path in same dir

import { Object3D, Column3D, Beam3D } from '../types/3d';

const mockColumn: Column3D = {
    id: 'c1',
    type: 'column',
    position: [0, 0, 0], // Center at 0,0,0, size 0.5x0.5 => Range [-0.25, 0.25]
    width: 0.5,
    depth: 0.5,
    height: 3.0,
    floor: '1F',
    layer: 'L1_AI',
    confidence: 1.0,
    created_by: 'AI',
    sourcePage: 1
};

// Case 1: Off-center beam passing through (芯ズレ)
// Beam at Z=0.1 (Shifted from center 0), X from -1 to 1.
// Should be cut at X=-0.25 and X=0.25.
const mockBeamOffCenter: Beam3D = {
    id: 'b1',
    type: 'beam',
    position: [0, 2.7, 0.1],
    start: [-1.0, 2.7, 0.1],
    end: [1.0, 2.7, 0.1],
    width: 0.3,
    height: 0.6,
    floor: '1F',
    layer: 'L1_AI',
    confidence: 1.0,
    created_by: 'AI',
    sourcePage: 1
};

console.log('--- Geometry Test (Off-Center) Start ---');
const result = applyConcretePriority([mockColumn, mockBeamOffCenter]);
const adjustedBeam = result.find(o => o.id === 'b1') as Beam3D;

if (!adjustedBeam) {
    console.error('Beam not found');
    process.exit(1);
}

console.log('Original Start:', mockBeamOffCenter.start);
console.log('Adjusted Start:', adjustedBeam.start);
console.log('Original End:', mockBeamOffCenter.end);
console.log('Adjusted End:', adjustedBeam.end);

// Expected: Start X moved to -0.25 (left face), End X moved to 0.25 (right face)??
// Wait, Liang-Barsky CLIPS the line to be INSIDE the box.
// But we want the beam to be OUTSIDE the box!
// "Concrete Wins" means beam should NOT exist inside the column.
// My logic in geometry3d.ts was:
// - If t0 > 0 (Entry), beam enters, so we must cut the END at Entry point? NO.
// - We want to Keep the part OUTSIDE.
// - If beam goes P0 -> P1 and passes through box.
// - It has 2 segments: P0->Entry and Exit->P1.
// - My code currently keeps ONE segment. 
// - If I cut both ends, I get... what?
// - Let's check the code logic again.
//   if (t0 > 0) currentEndX = ... (Move End to Entry) => Segment becomes P0 -> Entry. Correct for "Beam entering column".
//   if (t1 < 1) currentStartX = ... (Move Start to Exit) => Segment becomes Exit -> P1. Correct for "Beam exiting column".
//   BUT if it passes through (both checks true), what happens?
//   currentEndX becomes Entry. currentStartX becomes Exit.
//   So Start > End? (Coordinate-wise).
//   Yes, Exit > Entry usually.
//   So if I do both, I invert the beam? Or create a valid segment?
//   If P0 < Entry < Exit < P1.
//   NewEnd = Entry. NewStart = Exit.
//   So I get Exit -> Entry? That's inverted order.
//   This implies the beam is REMOVED between Entry and Exit.
//   BUT I can only return ONE beam object.
//   So if a beam passes through a column completely, it should technically be split into 2 beams.
//   However, usually beams go "Column to Column".
//   So a single beam object usually connects 2 columns, it doesn't pass through 10 columns.
//   If it passes through, it means it's a long continuous beam.
//   Splitting it is complex (ID generation etc).
//   For now, we assume "Beam connects to Column".
//   So it either enters a column (at end) or exits a column (at start).
//   If it passes through a column in the middle... we might just short it to the FIRST intersection?
//   Or we might ignore "pass through" and only fix "endpoints inside".

// Let's see what happens if I run this test.
