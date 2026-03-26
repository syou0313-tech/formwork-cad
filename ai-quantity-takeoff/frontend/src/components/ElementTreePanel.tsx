/**
 * ElementTreePanel - 左パネル: 部材階層ツリー表示
 * 
 * 機能:
 * - 部材タイプ別のツリー表示(柱・梁・壁・スラブ)
 * - 階層フィルター(1F, 2F, 3F...)
 * - レイヤーフィルター(L1_AI, L2_CONFIRMED)
 * - 検索ボックス(部材名・記号で検索)
 */

'use client';

import React, { useState, useMemo } from 'react';
import { Search, ChevronDown, ChevronRight, Layers, Filter } from 'lucide-react';

// 型定義
interface Object3D {
    id: string;
    type: 'column' | 'beam' | 'wall' | 'slab' | 'stair' | 'opening';
    position: [number, number, number];
    confidence: number;
    created_by: 'AI' | 'USER';
    layer?: 'L1_AI' | 'L2_CONFIRMED';
    floor?: string;
    name?: string;
}

interface ElementTreePanelProps {
    spatialObjects: Object3D[];
    selectedElementId: string | null;
    onElementSelect: (elementId: string) => void;
    /** 選択中の階（null = 全階） */
    selectedFloor?: string | null;
    /** 階選択変更時のコールバック */
    /** 階選択変更時のコールバック */
    onFloorSelect?: (floor: string | null) => void;
    /** 全フロールリスト（フィルタリング回避用） */
    availableFloors?: string[];
}

interface TreeNode {
    id: string;
    label: string;
    type: 'group' | 'element';
    children?: TreeNode[];
    element?: Object3D;
    count?: number;
}

// 部材タイプの日本語名
const TYPE_LABELS: Record<string, string> = {
    column: '柱',
    beam: '梁',
    wall: '壁',
    slab: 'スラブ',
    stair: '階段',
    opening: '開口',
};

// レイヤーの日本語名
const LAYER_LABELS: Record<string, string> = {
    L1_AI: 'AI検出',
    L2_CONFIRMED: '確認済み',
};

