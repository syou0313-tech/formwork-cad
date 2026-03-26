/**
 * 一括更新ダイアログコンポーネント
 * 複数部材の属性を一括で更新する機能を提供
 */

'use client';

import React, { useState, useEffect } from 'react';
import { X, Filter, RefreshCw } from 'lucide-react';
import { useLayerManagement, ElementType, Layer, FilterCriteria } from '@/hooks/useLayerManagement';

interface BulkUpdateDialogProps {
    projectId: string;
    isOpen: boolean;
    onClose: () => void;
    onUpdateComplete?: () => void;
}

interface AttributeUpdate {
    width_mm?: number;
    height_mm?: number;
    depth_mm?: number;
    thickness_mm?: number;
    type_name?: string;
}

export default function BulkUpdateDialog({
    projectId,
    isOpen,
    onClose,
    onUpdateComplete,
}: BulkUpdateDialogProps) {
    const { filterElements, bulkUpdateAttributes, isLoading } = useLayerManagement(projectId);

    // フィルター条件
    const [filters, setFilters] = useState<FilterCriteria>({
        element_type: undefined,
        layer: undefined,
        status: undefined,
        min_confidence: undefined,
    });

    // 更新する属性
    const [updates, setUpdates] = useState<AttributeUpdate>({});
    const [enabledFields, setEnabledFields] = useState<Record<string, boolean>>({
        width_mm: false,
        height_mm: false,
        depth_mm: false,
        thickness_mm: false,
        type_name: false,
    });

    // プレビューデータ
    const [previewData, setPreviewData] = useState<any>(null);
    const [isLoadingPreview, setIsLoadingPreview] = useState(false);

    // プレビューの更新
    const loadPreview = async () => {
        if (!filters.element_type) {
            setPreviewData(null);
            return;
        }

        setIsLoadingPreview(true);
        try {
            const result = await filterElements(filters);
            setPreviewData(result);
        } catch (error) {
            console.error('Preview load error:', error);
            setPreviewData(null);
        } finally {
            setIsLoadingPreview(false);
        }
    };

    // フィルター変更時にプレビューを更新
    useEffect(() => {
        if (isOpen) {
            loadPreview();
        }
    }, [filters, isOpen]);

    // 一括更新の実行
    const handleBulkUpdate = async () => {
        if (!filters.element_type || !previewData || previewData.length === 0) {
            alert('更新対象の部材がありません');
            return;
        }

        // 有効な更新属性のみを抽出
        const validUpdates: Record<string, any> = {};
        Object.keys(enabledFields).forEach((key) => {
            if (enabledFields[key] && updates[key as keyof AttributeUpdate] !== undefined) {
                let apiKey = key;
                // type_name キーを部材タイプに合わせて変換
                if (key === 'type_name') {
                    switch (filters.element_type) {
                        case 'column': apiKey = 'column_type_name'; break;
                        case 'beam': apiKey = 'beam_type_name'; break;
                        case 'wall': apiKey = 'wall_type_name'; break;
                        case 'slab': apiKey = 'slab_type_name'; break;
                    }
                }
                validUpdates[apiKey] = updates[key as keyof AttributeUpdate];
            }
        });

        if (Object.keys(validUpdates).length === 0) {
            alert('更新する属性を選択してください');
            return;
        }

        const elementIds = previewData.map((el: any) => el.id);

        try {
            await bulkUpdateAttributes(elementIds, filters.element_type, validUpdates);
            alert(`${elementIds.length}件の部材を更新しました`);
            onUpdateComplete?.();
            onClose();
        } catch (error) {
            console.error('Bulk update error:', error);
            alert('一括更新に失敗しました');
        }
    };

    if (!isOpen) return null;

    return (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
            <div className="bg-white rounded-lg shadow-xl w-full max-w-2xl max-h-[90vh] overflow-hidden flex flex-col">
                {/* ヘッダー */}
                <div className="px-6 py-4 border-b border-gray-200 bg-gray-50 flex items-center justify-between">
                    <h2 className="text-xl font-semibold text-gray-900">一括更新</h2>
                    <button
                        onClick={onClose}
                        className="text-gray-400 hover:text-gray-600 transition-colors"
                        aria-label="閉じる"
                    >
                        <X className="w-6 h-6" />
                    </button>
                </div>

                {/* コンテンツ */}
                <div className="flex-1 overflow-y-auto p-6 space-y-6">
                    {/* フィルター条件 */}
                    <div className="space-y-4">
                        <div className="flex items-center gap-2 text-lg font-medium text-gray-900">
                            <Filter className="w-5 h-5" />
                            <span>フィルター条件</span>
                        </div>

                        <div className="grid grid-cols-2 gap-4">
                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-2">
                                    部材タイプ *
                                </label>
                                <select
                                    value={filters.element_type || ''}
                                    onChange={(e) =>
                                        setFilters({ ...filters, element_type: e.target.value as ElementType || undefined })
                                    }
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                                    aria-label="部材タイプ"
                                >
                                    <option value="">選択してください</option>
                                    <option value="column">柱</option>
                                    <option value="beam">梁</option>
                                    <option value="wall">壁</option>
                                    <option value="slab">スラブ</option>
                                </select>
                            </div>

                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-2">
                                    レイヤー
                                </label>
                                <select
                                    value={filters.layer || ''}
                                    onChange={(e) =>
                                        setFilters({ ...filters, layer: e.target.value || undefined })
                                    }
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                                    aria-label="レイヤー"
                                >
                                    <option value="">全て</option>
                                    <option value="L1_AI">AI候補</option>
                                    <option value="L2_CONFIRMED">確定</option>
                                </select>
                            </div>

                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-2">
                                    ステータス
                                </label>
                                <select
                                    value={filters.status || ''}
                                    onChange={(e) =>
                                        setFilters({ ...filters, status: e.target.value as any || undefined })
                                    }
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                                    aria-label="ステータス"
                                >
                                    <option value="">全て</option>
                                    <option value="ai_suggestion">AI候補</option>
                                    <option value="confirmed">確定</option>
                                    <option value="manual">手動</option>
                                </select>
                            </div>

                            <div>
                                <label className="block text-sm font-medium text-gray-700 mb-2">
                                    最小信頼度
                                </label>
                                <input
                                    type="number"
                                    min="0"
                                    max="1"
                                    step="0.1"
                                    value={filters.min_confidence || ''}
                                    onChange={(e) =>
                                        setFilters({
                                            ...filters,
                                            min_confidence: e.target.value ? parseFloat(e.target.value) : undefined,
                                        })
                                    }
                                    placeholder="0.0 - 1.0"
                                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                                />
                            </div>
                        </div>
                    </div>

                    {/* 更新する属性 */}
                    <div className="space-y-4">
                        <div className="text-lg font-medium text-gray-900">更新する属性</div>

                        <div className="space-y-3">
                            {/* 幅 */}
                            <div className="flex items-center gap-3">
                                <input
                                    type="checkbox"
                                    id="width_mm"
                                    checked={enabledFields.width_mm}
                                    onChange={(e) =>
                                        setEnabledFields({ ...enabledFields, width_mm: e.target.checked })
                                    }
                                    className="w-4 h-4 text-blue-600 rounded focus:ring-2 focus:ring-blue-500"
                                />
                                <label htmlFor="width_mm" className="flex-1 flex items-center gap-2">
                                    <span className="text-sm font-medium text-gray-700">幅 (mm):</span>
                                    <input
                                        type="number"
                                        disabled={!enabledFields.width_mm}
                                        value={updates.width_mm || ''}
                                        onChange={(e) =>
                                            setUpdates({ ...updates, width_mm: parseFloat(e.target.value) })
                                        }
                                        className="flex-1 px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 disabled:bg-gray-100"
                                    />
                                </label>
                            </div>

                            {/* 高さ */}
                            <div className="flex items-center gap-3">
                                <input
                                    type="checkbox"
                                    id="height_mm"
                                    checked={enabledFields.height_mm}
                                    onChange={(e) =>
                                        setEnabledFields({ ...enabledFields, height_mm: e.target.checked })
                                    }
                                    className="w-4 h-4 text-blue-600 rounded focus:ring-2 focus:ring-blue-500"
                                />
                                <label htmlFor="height_mm" className="flex-1 flex items-center gap-2">
                                    <span className="text-sm font-medium text-gray-700">高さ (mm):</span>
                                    <input
                                        type="number"
                                        disabled={!enabledFields.height_mm}
                                        value={updates.height_mm || ''}
                                        onChange={(e) =>
                                            setUpdates({ ...updates, height_mm: parseFloat(e.target.value) })
                                        }
                                        className="flex-1 px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 disabled:bg-gray-100"
                                    />
                                </label>
                            </div>

                            {/* タイプ名 */}
                            <div className="flex items-center gap-3">
                                <input
                                    type="checkbox"
                                    id="type_name"
                                    checked={enabledFields.type_name}
                                    onChange={(e) =>
                                        setEnabledFields({ ...enabledFields, type_name: e.target.checked })
                                    }
                                    className="w-4 h-4 text-blue-600 rounded focus:ring-2 focus:ring-blue-500"
                                />
                                <label htmlFor="type_name" className="flex-1 flex items-center gap-2">
                                    <span className="text-sm font-medium text-gray-700">タイプ名:</span>
                                    <input
                                        type="text"
                                        disabled={!enabledFields.type_name}
                                        value={updates.type_name || ''}
                                        onChange={(e) =>
                                            setUpdates({ ...updates, type_name: e.target.value })
                                        }
                                        placeholder="例: C1"
                                        className="flex-1 px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 disabled:bg-gray-100"
                                    />
                                </label>
                            </div>
                        </div>
                    </div>

                    {/* プレビュー */}
                    <div className="space-y-4">
                        <div className="flex items-center justify-between">
                            <div className="text-lg font-medium text-gray-900">プレビュー</div>
                            <button
                                onClick={loadPreview}
                                disabled={isLoadingPreview}
                                className="flex items-center gap-2 px-3 py-1 text-sm text-blue-600 hover:bg-blue-50 rounded transition-colors"
                            >
                                <RefreshCw className={`w-4 h-4 ${isLoadingPreview ? 'animate-spin' : ''}`} />
                                更新
                            </button>
                        </div>

                        {isLoadingPreview ? (
                            <div className="text-center py-4 text-gray-500">読み込み中...</div>
                        ) : previewData ? (
                            <div className="bg-blue-50 border border-blue-200 rounded-lg p-4">
                                <div className="text-sm font-medium text-blue-900 mb-2">
                                    対象部材: {previewData.length}件
                                </div>
                                {previewData.length > 0 && (
                                    <div className="text-xs text-blue-700">
                                        更新対象のIDリスト: {previewData.slice(0, 5).map((el: any) => el.id).join(', ')}
                                        {previewData.length > 5 && ` ... 他${previewData.length - 5}件`}
                                    </div>
                                )}
                            </div>
                        ) : (
                            <div className="text-center py-4 text-gray-500">
                                部材タイプを選択してください
                            </div>
                        )}
                    </div>
                </div>

                {/* フッター */}
                <div className="px-6 py-4 border-t border-gray-200 bg-gray-50 flex items-center justify-end gap-3">
                    <button
                        onClick={onClose}
                        className="px-4 py-2 text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 transition-colors"
                    >
                        キャンセル
                    </button>
                    <button
                        onClick={handleBulkUpdate}
                        disabled={isLoading || !previewData || previewData.length === 0}
                        className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:bg-gray-300 disabled:cursor-not-allowed transition-colors"
                    >
                        {isLoading ? '更新中...' : '一括適用'}
                    </button>
                </div>
            </div>
        </div>
    );
}
