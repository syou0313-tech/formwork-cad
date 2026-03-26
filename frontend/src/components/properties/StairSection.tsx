'use client';

import React from 'react';
import { Member, useProjectStore } from '@/store/useProjectStore';

interface StairSectionProps {
    member: Member;
    readOnly?: boolean;
}

export const StairSection: React.FC<StairSectionProps> = ({ member, readOnly = false }) => {
    const { updateMember } = useProjectStore();
    const isDisabled = readOnly || member.is_locked || member.is_deleted;

    // Use member.properties to store stair details
    // Default to empty object if undefined
    const props = member.properties || {};

    // Extract values with defaults
    const stepCount = props.step_count as number | undefined;
    const riser = props.riser as number | undefined;
    const tread = props.tread as number | undefined;

    const handlePropChange = (key: string, value: number) => {
        const newProps = { ...props, [key]: value };
        updateMember(member.id, { properties: newProps });
    };

    if (member.type !== 'STR') return null;

    return (
        <div className="p-4 border-b border-border bg-yellow-900/10">
            <h4 className="text-xs text-yellow-500 mb-2 font-bold flex items-center gap-2">
                階段詳細 (Stair Details)
            </h4>

            <div className="grid grid-cols-3 gap-2">
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">段数 (Steps)</label>
                    <input
                        type="number"
                        placeholder="-"
                        value={stepCount ?? ''}
                        onChange={(e) => handlePropChange('step_count', parseInt(e.target.value) || 0)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">蹴上 (Riser)</label>
                    <input
                        type="number"
                        placeholder="mm"
                        value={riser ?? ''}
                        onChange={(e) => handlePropChange('riser', parseFloat(e.target.value) || 0)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">踏面 (Tread)</label>
                    <input
                        type="number"
                        placeholder="mm"
                        value={tread ?? ''}
                        onChange={(e) => handlePropChange('tread', parseFloat(e.target.value) || 0)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
            </div>

            {/* Validation / Helper Info */}
            <div className="mt-2 text-[10px] text-gray-400">
                {stepCount && riser ? (
                    <span>全高: {(stepCount * riser / 1000).toFixed(3)} m (計算値)</span>
                ) : (
                    <span>※ 全高 = 段数 × 蹴上</span>
                )}
            </div>
        </div>
    );
};
