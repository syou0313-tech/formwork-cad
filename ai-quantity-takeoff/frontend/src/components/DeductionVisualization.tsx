/**
 * DeductionVisualization - 減算エリアの可視化
 * 
 * 機能:
 * - 部材間の交差部分（減算エリア）をFabricCanvas上にオーバーレイ表示
 * - 赤色の斜線/半透明で描画 (User Request: "赤色")
 * - トグルボタンで表示/非表示を切り替え
 * - 統計情報を表示
 */

'use client';

import React, { useEffect, useState } from 'react';
import { Canvas, Polygon } from 'fabric';
import { Eye, EyeOff, AlertTriangle } from 'lucide-react';
import { spatialApi, DeductionResponse } from '../api/spatial';

interface DeductionVisualizationProps {
    projectId: string;
    fabricCanvas: Canvas | null;
    enabled: boolean;
    onToggle: (enabled: boolean) => void;
}

// GeoJSONをFabric.jsの座標に変換
const geoJsonToFabricCoords = (geoJson: string): number[][] => {
    try {
        const geom = JSON.parse(geoJson);

        if (geom.type === 'Polygon') {
            // Polygon: coordinates[0]が外側のリング
            return geom.coordinates[0].map((coord: number[]) => [coord[0], coord[1]]);
        } else if (geom.type === 'MultiPolygon') {
            // MultiPolygon: 最初のポリゴンを使用 (簡易対応)
            return geom.coordinates[0][0].map((coord: number[]) => [coord[0], coord[1]]);
        } else if (geom.type === 'Point') {
            // Point: 小さな矩形として表示
            const [x, y] = geom.coordinates;
            return [
                [x - 0.5, y - 0.5],
                [x + 0.5, y - 0.5],
                [x + 0.5, y + 0.5],
                [x - 0.5, y + 0.5]
            ];
        }

        return [];
    } catch (error) {
        console.error('❌ Error parsing GeoJSON:', error);
        return [];
    }
};

// 減算タイプの日本語ラベル
const getDeductionTypeLabel = (type: string): string => {
    const labels: Record<string, string> = {
        beam_column: '梁-柱 (Beam-Col)',
        wall_column: '壁-柱 (Wall-Col)',
        wall_beam: '壁-梁 (Wall-Beam)',
        slab_column: 'スラブ-柱 (Slab-Col)',
        slab_wall: 'スラブ-壁 (Slab-Wall)'
    };
    return labels[type] || type;
};

