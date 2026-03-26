import React, { useState } from 'react';
import MLITSettingsPanel, { MLITSettings } from './MLITSettingsPanel';
import FormworkSettingsPanel, { FormworkSettings } from './FormworkSettingsPanel';

interface SettingsTabsProps {
    mlitSettings: MLITSettings;
    formworkSettings: FormworkSettings;
    onMLITChange: (settings: MLITSettings) => void;
    onFormworkChange: (settings: FormworkSettings) => void;
}

export default function SettingsTabs({
    mlitSettings,
    formworkSettings,
    onMLITChange,
    onFormworkChange
}: SettingsTabsProps) {
    const [activeTab, setActiveTab] = useState<'mlit' | 'formwork'>('mlit');

    return (
        <div className="border border-gray-200 rounded-lg overflow-hidden">
            {/* タブヘッダー */}
            <div className="flex border-b border-gray-200 bg-gray-50">
                <button
                    onClick={() => setActiveTab('mlit')}
                    className={`flex-1 px-4 py-2 text-sm font-medium transition-colors ${activeTab === 'mlit'
                        ? 'bg-white text-blue-600 border-b-2 border-blue-600'
                        : 'text-gray-600 hover:text-gray-800 hover:bg-gray-100'
                        }`}
                >
                    🏛️ MLIT基準
                </button>
                <button
                    onClick={() => setActiveTab('formwork')}
                    className={`flex-1 px-4 py-2 text-sm font-medium transition-colors ${activeTab === 'formwork'
                        ? 'bg-white text-blue-600 border-b-2 border-blue-600'
                        : 'text-gray-600 hover:text-gray-800 hover:bg-gray-100'
                        }`}
                >
                    🏗️ 型枠設定
                </button>
            </div>

            {/* タブコンテンツ */}
            <div className="bg-white">
                {activeTab === 'mlit' && (
                    <div className="p-4">
                        <MLITSettingsPanel
                            settings={mlitSettings}
                            onChange={onMLITChange}
                        />
                    </div>
                )}
                {activeTab === 'formwork' && (
                    <div className="p-4">
                        <FormworkSettingsPanel
                            settings={formworkSettings}
                            onChange={onFormworkChange}
                        />
                    </div>
                )}
            </div>
        </div>
    );
}
