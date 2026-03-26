import React, { useState, useEffect } from 'react';
import { X, Save, Settings } from 'lucide-react';

interface SettingsDialogProps {
    isOpen: boolean;
    onClose: () => void;
    gridSize: number;
    snapThreshold: number;
    onSave: (newGridSize: number, newSnapThreshold: number) => void;
}

export default function SettingsDialog({ isOpen, onClose, gridSize, snapThreshold, onSave }: SettingsDialogProps) {
    const [localGridSize, setLocalGridSize] = useState(gridSize);
    const [localSnapThreshold, setLocalSnapThreshold] = useState(snapThreshold);

    useEffect(() => {
        if (isOpen) {
            setLocalGridSize(gridSize);
            setLocalSnapThreshold(snapThreshold);
        }
    }, [isOpen, gridSize, snapThreshold]);

    if (!isOpen) return null;

    const handleSave = () => {
        onSave(localGridSize, localSnapThreshold);
        onClose();
    };

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50">
            <div className="bg-white rounded-lg shadow-xl w-full max-w-md p-6 animate-in fade-in zoom-in-95 duration-200">
                <div className="flex justify-between items-center mb-6">
                    <div className="flex items-center gap-2 text-gray-800">
                        <Settings className="w-6 h-6" />
                        <h2 className="text-xl font-bold">設定</h2>
                    </div>
                    <button onClick={onClose} className="text-gray-500 hover:text-gray-700 transition-colors" aria-label="閉じる">
                        <X className="w-6 h-6" />
                    </button>
                </div>

                <div className="space-y-6">
                    <div>
                        <label htmlFor="grid-size" className="block text-sm font-medium text-gray-700 mb-1">
                            グリッドサイズ (px)
                        </label>
                        <p className="text-xs text-gray-500 mb-2">背景グリッドの間隔を設定します。</p>
                        <input
                            id="grid-size"
                            type="number"
                            min="10"
                            max="500"
                            value={localGridSize}
                            onChange={(e) => setLocalGridSize(Number(e.target.value))}
                            className="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                            aria-label="グリッドサイズ"
                        />
                    </div>

                    <div>
                        <label htmlFor="snap-threshold" className="block text-sm font-medium text-gray-700 mb-1">
                            スナップ閾値 (px)
                        </label>
                        <p className="text-xs text-gray-500 mb-2">スナップ機能が反応する距離を設定します。</p>
                        <input
                            id="snap-threshold"
                            type="number"
                            min="1"
                            max="50"
                            value={localSnapThreshold}
                            onChange={(e) => setLocalSnapThreshold(Number(e.target.value))}
                            className="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                            aria-label="スナップ閾値"
                        />
                    </div>
                </div>

                <div className="mt-8 flex justify-end gap-3">
                    <button
                        onClick={onClose}
                        className="px-4 py-2 text-gray-600 hover:bg-gray-100 rounded-md transition-colors"
                    >
                        キャンセル
                    </button>
                    <button
                        onClick={handleSave}
                        className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-md shadow transition-colors"
                    >
                        <Save className="w-4 h-4" />
                        <span>保存して適用</span>
                    </button>
                </div>
            </div>
        </div>
    );
}