export const DeductionVisualization: React.FC<DeductionVisualizationProps> = ({
    projectId,
    fabricCanvas,
    enabled,
    onToggle,
}) => {
    const [deductionData, setDeductionData] = useState<DeductionResponse | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [deductionObjects, setDeductionObjects] = useState<Polygon[]>([]);

    // 減算エリアデータを取得
    useEffect(() => {
        const fetchDeductions = async () => {
            if (!projectId) return;

            setLoading(true);
            setError(null);

            try {
                // spatialApiを使用
                const data = await spatialApi.getDeductions(projectId);
                setDeductionData(data);
            } catch (err) {
                console.error('❌ Error fetching deductions:', err);
                setError(err instanceof Error ? err.message : '減算エリアの取得に失敗しました');
            } finally {
                setLoading(false);
            }
        };

        fetchDeductions();
    }, [projectId]);

    // 減算エリアを描画
    useEffect(() => {
        if (!fabricCanvas || !enabled || !deductionData) {
            // 既存の減算エリアをクリア
            deductionObjects.forEach(obj => {
                try {
                    fabricCanvas?.remove(obj);
                } catch (e) {
                    // ignore
                }
            });
            setDeductionObjects([]);
            fabricCanvas?.requestRenderAll();
            return;
        }

        // 既存の減算エリアをクリア
        deductionObjects.forEach(obj => {
            try {
                fabricCanvas.remove(obj);
            } catch (e) {
                // ignore
            }
        });

        // 新しい減算エリアを作成
        const newDeductionObjects: Polygon[] = [];

        deductionData.deductions.forEach(deduction => {
            const coords = geoJsonToFabricCoords(deduction.geometry);

            if (coords.length === 0) return;

            // number[][]を{x, y}[]に変換 (Fabric v6対応)
            const points = coords.map(([x, y]) => ({ x, y }));

            // Fabric.jsのPolygonを作成
            // User Request: "赤色"で表示
            const polygon = new Polygon(points, {
                fill: 'rgba(255, 0, 0, 0.3)', // 赤色の半透明
                stroke: 'rgba(255, 0, 0, 0.9)', // 赤色の枠線
                strokeWidth: 2,
                // strokeDashArray: [5, 5], // 点線は削除（より目立たせるため）
                selectable: false,
                evented: false,
                hoverCursor: 'default',
            });

            fabricCanvas.add(polygon);
            newDeductionObjects.push(polygon);
        });

        setDeductionObjects(newDeductionObjects);
        fabricCanvas.requestRenderAll();

        // クリーンアップ
        return () => {
            newDeductionObjects.forEach(obj => {
                try {
                    fabricCanvas.remove(obj);
                } catch (e) {
                    // canvas disposed case
                }
            });
        };
    }, [fabricCanvas, deductionData, enabled]);

    // Loading State
    if (loading) {
        return (
            <div className="bg-red-900/50 rounded p-3 w-full border border-red-700/50 backdrop-blur-sm">
                <div className="flex items-center gap-2">
                    <div className="w-4 h-4 border-2 border-red-400 border-t-transparent rounded-full animate-spin" />
                    <span className="text-sm text-red-100">減算情報を解析中 (Analyzing)...</span>
                </div>
            </div>
        );
    }

    if (error) {
        return (
            <div className="bg-red-900/50 rounded p-3 w-full border border-red-700/50">
                <div className="flex items-center gap-2 text-red-400">
                    <AlertTriangle className="w-4 h-4" />
                    <span className="text-sm">{error}</span>
                </div>
            </div>
        );
    }

    if (!deductionData) return null;

    return (
        <div className="bg-red-950/40 rounded p-3 w-full border border-red-800/50 mt-2">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-semibold text-red-100 flex items-center gap-2">
                    <span>🛑</span>
                    <span>控除エリア (Deductions)</span>
                </h3>
                <button
                    onClick={() => onToggle(!enabled)}
                    className={`p-1.5 rounded transition-colors flex items-center gap-2 text-xs font-bold ${enabled
                        ? 'bg-red-600 text-white hover:bg-red-500 shadow-sm'
                        : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                        }`}
                    title={enabled ? '減算エリアを非表示' : '減算エリアを表示'}
                >
                    {enabled ? (
                        <>
                            <Eye className="w-4 h-4" />
                            <span>表示中</span>
                        </>
                    ) : (
                        <>
                            <EyeOff className="w-4 h-4" />
                            <span>非表示</span>
                        </>
                    )}
                </button>
            </div>

            {/* 統計情報 */}
            <div className="space-y-2 mb-3 bg-black/20 p-2 rounded">
                <div className="flex justify-between text-xs">
                    <span className="text-gray-300">干渉箇所 (Conflicts):</span>
                    <span className="font-semibold text-white">{deductionData.summary.total_count}箇所</span>
                </div>
                <div className="flex justify-between text-xs border-t border-red-900/50 pt-1 mt-1">
                    <span className="text-gray-300">控除面積 (Area):</span>
                    <span className="font-bold text-red-400">-{deductionData.summary.total_area_sqm.toFixed(2)} m²</span>
                </div>
            </div>

            {/* タイプ別の内訳 */}
            {enabled && (
                <div className="pt-2 border-t border-red-900/50 animate-in fade-in slide-in-from-top-1">
                    <h4 className="text-[10px] font-semibold text-red-300 mb-2 uppercase tracking-wider">Breakdown</h4>
                    <div className="space-y-1 pr-1 max-h-32 overflow-y-auto custom-scrollbar">
                        {Object.entries(deductionData.summary.by_type).map(([type, count]) => (
                            count > 0 && (
                                <div key={type} className="flex justify-between text-[11px] group hover:bg-red-900/30 p-1 rounded">
                                    <span className="text-gray-400 group-hover:text-white transition-colors">{getDeductionTypeLabel(type)}:</span>
                                    <span className="font-medium text-red-200">{count}</span>
                                </div>
                            )
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
};

export default DeductionVisualization;
