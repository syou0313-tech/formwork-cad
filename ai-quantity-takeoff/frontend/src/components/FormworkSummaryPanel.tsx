/**
 * FormworkSummaryPanel - 型枠数量集計パネル
 * 
 * 機能:
 * - 部材種別ごとの型枠数量を詳細表示
 * - フロア別・レイヤー別の集計
 * - CSVエクスポート機能
 * - フィルター機能
 */

'use client';

import React, { useState, useMemo } from 'react';
import { Download, Filter, X } from 'lucide-react';
import type { Object3D } from '@/types/3d';

interface FormworkSummaryPanelProps {
    spatialObjects: Object3D[];
    projectId: string;
}

// 部材種別のラベル
const getMemberTypeLabel = (type: string): string => {
    const labels: Record<string, string> = {
        column: '柱',
        beam: '梁',
        wall: '壁',
        slab: 'スラブ'
    };
    return labels[type] || type;
};

// CSVエクスポート関数
const exportToCSV = (data: Object3D[], filename: string) => {
    // CSVヘッダー
    const headers = [
        'ID',
        '部材種別',
        'フロア',
        'レイヤー',
        '幅(mm)',
        '奥行(mm)',
        '高さ(mm)',
        '型枠面積(m²)',
        '体積(m³)',
        '作成者'
    ];

    // CSVデータ
    const rows = data.map(obj => [
        obj.id,
        getMemberTypeLabel(obj.type),
        obj.floor || '-',
        obj.layer || '-',
        obj.width_mm || '-',
        obj.depth_mm || '-',
        obj.height_mm || '-',
        obj.formwork_area_sqm?.toFixed(4) || '0.0000',
        obj.net_volume_m3?.toFixed(4) || '0.0000',
        obj.created_by || 'Manual'
    ]);

    // CSV文字列を作成
    const csvContent = [
        headers.join(','),
        ...rows.map(row => row.join(','))
    ].join('\n');

    // BOM付きUTF-8でエンコード(Excel対応)
    const bom = '\uFEFF';
    const blob = new Blob([bom + csvContent], { type: 'text/csv;charset=utf-8;' });

    // ダウンロード
    const link = document.createElement('a');
    const url = URL.createObjectURL(blob);
    link.setAttribute('href', url);
    link.setAttribute('download', filename);
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
};

