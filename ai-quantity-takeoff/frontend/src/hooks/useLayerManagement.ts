/**
 * レイヤー管理フック
 * 積算士の実務に基づいたレイヤー構造を管理する
 */

import { useState, useCallback, useMemo } from 'react';
import useSWR, { mutate } from 'swr';

// --- レイヤー型定義 ---

/**
 * レイヤーID
 * 積算士の実務に基づいた分類
 */
export type LayerId =
    | 'L0_BACKGROUND'    // 図面背景（PNG/PDF画像）
    | 'L1_FRAME'         // 図面枠・タイトルブロック
    | 'L2_GRID_LINE'     // 通り芯（X1, Y1等）
    | 'L3_DIMENSION'     // 寸法線・引出線・注記
    | 'L4_COLUMN'        // 躯体：柱
    | 'L5_BEAM'          // 躯体：梁
    | 'L6_WALL'          // 躯体：壁
    | 'L7_SLAB'          // 躯体：スラブ
    | 'L8_OPENING'       // 開口（ドア・窓・設備開口）
    | 'L9_EQUIPMENT'     // 設備（配管・ダクト・機器）
    | 'L10_MEMO'         // メモ・注記（ユーザー追加）
    | 'L11_VECTOR'       // PDFから抽出したベクター
    | 'L12_AI_DETECTED'  // AI検出結果（候補）
    | 'L13_CONFIRMED'    // 確定済み部材
    | 'L14_MANUAL'       // 手動作図
    | 'L_CUSTOM';        // ユーザー追加レイヤー

/**
 * レイヤー定義
 */
export interface Layer {
    id: string;                    // ユニークID（カスタムレイヤー用）
    layerId: LayerId | string;     // レイヤー種別（カスタムはL_CUSTOM+番号）
    name: string;                  // 表示名
    visible: boolean;              // 表示/非表示
    locked: boolean;               // ロック状態
    color: string;                 // レイヤー色（線色）
    opacity: number;               // 透明度 (0-1)
    isEstimationTarget: boolean;   // 積算対象フラグ
    order: number;                 // 描画順序（小さい方が下）
    isDefault: boolean;            // デフォルトレイヤーか
    description?: string;          // 説明
}

/**
 * デフォルトレイヤー設定
 * 積算士の実務に基づいた初期レイヤー構成
 */
export const DEFAULT_LAYERS: Layer[] = [
    // === 背景・参照用レイヤー ===
    { id: 'layer-0', layerId: 'L0_BACKGROUND', name: '背景', visible: true, locked: true, color: '#666666', opacity: 1, isEstimationTarget: false, order: 0, isDefault: true, description: '図面画像（PNG/PDF）' },
    { id: 'layer-1', layerId: 'L1_FRAME', name: '図面枠', visible: true, locked: true, color: '#888888', opacity: 0.5, isEstimationTarget: false, order: 1, isDefault: true, description: 'タイトルブロック・図面枠線' },
    { id: 'layer-2', layerId: 'L2_GRID_LINE', name: '通り芯', visible: true, locked: false, color: '#ff00ff', opacity: 0.7, isEstimationTarget: false, order: 2, isDefault: true, description: 'X1, Y1などの通り芯' },
    { id: 'layer-3', layerId: 'L3_DIMENSION', name: '寸法線', visible: true, locked: true, color: '#ffffff', opacity: 0.8, isEstimationTarget: false, order: 3, isDefault: true, description: '寸法・引出線・文字注記' },

    // === 躯体レイヤー（積算対象） ===
    { id: 'layer-4', layerId: 'L4_COLUMN', name: '柱', visible: true, locked: false, color: '#ff0000', opacity: 1, isEstimationTarget: true, order: 10, isDefault: true, description: '柱の断面・位置' },
    { id: 'layer-5', layerId: 'L5_BEAM', name: '梁', visible: true, locked: false, color: '#00ff00', opacity: 1, isEstimationTarget: true, order: 11, isDefault: true, description: '梁の断面・位置' },
    { id: 'layer-6', layerId: 'L6_WALL', name: '壁', visible: true, locked: false, color: '#0000ff', opacity: 1, isEstimationTarget: true, order: 12, isDefault: true, description: '壁の断面・位置' },
    { id: 'layer-7', layerId: 'L7_SLAB', name: 'スラブ', visible: true, locked: false, color: '#ffff00', opacity: 0.8, isEstimationTarget: true, order: 13, isDefault: true, description: 'スラブ範囲' },

    // === 控除・設備レイヤー ===
    { id: 'layer-8', layerId: 'L8_OPENING', name: '開口', visible: true, locked: false, color: '#ff6600', opacity: 1, isEstimationTarget: true, order: 20, isDefault: true, description: 'ドア・窓・設備開口（控除用）' },
    { id: 'layer-9', layerId: 'L9_EQUIPMENT', name: '設備', visible: true, locked: true, color: '#00ffff', opacity: 0.6, isEstimationTarget: false, order: 21, isDefault: true, description: '配管・ダクト・機器' },

    // === 作業用レイヤー ===
    { id: 'layer-10', layerId: 'L10_MEMO', name: 'メモ', visible: true, locked: false, color: '#ffcc00', opacity: 1, isEstimationTarget: false, order: 30, isDefault: true, description: '積算士の注記・メモ' },

    // === システムレイヤー ===
    { id: 'layer-11', layerId: 'L11_VECTOR', name: 'ベクター', visible: true, locked: false, color: '#333333', opacity: 1, isEstimationTarget: false, order: 5, isDefault: true, description: 'PDFから抽出したベクター' },
    { id: 'layer-12', layerId: 'L12_AI_DETECTED', name: 'AI検出', visible: true, locked: false, color: '#00ff88', opacity: 0.8, isEstimationTarget: false, order: 40, isDefault: true, description: 'AI検出結果（候補）' },
    { id: 'layer-13', layerId: 'L13_CONFIRMED', name: '確定済み', visible: true, locked: false, color: '#0088ff', opacity: 1, isEstimationTarget: true, order: 41, isDefault: true, description: '確定した部材' },
    { id: 'layer-14', layerId: 'L14_MANUAL', name: '手動作図', visible: true, locked: false, color: '#ff8800', opacity: 1, isEstimationTarget: true, order: 42, isDefault: true, description: 'ユーザーが手動で作図' },
];

