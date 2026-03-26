import React, { useState } from 'react';

export interface MLITSettings {
    enabled: boolean;
    small_opening_threshold_sqm: number;
    opening_threshold_sqm: number;
    haunch_calculation_method: 'include' | 'exclude' | 'half';
    rounding_rule: 'up' | 'down' | 'nearest';
    rounding_precision: number;
}

interface MLITSettingsPanelProps {
    settings?: MLITSettings;
    onChange?: (settings: MLITSettings) => void;
}

const defaultSettings: MLITSettings = {
    enabled: true,
    small_opening_threshold_sqm: 0.1,
    opening_threshold_sqm: 0.5,
    haunch_calculation_method: 'include',
    rounding_rule: 'nearest',
    rounding_precision: 2,
};

export default function MLITSettingsPanel({ settings: propSettings, onChange }: MLITSettingsPanelProps) {
    // 内部状態を使用（propsが指定されない場合）
    const [internalSettings, setInternalSettings] = useState<MLITSettings>(defaultSettings);

    const settings = propSettings ?? internalSettings;

    const handleChange = (newSettings: MLITSettings) => {
        if (onChange) {
            onChange(newSettings);
        } else {
            setInternalSettings(newSettings);
        }
    };

    return (
        <div className="p-4 space-y-4 bg-blue-50 rounded-lg border border-blue-200">
            <div className="flex items-center justify-between">
                <h3 className="font-semibold text-blue-900 flex items-center gap-2">
                    <span>🏛️</span>
                    <span>MLIT基準設定</span>
                </h3>
            </div>

            <div className="space-y-3 pt-2 border-t border-blue-200">
                {/* MLIT基準を適用 */}
                <div className="flex items-center justify-between p-3 bg-white rounded border border-blue-300">
                    <div>
                        <span className="block text-sm font-medium text-gray-800">MLIT基準を適用</span>
                        <span className="text-xs text-gray-500">公共建築工事数量積算基準に準拠</span>
                    </div>
                    <label className="relative inline-flex items-center cursor-pointer">
                        <input
                            type="checkbox"
                            className="sr-only peer"
                            checked={settings.enabled}
                            onChange={(e) => handleChange({ ...settings, enabled: e.target.checked })}
                            aria-label="MLIT基準を適用"
                        />
                        <div className="w-11 h-6 bg-gray-300 peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-blue-500 rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-blue-600"></div>
                    </label>
                </div>

                {/* 開口部控除（大） */}
                <div className={settings.enabled ? '' : 'opacity-50 pointer-events-none'}>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        開口部控除（大）
                    </label>
                    <div className="flex items-center gap-2">
                        <input
                            type="number"
                            step="0.1"
                            min="0"
                            value={settings.opening_threshold_sqm}
                            onChange={(e) => handleChange({
                                ...settings,
                                opening_threshold_sqm: parseFloat(e.target.value) || 0.5
                            })}
                            className="w-24 px-3 py-2 border border-gray-300 rounded-md focus:ring-blue-500 focus:border-blue-500"
                            aria-label="開口部控除（大）"
                        />
                        <span className="text-sm text-gray-600">m²</span>
                    </div>
                    <p className="text-xs text-gray-500 mt-1">
                        ※ この面積より大きい開口部は控除します
                    </p>
                </div>

                {/* 開口部控除（小） */}
                <div className={settings.enabled ? '' : 'opacity-50 pointer-events-none'}>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        開口部控除（小）
                    </label>
                    <div className="flex items-center gap-2">
                        <input
                            type="number"
                            step="0.05"
                            min="0"
                            value={settings.small_opening_threshold_sqm}
                            onChange={(e) => handleChange({
                                ...settings,
                                small_opening_threshold_sqm: parseFloat(e.target.value) || 0.1
                            })}
                            className="w-24 px-3 py-2 border border-gray-300 rounded-md focus:ring-blue-500 focus:border-blue-500"
                            aria-label="開口部控除（小）"
                        />
                        <span className="text-sm text-gray-600">m²</span>
                    </div>
                    <p className="text-xs text-gray-500 mt-1">
                        ※ 小開口の定義
                    </p>
                </div>

                {/* ハンチの取り扱い */}
                <div className={settings.enabled ? '' : 'opacity-50 pointer-events-none'}>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        ハンチの取り扱い
                    </label>
                    <select
                        value={settings.haunch_calculation_method}
                        onChange={(e) => handleChange({
                            ...settings,
                            haunch_calculation_method: e.target.value as 'include' | 'exclude' | 'half'
                        })}
                        className="w-full px-3 py-2 border border-gray-300 rounded-md focus:ring-blue-500 focus:border-blue-500"
                        aria-label="ハンチの取り扱い"
                    >
                        <option value="include">全量含む</option>
                        <option value="half">半分のみ</option>
                        <option value="exclude">無視する</option>
                    </select>
                </div>

                {/* 端数処理 */}
                <div className={settings.enabled ? '' : 'opacity-50 pointer-events-none'}>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        端数処理
                    </label>
                    <select
                        value={settings.rounding_rule}
                        onChange={(e) => handleChange({
                            ...settings,
                            rounding_rule: e.target.value as 'up' | 'down' | 'nearest'
                        })}
                        className="w-full px-3 py-2 border border-gray-300 rounded-md focus:ring-blue-500 focus:border-blue-500"
                        aria-label="端数処理"
                    >
                        <option value="nearest">四捨五入</option>
                        <option value="up">切り上げ</option>
                        <option value="down">切り捨て</option>
                    </select>
                </div>

                {/* 端数精度 */}
                <div className={settings.enabled ? '' : 'opacity-50 pointer-events-none'}>
                    <label className="block text-sm font-medium text-gray-700 mb-1">
                        端数精度（小数点以下桁数）
                    </label>
                    <input
                        type="number"
                        min="0"
                        max="4"
                        value={settings.rounding_precision}
                        onChange={(e) => handleChange({
                            ...settings,
                            rounding_precision: parseInt(e.target.value) || 2
                        })}
                        className="w-24 px-3 py-2 border border-gray-300 rounded-md focus:ring-blue-500 focus:border-blue-500"
                        aria-label="端数精度"
                    />
                    <p className="text-xs text-gray-500 mt-1">
                        ※ 標準: 2桁（0.01m²単位）
                    </p>
                </div>

                {/* MLIT基準の説明 */}
                <div className="bg-blue-100 p-3 rounded border border-blue-300">
                    <h4 className="text-xs font-semibold text-blue-900 mb-2">
                        💡 MLIT基準について
                    </h4>
                    <ul className="text-xs text-blue-800 space-y-1">
                        <li>• 公共建築工事数量積算基準に準拠</li>
                        <li>• 開口部の控除ルールを適用</li>
                        <li>• ハンチ・端数処理を統一</li>
                    </ul>
                </div>
            </div>
        </div>
    );
}
