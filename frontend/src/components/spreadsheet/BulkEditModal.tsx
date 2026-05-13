'use client';

import React, { useState } from 'react';
import { FormworkType, LocationType } from '@/store/useProjectStore';

interface BulkEditModalProps {
    selectedCount: number;
    onApply: (updates: Record<string, unknown>) => void;
    onClose: () => void;
}

const FORMWORK_TYPE_OPTIONS: { value: FormworkType; label: string }[] = [
    { value: 'NORMAL', label: '普通型枠' },
    { value: 'EXPOSED', label: '打放型枠' },
];

const LOCATION_TYPE_OPTIONS: { value: LocationType; label: string }[] = [
    { value: 'FOUNDATION', label: '基礎部' },
    { value: 'ABOVE_GROUND', label: '地上部' },
    { value: 'EQUIPMENT_FOUNDATION', label: '設備基礎' },
];

export const BulkEditModal = ({ selectedCount, onApply, onClose }: BulkEditModalProps) => {
    const [width, setWidth] = useState<string>('');
    const [height, setHeight] = useState<string>('');
    const [depth, setDepth] = useState<string>('');
    const [formworkType, setFormworkType] = useState<string>('');
    const [locationType, setLocationType] = useState<string>('');

    const handleApply = () => {
        const updates: Record<string, unknown> = {};
        if (width !== '') {
            const v = parseFloat(width);
            if (!isNaN(v) && v >= 0) updates.width = v / 1000;
        }
        if (height !== '') {
            const v = parseFloat(height);
            if (!isNaN(v) && v >= 0) updates.height = v / 1000;
        }
        if (depth !== '') {
            const v = parseFloat(depth);
            if (!isNaN(v) && v >= 0) updates.depth = v / 1000;
        }
        if (formworkType) updates.formwork_type = formworkType;
        if (locationType) updates.location_type = locationType;

        if (Object.keys(updates).length === 0) {
            onClose();
            return;
        }
        onApply(updates);
    };

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
            <div
                className="bg-zinc-900 border border-zinc-700 rounded-lg p-6 w-96 max-w-[90vw]"
                onClick={(e) => e.stopPropagation()}
            >
                <h3 className="text-lg font-bold text-white mb-4">
                    一括編集 ({selectedCount}件)
                </h3>
                <p className="text-xs text-gray-400 mb-4">
                    空欄のフィールドは変更されません
                </p>

                <div className="space-y-3">
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">幅 (mm)</label>
                        <input
                            type="number"
                            min="0"
                            value={width}
                            onChange={(e) => setWidth(e.target.value)}
                            placeholder="変更しない"
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">高さ (mm)</label>
                        <input
                            type="number"
                            min="0"
                            value={height}
                            onChange={(e) => setHeight(e.target.value)}
                            placeholder="変更しない"
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">奥行 (mm)</label>
                        <input
                            type="number"
                            min="0"
                            value={depth}
                            onChange={(e) => setDepth(e.target.value)}
                            placeholder="変更しない"
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">仕上げ</label>
                        <select
                            value={formworkType}
                            onChange={(e) => setFormworkType(e.target.value)}
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        >
                            <option value="">変更しない</option>
                            {FORMWORK_TYPE_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">部位</label>
                        <select
                            value={locationType}
                            onChange={(e) => setLocationType(e.target.value)}
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        >
                            <option value="">変更しない</option>
                            {LOCATION_TYPE_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                        </select>
                    </div>
                </div>

                <div className="flex justify-end gap-2 mt-6">
                    <button
                        onClick={onClose}
                        className="px-4 py-2 text-sm bg-zinc-700 hover:bg-zinc-600 text-gray-200 rounded"
                    >
                        キャンセル
                    </button>
                    <button
                        onClick={handleApply}
                        className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-500 text-white rounded"
                    >
                        適用
                    </button>
                </div>
            </div>
        </div>
    );
};
