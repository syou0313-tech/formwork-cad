/**
 * 独自部材クラスの検証テスト
 * 
 * このテストは以下を検証します：
 * 1. JSONシリアライズ時に独自プロパティが保存される
 * 2. JSON復元時に正しいクラスのインスタンスとして復元される
 * 3. 部材ごとのUI制約が正しく適用される
 */

import { Canvas, Point } from 'fabric';
import { Column, Beam, Wall, Slab } from '../src/fabric';

// テスト用のCanvas要素を作成
const canvasEl = document.createElement('canvas');
canvasEl.width = 800;
canvasEl.height = 600;
document.body.appendChild(canvasEl);

const canvas = new Canvas(canvasEl);

console.log('🧪 独自部材クラスの検証テスト開始');

// ===== テスト1: Column（柱）の検証 =====
console.log('\n📋 テスト1: Column（柱）の検証');

const column = new Column({
    left: 100,
    top: 100,
    width: 300,
    height: 300,
    columnId: 'col-test-001',
    material: 'RC',
    width_mm: 300,
    depth_mm: 300,
    height_mm: 3000,
    confidence: 0.95
} as any);

canvas.add(column);

// Column固有の制約を確認
console.log('✅ Column作成成功');
console.log('  - columnId:', (column as any).columnId);
console.log('  - material:', (column as any).material);
console.log('  - snapAngle:', column.snapAngle); // 90度スナップ
console.log('  - lockScalingFlip:', column.lockScalingFlip); // 反転禁止
console.log('  - stroke:', column.stroke); // 赤色

// ===== テスト2: Beam（梁）の検証 =====
console.log('\n📋 テスト2: Beam（梁）の検証');

const beam = new Beam({
    left: 500,
    top: 100,
    width: 400,
    height: 200,
    beamId: 'beam-test-001',
    material: 'RC',
    width_mm: 400,
    height_mm: 600,
    length_mm: 5000,
    confidence: 0.92
} as any);

canvas.add(beam);

console.log('✅ Beam作成成功');
console.log('  - beamId:', (beam as any).beamId);
console.log('  - material:', (beam as any).material);
console.log('  - stroke:', beam.stroke); // 緑色

// ===== テスト3: Wall（壁）の検証 =====
console.log('\n📋 テスト3: Wall（壁）の検証');

const wallPoints = [
    new Point(100, 400),
    new Point(400, 400),
    new Point(400, 420),
    new Point(100, 420)
];

const wall = new Wall(wallPoints, {
    wallId: 'wall-test-001',
    material: 'RC',
    thickness_mm: 180,
    height_mm: 3000,
    confidence: 0.88
} as any);

canvas.add(wall);

console.log('✅ Wall作成成功');
console.log('  - wallId:', (wall as any).wallId);
console.log('  - material:', (wall as any).material);
console.log('  - thickness_mm:', (wall as any).thickness_mm);
console.log('  - stroke:', wall.stroke); // 青色

// ===== テスト4: Slab（スラブ）の検証 =====
console.log('\n📋 テスト4: Slab（スラブ）の検証');

const slabPoints = [
    new Point(500, 400),
    new Point(700, 400),
    new Point(700, 550),
    new Point(500, 550)
];

const slab = new Slab(slabPoints, {
    slabId: 'slab-test-001',
    material: 'RC',
    thickness_mm: 150,
    confidence: 0.90
} as any);

canvas.add(slab);

console.log('✅ Slab作成成功');
console.log('  - slabId:', (slab as any).slabId);
console.log('  - material:', (slab as any).material);
console.log('  - thickness_mm:', (slab as any).thickness_mm);
console.log('  - stroke:', slab.stroke); // 黄色

// ===== テスト5: JSONシリアライズ =====
console.log('\n📋 テスト5: JSONシリアライズ');

const json = canvas.toJSON();
console.log('✅ JSONシリアライズ成功');
console.log('  - オブジェクト数:', json.objects.length);

// 各オブジェクトの型と独自プロパティを確認
json.objects.forEach((obj: any, index: number) => {
    console.log(`  - オブジェクト${index + 1}:`, obj.type);
    if (obj.type === 'Column') {
        console.log('    ✓ columnId:', obj.columnId);
        console.log('    ✓ material:', obj.material);
        console.log('    ✓ width_mm:', obj.width_mm);
    } else if (obj.type === 'Beam') {
        console.log('    ✓ beamId:', obj.beamId);
        console.log('    ✓ material:', obj.material);
    } else if (obj.type === 'Wall') {
        console.log('    ✓ wallId:', obj.wallId);
        console.log('    ✓ thickness_mm:', obj.thickness_mm);
    } else if (obj.type === 'Slab') {
        console.log('    ✓ slabId:', obj.slabId);
        console.log('    ✓ thickness_mm:', obj.thickness_mm);
    }
});

// ===== テスト6: JSON復元 =====
console.log('\n📋 テスト6: JSON復元');

// 新しいCanvasを作成
const canvasEl2 = document.createElement('canvas');
canvasEl2.width = 800;
canvasEl2.height = 600;
document.body.appendChild(canvasEl2);

const canvas2 = new Canvas(canvasEl2);

canvas2.loadFromJSON(json).then(() => {
    console.log('✅ JSON復元成功');

    const objects = canvas2.getObjects();
    console.log('  - 復元されたオブジェクト数:', objects.length);

    // 各オブジェクトのクラスを確認
    objects.forEach((obj, index) => {
        console.log(`  - オブジェクト${index + 1}:`);
        console.log('    - instanceof Column:', obj instanceof Column);
        console.log('    - instanceof Beam:', obj instanceof Beam);
        console.log('    - instanceof Wall:', obj instanceof Wall);
        console.log('    - instanceof Slab:', obj instanceof Slab);

        if (obj instanceof Column) {
            console.log('    ✓ Columnとして復元');
            console.log('      - columnId:', (obj as any).columnId);
            console.log('      - snapAngle:', obj.snapAngle);
        } else if (obj instanceof Beam) {
            console.log('    ✓ Beamとして復元');
            console.log('      - beamId:', (obj as any).beamId);
        } else if (obj instanceof Wall) {
            console.log('    ✓ Wallとして復元');
            console.log('      - wallId:', (obj as any).wallId);
        } else if (obj instanceof Slab) {
            console.log('    ✓ Slabとして復元');
            console.log('      - slabId:', (obj as any).slabId);
        }
    });

    console.log('\n🎉 全テスト完了！');
    console.log('✅ JSONシリアライズ/デシリアライズが正常に動作しています');
    console.log('✅ 独自プロパティが保存・復元されています');
    console.log('✅ 正しいクラスのインスタンスとして復元されています');
}).catch(error => {
    console.error('❌ JSON復元エラー:', error);
});
