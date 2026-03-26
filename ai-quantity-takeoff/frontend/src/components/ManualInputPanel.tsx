/**
 * 手動入力パネルコンポーネント
 * 積算士が手動で部材を追加するためのUI
 */

'use client';

import React, { useState } from 'react';
import { Plus, X } from 'lucide-react';
import { ElementType } from '@/hooks/useLayerManagement';

interface ManualInputPanelProps {
    projectId: string;
    onElementAdded?: () => void;
}

type FormData = {
    elementType: ElementType;
    // 柱
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    position_x?: number;
    position_y?: number;
    column_type_name?: string;
    // 梁
    beam_width_mm?: number;
    beam_height_mm?: number;
    length_mm?: number;
    start_x?: number;
    start_y?: number;
    end_x?: number;
    end_y?: number;
    beam_type_name?: string;
    // 壁
    thickness_mm?: number;
    wall_height_mm?: number;
    wall_start_x?: number;
    wall_start_y?: number;
    wall_end_x?: number;
    wall_end_y?: number;
    wall_type_name?: string;
    // スラブ
    slab_thickness_mm?: number;
    min_x?: number;
    min_y?: number;
    max_x?: number;
    max_y?: number;
    slab_type_name?: string;
};

export default function ManualInputPanel({
    projectId,
    onElementAdded,
}: ManualInputPanelProps) {
    const [isOpen, setIsOpen] = useState(false);
    const [isSubmitting, setIsSubmitting] = useState(false);
    const [formData, setFormData] = useState<FormData>({
        elementType: 'column',
    });

    const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

    // フォームリセット
    const resetForm = () => {
        setFormData({ elementType: 'column' });
    };

    // 部材追加
    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setIsSubmitting(true);

        try {
            let endpoint = '';
            let body: any = {};

            switch (formData.elementType) {
                case 'column':
                    endpoint = `/api/projects/${projectId}/manual/column`;
                    body = {
                        width_mm: formData.width_mm,
                        depth_mm: formData.depth_mm,
                        height_mm: formData.height_mm,
                        position_x: formData.position_x,
                        position_y: formData.position_y,
                        column_type_name: formData.column_type_name || null,
                    };
                    break;
                case 'beam':
                    endpoint = `/api/projects/${projectId}/manual/beam`;
                    body = {
                        width_mm: formData.beam_width_mm,
                        height_mm: formData.beam_height_mm,
                        length_mm: formData.length_mm,
                        start_x: formData.start_x,
                        start_y: formData.start_y,
                        end_x: formData.end_x,
                        end_y: formData.end_y,
                        beam_type_name: formData.beam_type_name || null,
                    };
                    break;
                case 'wall':
                    endpoint = `/api/projects/${projectId}/manual/wall`;
                    body = {
                        thickness_mm: formData.thickness_mm,
                        height_mm: formData.wall_height_mm,
                        start_x: formData.wall_start_x,
                        start_y: formData.wall_start_y,
                        end_x: formData.wall_end_x,
                        end_y: formData.wall_end_y,
                        wall_type_name: formData.wall_type_name || null,
                    };
                    break;
                case 'slab':
                    endpoint = `/api/projects/${projectId}/manual/slab`;
                    body = {
                        thickness_mm: formData.slab_thickness_mm,
                        min_x: formData.min_x,
                        min_y: formData.min_y,
                        max_x: formData.max_x,
                        max_y: formData.max_y,
                        slab_type_name: formData.slab_type_name || null,
                    };
                    break;
            }

            const res = await fetch(`${apiBase}${endpoint}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });

            if (!res.ok) {
                const errorData = await res.json();
                throw new Error(errorData.detail || '部材の追加に失敗しました');
            }

            alert('部材を追加しました');
            resetForm();
            setIsOpen(false);
            onElementAdded?.();
        } catch (error: any) {
            console.error('Manual input error:', error);
            alert(error.message || '部材の追加に失敗しました');
        } finally {
            setIsSubmitting(false);
        }
    };

    if (!isOpen) {
        return (
            <button
                onClick={() => setIsOpen(true)}
                className="w-full px-4 py-3 bg-blue-600 text-white rounded-lg font-medium hover:bg-blue-700 transition-colors flex items-center justify-center gap-2"
                title="手動で部材を追加パネルを開く"
            >
                <Plus className="w-5 h-5" />
                手動で部材を追加
            </button>
        );
    }

    return (
        <div className="bg-white border border-gray-200 rounded-lg shadow-sm">
            {/* ヘッダー */}
            <div className="px-4 py-3 border-b border-gray-200 bg-gray-50 flex items-center justify-between">
                <h3 className="font-semibold text-gray-900">手動入力</h3>
                <button
                    onClick={() => {
                        setIsOpen(false);
                        resetForm();
                    }}
                    className="text-gray-400 hover:text-gray-600"
                    title="閉じる"
                >
                    <X className="w-5 h-5" />
                </button>
            </div>

            {/* フォーム */}
            <form onSubmit={handleSubmit} className="p-4 space-y-4">
                {/* 部材タイプ選択 */}
                <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                        部材タイプ
                    </label>
                    <select
                        value={formData.elementType}
                        onChange={(e) =>
                            setFormData({ ...formData, elementType: e.target.value as ElementType })
                        }
                        className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                        title="部材タイプを選択"
                    >
                        <option value="column">柱</option>
                        <option value="beam">梁</option>
                        <option value="wall">壁</option>
                        <option value="slab">スラブ</option>
                    </select>
                </div>

                {/* 柱の入力フォーム */}
                {formData.elementType === 'column' && (
                    <div className="space-y-3">
                        <div className="grid grid-cols-2 gap-3">
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">
                                    幅 (mm) *
                                </label>
                                <input
                                    type="number"
                                    required
                                    step="0.1"
                                    value={formData.width_mm || ''}
                                    onChange={(e) =>
                                        setFormData({ ...formData, width_mm: parseFloat(e.target.value) })
                                    }
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                                    title="柱 幅"
                                    placeholder="500"
                                />
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">
                                    奥行き (mm) *
                                </label>
                                <input
                                    type="number"
                                    required
                                    step="0.1"
                                    value={formData.depth_mm || ''}
                                    onChange={(e) =>
                                        setFormData({ ...formData, depth_mm: parseFloat(e.target.value) })
                                    }
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                                    title="柱 奥行き"
                                    placeholder="500"
                                />
                            </div>
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                高さ (mm) *
                            </label>
                            <input
                                type="number"
                                required
                                step="0.1"
                                value={formData.height_mm || ''}
                                onChange={(e) =>
                                    setFormData({ ...formData, height_mm: parseFloat(e.target.value) })
                                }
                                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                                title="柱 高さ"
                                placeholder="3000"
                            />
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">
                                    X座標 (m) *
                                </label>
                                <input
                                    type="number"
                                    required
                                    step="0.01"
                                    value={formData.position_x || ''}
                                    onChange={(e) =>
                                        setFormData({ ...formData, position_x: parseFloat(e.target.value) })
                                    }
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                                    title="柱 X座標"
                                    placeholder="0.0"
                                />
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">
                                    Y座標 (m) *
                                </label>
                                <input
                                    type="number"
                                    required
                                    step="0.01"
                                    value={formData.position_y || ''}
                                    onChange={(e) =>
                                        setFormData({ ...formData, position_y: parseFloat(e.target.value) })
                                    }
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                                    title="柱 Y座標"
                                    placeholder="0.0"
                                />
                            </div>
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                タイプ名
                            </label>
                            <input
                                type="text"
                                value={formData.column_type_name || ''}
                                onChange={(e) =>
                                    setFormData({ ...formData, column_type_name: e.target.value })
                                }
                                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                                placeholder="例: C1"
                                title="柱 タイプ名"
                            />
                        </div>
                    </div>
                )}

                {/* 梁の入力フォーム */}
                {formData.elementType === 'beam' && (
                    <div className="space-y-3">
                        <div className="grid grid-cols-2 gap-3">
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">幅 (mm) *</label>
                                <input type="number" required step="0.1" title="梁 幅" placeholder="400" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.beam_width_mm || ''} onChange={(e) => setFormData({ ...formData, beam_width_mm: parseFloat(e.target.value) })} />
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">高さ (mm) *</label>
                                <input type="number" required step="0.1" title="梁 高さ" placeholder="600" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.beam_height_mm || ''} onChange={(e) => setFormData({ ...formData, beam_height_mm: parseFloat(e.target.value) })} />
                            </div>
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">長さ (mm) *</label>
                            <input type="number" required step="0.1" title="梁 長さ" placeholder="5000" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.length_mm || ''} onChange={(e) => setFormData({ ...formData, length_mm: parseFloat(e.target.value) })} />
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">始点X (m) *</label><input type="number" required step="0.01" title="始点X" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.start_x || ''} onChange={(e) => setFormData({ ...formData, start_x: parseFloat(e.target.value) })} /></div>
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">始点Y (m) *</label><input type="number" required step="0.01" title="始点Y" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.start_y || ''} onChange={(e) => setFormData({ ...formData, start_y: parseFloat(e.target.value) })} /></div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">終点X (m) *</label><input type="number" required step="0.01" title="終点X" placeholder="5.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.end_x || ''} onChange={(e) => setFormData({ ...formData, end_x: parseFloat(e.target.value) })} /></div>
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">終点Y (m) *</label><input type="number" required step="0.01" title="終点Y" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.end_y || ''} onChange={(e) => setFormData({ ...formData, end_y: parseFloat(e.target.value) })} /></div>
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">タイプ名</label>
                            <input type="text" title="梁 タイプ名" placeholder="例: G1" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.beam_type_name || ''} onChange={(e) => setFormData({ ...formData, beam_type_name: e.target.value })} />
                        </div>
                    </div>
                )}

                {/* 壁の入力フォーム */}
                {formData.elementType === 'wall' && (
                    <div className="space-y-3">
                        <div className="grid grid-cols-2 gap-3">
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">厚さ (mm) *</label><input type="number" required step="0.1" title="壁 厚さ" placeholder="150" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.thickness_mm || ''} onChange={(e) => setFormData({ ...formData, thickness_mm: parseFloat(e.target.value) })} /></div>
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">高さ (mm) *</label><input type="number" required step="0.1" title="壁 高さ" placeholder="3000" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.wall_height_mm || ''} onChange={(e) => setFormData({ ...formData, wall_height_mm: parseFloat(e.target.value) })} /></div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">始点X (m) *</label><input type="number" required step="0.01" title="始点X" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.wall_start_x || ''} onChange={(e) => setFormData({ ...formData, wall_start_x: parseFloat(e.target.value) })} /></div>
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">始点Y (m) *</label><input type="number" required step="0.01" title="始点Y" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.wall_start_y || ''} onChange={(e) => setFormData({ ...formData, wall_start_y: parseFloat(e.target.value) })} /></div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">終点X (m) *</label><input type="number" required step="0.01" title="終点X" placeholder="5.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.wall_end_x || ''} onChange={(e) => setFormData({ ...formData, wall_end_x: parseFloat(e.target.value) })} /></div>
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">終点Y (m) *</label><input type="number" required step="0.01" title="終点Y" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.wall_end_y || ''} onChange={(e) => setFormData({ ...formData, wall_end_y: parseFloat(e.target.value) })} /></div>
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">タイプ名</label>
                            <input type="text" title="壁 タイプ名" placeholder="例: W15" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.wall_type_name || ''} onChange={(e) => setFormData({ ...formData, wall_type_name: e.target.value })} />
                        </div>
                    </div>
                )}

                {/* スラブの入力フォーム */}
                {formData.elementType === 'slab' && (
                    <div className="space-y-3">
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">厚さ (mm) *</label>
                            <input type="number" required step="0.1" title="スラブ 厚さ" placeholder="150" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.slab_thickness_mm || ''} onChange={(e) => setFormData({ ...formData, slab_thickness_mm: parseFloat(e.target.value) })} />
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">最小X (m) *</label><input type="number" required step="0.01" title="最小X" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.min_x || ''} onChange={(e) => setFormData({ ...formData, min_x: parseFloat(e.target.value) })} /></div>
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">最小Y (m) *</label><input type="number" required step="0.01" title="最小Y" placeholder="0.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.min_y || ''} onChange={(e) => setFormData({ ...formData, min_y: parseFloat(e.target.value) })} /></div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">最大X (m) *</label><input type="number" required step="0.01" title="最大X" placeholder="10.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.max_x || ''} onChange={(e) => setFormData({ ...formData, max_x: parseFloat(e.target.value) })} /></div>
                            <div><label className="block text-sm font-medium text-gray-700 mb-1">最大Y (m) *</label><input type="number" required step="0.01" title="最大Y" placeholder="10.0" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.max_y || ''} onChange={(e) => setFormData({ ...formData, max_y: parseFloat(e.target.value) })} /></div>
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">タイプ名</label>
                            <input type="text" title="スラブ タイプ名" placeholder="例: S1" className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500" value={formData.slab_type_name || ''} onChange={(e) => setFormData({ ...formData, slab_type_name: e.target.value })} />
                        </div>
                    </div>
                )}

                {/* 送信ボタン */}
                <button
                    type="submit"
                    disabled={isSubmitting}
                    className="w-full px-4 py-3 bg-blue-600 text-white rounded-lg font-medium hover:bg-blue-700 disabled:bg-gray-300 disabled:cursor-not-allowed transition-colors"
                >
                    {isSubmitting ? '追加中...' : '部材を追加'}
                </button>
            </form>
        </div>
    );
}
