/**
 * TakeoffPanel - 拾いパネル
 * バックエンドの/recalculate APIを活用したAI自動認識と手動補正
 */

import React, { useState, useEffect } from 'react';
import { Loader2, RefreshCw, Save, AlertTriangle, CheckCircle } from 'lucide-react';
import { recalculateEstimation, RecalculationRequest, TakeoffResult, RoomDefinition, FeatureDefinition } from '../api/estimation';
import MLITSettingsPanel, { MLITSettings } from './MLITSettingsPanel';
import FormworkSettingsPanel, { FormworkSettings } from './FormworkSettingsPanel';
import SettingsTabs from './SettingsTabs';

interface TakeoffPanelProps {
    projectId: string;
    scaleInfo: { raw_text: string; pixels_per_meter: number };
    onResultUpdate?: (result: TakeoffResult) => void;
}

export default function TakeoffPanel({ projectId, scaleInfo, onResultUpdate }: TakeoffPanelProps) {
    const [isLoading, setIsLoading] = useState(false);
    const [result, setResult] = useState<TakeoffResult | null>(null);
    const [error, setError] = useState<string | null>(null);

    // MLIT設定状態
    const [mlitSettings, setMLITSettings] = useState<MLITSettings>({
        enabled: true,
        small_opening_threshold_sqm: 0.1,
        opening_threshold_sqm: 0.5,
        haunch_calculation_method: 'include',
        rounding_rule: 'up',
        rounding_precision: 2
    });

    // 型枠設定状態
    const [formworkSettings, setFormworkSettings] = useState<FormworkSettings>({
        reuse_count: 3,
        ceiling_height_override: null,
        formwork_type: 'wall'
    });

    /**
     * AI自動認識を実行
     */
    const handleAutoDetect = async () => {
        setIsLoading(true);
        setError(null);

        try {
            // バックエンドの/recalculate APIを呼び出し
            // rooms/featuresを空で送信 → AIが自動検出
            const request: RecalculationRequest = {
                scale_info: scaleInfo,
                rooms: [], // 空 = AI自動検出
                features: [], // 空 = AI自動検出
                mlit_settings: mlitSettings.enabled ? {
                    enabled: mlitSettings.enabled,
                    small_opening_threshold_sqm: mlitSettings.small_opening_threshold_sqm,
                    opening_threshold_sqm: mlitSettings.opening_threshold_sqm,
                    haunch_calculation_method: mlitSettings.haunch_calculation_method,
                    rounding_rule: mlitSettings.rounding_rule,
                    rounding_precision: mlitSettings.rounding_precision
                } : undefined,
                formwork_settings: {
                    reuse_count: formworkSettings.reuse_count,
                    ceiling_height_override: formworkSettings.ceiling_height_override ?? undefined,
                    formwork_type: formworkSettings.formwork_type
                }
            };

            const detectedResult = await recalculateEstimation(request);
            setResult(detectedResult);

            if (onResultUpdate) {
                onResultUpdate(detectedResult);
            }

            console.log('✅ AI自動認識完了:', detectedResult);
        } catch (err: any) {
            setError(err.message || 'AI自動認識に失敗しました');
            console.error('❌ AI自動認識エラー:', err);
        } finally {
            setIsLoading(false);
        }
    };

    /**
     * 部屋の面積を計算（Shoelace公式）
     */
    const calculateRoomArea = (room: RoomDefinition): number => {
        const points = room.polygon_vertices;
        if (points.length < 3) return 0;

        let area = 0;
        for (let i = 0; i < points.length; i++) {
            const j = (i + 1) % points.length;
            area += points[i].x * points[j].y;
            area -= points[j].x * points[i].y;
        }
        area = Math.abs(area) / 2;

        // ピクセル面積 → m²
        const pixelsPerMeter = scaleInfo.pixels_per_meter;
        const areaM2 = (area / (pixelsPerMeter * pixelsPerMeter));
        return Math.round(areaM2 * 100) / 100;
    };

    return (
        <div className="flex flex-col h-full bg-white border-l border-gray-200">
            {/* ヘッダー */}
            <div className="border-b border-gray-200 bg-gray-50 p-4">
                <h2 className="text-lg font-bold text-gray-800">📊 拾い（Takeoff）</h2>
                <p className="text-xs text-gray-500 mt-1">AI自動認識 + 手動補正</p>
            </div>

            {/* スクロール可能なコンテンツ領域 */}
            <div className="flex-1 overflow-y-auto">
                {/* コントロール */}
                <div className="p-4 border-b border-gray-200">
                    <button
                        onClick={handleAutoDetect}
                        disabled={isLoading}
                        className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded transition-colors disabled:opacity-50"
                    >
                        {isLoading ? (
                            <>
                                <Loader2 className="w-4 h-4 animate-spin" />
                                <span>AI解析中...</span>
                            </>
                        ) : (
                            <>
                                <RefreshCw className="w-4 h-4" />
                                <span>AI自動認識</span>
                            </>
                        )}
                    </button>

                    {/* 設定タブ */}
                    <div className="mt-4">
                        <SettingsTabs
                            mlitSettings={mlitSettings}
                            formworkSettings={formworkSettings}
                            onMLITChange={setMLITSettings}
                            onFormworkChange={setFormworkSettings}
                        />
                    </div>

                    {error && (
                        <div className="mt-2 p-2 bg-red-50 border border-red-200 rounded text-xs text-red-700 flex items-start gap-2">
                            <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
                            <span>{error}</span>
                        </div>
                    )}
                </div>
            </div>

            {/* 結果表示 */}
            <div className="flex-1 overflow-y-auto p-4">
                {!result && !isLoading && (
                    <div className="text-center text-gray-400 py-8">
                        <p className="text-sm">「AI自動認識」ボタンをクリックして</p>
                        <p className="text-sm">図面から部屋と開口部を検出します</p>
                    </div>
                )}

                {result && (
                    <div className="space-y-4">
                        {/* 部屋リスト */}
                        <div>
                            <h3 className="text-sm font-semibold text-gray-700 mb-2 flex items-center gap-2">
                                <CheckCircle className="w-4 h-4 text-green-500" />
                                検出された部屋
                            </h3>
                            <div className="space-y-2">
                                {result.rooms.map((room, index) => (
                                    <div
                                        key={room.id || index}
                                        className="p-3 bg-green-50 border border-green-200 rounded"
                                    >
                                        <div className="flex justify-between items-start">
                                            <div>
                                                <p className="text-sm font-medium text-gray-800">{room.name}</p>
                                                <p className="text-xs text-gray-500">
                                                    カテゴリ: {room.category}
                                                </p>
                                            </div>
                                            <div className="text-right">
                                                <p className="text-lg font-bold text-green-700">
                                                    {calculateRoomArea(room)} m²
                                                </p>
                                                {room.ceiling_height && (
                                                    <p className="text-xs text-gray-500">
                                                        天井高: {room.ceiling_height}m
                                                    </p>
                                                )}
                                            </div>
                                        </div>
                                    </div>
                                ))}
                                {result.rooms.length === 0 && (
                                    <p className="text-xs text-gray-400 text-center py-2">
                                        部屋が検出されませんでした
                                    </p>
                                )}
                            </div>
                        </div>

                        {/* 開口部リスト */}
                        <div>
                            <h3 className="text-sm font-semibold text-gray-700 mb-2 flex items-center gap-2">
                                <AlertTriangle className="w-4 h-4 text-yellow-500" />
                                開口部（控除対象）
                            </h3>
                            <div className="space-y-2">
                                {result.features.map((feature, index) => (
                                    <div
                                        key={feature.id || index}
                                        className="p-3 bg-yellow-50 border border-yellow-200 rounded"
                                    >
                                        <div className="flex justify-between items-start">
                                            <div>
                                                <p className="text-sm font-medium text-gray-800">{feature.name}</p>
                                                <p className="text-xs text-gray-500">
                                                    タイプ: {feature.type}
                                                </p>
                                            </div>
                                            <div className="text-right">
                                                <p className="text-lg font-bold text-yellow-700">
                                                    {calculateRoomArea(feature as any)} m²
                                                </p>
                                            </div>
                                        </div>
                                    </div>
                                ))}
                                {result.features.length === 0 && (
                                    <p className="text-xs text-gray-400 text-center py-2">
                                        開口部が検出されませんでした
                                    </p>
                                )}
                            </div>
                        </div>

                        {/* MLIT準拠結果 */}
                        {result.mlit_compliance && (
                            <div className="mt-4 p-3 bg-blue-50 border border-blue-200 rounded">
                                <h3 className="text-sm font-semibold text-gray-700 mb-2">
                                    📋 MLIT基準適用結果
                                </h3>
                                <div className="text-xs space-y-1">
                                    <p>総床面積: {result.mlit_compliance.total_floor_area_sqm?.toFixed(2) || 0} m²</p>
                                    <p>控除面積: {result.mlit_compliance.total_deduction_sqm?.toFixed(2) || 0} m²</p>
                                    <p>純床面積: {result.mlit_compliance.net_floor_area_sqm?.toFixed(2) || 0} m²</p>
                                </div>
                            </div>
                        )}

                        {/* 型枠コスト */}
                        {result.formwork_cost && (
                            <div className="mt-4 p-3 bg-purple-50 border border-purple-200 rounded">
                                <h3 className="text-sm font-semibold text-gray-700 mb-2">
                                    💰 型枠コスト
                                </h3>
                                <div className="text-xs space-y-1">
                                    <p>型枠面積: {result.formwork_cost.area_sqm?.toFixed(2) || 0} m²</p>
                                    <p>材料費: ¥{result.formwork_cost.depreciation_cost?.toLocaleString() || 0}/m² (転用{result.formwork_cost.reuse_count}回)</p>
                                    <p>最終単価: ¥{result.formwork_cost.final_unit_cost?.toLocaleString() || 0}/m²</p>
                                    <p className="font-bold text-purple-700 mt-2">
                                        総コスト: ¥{result.formwork_cost.total_cost?.toLocaleString() || 0}
                                    </p>
                                </div>
                            </div>
                        )}
                    </div>
                )}
            </div>

            {/* フッター */}
            {result && (
                <div className="border-t border-gray-200 p-4">
                    <button
                        className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-green-600 hover:bg-green-700 text-white rounded transition-colors"
                    >
                        <Save className="w-4 h-4" />
                        <span>保存</span>
                    </button>
                </div>
            )}
        </div>
    );
}
