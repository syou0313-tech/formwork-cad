/**
 * レイヤーマネージャーコンポーネント
 * 積算士の実務に基づいたレイヤー管理を行う
 * - 15種類のデフォルトレイヤー
 * - カスタムレイヤー追加機能
 * - 積算対象の選択
 */

'use client';

import React, { useState } from 'react';
import {
    Layers, Eye, EyeOff, Lock, Unlock, Plus, Trash2, Calculator,
    ChevronDown, ChevronRight, Settings, RefreshCw
} from 'lucide-react';
import { useLayerManagement, Layer, ElementType, DEFAULT_LAYERS } from '@/hooks/useLayerManagement';

interface LayerManagerProps {
    projectId: string;
    onLayerChange?: (layerId: string) => void;
    onVisibilityChange?: (layerId: string, visible: boolean) => void;
}

export default function LayerManager({
    projectId,
    onLayerChange,
    onVisibilityChange,
}: LayerManagerProps) {
    const [isAddingLayer, setIsAddingLayer] = useState(false);
    const [newLayerName, setNewLayerName] = useState('');
    const [newLayerColor, setNewLayerColor] = useState('#ffffff');
    const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({
        reference: true,
        structure: true,
        work: true,
        system: false,
    });

    const {
        layers,
        activeLayer,
        activeLayerId,
        setActiveLayerId,
        estimationTargetLayers,
        toggleLayerVisibility,
        toggleLayerLock,
        toggleEstimationTarget,
        addCustomLayer,
        removeLayer,
        resetToDefault,
        isLoading,
    } = useLayerManagement(projectId);

    // レイヤーをグループ分け
    const groupedLayers = {
        reference: layers.filter(l => ['L0_BACKGROUND', 'L1_FRAME', 'L2_GRID_LINE', 'L3_DIMENSION'].includes(l.layerId)),
        structure: layers.filter(l => ['L4_COLUMN', 'L5_BEAM', 'L6_WALL', 'L7_SLAB', 'L8_OPENING', 'L9_EQUIPMENT'].includes(l.layerId)),
        work: layers.filter(l => ['L10_MEMO', 'L14_MANUAL'].includes(l.layerId) || l.layerId === 'L_CUSTOM'),
        system: layers.filter(l => ['L11_VECTOR', 'L12_AI_DETECTED', 'L13_CONFIRMED'].includes(l.layerId)),
    };

    const toggleGroup = (groupId: string) => {
        setExpandedGroups(prev => ({ ...prev, [groupId]: !prev[groupId] }));
    };

    const handleAddLayer = () => {
        if (!newLayerName.trim()) {
            alert('レイヤー名を入力してください');
            return;
        }
        addCustomLayer(newLayerName.trim(), newLayerColor);
        setNewLayerName('');
        setNewLayerColor('#ffffff');
        setIsAddingLayer(false);
    };

    const handleLayerClick = (layerId: string) => {
        setActiveLayerId(layerId);
        onLayerChange?.(layerId);
    };

    const handleVisibilityToggle = (layerId: string) => {
        toggleLayerVisibility(layerId);
        const layer = layers.find(l => l.id === layerId);
        onVisibilityChange?.(layerId, !layer?.visible);
    };

    // レイヤーアイテムのレンダリング
    const renderLayerItem = (layer: Layer) => (
        <div
            key={layer.id}
            className={`flex items-center gap-2 px-2 py-1.5 rounded cursor-pointer transition-colors ${activeLayerId === layer.id
                    ? 'bg-blue-100 border border-blue-400'
                    : 'hover:bg-gray-100'
                }`}
            onClick={() => handleLayerClick(layer.id)}
        >
            {/* レイヤー色インジケーター */}
            <div
                className="w-4 h-4 rounded border border-gray-300"
                style={{ backgroundColor: layer.color }}
            />

            {/* レイヤー名 */}
            <span className="flex-1 text-sm truncate" title={layer.description}>
                {layer.name}
            </span>

            {/* 積算対象チェックボックス */}
            <button
                onClick={(e) => {
                    e.stopPropagation();
                    toggleEstimationTarget(layer.id);
                }}
                className={`p-1 rounded transition-colors ${layer.isEstimationTarget
                        ? 'text-green-600 bg-green-50 hover:bg-green-100'
                        : 'text-gray-400 hover:text-gray-600 hover:bg-gray-100'
                    }`}
                title={layer.isEstimationTarget ? '積算対象' : '積算対象外'}
            >
                <Calculator className="w-3.5 h-3.5" />
            </button>

            {/* 表示/非表示ボタン */}
            <button
                onClick={(e) => {
                    e.stopPropagation();
                    handleVisibilityToggle(layer.id);
                }}
                className={`p-1 rounded transition-colors ${layer.visible
                        ? 'text-blue-600 hover:bg-blue-50'
                        : 'text-gray-300 hover:text-gray-600 hover:bg-gray-100'
                    }`}
                title={layer.visible ? '表示中' : '非表示'}
            >
                {layer.visible ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
            </button>

            {/* ロックボタン */}
            <button
                onClick={(e) => {
                    e.stopPropagation();
                    toggleLayerLock(layer.id);
                }}
                className={`p-1 rounded transition-colors ${layer.locked
                        ? 'text-orange-500 hover:bg-orange-50'
                        : 'text-gray-300 hover:text-gray-600 hover:bg-gray-100'
                    }`}
                title={layer.locked ? 'ロック中' : 'ロック解除'}
            >
                {layer.locked ? <Lock className="w-3.5 h-3.5" /> : <Unlock className="w-3.5 h-3.5" />}
            </button>

            {/* 削除ボタン（カスタムレイヤーのみ） */}
            {!layer.isDefault && (
                <button
                    onClick={(e) => {
                        e.stopPropagation();
                        if (confirm(`「${layer.name}」レイヤーを削除しますか？`)) {
                            removeLayer(layer.id);
                        }
                    }}
                    className="p-1 rounded text-gray-300 hover:text-red-600 hover:bg-red-50 transition-colors"
                    title="削除"
                >
                    <Trash2 className="w-3.5 h-3.5" />
                </button>
            )}
        </div>
    );

    // グループのレンダリング
    const renderGroup = (groupId: string, title: string, layers: Layer[], color: string) => (
        <div key={groupId} className="mb-2">
            <button
                onClick={() => toggleGroup(groupId)}
                className={`w-full flex items-center gap-2 px-2 py-1.5 text-sm font-medium rounded transition-colors ${color}`}
            >
                {expandedGroups[groupId] ? (
                    <ChevronDown className="w-4 h-4" />
                ) : (
                    <ChevronRight className="w-4 h-4" />
                )}
                <span>{title}</span>
                <span className="text-xs text-gray-500">({layers.length})</span>
            </button>
            {expandedGroups[groupId] && (
                <div className="pl-2 mt-1 space-y-1">
                    {layers.map(renderLayerItem)}
                </div>
            )}
        </div>
    );

    return (
        <div className="bg-white border border-gray-200 rounded-lg shadow-sm h-full flex flex-col">
            {/* ヘッダー */}
            <div className="px-4 py-3 border-b border-gray-200 bg-gray-50 flex items-center justify-between">
                <div className="flex items-center gap-2">
                    <Layers className="w-5 h-5 text-blue-600" />
                    <h3 className="font-semibold text-gray-900">レイヤー管理</h3>
                </div>
                <div className="flex items-center gap-1">
                    <button
                        onClick={resetToDefault}
                        className="p-1.5 rounded hover:bg-gray-200 transition-colors"
                        title="デフォルトに戻す"
                    >
                        <RefreshCw className="w-4 h-4 text-gray-600" />
                    </button>
                    <button
                        onClick={() => setIsAddingLayer(true)}
                        className="p-1.5 rounded bg-blue-100 hover:bg-blue-200 transition-colors"
                        title="レイヤー追加"
                    >
                        <Plus className="w-4 h-4 text-blue-600" />
                    </button>
                </div>
            </div>

            {/* 積算対象サマリー */}
            <div className="px-4 py-2 bg-green-50 border-b border-green-200 flex items-center gap-2">
                <Calculator className="w-4 h-4 text-green-600" />
                <span className="text-sm text-green-700">
                    積算対象: <strong>{estimationTargetLayers.length}</strong> レイヤー
                </span>
            </div>

            {/* レイヤーリスト */}
            <div className="flex-1 overflow-y-auto p-2">
                {isLoading ? (
                    <div className="text-center py-4 text-gray-500">読み込み中...</div>
                ) : (
                    <>
                        {renderGroup('reference', '📐 参照レイヤー', groupedLayers.reference, 'bg-gray-100 hover:bg-gray-200 text-gray-700')}
                        {renderGroup('structure', '🏗️ 躯体レイヤー', groupedLayers.structure, 'bg-blue-50 hover:bg-blue-100 text-blue-700')}
                        {renderGroup('work', '✏️ 作業レイヤー', groupedLayers.work, 'bg-orange-50 hover:bg-orange-100 text-orange-700')}
                        {renderGroup('system', '⚙️ システムレイヤー', groupedLayers.system, 'bg-purple-50 hover:bg-purple-100 text-purple-700')}
                    </>
                )}
            </div>

            {/* カスタムレイヤー追加ダイアログ */}
            {isAddingLayer && (
                <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
                    <div className="bg-white rounded-lg shadow-xl p-6 w-80">
                        <h4 className="text-lg font-semibold mb-4">レイヤー追加</h4>
                        <div className="space-y-4">
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">
                                    レイヤー名
                                </label>
                                <input
                                    type="text"
                                    value={newLayerName}
                                    onChange={(e) => setNewLayerName(e.target.value)}
                                    placeholder="例: チェック用メモ"
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                                    autoFocus
                                />
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-1">
                                    レイヤー色
                                </label>
                                <div className="flex items-center gap-2">
                                    <input
                                        type="color"
                                        value={newLayerColor}
                                        onChange={(e) => setNewLayerColor(e.target.value)}
                                        className="w-10 h-10 rounded border border-gray-300 cursor-pointer"
                                    />
                                    <input
                                        type="text"
                                        value={newLayerColor}
                                        onChange={(e) => setNewLayerColor(e.target.value)}
                                        className="flex-1 px-3 py-2 border border-gray-300 rounded-lg text-sm"
                                    />
                                </div>
                            </div>
                        </div>
                        <div className="flex justify-end gap-2 mt-6">
                            <button
                                onClick={() => setIsAddingLayer(false)}
                                className="px-4 py-2 text-gray-600 hover:bg-gray-100 rounded-lg transition-colors"
                            >
                                キャンセル
                            </button>
                            <button
                                onClick={handleAddLayer}
                                className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
                            >
                                追加
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* アクティブレイヤー情報 */}
            {activeLayer && (
                <div className="px-4 py-3 border-t border-gray-200 bg-gray-50">
                    <div className="flex items-center gap-2">
                        <div
                            className="w-4 h-4 rounded border border-gray-300"
                            style={{ backgroundColor: activeLayer.color }}
                        />
                        <span className="text-sm font-medium">現在のレイヤー:</span>
                        <span className="text-sm text-blue-600">{activeLayer.name}</span>
                    </div>
                </div>
            )}
        </div>
    );
}
