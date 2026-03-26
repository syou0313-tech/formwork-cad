/**
 * ConfidenceHeatmap - AI検出結果の信頼度をヒートマップで視覚化
 * 
 * 機能:
 * - spatialObjectsのconfidenceフィールドを読み取り
 * - 信頼度に応じて色分け(緑:高、黄:中、赤:低)
 * - FabricCanvas上にオーバーレイとして描画
 * - トグルボタンで表示/非表示を切り替え
 */

'use client';

import React, { useEffect, useState } from 'react';
import { Canvas, Rect } from 'fabric';
import { Eye, EyeOff } from 'lucide-react';

// 型定義
// 型定義
import { Object3D } from '@/types/3d';
// interface Object3D removed

interface ConfidenceHeatmapProps {
    spatialObjects: Object3D[];
    fabricCanvas: Canvas | null;
    enabled: boolean;
    onToggle: (enabled: boolean) => void;
}

// 信頼度に応じた色を返す
const getConfidenceColor = (confidence: number): string => {
    if (confidence >= 0.8) {
        return 'rgba(34, 197, 94, 0.3)'; // 緑(高信頼)
    } else if (confidence >= 0.5) {
        return 'rgba(234, 179, 8, 0.3)'; // 黄(中信頼)
    } else {
        return 'rgba(239, 68, 68, 0.3)'; // 赤(低信頼)
    }
};

// 信頼度レベルのラベル
const getConfidenceLabel = (confidence: number): string => {
    if (confidence >= 0.8) return '高信頼';
    if (confidence >= 0.5) return '中信頼';
    return '低信頼';
};

export const ConfidenceHeatmap: React.FC<ConfidenceHeatmapProps> = ({
    spatialObjects,
    fabricCanvas,
    enabled,
    onToggle,
}) => {
    const [heatmapObjects, setHeatmapObjects] = useState<Rect[]>([]);

    // ヒートマップを描画
    useEffect(() => {
        if (!fabricCanvas || !enabled) {
            // ヒートマップをクリア
            heatmapObjects.forEach(obj => fabricCanvas?.remove(obj));
            setHeatmapObjects([]);
            fabricCanvas?.requestRenderAll();
            return;
        }

        // 既存のヒートマップをクリア
        heatmapObjects.forEach(obj => fabricCanvas.remove(obj));

        // AI検出部材のみをフィルタ
        const aiObjects = spatialObjects.filter(obj => obj.created_by === 'AI');

        // 新しいヒートマップを作成
        const newHeatmapObjects: Rect[] = [];

        aiObjects.forEach(obj => {
            // 2D座標に変換(簡易版: X, Y座標をそのまま使用)
            const x = obj.position[0];
            const y = obj.position[1];

            // 信頼度に応じた色
            const color = getConfidenceColor(obj.confidence);

            // Fabric.jsの矩形を作成
            const rect = new Rect({
                left: x - 25,
                top: y - 25,
                width: 50,
                height: 50,
                fill: color,
                stroke: color.replace('0.3', '0.6'),
                strokeWidth: 2,
                selectable: false,
                evented: false,
                hoverCursor: 'default',
            });

            fabricCanvas.add(rect);
            newHeatmapObjects.push(rect);
        });

        setHeatmapObjects(newHeatmapObjects);
        fabricCanvas.requestRenderAll();

        // クリーンアップ
        return () => {
            newHeatmapObjects.forEach(obj => fabricCanvas.remove(obj));
            fabricCanvas.requestRenderAll();
        };
    }, [fabricCanvas, spatialObjects, enabled]);

    // 統計情報を計算
    const stats = React.useMemo(() => {
        const aiObjects = spatialObjects.filter(obj => obj.created_by === 'AI');
        const high = aiObjects.filter(obj => obj.confidence >= 0.8).length;
        const medium = aiObjects.filter(obj => obj.confidence >= 0.5 && obj.confidence < 0.8).length;
        const low = aiObjects.filter(obj => obj.confidence < 0.5).length;
        return { high, medium, low, total: aiObjects.length };
    }, [spatialObjects]);

    return (
        <div className="bg-blue-900 bg-opacity-50 rounded p-3 w-full border border-blue-700">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-semibold text-blue-100">AI信頼度ヒートマップ</h3>
                <button
                    onClick={() => onToggle(!enabled)}
                    className={`p-2 rounded transition-colors ${enabled
                        ? 'bg-blue-100 text-blue-600 hover:bg-blue-200'
                        : 'bg-gray-100 text-white hover:bg-gray-200'
                        }`}
                    title={enabled ? 'ヒートマップを非表示' : 'ヒートマップを表示'}
                >
                    {enabled ? <Eye className="w-4 h-4" /> : <EyeOff className="w-4 h-4" />}
                </button>
            </div>

            {/* 凡例 */}
            <div className="space-y-2 mb-3">
                <div className="flex items-center gap-2">
                    <div className="w-4 h-4 rounded" style={{ backgroundColor: 'rgba(34, 197, 94, 0.6)' }} />
                    <span className="text-xs text-blue-200">高信頼 (≥0.8)</span>
                    <span className="ml-auto text-xs font-semibold text-blue-50">{stats.high}件</span>
                </div>
                <div className="flex items-center gap-2">
                    <div className="w-4 h-4 rounded" style={{ backgroundColor: 'rgba(234, 179, 8, 0.6)' }} />
                    <span className="text-xs text-blue-200">中信頼 (0.5-0.8)</span>
                    <span className="ml-auto text-xs font-semibold text-blue-50">{stats.medium}件</span>
                </div>
                <div className="flex items-center gap-2">
                    <div className="w-4 h-4 rounded" style={{ backgroundColor: 'rgba(239, 68, 68, 0.6)' }} />
                    <span className="text-xs text-blue-200">低信頼 (\u003c0.5)</span>
                    <span className="ml-auto text-xs font-semibold text-blue-50">{stats.low}件</span>
                </div>
            </div>

            {/* 統計情報 */}
            <div className="pt-3 border-t border-gray-200">
                <div className="flex justify-between text-xs">
                    <span className="text-white">AI検出部材:</span>
                    <span className="font-semibold text-blue-50">{stats.total}件</span>
                </div>
            </div>

            {/* ヒント */}
            {enabled && stats.low > 0 && (
                <div className="mt-3 p-2 bg-yellow-50 border border-yellow-200 rounded text-xs text-yellow-800">
                    💡 低信頼度の部材({stats.low}件)を確認してください
                </div>
            )}
        </div>
    );
};

export default ConfidenceHeatmap;
