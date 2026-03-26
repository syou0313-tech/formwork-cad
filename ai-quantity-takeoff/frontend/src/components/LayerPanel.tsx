import React, { useState } from 'react';
import { Eye, EyeOff, Lock, Unlock, Plus, Trash2, Layers } from 'lucide-react';
import { Layer } from '@/store/canvasStore'; // Import Layer interface from store

interface LayerPanelProps {
    layers: Layer[];
    activeLayerId: string;
    onToggleVisible: (id: string) => void;
    onToggleLock: (id: string) => void;
    onSetActive: (id: string) => void;
    onAddLayer: (name: string) => void;
    onDeleteLayer: (id: string) => void;
    onUpdateLayerColor: (id: string, color: string) => void;
}

export default function LayerPanel({
    layers,
    activeLayerId,
    onToggleVisible,
    onToggleLock,
    onSetActive,
    onAddLayer,
    onDeleteLayer,
    onUpdateLayerColor
}: LayerPanelProps) {
    const [newLayerName, setNewLayerName] = useState('');
    const [isAdding, setIsAdding] = useState(false);

    const handleAdd = (e: React.FormEvent) => {
        e.preventDefault();
        if (newLayerName.trim()) {
            onAddLayer(newLayerName.trim());
            setNewLayerName('');
            setIsAdding(false);
        }
    };

    return (
        <div className="absolute top-20 right-4 z-10 bg-white rounded-lg shadow-xl border border-gray-200 w-64 flex flex-col max-h-[500px]">
            <div className="p-3 border-b border-gray-200 flex justify-between items-center bg-gray-50 rounded-t-lg">
                <div className="flex items-center gap-2 font-semibold text-gray-700">
                    <Layers className="w-4 h-4" />
                    <span>レイヤー</span>
                </div>
                <button
                    onClick={() => setIsAdding(true)}
                    className="p-1 hover:bg-gray-200 rounded text-gray-600"
                    title="新規レイヤー"
                >
                    <Plus className="w-4 h-4" />
                </button>
            </div>

            <div className="flex-1 overflow-y-auto p-2 space-y-1">
                {isAdding && (
                    <form onSubmit={handleAdd} className="mb-2 p-1">
                        <input
                            type="text"
                            value={newLayerName}
                            onChange={(e) => setNewLayerName(e.target.value)}
                            placeholder="レイヤー名"
                            className="w-full px-2 py-1 text-sm border rounded focus:ring-2 focus:ring-blue-500 outline-none"
                            autoFocus
                            onBlur={() => !newLayerName && setIsAdding(false)}
                        />
                    </form>
                )}

                {layers.slice().reverse().map((layer) => (
                    <div
                        key={layer.id}
                        className={`flex items-center gap-2 p-2 rounded cursor-pointer transition-colors border ${activeLayerId === layer.id
                            ? 'bg-blue-50 border-blue-200'
                            : 'hover:bg-gray-50 border-transparent'
                            }`}
                        onClick={() => onSetActive(layer.id)}
                    >
                        {/* Status Icons */}
                        <div className="flex gap-1">
                            <button
                                onClick={(e) => {
                                    e.stopPropagation();
                                    onToggleVisible(layer.id);
                                }}
                                className={`p-1 rounded hover:bg-gray-200 ${layer.visible ? 'text-gray-600' : 'text-gray-400'
                                    }`}
                                title={layer.visible ? '非表示' : '表示'}
                            >
                                {layer.visible ? <Eye className="w-3 h-3" /> : <EyeOff className="w-3 h-3" />}
                            </button>
                            <button
                                onClick={(e) => {
                                    e.stopPropagation();
                                    onToggleLock(layer.id);
                                }}
                                className={`p-1 rounded hover:bg-gray-200 ${layer.locked ? 'text-red-500' : 'text-gray-300'
                                    }`}
                                title={layer.locked ? 'ロック解除' : 'ロック'}
                            >
                                {layer.locked ? <Lock className="w-3 h-3" /> : <Unlock className="w-3 h-3" />}
                            </button>
                        </div>

                        {/* Color Indicator */}
                        <input
                            type="color"
                            value={layer.color}
                            onChange={(e) => onUpdateLayerColor(layer.id, e.target.value)}
                            className="w-4 h-4 p-0 border-none rounded cursor-pointer bg-transparent"
                            onClick={(e) => e.stopPropagation()}
                            aria-label={`レイヤー「${layer.name}」の色変更`}
                        />

                        {/* Name */}
                        <span className={`flex-1 text-sm truncate ${activeLayerId === layer.id ? 'font-medium text-blue-700' : 'text-gray-700'
                            }`}>
                            {layer.name}
                        </span>

                        {/* Delete Action (Protect 'default') */}
                        {layer.id !== 'default' && (
                            <button
                                onClick={(e) => {
                                    e.stopPropagation();
                                    if (confirm(`レイヤー「${layer.name}」を削除しますか？\n含まれる図形も削除されます。`)) {
                                        onDeleteLayer(layer.id);
                                    }
                                }}
                                className="p-1 text-gray-400 hover:text-red-500 hover:bg-red-50 rounded opacity-0 group-hover:opacity-100 transition-opacity"
                                aria-label={`レイヤー「${layer.name}」を削除`}
                            >
                                <Trash2 className="w-3 h-3" />
                            </button>
                        )}
                    </div>
                ))}
            </div>
        </div>
    );
}
