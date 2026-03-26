'use client';

/**
 * Manifold-3d PoC テストページ
 * 
 * CSGエンジンの動作確認:
 * 1. WASMモジュールの初期化
 * 2. 基本形状（直方体）の生成
 * 3. ブーリアン差分演算
 * 4. 体積・表面積の計算
 */

import { useState, useEffect } from 'react';
import dynamic from 'next/dynamic';

// SSR無効化（WASMはクライアントサイドのみ）
const ManifoldTest = dynamic(() => Promise.resolve(ManifoldTestComponent), {
    ssr: false,
    loading: () => <div className="p-8 text-center">Loading WASM module...</div>
});

function ManifoldTestComponent() {
    const [status, setStatus] = useState<string>('初期化中...');
    const [results, setResults] = useState<string[]>([]);
    const [isRunning, setIsRunning] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const addResult = (msg: string) => {
        setResults(prev => [...prev, `[${new Date().toLocaleTimeString()}] ${msg}`]);
    };

    const runTest = async () => {
        setIsRunning(true);
        setResults([]);
        setError(null);

        try {
            addResult('🚀 Manifold-3d PoC テスト開始');

            // Step 1: モジュールインポート
            addResult('📦 モジュールをインポート中...');
            // @ts-ignore - manifold-3dは型定義がない
            const Module = await import('manifold-3d');
            addResult('✅ モジュールインポート成功');

            // Step 2: WASM初期化
            addResult('🔧 WASM初期化中...');
            const wasm = await Module.default();
            await wasm.setup();
            addResult('✅ WASM初期化成功');

            const { Manifold } = wasm;

            // Step 3: 壁を作成（5000mm x 200mm x 3000mm）
            addResult('🧱 壁を作成中 (5000mm x 200mm x 3000mm)...');
            const wall = Manifold.cube([5000, 200, 3000], true);
            const wallStats = {
                vertices: wall.numVert(),
                triangles: wall.numTri(),
                volume: wall.volume(),
                surfaceArea: wall.surfaceArea()
            };
            addResult(`✅ 壁作成成功: ${wallStats.vertices}頂点, ${wallStats.triangles}三角形`);
            addResult(`   体積: ${wallStats.volume.toLocaleString()} mm³ (${(wallStats.volume / 1e9).toFixed(3)} m³)`);
            addResult(`   表面積: ${wallStats.surfaceArea.toLocaleString()} mm² (${(wallStats.surfaceArea / 1e6).toFixed(3)} m²)`);

            // Step 4: 梁を作成（300mm x 600mm x 5000mm）
            addResult('🔩 梁を作成中 (300mm x 600mm x 5000mm)...');
            const beam = Manifold.cube([300, 600, 5000], true);
            // 梁を壁の上部に配置
            const beamTranslated = beam.translate(0, 0, 1500);
            const beamStats = {
                vertices: beamTranslated.numVert(),
                triangles: beamTranslated.numTri(),
                volume: beamTranslated.volume(),
                surfaceArea: beamTranslated.surfaceArea()
            };
            addResult(`✅ 梁作成成功: ${beamStats.vertices}頂点, ${beamStats.triangles}三角形`);
            addResult(`   体積: ${beamStats.volume.toLocaleString()} mm³`);

            // Step 5: ブーリアン差分（壁 - 梁）
            addResult('⚙️ ブーリアン差分演算中 (壁 - 梁)...');
            const startTime = performance.now();
            const result = wall.subtract(beamTranslated);
            const endTime = performance.now();

            const resultStats = {
                vertices: result.numVert(),
                triangles: result.numTri(),
                volume: result.volume(),
                surfaceArea: result.surfaceArea()
            };

            addResult(`✅ ブーリアン演算成功: ${(endTime - startTime).toFixed(2)}ms`);
            addResult(`   結果: ${resultStats.vertices}頂点, ${resultStats.triangles}三角形`);
            addResult(`   体積: ${resultStats.volume.toLocaleString()} mm³ (${(resultStats.volume / 1e9).toFixed(3)} m³)`);
            addResult(`   表面積: ${resultStats.surfaceArea.toLocaleString()} mm² (${(resultStats.surfaceArea / 1e6).toFixed(3)} m²)`);

            // Step 6: 型枠面積の計算
            const wallFormworkBeforeDeduction = wallStats.surfaceArea;
            const wallFormworkAfterDeduction = resultStats.surfaceArea;
            const deductedArea = wallFormworkBeforeDeduction - wallFormworkAfterDeduction;

            addResult('');
            addResult('📊 型枠積算結果:');
            addResult(`   控除前: ${(wallFormworkBeforeDeduction / 1e6).toFixed(3)} m²`);
            addResult(`   控除後: ${(wallFormworkAfterDeduction / 1e6).toFixed(3)} m²`);
            addResult(`   控除量: ${(deductedArea / 1e6).toFixed(3)} m²`);

            // クリーンアップ
            wall.delete();
            beam.delete();
            beamTranslated.delete();
            result.delete();

            addResult('');
            addResult('🎉 PoC テスト完了！Manifold-3dは正常に動作しています。');
            setStatus('✅ テスト成功');

        } catch (err) {
            const errorMessage = err instanceof Error ? err.message : String(err);
            addResult(`❌ エラー: ${errorMessage}`);
            setError(errorMessage);
            setStatus('❌ テスト失敗');
            console.error('Manifold test error:', err);
        } finally {
            setIsRunning(false);
        }
    };

    return (
        <div className="min-h-screen bg-gray-900 text-white p-8">
            <div className="max-w-4xl mx-auto">
                <h1 className="text-3xl font-bold mb-2">🔧 Manifold-3d PoC テスト</h1>
                <p className="text-gray-400 mb-6">
                    WebAssembly CSGエンジンの動作確認
                </p>

                <div className="mb-6">
                    <button
                        onClick={runTest}
                        disabled={isRunning}
                        className={`px-6 py-3 rounded-lg font-semibold transition-all ${isRunning
                            ? 'bg-gray-600 cursor-not-allowed'
                            : 'bg-blue-600 hover:bg-blue-700'
                            }`}
                    >
                        {isRunning ? '⏳ テスト実行中...' : '▶️ テスト実行'}
                    </button>
                    <span className="ml-4 text-lg">{status}</span>
                </div>

                {error && (
                    <div className="bg-red-900/50 border border-red-500 p-4 rounded-lg mb-6">
                        <h3 className="text-red-400 font-bold">エラー詳細:</h3>
                        <pre className="text-sm mt-2 overflow-x-auto">{error}</pre>
                    </div>
                )}

                <div className="bg-gray-800 rounded-lg p-4 font-mono text-sm">
                    <h3 className="text-gray-400 mb-2">実行ログ:</h3>
                    <div className="h-96 overflow-y-auto space-y-1">
                        {results.length === 0 ? (
                            <p className="text-gray-500">「テスト実行」ボタンをクリックしてください</p>
                        ) : (
                            results.map((msg, i) => (
                                <div key={i} className={msg.includes('❌') ? 'text-red-400' : msg.includes('✅') ? 'text-green-400' : ''}>
                                    {msg}
                                </div>
                            ))
                        )}
                    </div>
                </div>

                <div className="mt-8 bg-gray-800 rounded-lg p-4">
                    <h3 className="text-lg font-semibold mb-2">📋 テスト内容</h3>
                    <ul className="list-disc list-inside space-y-1 text-gray-300">
                        <li>WASMモジュールの動的インポート</li>
                        <li>Manifold初期化 (setup())</li>
                        <li>直方体の作成 (cube)</li>
                        <li>移動変換 (translate)</li>
                        <li>ブーリアン差分 (subtract)</li>
                        <li>体積・表面積計算</li>
                        <li>メモリ解放 (delete)</li>
                    </ul>
                </div>
            </div>
        </div>
    );
}

export default function ManifoldPocPage() {
    return <ManifoldTest />;
}
