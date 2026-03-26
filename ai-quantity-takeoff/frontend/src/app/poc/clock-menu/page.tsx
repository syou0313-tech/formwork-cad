'use client';

/**
 * クロックメニュー PoC テストページ
 */

import { useState, useCallback } from 'react';
import RadialMenu, { DEFAULT_CLOCK_COMMANDS, ClockMenuConfig } from '@/components/RadialMenu';
import { useClockMenu, CADContext } from '@/hooks/useClockMenu';

export default function ClockMenuPocPage() {
    const [commandLog, setCommandLog] = useState<string[]>([]);
    const [context, setContext] = useState<CADContext>('none');
    const [menuEnabled, setMenuEnabled] = useState(true);

    const addLog = (msg: string) => {
        setCommandLog(prev => [...prev.slice(-19), `[${new Date().toLocaleTimeString()}] ${msg}`]);
    };

    const handleCommand = useCallback((commandId: string, ctx: CADContext) => {
        addLog(`コマンド実行: ${commandId} (コンテキスト: ${ctx})`);
    }, []);

    const { menuConfig } = useClockMenu(context);

    const contextOptions: CADContext[] = [
        'none', 'single_object', 'multi_object', 'drawing',
        'column', 'beam', 'wall', 'slab'
    ];

    const contextLabels: Record<CADContext, string> = {
        none: '何も選択なし',
        single_object: '単一オブジェクト',
        multi_object: '複数オブジェクト',
        drawing: '描画中',
        column: '柱選択',
        beam: '梁選択',
        wall: '壁選択',
        slab: 'スラブ選択',
    };

    return (
        <div className="min-h-screen bg-gray-900 text-white p-8">
            <div className="max-w-6xl mx-auto">
                <h1 className="text-3xl font-bold mb-2">🕐 クロックメニュー PoC</h1>
                <p className="text-gray-400 mb-6">
                    JW_CAD風のラジアルメニュー。右クリック+ドラッグで操作してください。
                </p>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                    {/* 左: テストエリア */}
                    <div>
                        <div className="bg-gray-800 rounded-lg p-4 mb-4">
                            <h3 className="text-lg font-semibold mb-4">📋 設定</h3>

                            <div className="mb-4">
                                <label className="block text-sm text-gray-400 mb-2">コンテキスト選択:</label>
                                <div className="grid grid-cols-2 gap-2">
                                    {contextOptions.map(ctx => (
                                        <button
                                            key={ctx}
                                            onClick={() => setContext(ctx)}
                                            className={`px-3 py-2 rounded text-sm ${context === ctx
                                                ? 'bg-blue-600 text-white'
                                                : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                                                }`}
                                        >
                                            {contextLabels[ctx]}
                                        </button>
                                    ))}
                                </div>
                            </div>

                            <div className="flex items-center gap-4">
                                <label className="flex items-center gap-2">
                                    <input
                                        type="checkbox"
                                        checked={menuEnabled}
                                        onChange={(e) => setMenuEnabled(e.target.checked)}
                                        className="w-4 h-4"
                                    />
                                    <span>メニュー有効</span>
                                </label>
                            </div>
                        </div>

                        <div
                            className="bg-gray-800 rounded-lg p-8 min-h-[400px] flex items-center justify-center border-2 border-dashed border-gray-600"
                            style={{ cursor: 'crosshair' }}
                        >
                            <div className="text-center text-gray-500">
                                <p className="text-4xl mb-4">🖱️</p>
                                <p className="text-lg">このエリアで右クリック+ドラッグ</p>
                                <p className="text-sm mt-2">ドラッグ方向でコマンドを選択</p>
                            </div>
                        </div>
                    </div>

                    {/* 右: ログ */}
                    <div>
                        <div className="bg-gray-800 rounded-lg p-4">
                            <h3 className="text-lg font-semibold mb-4">📝 コマンドログ</h3>
                            <div className="bg-gray-900 rounded p-4 h-64 overflow-y-auto font-mono text-sm">
                                {commandLog.length === 0 ? (
                                    <p className="text-gray-500">コマンドを実行するとここに表示されます</p>
                                ) : (
                                    commandLog.map((log, i) => (
                                        <div key={i} className="text-green-400">{log}</div>
                                    ))
                                )}
                            </div>
                        </div>

                        <div className="bg-gray-800 rounded-lg p-4 mt-4">
                            <h3 className="text-lg font-semibold mb-4">🎯 現在のメニュー配置</h3>
                            <div className="grid grid-cols-3 gap-2 text-sm">
                                {(['h11', 'h12', 'h1', 'h10', '', 'h2', 'h9', '', 'h3', 'h8', 'h7', 'h6', '', 'h5', 'h4'] as const).map((hour, i) => {
                                    if (hour === '') {
                                        return <div key={i} className="p-2"></div>;
                                    }
                                    const cmd = menuConfig[hour as keyof ClockMenuConfig];
                                    if (!cmd) return <div key={i} className="p-2 bg-gray-700 rounded text-gray-500">-</div>;
                                    return (
                                        <div key={i} className="p-2 bg-gray-700 rounded text-center">
                                            <span className="text-lg">{cmd.icon}</span>
                                            <div className="text-xs text-gray-400 mt-1">{cmd.label}</div>
                                        </div>
                                    );
                                })}
                            </div>
                        </div>

                        <div className="bg-gray-800 rounded-lg p-4 mt-4">
                            <h3 className="text-lg font-semibold mb-2">📖 使い方</h3>
                            <ol className="list-decimal list-inside space-y-1 text-gray-300 text-sm">
                                <li>テストエリアで右クリックを押し続ける</li>
                                <li>目的の方向にドラッグ</li>
                                <li>マウスボタンを離すとコマンド実行</li>
                            </ol>
                        </div>
                    </div>
                </div>
            </div>

            {/* クロックメニュー */}
            <RadialMenu
                config={menuConfig}
                onCommand={(cmd) => handleCommand(cmd, context)}
                enabled={menuEnabled}
            />
        </div>
    );
}
