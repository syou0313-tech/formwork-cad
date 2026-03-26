/**
 * AIDisplayControls - AI解析結果の表示制御パネル
 * 
 * 機能:
 * - 信頼度ヒートマップの表示/非表示
 * - AI検出レイヤーの透明度調整
 * - スマートラベルの表示モード切替（なし/ホバー/常時）
 * - スマートラベルの内容切替（部材名/寸法/面積）
 * - 背景画像の「白抜き（透明化）」トグル
 */

'use client';

import React, { useState } from 'react';
import { Eye, EyeOff, Settings, Type, Ruler, Box, Layers, MousePointer2 } from 'lucide-react';

export type LabelMode = 'none' | 'hover' | 'always';
export type LabelContent = 'name' | 'dimensions' | 'area';

interface AIDisplayControlsProps {
    // ヒートマップ制御
    showHeatmap: boolean;
    onToggleHeatmap: (show: boolean) => void;
    heatmapStats: { high: number; medium: number; low: number; total: number };

    // 透明度制御
    opacity: number;
    onOpacityChange: (opacity: number) => void;

    // ラベル制御
    labelMode: LabelMode;
    onLabelModeChange: (mode: LabelMode) => void;
    labelContent: LabelContent;
    onLabelContentChange: (content: LabelContent) => void;
    colorMode: 'material' | 'status';
    onColorModeChange: (mode: 'material' | 'status') => void;

    // 背景制御
    transparentBackground: boolean;
    onToggleBackground: (transparent: boolean) => void;
}