export const ElementTreePanel: React.FC<ElementTreePanelProps> = ({
    spatialObjects,
    selectedElementId,
    onElementSelect,
    selectedFloor: externalSelectedFloor,
    onFloorSelect,
    availableFloors,
}) => {
    const [searchQuery, setSearchQuery] = useState('');
    const [expandedNodes, setExpandedNodes] = useState<Set<string>>(new Set(['root']));
    const [selectedFloors, setSelectedFloors] = useState<Set<string>>(new Set());
    const [selectedLayers, setSelectedLayers] = useState<Set<string>>(new Set());
    const [showFilters, setShowFilters] = useState(false);

    // フロア一覧を取得
    const floors = useMemo(() => {
        // 親から全フロアリストが渡されている場合はそれを使用
        if (availableFloors && availableFloors.length > 0) {
            return availableFloors;
        }

        // フォールバック: 現在のオブジェクトから抽出（フィルタリングされていると一部消える可能性あり）
        const floorSet = new Set<string>();
        spatialObjects.forEach(obj => {
            if (obj.floor) floorSet.add(obj.floor);
        });
        return Array.from(floorSet).sort();
    }, [spatialObjects, availableFloors]);

    // レイヤー一覧を取得
    const layers = useMemo(() => {
        const layerSet = new Set<string>();
        spatialObjects.forEach(obj => {
            if (obj.layer) layerSet.add(obj.layer);
        });
        return Array.from(layerSet);
    }, [spatialObjects]);

    // フィルタリングされた部材
    const filteredObjects = useMemo(() => {
        return spatialObjects.filter(obj => {
            // 検索クエリでフィルタ
            if (searchQuery) {
                const query = searchQuery.toLowerCase();
                const name = obj.name?.toLowerCase() || '';
                const type = TYPE_LABELS[obj.type]?.toLowerCase() || '';
                if (!name.includes(query) && !type.includes(query)) {
                    return false;
                }
            }

            // フロアでフィルタ
            if (selectedFloors.size > 0 && obj.floor) {
                if (!selectedFloors.has(obj.floor)) return false;
            }

            // レイヤーでフィルタ
            if (selectedLayers.size > 0 && obj.layer) {
                if (!selectedLayers.has(obj.layer)) return false;
            }

            return true;
        });
    }, [spatialObjects, searchQuery, selectedFloors, selectedLayers]);

    // ツリー構造を構築
    const treeData = useMemo(() => {
        const tree: TreeNode = {
            id: 'root',
            label: '全ての部材',
            type: 'group',
            children: [],
        };

        // 部材タイプ別にグループ化
        const typeGroups: Record<string, Object3D[]> = {
            column: [],
            beam: [],
            wall: [],
            slab: [],
            stair: [],
        };

        filteredObjects.forEach(obj => {
            typeGroups[obj.type]?.push(obj);
        });

        // 各タイプのグループノードを作成
        Object.entries(typeGroups).forEach(([type, objects]) => {
            if (objects.length === 0) return;

            const typeNode: TreeNode = {
                id: `type-${type}`,
                label: TYPE_LABELS[type] || type,
                type: 'group',
                count: objects.length,
                children: [],
            };

            // フロア別にグループ化
            const floorGroups: Record<string, Object3D[]> = {};
            objects.forEach(obj => {
                const floor = obj.floor || '未分類';
                if (!floorGroups[floor]) floorGroups[floor] = [];
                floorGroups[floor].push(obj);
            });

            // 各フロアのグループノードを作成
            Object.entries(floorGroups).forEach(([floor, floorObjects]) => {
                const floorNode: TreeNode = {
                    id: `floor-${type}-${floor}`,
                    label: floor,
                    type: 'group',
                    count: floorObjects.length,
                    children: [],
                };

                // 部材ノードを作成
                floorObjects.forEach(obj => {
                    floorNode.children!.push({
                        id: obj.id,
                        label: obj.name || `${TYPE_LABELS[obj.type]}-${obj.id.slice(0, 8)}`,
                        type: 'element',
                        element: obj,
                    });
                });

                typeNode.children!.push(floorNode);
            });

            tree.children!.push(typeNode);
        });

        return tree;
    }, [filteredObjects]);

    // ノードの展開/折りたたみ
    const toggleNode = (nodeId: string) => {
        setExpandedNodes(prev => {
            const next = new Set(prev);
            if (next.has(nodeId)) {
                next.delete(nodeId);
            } else {
                next.add(nodeId);
            }
            return next;
        });
    };

    // フロアフィルターのトグル
    const toggleFloor = (floor: string) => {
        setSelectedFloors(prev => {
            const next = new Set(prev);
            if (next.has(floor)) {
                next.delete(floor);
            } else {
                next.add(floor);
            }
            return next;
        });
    };

    // レイヤーフィルターのトグル
    const toggleLayer = (layer: string) => {
        setSelectedLayers(prev => {
            const next = new Set(prev);
            if (next.has(layer)) {
                next.delete(layer);
            } else {
                next.add(layer);
            }
            return next;
        });
    };

    // ツリーノードをレンダリング
    const renderTreeNode = (node: TreeNode, level: number = 0): React.ReactNode => {
        const isExpanded = expandedNodes.has(node.id);
        const isSelected = node.element && node.element.id === selectedElementId;
        const hasChildren = node.children && node.children.length > 0;

        return (
            <div key={node.id} className="select-none">
                <div
                    className={`flex items-center gap-2 px-2 py-1.5 cursor-pointer hover:bg-gray-700 rounded ${isSelected ? 'bg-blue-600 text-white' : ''
                        }`}
                    style={{ paddingLeft: `${level * 16 + 8}px` }}
                    onClick={() => {
                        if (node.type === 'group') {
                            toggleNode(node.id);
                        } else if (node.element) {
                            onElementSelect(node.element.id);
                        }
                    }}
                >
                    {hasChildren && (
                        <span className="flex-shrink-0">
                            {isExpanded ? (
                                <ChevronDown className="w-4 h-4" />
                            ) : (
                                <ChevronRight className="w-4 h-4" />
                            )}
                        </span>
                    )}
                    {!hasChildren && <span className="w-4" />}

                    <span className="flex-1 truncate text-sm">
                        {node.label}
                        {node.count !== undefined && (
                            <span className="ml-2 text-xs text-gray-400">({node.count})</span>
                        )}
                    </span>

                    {node.element && node.element.layer && (
                        <span className={`text-xs px-1.5 py-0.5 rounded ${node.element.layer === 'L1_AI'
                            ? 'bg-yellow-600 text-white'
                            : 'bg-green-600 text-white'
                            }`}>
                            {LAYER_LABELS[node.element.layer]}
                        </span>
                    )}
                </div>

                {hasChildren && isExpanded && (
                    <div>
                        {node.children!.map(child => renderTreeNode(child, level + 1))}
                    </div>
                )}
            </div>
        );
    };

    return (
        <div className="h-full flex flex-col bg-gray-800 text-white">
            {/* 図面・ページ選択 (最上部に配置) */}
            <div className="p-4 border-b border-gray-700">
                <div className="grid grid-cols-2 gap-2">
                    <button
                        onClick={() => (window as any).togglePanel?.('drawingSelector')}
                        className="flex items-center justify-center gap-2 px-3 py-2 bg-blue-600 hover:bg-blue-700 rounded text-sm font-medium"
                    >
                        📄 図面選択
                    </button>
                    <button
                        onClick={() => (window as any).togglePanel?.('pageSelector')}
                        className="flex items-center justify-center gap-2 px-3 py-2 bg-blue-600 hover:bg-blue-700 rounded text-sm font-medium"
                    >
                        📑 ページ選択
                    </button>
                </div>
            </div>

            {/* タイトル */}
            <div className="p-4 pb-0">
                <h2 className="text-lg font-semibold">部材一覧</h2>
            </div>

            {/* 検索・フィルター */}
            <div className="p-4 border-b border-gray-700">
                {/* 検索ボックス */}
                <div className="relative mb-3">
                    <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 w-4 h-4 text-gray-400" />
                    <input
                        type="text"
                        placeholder="部材を検索..."
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                        className="w-full pl-10 pr-3 py-2 bg-gray-700 border border-gray-600 rounded text-sm focus:outline-none focus:border-blue-500"
                    />
                </div>

                {/* フィルターボタン */}
                <button
                    onClick={() => setShowFilters(!showFilters)}
                    className="flex items-center gap-2 px-3 py-1.5 bg-gray-700 hover:bg-gray-600 rounded text-sm w-full"
                >
                    <Filter className="w-4 h-4" />
                    <span>フィルター</span>
                    {(selectedFloors.size > 0 || selectedLayers.size > 0) && (
                        <span className="ml-auto bg-blue-600 text-white text-xs px-2 py-0.5 rounded-full">
                            {selectedFloors.size + selectedLayers.size}
                        </span>
                    )}
                </button>

                {/* フィルターパネル */}
                {showFilters && (
                    <div className="mt-3 p-3 bg-gray-700 rounded space-y-3">
                        {/* フロアフィルター（親コンポーネント連携） */}
                        {floors.length > 0 && (
                            <div>
                                <div className="text-xs font-semibold mb-2 text-gray-300">フロア選択</div>
                                <div className="flex flex-wrap gap-2">
                                    {/* 全階ボタン */}
                                    <button
                                        onClick={() => {
                                            onFloorSelect?.(null);
                                            setSelectedFloors(new Set());
                                        }}
                                        className={`px-2 py-1 text-xs rounded ${externalSelectedFloor === null && selectedFloors.size === 0
                                            ? 'bg-blue-600 text-white'
                                            : 'bg-gray-600 hover:bg-gray-500'
                                            }`}
                                    >
                                        全階
                                    </button>
                                    {floors.map(floor => (
                                        <button
                                            key={floor}
                                            onClick={() => {
                                                onFloorSelect?.(floor);
                                                setSelectedFloors(new Set([floor]));
                                            }}
                                            className={`px-2 py-1 text-xs rounded ${externalSelectedFloor === floor || selectedFloors.has(floor)
                                                ? 'bg-blue-600 text-white'
                                                : 'bg-gray-600 hover:bg-gray-500'
                                                }`}
                                        >
                                            {floor}
                                        </button>
                                    ))}
                                </div>
                            </div>
                        )}

                        {/* レイヤーフィルター */}
                        {layers.length > 0 && (
                            <div>
                                <div className="text-xs font-semibold mb-2 text-gray-300">レイヤー</div>
                                <div className="flex flex-wrap gap-2">
                                    {layers.map(layer => (
                                        <button
                                            key={layer}
                                            onClick={() => toggleLayer(layer)}
                                            className={`px-2 py-1 text-xs rounded ${selectedLayers.has(layer)
                                                ? 'bg-blue-600 text-white'
                                                : 'bg-gray-600 hover:bg-gray-500'
                                                }`}
                                        >
                                            {LAYER_LABELS[layer] || layer}
                                        </button>
                                    ))}
                                </div>
                            </div>
                        )}
                    </div>
                )}
            </div>

            {/* ツリー表示 */}
            <div className="flex-1 overflow-y-auto p-2">
                {treeData.children && treeData.children.length > 0 ? (
                    <div>
                        {treeData.children.map(child => renderTreeNode(child, 0))}
                    </div>
                ) : (
                    <div className="text-center text-gray-400 text-sm mt-8">
                        部材が見つかりません
                    </div>
                )}
            </div>

            {/* フッター: 統計情報 */}
            <div className="p-3 border-t border-gray-700 text-xs text-gray-400">
                <div className="flex justify-between">
                    <span>表示中:</span>
                    <span className="font-semibold text-white">{filteredObjects.length}件</span>
                </div>
                <div className="flex justify-between mt-1">
                    <span>全体:</span>
                    <span className="font-semibold text-white">{spatialObjects.length}件</span>
                </div>
            </div>
        </div>
    );
};

export default ElementTreePanel;
