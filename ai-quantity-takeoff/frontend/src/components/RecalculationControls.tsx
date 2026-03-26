import React, { useState } from 'react';
import { Settings, RefreshCw, AlertCircle, Play } from 'lucide-react';
import { MLITComplianceSettings, FormworkSettings } from '../api/estimation';

interface RecalculationControlsProps {
    onRecalculate: (mlitSettings: MLITComplianceSettings, formworkSettings: FormworkSettings) => void;
    isRecalculating: boolean;
}

const RecalculationControls: React.FC<RecalculationControlsProps> = ({ onRecalculate, isRecalculating }) => {
    const [isOpen, setIsOpen] = useState(false);

    // Default Settings
    const [mlitEnabled, setMlitEnabled] = useState(true);
    const [reuseCount, setReuseCount] = useState(3);
    const [ceilingHeight, setCeilingHeight] = useState<number | ''>(''); // Empty = Auto
    const [formworkType, setFormworkType] = useState('wall');
    const [finishType, setFinishType] = useState<'standard' | 'exposed' | 'coated'>('standard');

    const handleRun = () => {
        const mlitSettings: MLITComplianceSettings = {
            enabled: mlitEnabled,
            small_opening_threshold_sqm: 0.1,
            opening_threshold_sqm: 0.5,
            rounding_rule: 'up'
        };

        const formworkSettings: FormworkSettings = {
            reuse_count: reuseCount,
            ceiling_height_override: ceilingHeight === '' ? undefined : Number(ceilingHeight),
            formwork_type: formworkType,
            finish_type: finishType
        };

        onRecalculate(mlitSettings, formworkSettings);
    };

    return (
        <div className="border-b border-gray-200 bg-white">
            <button
                onClick={() => setIsOpen(!isOpen)}
                className="w-full flex items-center justify-between p-3 bg-gray-50 hover:bg-gray-100 transition-colors text-xs font-semibold text-gray-700"
            >
                <div className="flex items-center gap-2">
                    <Settings className="w-4 h-4 text-gray-500" />
                    積算条件設定 (AI Parameters)
                </div>
                <span>{isOpen ? '▼' : '▶'}</span>
            </button>

            {isOpen && (
                <div className="p-4 space-y-4 bg-gray-50/50">
                    {/* MLIT Settings */}
                    <div className="space-y-2">
                        <div className="flex items-center justify-between">
                            <label className="text-xs font-bold text-gray-600">MLIT基準適合 (官庁対応)</label>
                            <input
                                type="checkbox"
                                checked={mlitEnabled}
                                onChange={e => setMlitEnabled(e.target.checked)}
                                aria-label="MLIT基準適合"
                                className="toggle"
                            />
                        </div>
                        {mlitEnabled && (
                            <div className="text-[10px] text-gray-400 pl-2 border-l-2 border-green-200">
                                公共建築計算基準を適用中<br />
                                ・0.5㎡超の開口部を控除<br />
                                ・0.1㎡以下の小開口を無視
                            </div>
                        )}
                    </div>

                    <hr className="border-gray-200" />

                    {/* Formwork Settings */}
                    <div className="space-y-3">
                        <label className="text-xs font-bold text-gray-600 block">型枠詳細設定</label>

                        <div className="grid grid-cols-2 gap-2">
                            <div>
                                <label className="text-[10px] text-gray-500 block mb-1">転用回数</label>
                                <input
                                    type="number"
                                    min="1" max="20"
                                    value={reuseCount}
                                    onChange={e => setReuseCount(Number(e.target.value))}
                                    className="w-full border rounded px-2 py-1 text-xs"
                                    aria-label="転用回数"
                                />
                            </div>
                            <div>
                                <label className="text-[10px] text-gray-500 block mb-1">階高指定 (m)</label>
                                <input
                                    type="number"
                                    step="0.1"
                                    placeholder="自動"
                                    value={ceilingHeight}
                                    onChange={e => setCeilingHeight(e.target.value === '' ? '' : Number(e.target.value))}
                                    className="w-full border rounded px-2 py-1 text-xs"
                                    aria-label="階高指定"
                                />
                            </div>
                        </div>

                        <div>
                            <label className="text-[10px] text-gray-500 block mb-1">型枠種別</label>
                            <select
                                value={formworkType}
                                onChange={e => setFormworkType(e.target.value)}
                                className="w-full border rounded px-2 py-1 text-xs bg-white"
                                aria-label="型枠種別"
                            >
                                <option value="wall">壁型枠 (Wall)</option>
                                <option value="slab">スラブ型枠 (Slab)</option>
                                <option value="column">柱型枠 (Column)</option>
                                <option value="beam">梁型枠 (Beam)</option>
                            </select>
                        </div>

                        {/* Finish Type (New) */}
                        <div>
                            <label className="text-[10px] text-gray-500 block mb-1">仕上げ区分 (Finish)</label>
                            <select
                                value={finishType}
                                onChange={e => {
                                    const val = e.target.value as 'standard' | 'exposed' | 'coated';
                                    setFinishType(val);
                                    // Auto-update reuse count
                                    if (val === 'exposed') setReuseCount(1);
                                    else if (val === 'coated') setReuseCount(10);
                                    else setReuseCount(3);
                                }}
                                className="w-full border rounded px-2 py-1 text-xs bg-white"
                                aria-label="仕上げ区分"
                            >
                                <option value="standard">普通合板 (Standard)</option>
                                <option value="exposed">化粧打放 (Exposed)</option>
                                <option value="coated">塗装合板 (Coated)</option>
                            </select>
                        </div>
                    </div>

                    <button
                        onClick={handleRun}
                        disabled={isRecalculating}
                        className={`
                            w-full flex items-center justify-center gap-2 py-2 px-4 rounded text-xs font-bold text-white transition-all
                            ${isRecalculating ? 'bg-gray-400 cursor-not-allowed' : 'bg-blue-600 hover:bg-blue-700 shadow-sm'}
                        `}
                    >
                        {isRecalculating ? (
                            <RefreshCw className="w-3 h-3 animate-spin" />
                        ) : (
                            <Play className="w-3 h-3" />
                        )}
                        {isRecalculating ? '再計算中...' : '条件を適用して再計算'}
                    </button>

                    <div className="flex items-start gap-1 text-[10px] text-gray-400">
                        <AlertCircle className="w-3 h-3 mt-0.5 shrink-0" />
                        <span>変更後、「適用」を押すとプレビューが表示されます。確定ボタンで保存されます。</span>
                    </div>
                </div>
            )}
        </div>
    );
};

export default RecalculationControls;