export const AIDisplayControls: React.FC<AIDisplayControlsProps> = ({
    showHeatmap,
    onToggleHeatmap,
    heatmapStats,
    opacity,
    onOpacityChange,
    labelMode,
    onLabelModeChange,
    labelContent,
    onLabelContentChange,
    colorMode,
    onColorModeChange,
    transparentBackground,
    onToggleBackground,
}) => {
    const [isExpanded, setIsExpanded] = useState(true);

    if (!isExpanded) {
        return (
            <button
                onClick={() => setIsExpanded(true)}
                className="bg-blue-900 text-white p-2 rounded-lg shadow-lg hover:bg-blue-800 transition-colors"
                title="AI表示設定を開く"
            >
                <Settings className="w-5 h-5" />
            </button>
        );
    }

    return (
        <div className="bg-white rounded-lg shadow-xl border border-gray-200 w-72 overflow-hidden">
            {/* ヘッダー */}
            <div className="bg-blue-900 px-4 py-2 flex items-center justify-between">
                <div className="flex items-center gap-2 text-white">
                    <Layers className="w-4 h-4" />
                    <span className="text-sm font-semibold">AI表示設定</span>
                </div>
                <button
                    onClick={() => setIsExpanded(false)}
                    className="text-blue-200 hover:text-white transition-colors"
                >
                    <EyeOff className="w-4 h-4" />
                </button>
            </div>

            <div className="p-4 space-y-6">
                {/* 1. 透明度スライダー */}
                <div className="space-y-2">
                    <div className="flex justify-between items-center text-sm">
                        <span className="font-medium text-gray-700">塗りつぶし濃度</span>
                        <span className="text-blue-600 font-mono">{Math.round(opacity * 100)}%</span>
                    </div>
                    <input
                        type="range"
                        min="0"
                        max="1"
                        step="0.05"
                        value={opacity}
                        onChange={(e) => onOpacityChange(parseFloat(e.target.value))}
                        className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer accent-blue-600"
                    />
                    <p className="text-xs text-gray-500">0%に近づけると図面の文字が見やすくなります</p>
                </div>

                <div className="h-px bg-gray-200" />

                {/* 2. スマートラベル設定 */}
                <div className="space-y-3">
                    <span className="text-sm font-medium text-gray-700 block">スマートラベル</span>

                    {/* 表示モード */}
                    <div className="grid grid-cols-3 gap-1 bg-gray-100 p-1 rounded-lg">
                        <button
                            onClick={() => onLabelModeChange('none')}
                            className={`px-2 py-1.5 text-xs rounded-md transition-colors ${labelMode === 'none'
                                ? 'bg-white text-blue-600 shadow-sm font-medium'
                                : 'text-gray-500 hover:text-gray-700'
                                }`}
                        >
                            なし
                        </button>
                        <button
                            onClick={() => onLabelModeChange('hover')}
                            className={`px-2 py-1.5 text-xs rounded-md transition-colors flex items-center justify-center gap-1 ${labelMode === 'hover'
                                ? 'bg-white text-blue-600 shadow-sm font-medium'
                                : 'text-gray-500 hover:text-gray-700'
                                }`}
                        >
                            <MousePointer2 className="w-3 h-3" />
                            ホバー
                        </button>
                        <button
                            onClick={() => onLabelModeChange('always')}
                            className={`px-2 py-1.5 text-xs rounded-md transition-colors ${labelMode === 'always'
                                ? 'bg-white text-blue-600 shadow-sm font-medium'
                                : 'text-gray-500 hover:text-gray-700'
                                }`}
                        >
                            常時
                        </button>
                    </div>

                    {/* 表示内容（モード有効時のみ） */}
                    {labelMode !== 'none' && (
                        <div className="grid grid-cols-3 gap-1">
                            <button
                                onClick={() => onLabelContentChange('name')}
                                className={`flex flex-col items-center gap-1 p-2 rounded border transition-colors ${labelContent === 'name'
                                    ? 'bg-blue-50 border-blue-200 text-blue-700'
                                    : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
                                    }`}
                            >
                                <Type className="w-4 h-4" />
                                <span className="text-[10px]">部材名</span>
                            </button>
                            <button
                                onClick={() => onLabelContentChange('dimensions')}
                                className={`flex flex-col items-center gap-1 p-2 rounded border transition-colors ${labelContent === 'dimensions'
                                    ? 'bg-blue-50 border-blue-200 text-blue-700'
                                    : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
                                    }`}
                            >
                                <Ruler className="w-4 h-4" />
                                <span className="text-[10px]">寸法</span>
                            </button>
                            <button
                                onClick={() => onLabelContentChange('area')}
                                className={`flex flex-col items-center gap-1 p-2 rounded border transition-colors ${labelContent === 'area'
                                    ? 'bg-blue-50 border-blue-200 text-blue-700'
                                    : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
                                    }`}
                            >
                                <Box className="w-4 h-4" />
                                <span className="text-[10px]">面積</span>
                            </button>
                        </div>
                    )}
                </div>

                <div className="h-px bg-gray-200" />

                {/* 3. 背景設定 */}
                <div className="flex items-center justify-between">
                    <span className="text-sm font-medium text-gray-700">背景の白色を透明化</span>
                    <button
                        onClick={() => onToggleBackground(!transparentBackground)}
                        className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${transparentBackground ? 'bg-blue-600' : 'bg-gray-200'
                            }`}
                    >
                        <span
                            className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${transparentBackground ? 'translate-x-6' : 'translate-x-1'
                                }`}
                        />
                    </button>
                </div>

                {/* 4. ヒートマップ統計（コンパクト版） */}
                <div className="bg-gray-50 p-2 rounded-lg text-xs space-y-1">
                    <div className="flex justify-between font-medium text-gray-600 mb-1">
                        <span>AI検出数: {heatmapStats.total}</span>
                        <button
                            onClick={() => onToggleHeatmap(!showHeatmap)}
                            className="text-blue-600 hover:underline"
                        >
                            {showHeatmap ? '詳細非表示' : '詳細表示'}
                        </button>
                    </div>
                    {showHeatmap && (
                        <div className="grid grid-cols-3 gap-1">
                            <div className="flex items-center gap-1">
                                <div className="w-2 h-2 rounded-full bg-green-500" />
                                <span>高 {heatmapStats.high}</span>
                            </div>
                            <div className="flex items-center gap-1">
                                <div className="w-2 h-2 rounded-full bg-yellow-500" />
                                <span>中 {heatmapStats.medium}</span>
                            </div>
                            <div className="flex items-center gap-1">
                                <div className="w-2 h-2 rounded-full bg-red-500" />
                                <span>低 {heatmapStats.low}</span>
                            </div>
                        </div>
                    )}
                </div>

                {/* Coloring Mode Selector */}
                <div className="mb-4">
                    <label className="block text-sm font-medium text-gray-700 mb-1">配色モード (Coloring)</label>
                    <div className="flex bg-gray-100 rounded p-1">
                        <button
                            onClick={() => onColorModeChange('material')}
                            className={`flex-1 py-1 px-2 text-xs rounded transition-colors ${colorMode === 'material' ? 'bg-white shadow text-blue-600 font-medium' : 'text-gray-500 hover:text-gray-700'
                                }`}
                            title="部材種類で色分け"
                        >
                            部材種別
                        </button>
                        <button
                            onClick={() => onColorModeChange('status')}
                            className={`flex-1 py-1 px-2 text-xs rounded transition-colors ${colorMode === 'status' ? 'bg-white shadow text-blue-600 font-medium' : 'text-gray-500 hover:text-gray-700'
                                }`}
                            title="確認ステータスで色分け"
                        >
                            ステータス
                        </button>
                    </div>
                </div>
            </div>
        </div>
    );
};
