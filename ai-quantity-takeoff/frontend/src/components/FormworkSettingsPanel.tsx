import React from 'react';

export interface FormworkSettings {
    reuse_count: number;
    ceiling_height_override: number | null;
    formwork_type: 'wall' | 'slab' | 'beam' | 'column';
    finish_type?: 'standard' | 'exposed' | 'coated';
}

interface FormworkSettingsPanelProps {
    settings: FormworkSettings;
    onChange: (settings: FormworkSettings) => void;
}

export default function FormworkSettingsPanel({ settings, onChange }: FormworkSettingsPanelProps) {
    return (
        <div className="p-4 space-y-4 bg-orange-50 rounded-lg border border-orange-200">
            <div className="flex items-center justify-between">
                <h3 className="font-semibold text-orange-900 flex items-center gap-2">
                    <span>🏗️</span>
                    <span>型枠設定</span>
                </h3>
            </div>

            <div className="space-y-3 pt-2 border-t border-orange-200">
                {/* 転用回数 */}
                <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        転用回数
                    </label>
                    <input
                        type="number"
                        min="1"
                        max="10"
                        value={settings.reuse_count}
                        onChange={(e) => onChange({
                            ...settings,
                            reuse_count: parseInt(e.target.value) || 3
                        })}
                        className="w-full px-3 py-2 border border-gray-300 rounded-md focus:ring-orange-500 focus:border-orange-500"
                        aria-label="転用回数"
                    />
                    <p className="text-xs text-gray-500 mt-1">
                        ※ 型枠材料を何回使い回すか（標準: 3回）
                    </p>
                    <div className="mt-2 text-xs text-gray-600">
                        <p>• 1回: 打放しコンクリート等</p>
                        <p>• 3回: 一般的な現場（標準）</p>
                        <p>• 5回以上: 大規模現場、システム型枠</p>
                    </div>
                </div>

                {/* 階高上書き */}
                <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        階高上書き（m）
                    </label>
                    <div className="flex items-center gap-2">
                        <input
                            type="number"
                            step="0.1"
                            min="0"
                            value={settings.ceiling_height_override || ''}
                            onChange={(e) => onChange({
                                ...settings,
                                ceiling_height_override: e.target.value ? parseFloat(e.target.value) : null
                            })}
                            placeholder="自動（図面から検出）"
                            className="flex-1 px-3 py-2 border border-gray-300 rounded-md focus:ring-orange-500 focus:border-orange-500"
                            aria-label="階高上書き"
                        />
                        {settings.ceiling_height_override && (
                            <button
                                onClick={() => onChange({ ...settings, ceiling_height_override: null })}
                                className="px-3 py-2 text-sm bg-gray-200 hover:bg-gray-300 rounded transition-colors"
                                title="リセット"
                            >
                                リセット
                            </button>
                        )}
                    </div>
                    <p className="text-xs text-gray-500 mt-1">
                        ※ 空欄の場合は図面から自動検出します
                    </p>
                    <div className="mt-2 text-xs text-gray-600">
                        <p>• 〜3.5m: パイプサポート</p>
                        <p>• 3.5〜6.0m: 枠組足場</p>
                        <p>• 6.0m超: システム支保工</p>
                    </div>
                </div>

                {/* 型枠タイプ */}
                <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        型枠タイプ
                    </label>
                    <select
                        value={settings.formwork_type}
                        onChange={(e) => onChange({
                            ...settings,
                            formwork_type: e.target.value as 'wall' | 'slab' | 'beam' | 'column'
                        })}
                        className="w-full px-3 py-2 border border-gray-300 rounded-md focus:ring-orange-500 focus:border-orange-500"
                        aria-label="型枠タイプ"
                    >
                        <option value="wall">壁</option>
                        <option value="slab">スラブ（床）</option>
                        <option value="beam">梁</option>
                        <option value="column">柱</option>
                    </select>
                    <p className="text-xs text-gray-500 mt-1">
                        ※ 型枠の種類により材料費・労務費が異なります
                    </p>
                </div>

                {/* 仕上げ区分 (New) */}
                <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        仕上げ区分 (転用回数設定)
                    </label>
                    <select
                        value={settings.finish_type || 'standard'}
                        onChange={(e) => {
                            const newFinishType = e.target.value as 'standard' | 'exposed' | 'coated';
                            // Update reuse count based on finish type
                            let newReuseCount = 3;
                            if (newFinishType === 'exposed') newReuseCount = 1;
                            if (newFinishType === 'coated') newReuseCount = 10;

                            onChange({
                                ...settings,
                                finish_type: newFinishType,
                                reuse_count: newReuseCount // Auto-update reuse count
                            });
                        }}
                        className="w-full px-3 py-2 border border-gray-300 rounded-md focus:ring-orange-500 focus:border-orange-500"
                        aria-label="仕上げ区分"
                    >
                        <option value="standard">普通合板 (標準 - 3回)</option>
                        <option value="exposed">化粧打放 (高品質 - 1回)</option>
                        <option value="coated">塗装合板 (高転用 - 10回)</option>
                    </select>
                    <p className="text-xs text-gray-500 mt-1">
                        ※ 仕上げにより転用回数と材料単価が自動調整されます
                    </p>
                </div>

                {/* 型枠計算の説明 */}
                <div className="bg-orange-100 p-3 rounded border border-orange-300">
                    <h4 className="text-xs font-semibold text-orange-900 mb-2">
                        💡 型枠コスト計算式
                    </h4>
                    <ul className="text-xs text-orange-800 space-y-1">
                        <li>• 材料費単価 = 基本単価 ÷ 転用回数</li>
                        <li>• 支保工費 = 階高に応じた追加費用</li>
                        <li>• 最終単価 = 材料費単価 + 支保工費 + 労務費</li>
                        <li>• 総コスト = 型枠面積 × 最終単価</li>
                    </ul>
                </div>
            </div>
        </div>
    );
}
