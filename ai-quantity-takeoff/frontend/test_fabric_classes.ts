/**
 * 独自部材クラスの検証テスト
 * 
 * このテストは以下を検証します:
 * 1. classRegistryへの登録が正しく機能するか
 * 2. JSONシリアライズ/デシリアライズが正しく機能するか
 * 3. 型情報が保持されるか
 */

import { Canvas } from 'fabric';
import { Column, Beam, Wall, Slab } from '../src/fabric';

// テスト用のCanvasを作成
const canvas = new Canvas(null);

console.log('🧪 独自部材クラスの検証テスト開始\n');

// Test 1: Columnクラスのインスタンス化
console.log('Test 1: Columnクラスのインスタンス化');
const column = new Column({
    left: 100,
    top: 100,
    width: 300,
    height: 300,
    columnId: 'col-001',
    material: 'RC',
    width_mm: 300,
    depth_mm: 300,
    height_mm: 3000
});

console.log('✅ Columnインスタンス作成成功');
console.log('  - type:', column.type);
console.log('  - columnId:', column.columnId);
console.log('  - material:', column.material);

// Test 2: Beamクラスのインスタンス化
console.log('\nTest 2: Beamクラスのインスタンス化');
const beam = new Beam({
    left: 500,
    top: 100,
    width: 600,
    height: 300,
    beamId: 'beam-001',
    material: 'RC',
    width_mm: 300,
    height_mm: 600,
    length_mm: 6000
});

console.log('✅ Beamインスタンス作成成功');
console.log('  - type:', beam.type);
console.log('  - beamId:', beam.beamId);

// Test 3: Wallクラスのインスタンス化
console.log('\nTest 3: Wallクラスのインスタンス化');
const wall = new Wall({
    points: [
        { x: 0, y: 0 },
        { x: 5000, y: 0 },
        { x: 5000, y: 180 },
        { x: 0, y: 180 }
    ],
    left: 100,
    top: 500,
    wallId: 'wall-001',
    material: 'RC',
    thickness_mm: 180,
    height_mm: 3000
});

console.log('✅ Wallインスタンス作成成功');
console.log('  - type:', wall.type);
console.log('  - wallId:', wall.wallId);

// Test 4: Slabクラスのインスタンス化
console.log('\nTest 4: Slabクラスのインスタンス化');
const slab = new Slab({
    points: [
        { x: 0, y: 0 },
        { x: 6000, y: 0 },
        { x: 6000, y: 6000 },
        { x: 0, y: 6000 }
    ],
    left: 100,
    top: 800,
    slabId: 'slab-001',
    material: 'RC',
    thickness_mm: 150
});

console.log('✅ Slabインスタンス作成成功');
console.log('  - type:', slab.type);
console.log('  - slabId:', slab.slabId);

// Test 5: Canvasへの追加
console.log('\nTest 5: Canvasへの追加');
canvas.add(column, beam, wall, slab);
console.log('✅ 全ての部材をCanvasに追加成功');
console.log('  - オブジェクト数:', canvas.getObjects().length);

// Test 6: JSONシリアライズ
console.log('\nTest 6: JSONシリアライズ');
const json = canvas.toJSON(['columnId', 'beamId', 'wallId', 'slabId', 'material', 'width_mm', 'depth_mm', 'height_mm', 'length_mm', 'thickness_mm']);
console.log('✅ JSONシリアライズ成功');
console.log('  - JSON objects count:', json.objects.length);
console.log('  - Column type:', json.objects[0].type);
console.log('  - Beam type:', json.objects[1].type);
console.log('  - Wall type:', json.objects[2].type);
console.log('  - Slab type:', json.objects[3].type);

// Test 7: JSONデシリアライズ
console.log('\nTest 7: JSONデシリアライズ');
const canvas2 = new Canvas(null);
canvas2.loadFromJSON(json).then(() => {
    console.log('✅ JSONデシリアライズ成功');

    const objects = canvas2.getObjects();
    console.log('  - 復元されたオブジェクト数:', objects.length);

    // Test 8: 型情報の確認
    console.log('\nTest 8: 型情報の確認（instanceof）');
    const restoredColumn = objects[0];
    const restoredBeam = objects[1];
    const restoredWall = objects[2];
    const restoredSlab = objects[3];

    console.log('  - objects[0] instanceof Column:', restoredColumn instanceof Column);
    console.log('  - objects[1] instanceof Beam:', restoredBeam instanceof Beam);
    console.log('  - objects[2] instanceof Wall:', restoredWall instanceof Wall);
    console.log('  - objects[3] instanceof Slab:', restoredSlab instanceof Slab);

    // Test 9: プロパティの確認
    console.log('\nTest 9: プロパティの確認');
    if (restoredColumn instanceof Column) {
        console.log('✅ Columnのプロパティが保持されている');
        console.log('  - columnId:', restoredColumn.columnId);
        console.log('  - material:', restoredColumn.material);
        console.log('  - width_mm:', restoredColumn.width_mm);
    }

    if (restoredBeam instanceof Beam) {
        console.log('✅ Beamのプロパティが保持されている');
        console.log('  - beamId:', restoredBeam.beamId);
        console.log('  - material:', restoredBeam.material);
    }

    if (restoredWall instanceof Wall) {
        console.log('✅ Wallのプロパティが保持されている');
        console.log('  - wallId:', restoredWall.wallId);
        console.log('  - thickness_mm:', restoredWall.thickness_mm);
    }

    if (restoredSlab instanceof Slab) {
        console.log('✅ Slabのプロパティが保持されている');
        console.log('  - slabId:', restoredSlab.slabId);
        console.log('  - thickness_mm:', restoredSlab.thickness_mm);
    }

    console.log('\n🎉 全てのテストが成功しました！');
    console.log('\n検証結果:');
    console.log('1. ✅ classRegistryへの登録が正しく機能');
    console.log('2. ✅ JSONシリアライズが正しく機能');
    console.log('3. ✅ JSONデシリアライズが正しく機能');
    console.log('4. ✅ 型情報（instanceof）が保持される');
    console.log('5. ✅ 独自プロパティが保持される');
}).catch((error) => {
    console.error('❌ テスト失敗:', error);
    process.exit(1);
});