// 互換性のための型エイリアス
export type ElementStatus = 'ai_suggestion' | 'confirmed' | 'manual';
export type ElementType = 'column' | 'beam' | 'wall' | 'slab';

export interface LayerElement {
    id: number;
    project_id: string;
    layer: string;
    status: ElementStatus;
    confidence?: number;
    edited_by_user: boolean;
    created_at: string;
    updated_at: string;
}

export interface FilterCriteria {
    element_type?: ElementType;
    layer?: string;
    status?: ElementStatus;
    min_confidence?: number;
}

export interface LayerData {
    column: LayerElement[];
    beam: LayerElement[];
    wall: LayerElement[];
    slab: LayerElement[];
}

// --- API関数 ---

const fetcher = async (url: string) => {
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to fetch');
    return res.json();
};

/**
 * レイヤー管理フック
 */
export function useLayerManagement(projectId: string) {
    // レイヤー状態（ローカルストレージから復元）
    const [layers, setLayers] = useState<Layer[]>(() => {
        if (typeof window !== 'undefined') {
            const saved = localStorage.getItem(`layers_${projectId}`);
            if (saved) {
                try {
                    return JSON.parse(saved);
                } catch {
                    return [...DEFAULT_LAYERS];
                }
            }
        }
        return [...DEFAULT_LAYERS];
    });

    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [activeLayerId, setActiveLayerId] = useState<string>('layer-14'); // デフォルトは手動作図

    const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

    // L1 (AI候補) データの取得
    const {
        data: l1Data,
        error: l1Error,
        isLoading: l1Loading,
    } = useSWR<LayerData>(
        projectId ? `${apiBase}/api/projects/${projectId}/layers/L1_AI` : null,
        fetcher
    );

    // L2 (確定) データの取得
    const {
        data: l2Data,
        error: l2Error,
        isLoading: l2Loading,
    } = useSWR<LayerData>(
        projectId ? `${apiBase}/api/projects/${projectId}/layers/L2_CONFIRMED` : null,
        fetcher
    );

    // === レイヤー操作関数 ===

    /**
     * レイヤーを保存（ローカルストレージ）
     */
    const saveLayers = useCallback((newLayers: Layer[]) => {
        setLayers(newLayers);
        if (typeof window !== 'undefined') {
            localStorage.setItem(`layers_${projectId}`, JSON.stringify(newLayers));
        }
    }, [projectId]);

    /**
     * レイヤーの表示/非表示を切り替え
     */
    const toggleLayerVisibility = useCallback((layerId: string) => {
        setLayers(prev => {
            const newLayers = prev.map(layer =>
                layer.id === layerId ? { ...layer, visible: !layer.visible } : layer
            );
            saveLayers(newLayers);
            return newLayers;
        });
    }, [saveLayers]);

    /**
     * レイヤーのロック状態を切り替え
     */
    const toggleLayerLock = useCallback((layerId: string) => {
        setLayers(prev => {
            const newLayers = prev.map(layer =>
                layer.id === layerId ? { ...layer, locked: !layer.locked } : layer
            );
            saveLayers(newLayers);
            return newLayers;
        });
    }, [saveLayers]);

    /**
     * レイヤーの積算対象フラグを切り替え
     */
    const toggleEstimationTarget = useCallback((layerId: string) => {
        setLayers(prev => {
            const newLayers = prev.map(layer =>
                layer.id === layerId ? { ...layer, isEstimationTarget: !layer.isEstimationTarget } : layer
            );
            saveLayers(newLayers);
            return newLayers;
        });
    }, [saveLayers]);

    /**
     * 新しいカスタムレイヤーを追加
     */
    const addCustomLayer = useCallback((name: string, color: string = '#ffffff') => {
        const newId = `layer-custom-${Date.now()}`;
        const maxOrder = Math.max(...layers.map(l => l.order));

        const newLayer: Layer = {
            id: newId,
            layerId: 'L_CUSTOM',
            name,
            visible: true,
            locked: false,
            color,
            opacity: 1,
            isEstimationTarget: true,
            order: maxOrder + 1,
            isDefault: false,
            description: 'ユーザー追加レイヤー'
        };

        setLayers(prev => {
            const newLayers = [...prev, newLayer];
            saveLayers(newLayers);
            return newLayers;
        });

        return newLayer;
    }, [layers, saveLayers]);

    /**
     * レイヤーを削除（カスタムレイヤーのみ）
     */
    const removeLayer = useCallback((layerId: string) => {
        setLayers(prev => {
            const layer = prev.find(l => l.id === layerId);
            if (layer?.isDefault) {
                console.warn('デフォルトレイヤーは削除できません');
                return prev;
            }
            const newLayers = prev.filter(l => l.id !== layerId);
            saveLayers(newLayers);
            return newLayers;
        });
    }, [saveLayers]);

    /**
     * レイヤー名を変更
     */
    const renameLayer = useCallback((layerId: string, newName: string) => {
        setLayers(prev => {
            const newLayers = prev.map(layer =>
                layer.id === layerId ? { ...layer, name: newName } : layer
            );
            saveLayers(newLayers);
            return newLayers;
        });
    }, [saveLayers]);

    /**
     * レイヤー色を変更
     */
    const setLayerColor = useCallback((layerId: string, color: string) => {
        setLayers(prev => {
            const newLayers = prev.map(layer =>
                layer.id === layerId ? { ...layer, color } : layer
            );
            saveLayers(newLayers);
            return newLayers;
        });
    }, [saveLayers]);

    /**
     * レイヤーをデフォルトにリセット
     */
    const resetToDefault = useCallback(() => {
        saveLayers([...DEFAULT_LAYERS]);
    }, [saveLayers]);

    // === 既存の部材操作関数（互換性維持） ===

    /**
     * 単一部材を L1 → L2 へ昇格
     */
    const promoteToConfirmed = useCallback(
        async (elementId: number, elementType: ElementType) => {
            setIsLoading(true);
            setError(null);

            try {
                const res = await fetch(
                    `${apiBase}/api/projects/${projectId}/elements/${elementType}/${elementId}/promote`,
                    {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                    }
                );

                if (!res.ok) {
                    const errorData = await res.json();
                    throw new Error(errorData.detail || 'Failed to promote element');
                }

                // データを再取得
                await mutate(`${apiBase}/api/projects/${projectId}/layers/L1_AI`);
                await mutate(`${apiBase}/api/projects/${projectId}/layers/L2_CONFIRMED`);

                return await res.json();
            } catch (err: any) {
                setError(err.message);
                throw err;
            } finally {
                setIsLoading(false);
            }
        },
        [projectId, apiBase]
    );

    /**
     * 複数部材を一括昇格
     */
    const bulkPromote = useCallback(
        async (elementIds: number[], elementType: ElementType) => {
            setIsLoading(true);
            setError(null);

            try {
                const res = await fetch(`${apiBase}/api/projects/${projectId}/bulk/promote`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ element_ids: elementIds, element_type: elementType }),
                });

                if (!res.ok) {
                    const errorData = await res.json();
                    throw new Error(errorData.detail || 'Failed to bulk promote');
                }

                // データを再取得
                await mutate(`${apiBase}/api/projects/${projectId}/layers/L1_AI`);
                await mutate(`${apiBase}/api/projects/${projectId}/layers/L2_CONFIRMED`);

                return await res.json();
            } catch (err: any) {
                setError(err.message);
                throw err;
            } finally {
                setIsLoading(false);
            }
        },
        [projectId, apiBase]
    );

    /**
     * フィルタ条件で部材を検索
     */
    const filterElements = useCallback(
        async (filters: FilterCriteria) => {
            setIsLoading(true);
            setError(null);

            try {
                const res = await fetch(`${apiBase}/api/projects/${projectId}/bulk/filter`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(filters),
                });

                if (!res.ok) {
                    const errorData = await res.json();
                    throw new Error(errorData.detail || 'Failed to filter elements');
                }

                return await res.json();
            } catch (err: any) {
                setError(err.message);
                throw err;
            } finally {
                setIsLoading(false);
            }
        },
        [projectId, apiBase]
    );

    /**
     * 複数部材の属性を一括更新
     */
    const bulkUpdateAttributes = useCallback(
        async (
            elementIds: number[],
            elementType: ElementType,
            updates: Record<string, any>
        ) => {
            setIsLoading(true);
            setError(null);

            try {
                const res = await fetch(
                    `${apiBase}/api/projects/${projectId}/bulk/update-attributes`,
                    {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            element_ids: elementIds,
                            element_type: elementType,
                            updates,
                        }),
                    }
                );

                if (!res.ok) {
                    const errorData = await res.json();
                    throw new Error(errorData.detail || 'Failed to bulk update');
                }

                // データを再取得
                await mutate(`${apiBase}/api/projects/${projectId}/layers/L1_AI`);
                await mutate(`${apiBase}/api/projects/${projectId}/layers/L2_CONFIRMED`);

                return await res.json();
            } catch (err: any) {
                setError(err.message);
                throw err;
            } finally {
                setIsLoading(false);
            }
        },
        [projectId, apiBase]
    );

    // L1とL2のデータを統合
    const l1Elements = l1Data || { column: [], beam: [], wall: [], slab: [] };
    const l2Elements = l2Data || { column: [], beam: [], wall: [], slab: [] };

    // 各タイプの要素数をカウント
    const l1Count =
        l1Elements.column.length +
        l1Elements.beam.length +
        l1Elements.wall.length +
        l1Elements.slab.length;

    const l2Count =
        l2Elements.column.length +
        l2Elements.beam.length +
        l2Elements.wall.length +
        l2Elements.slab.length;

    // 積算対象レイヤーのみ抽出
    const estimationTargetLayers = useMemo(() =>
        layers.filter(l => l.isEstimationTarget),
        [layers]
    );

    // 可視レイヤーのみ抽出
    const visibleLayers = useMemo(() =>
        layers.filter(l => l.visible),
        [layers]
    );

    // アクティブレイヤー
    const activeLayer = useMemo(() =>
        layers.find(l => l.id === activeLayerId) || layers.find(l => l.layerId === 'L14_MANUAL'),
        [layers, activeLayerId]
    );

    return {
        // レイヤーデータ
        layers,
        activeLayer,
        activeLayerId,
        setActiveLayerId,
        estimationTargetLayers,
        visibleLayers,

        // レイヤー操作
        toggleLayerVisibility,
        toggleLayerLock,
        toggleEstimationTarget,
        addCustomLayer,
        removeLayer,
        renameLayer,
        setLayerColor,
        resetToDefault,

        // 部材データ（互換性維持）
        l1Elements,
        l2Elements,
        l1Count,
        l2Count,

        // ローディング状態
        isLoading: isLoading || l1Loading || l2Loading,
        error: error || l1Error || l2Error,

        // 操作関数
        promoteToConfirmed,
        bulkPromote,
        filterElements,
        bulkUpdateAttributes,

        // データ再取得
        refresh: () => {
            mutate(`${apiBase}/api/projects/${projectId}/layers/L1_AI`);
            mutate(`${apiBase}/api/projects/${projectId}/layers/L2_CONFIRMED`);
        },
    };
}
