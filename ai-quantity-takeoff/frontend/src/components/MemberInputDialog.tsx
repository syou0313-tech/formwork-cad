'use client';

import React, { useState } from 'react';
import { X, Plus } from 'lucide-react';

interface MemberInputDialogProps {
    projectId: string;
    onClose: () => void;
    onSuccess: () => void;
}

type MemberType = 'column' | 'beam' | 'wall' | 'slab';

export default function MemberInputDialog({ projectId, onClose, onSuccess }: MemberInputDialogProps) {
    const [memberType, setMemberType] = useState<MemberType>('column');
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    // 柱の寸法
    const [columnWidth, setColumnWidth] = useState('300');
    const [columnDepth, setColumnDepth] = useState('300');
    const [columnHeight, setColumnHeight] = useState('3000');

    // 梁の寸法
    const [beamWidth, setBeamWidth] = useState('300');
    const [beamDepth, setBeamDepth] = useState('600');
    const [beamLength, setBeamLength] = useState('5000');

    // 壁の寸法
    const [wallLength, setWallLength] = useState('5000');
    const [wallHeight, setWallHeight] = useState('3000');
    const [wallThickness, setWallThickness] = useState('150');

    // スラブの寸法
    const [slabWidth, setSlabWidth] = useState('5000');
    const [slabLength, setSlabLength] = useState('4000');
    const [slabThickness, setSlabThickness] = useState('150');

    // 共通
    const [posX, setPosX] = useState('0');
    const [posY, setPosY] = useState('0');
    const [layer, setLayer] = useState('default');

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setLoading(true);
        setError(null);

        try {
            const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

            // リクエストボディを構築
            const requestBody: any = {
                member_type: memberType,
                position: {
                    x: parseFloat(posX),
                    y: parseFloat(posY)
                },
                layer
            };

            // 部材タイプに応じた寸法を追加
            if (memberType === 'column') {
                requestBody.column_dimensions = {
                    width: parseFloat(columnWidth),
                    depth: parseFloat(columnDepth),
                    height: parseFloat(columnHeight)
                };
            } else if (memberType === 'beam') {
                requestBody.beam_dimensions = {
                    width: parseFloat(beamWidth),
                    depth: parseFloat(beamDepth),
                    length: parseFloat(beamLength)
                };
            } else if (memberType === 'wall') {
                requestBody.wall_dimensions = {
                    length: parseFloat(wallLength),
                    height: parseFloat(wallHeight),
                    thickness: parseFloat(wallThickness)
                };
            } else if (memberType === 'slab') {
                requestBody.slab_dimensions = {
                    width: parseFloat(slabWidth),
                    length: parseFloat(slabLength),
                    thickness: parseFloat(slabThickness)
                };
            }

            const response = await fetch(`${apiBase}/api/projects/${projectId}/members/manual`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(requestBody)
            });

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(errorData.detail || '部材の追加に失敗しました');
            }

            const result = await response.json();
            console.log('✅ 部材を追加しました:', result);

            onSuccess();
            onClose();

        } catch (err: any) {
            console.error('❌ エラー:', err);
            setError(err.message || 'エラーが発生しました');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
            <div className="bg-slate-800 rounded-xl shadow-2xl w-full max-w-md max-h-[90vh] overflow-y-auto">
                {/* ヘッダー */}
                <div className="flex items-center justify-between p-6 border-b border-slate-700">
                    <h2 className="text-xl font-bold text-white">部材入力</h2>
                    <button
                        onClick={onClose}
                        className="text-slate-400 hover:text-white transition-colors"
                        aria-label="閉じる"
                    >
                        <X className="w-6 h-6" />
                    </button>
                </div>

                {/* フォーム */}
                <form onSubmit={handleSubmit} className="p-6 space-y-6">
                    {/* 部材タイプ */}
                    <div>
                        <label className="block text-sm font-semibold text-slate-200 mb-2">
                            部材タイプ
                        </label>
                        <select
                            value={memberType}
                            onChange={(e) => setMemberType(e.target.value as MemberType)}
                            className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                            aria-label="部材タイプ"
                        >
                            <option value="column">柱</option>
                            <option value="beam">梁</option>
                            <option value="wall">壁</option>
                            <option value="slab">スラブ</option>
                        </select>
                    </div>

                    {/* 寸法入力 */}
                    <div className="space-y-4">
                        <h3 className="text-sm font-semibold text-slate-200">寸法</h3>

                        {memberType === 'column' && (
                            <>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">幅 (mm)</label>
                                    <input
                                        type="number"
                                        value={columnWidth}
                                        onChange={(e) => setColumnWidth(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="柱の幅"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">奥行 (mm)</label>
                                    <input
                                        type="number"
                                        value={columnDepth}
                                        onChange={(e) => setColumnDepth(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="柱の奥行"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">高さ (mm)</label>
                                    <input
                                        type="number"
                                        value={columnHeight}
                                        onChange={(e) => setColumnHeight(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="柱の高さ"
                                        required
                                    />
                                </div>
                            </>
                        )}

                        {memberType === 'beam' && (
                            <>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">幅 (mm)</label>
                                    <input
                                        type="number"
                                        value={beamWidth}
                                        onChange={(e) => setBeamWidth(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="梁の幅"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">せい (mm)</label>
                                    <input
                                        type="number"
                                        value={beamDepth}
                                        onChange={(e) => setBeamDepth(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="梁のせい"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">長さ (mm)</label>
                                    <input
                                        type="number"
                                        value={beamLength}
                                        onChange={(e) => setBeamLength(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="梁の長さ"
                                        required
                                    />
                                </div>
                            </>
                        )}

                        {memberType === 'wall' && (
                            <>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">長さ (mm)</label>
                                    <input
                                        type="number"
                                        value={wallLength}
                                        onChange={(e) => setWallLength(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="壁の長さ"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">高さ (mm)</label>
                                    <input
                                        type="number"
                                        value={wallHeight}
                                        onChange={(e) => setWallHeight(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="壁の高さ"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">厚さ (mm)</label>
                                    <input
                                        type="number"
                                        value={wallThickness}
                                        onChange={(e) => setWallThickness(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="壁の厚さ"
                                        required
                                    />
                                </div>
                            </>
                        )}

                        {memberType === 'slab' && (
                            <>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">幅 (mm)</label>
                                    <input
                                        type="number"
                                        value={slabWidth}
                                        onChange={(e) => setSlabWidth(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="スラブの幅"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">長さ (mm)</label>
                                    <input
                                        type="number"
                                        value={slabLength}
                                        onChange={(e) => setSlabLength(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="スラブの長さ"
                                        required
                                    />
                                </div>
                                <div>
                                    <label className="block text-xs text-slate-400 mb-1">厚さ (mm)</label>
                                    <input
                                        type="number"
                                        value={slabThickness}
                                        onChange={(e) => setSlabThickness(e.target.value)}
                                        className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                        aria-label="スラブの厚さ"
                                        required
                                    />
                                </div>
                            </>
                        )}
                    </div>

                    {/* 位置 */}
                    <div className="space-y-4">
                        <h3 className="text-sm font-semibold text-slate-200">位置</h3>
                        <div className="grid grid-cols-2 gap-4">
                            <div>
                                <label className="block text-xs text-slate-400 mb-1">X座標 (mm)</label>
                                <input
                                    type="number"
                                    value={posX}
                                    onChange={(e) => setPosX(e.target.value)}
                                    className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                    aria-label="X座標"
                                    required
                                />
                            </div>
                            <div>
                                <label className="block text-xs text-slate-400 mb-1">Y座標 (mm)</label>
                                <input
                                    type="number"
                                    value={posY}
                                    onChange={(e) => setPosY(e.target.value)}
                                    className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                                    aria-label="Y座標"
                                    required
                                />
                            </div>
                        </div>
                    </div>

                    {/* レイヤー */}
                    <div>
                        <label className="block text-sm font-semibold text-slate-200 mb-2">
                            レイヤー
                        </label>
                        <input
                            type="text"
                            value={layer}
                            onChange={(e) => setLayer(e.target.value)}
                            className="w-full bg-slate-700 text-white rounded-lg px-4 py-2 border border-slate-600 focus:border-blue-500 focus:outline-none"
                            placeholder="default"
                        />
                    </div>

                    {/* エラーメッセージ */}
                    {error && (
                        <div className="p-4 bg-red-900/50 text-red-200 rounded-lg text-sm">
                            {error}
                        </div>
                    )}

                    {/* ボタン */}
                    <div className="flex gap-3">
                        <button
                            type="button"
                            onClick={onClose}
                            className="flex-1 px-4 py-2 bg-slate-700 text-white rounded-lg hover:bg-slate-600 transition-colors"
                        >
                            キャンセル
                        </button>
                        <button
                            type="submit"
                            disabled={loading}
                            className="flex-1 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                        >
                            {loading ? (
                                <>処理中...</>
                            ) : (
                                <>
                                    <Plus className="w-4 h-4" />
                                    追加
                                </>
                            )}
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
}
