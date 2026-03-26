/**
 * 座標変換ユーティリティのテストスクリプト
 */

import {
    toMetric,
    toPixel,
    pointToMetric,
    pointToPixel,
    areaToMetric,
    areaToPixel,
    DEFAULT_SCALE,
    isValidScale,
} from '../src/utils/converters';

console.log('🧪 座標変換ユーティリティのテスト開始\n');

let passedTests = 0;
let totalTests = 0;

function test(description: string, condition: boolean) {
    totalTests++;
    if (condition) {
        console.log(`✅ ${description}`);
        passedTests++;
    } else {
        console.log(`❌ ${description}`);
    }
}

// 基本的な変換テスト
console.log('📐 基本的な変換テスト');
test('toMetric(100, 100) = 1.0', toMetric(100, 100) === 1.0);
test('toMetric(250, 100) = 2.5', toMetric(250, 100) === 2.5);
test('toPixel(1.0, 100) = 100', toPixel(1.0, 100) === 100);
test('toPixel(2.5, 100) = 250', toPixel(2.5, 100) === 250);

// 2D座標変換テスト
console.log('\n📍 2D座標変換テスト');
const point1 = pointToMetric({ x: 100, y: 200 }, 100);
test('pointToMetric({ x: 100, y: 200 }, 100).x = 1.0', point1.x === 1.0);
test('pointToMetric({ x: 100, y: 200 }, 100).y = 2.0', point1.y === 2.0);

const point2 = pointToPixel({ x: 1.0, y: 2.0 }, 100);
test('pointToPixel({ x: 1.0, y: 2.0 }, 100).x = 100', point2.x === 100);
test('pointToPixel({ x: 1.0, y: 2.0 }, 100).y = 200', point2.y === 200);

// 面積変換テスト
console.log('\n📏 面積変換テスト');
test('areaToMetric(10000, 100) = 1.0', areaToMetric(10000, 100) === 1.0);
test('areaToPixel(1.0, 100) = 10000', areaToPixel(1.0, 100) === 10000);

// スケール検証テスト
console.log('\n🔍 スケール検証テスト');
test('isValidScale(100) = true', isValidScale(100) === true);
test('isValidScale(0) = false', isValidScale(0) === false);
test('isValidScale(-1) = false', isValidScale(-1) === false);

// エラーハンドリングテスト
console.log('\n⚠️ エラーハンドリングテスト');
try {
    toMetric(100, 0);
    test('toMetric(100, 0) throws error', false);
} catch (e) {
    test('toMetric(100, 0) throws error', true);
}

try {
    toPixel(1.0, -1);
    test('toPixel(1.0, -1) throws error', false);
} catch (e) {
    test('toPixel(1.0, -1) throws error', true);
}

// デフォルトスケールテスト
console.log('\n🎯 デフォルトスケールテスト');
test('DEFAULT_SCALE = 100', DEFAULT_SCALE === 100);

// 結果表示
console.log('\n' + '='.repeat(50));
console.log(`テスト結果: ${passedTests}/${totalTests} 成功`);
console.log('='.repeat(50));

if (passedTests === totalTests) {
    console.log('✅ 全てのテストが成功しました！');
    process.exit(0);
} else {
    console.log(`❌ ${totalTests - passedTests}個のテストが失敗しました`);
    process.exit(1);
}