export const FormworkSummaryPanel: React.FC<FormworkSummaryPanelProps> = ({
    spatialObjects,
    projectId,
}) => {
    const [filterType, setFilterType] = useState<string | null>(null);
    const [filterFloor, setFilterFloor] = useState<string | null>(null);
    const [showFilters, setShowFilters] = useState(false);

    // フィルター適用
    const filteredObjects = useMemo(() => {
        return spatialObjects.filter(obj => {
            if (filterType && obj.type !== filterType) return false;
            if (filterFloor && obj.floor !== filterFloor) return false;
            return true;
        });
    }, [spatialObjects, filterType, filterFloor]);

    // 部材種別ごとの集計
    const summaryByType = useMemo(() => {
        const summary: Record<string, { count: number; area: number; volume: number }> = {};

        filteredObjects.forEach(obj => {
            if (!summary[obj.type]) {
                summary[obj.type] = { count: 0, area: 0, volume: 0 };
            }
            summary[obj.type].count += 1;
            summary[obj.type].area += obj.formwork_area_sqm || 0;
            summary[obj.type].volume += obj.net_volume_m3 || 0;
        });

        return summary;
    }, [filteredObjects]);

    // フロア別の集計
    const summaryByFloor = useMemo(() => {
        const summary: Record<string, { count: number; area: number }> = {};

        filteredObjects.forEach(obj => {
            const floor = obj.floor || '未分類';
            if (!summary[floor]) {
                summary[floor] = { count: 0, area: 0 };
            }
            summary[floor].count += 1;
            summary[floor].area += obj.formwork_area_sqm || 0;
        });

        return summary;
    }, [filteredObjects]);

    // 総計
    const totalArea = useMemo(() => {
        return filteredObjects.reduce((sum, obj) => sum + (obj.formwork_area_sqm || 0), 0);
    }, [filteredObjects]);

    const totalVolume = useMemo(() => {
        return filteredObjects.reduce((sum, obj) => sum + (obj.net_volume_m3 || 0), 0);
    }, [filteredObjects]);

    // ユニークなフロアリスト
    const uniqueFloors = useMemo(() => {
        const floors = new Set(spatialObjects.map(obj => obj.floor).filter(Boolean));
        return Array.from(floors).sort();
    }, [spatialObjects]);

    // CSVエクスポート
    const handleExport = () => {
        const timestamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, -5);
        const filename = `formwork_summary_${projectId}_${timestamp}.csv`;
        exportToCSV(filteredObjects, filename);
    };

    // フィルタークリア
    const clearFilters = () => {
        setFilterType(null);
        setFilterFloor(null);
    };

    const hasActiveFilters = filterType !== null || filterFloor !== null;

    return (
        <div className="h-full flex flex-col bg-gray-50">
            {/* ヘッダー */}
            <div className="p-4 bg-white border-b border-gray-200">
                <div className="flex items-center justify-between mb-3">
                    <h2 className="text-lg font-bold text-gray-800">📊 型枠数量集計</h2>
                    <div className="flex gap-2">
                        <button
                            onClick={() => setShowFilters(!showFilters)}
                            className={`p-2 rounded transition-colors ${showFilters || hasActiveFilters
                                    ? 'bg-blue-100 text-blue-600'
                                    : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
                                }`}
                            title="フィルター"
                        >
                            <Filter className="w-4 h-4" />
                        </button>
                        <button
                            onClick={handleExport}
                            className="p-2 bg-green-100 text-green-600 rounded hover:bg-green-200 transition-colors"
                            title="CSVエクスポート"
                        >
                            <Download className="w-4 h-4" />
                        </button>
                    </div>
                </div>

                {/* フィルター */}
                {showFilters && (
                    <div className="space-y-2 p-3 bg-gray-50 rounded border border-gray-200">
                        <div className="flex items-center justify-between mb-2">
                            <span className="text-sm font-semibold text-gray-700">フィルター</span>
                            {hasActiveFilters && (
                                <button
                                    onClick={clearFilters}
                                    className="text-xs text-blue-600 hover:text-blue-800"
                                >
                                    クリア
                                </button>
                            )}
                        </div>

                        <div>
                            <label className="block text-xs text-gray-600 mb-1">部材種別</label>
                            <select
                                value={filterType || ''}
                                onChange={(e) => setFilterType(e.target.value || null)}
                                className="w-full text-sm border border-gray-300 rounded px-2 py-1"
                            >
                                <option value="">すべて</option>
                                <option value="column">柱</option>
                                <option value="beam">梁</option>
                                <option value="wall">壁</option>
                                <option value="slab">スラブ</option>
                            </select>
                        </div>

                        <div>
                            <label className="block text-xs text-gray-600 mb-1">フロア</label>
                            <select
                                value={filterFloor || ''}
                                onChange={(e) => setFilterFloor(e.target.value || null)}
                                className="w-full text-sm border border-gray-300 rounded px-2 py-1"
                            >
                                <option value="">すべて</option>
                                {uniqueFloors.map(floor => (
                                    <option key={floor} value={floor}>{floor}</option>
                                ))}
                            </select>
                        </div>
                    </div>
                )}
            </div>

            {/* コンテンツ */}
            <div className="flex-1 overflow-y-auto p-4 space-y-4">
                {/* 総計 */}
                <div className="bg-blue-50 p-4 rounded-lg border border-blue-200">
                    <h3 className="font-semibold text-blue-900 mb-3">総計</h3>
                    <div className="grid grid-cols-2 gap-3 text-sm">
                        <div>
                            <span className="text-gray-600">部材数:</span>
                            <span className="ml-2 font-bold text-blue-700">{filteredObjects.length}個</span>
                        </div>
                        <div>
                            <span className="text-gray-600">総型枠面積:</span>
                            <span className="ml-2 font-bold text-blue-700">{totalArea.toFixed(2)} m²</span>
                        </div>
                        <div className="col-span-2">
                            <span className="text-gray-600">総体積:</span>
                            <span className="ml-2 font-bold text-blue-700">{totalVolume.toFixed(2)} m³</span>
                        </div>
                    </div>
                </div>

                {/* 部材種別ごとの集計 */}
                <div className="bg-white p-4 rounded-lg border border-gray-200">
                    <h3 className="font-semibold text-gray-800 mb-3">部材種別ごとの集計</h3>
                    <div className="space-y-2">
                        {Object.entries(summaryByType).map(([type, data]) => (
                            <div key={type} className="p-3 bg-gray-50 rounded border border-gray-200">
                                <div className="flex justify-between items-center mb-2">
                                    <span className="font-semibold text-gray-800">{getMemberTypeLabel(type)}</span>
                                    <span className="text-sm text-gray-600">{data.count}個</span>
                                </div>
                                <div className="grid grid-cols-2 gap-2 text-xs">
                                    <div>
                                        <span className="text-gray-500">型枠面積:</span>
                                        <span className="ml-1 font-medium">{data.area.toFixed(2)} m²</span>
                                    </div>
                                    <div>
                                        <span className="text-gray-500">体積:</span>
                                        <span className="ml-1 font-medium">{data.volume.toFixed(2)} m³</span>
                                    </div>
                                </div>
                            </div>
                        ))}
                    </div>
                </div>

                {/* フロア別の集計 */}
                {uniqueFloors.length > 0 && (
                    <div className="bg-white p-4 rounded-lg border border-gray-200">
                        <h3 className="font-semibold text-gray-800 mb-3">フロア別の集計</h3>
                        <div className="space-y-2">
                            {Object.entries(summaryByFloor).map(([floor, data]) => (
                                <div key={floor} className="flex justify-between items-center p-2 bg-gray-50 rounded text-sm">
                                    <span className="font-medium text-gray-700">{floor}</span>
                                    <div className="flex gap-4">
                                        <span className="text-gray-600">{data.count}個</span>
                                        <span className="font-semibold text-gray-800">{data.area.toFixed(2)} m²</span>
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>
                )}

                {/* データなし */}
                {filteredObjects.length === 0 && (
                    <div className="bg-gray-100 p-6 rounded-lg border border-gray-200 text-center">
                        <p className="text-gray-500">データがありません</p>
                        {hasActiveFilters && (
                            <button
                                onClick={clearFilters}
                                className="mt-2 text-sm text-blue-600 hover:text-blue-800"
                            >
                                フィルターをクリア
                            </button>
                        )}
                    </div>
                )}
            </div>
        </div>
    );
};

export default FormworkSummaryPanel;
