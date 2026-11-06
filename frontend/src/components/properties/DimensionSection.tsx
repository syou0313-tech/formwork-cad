'use client';

import React from 'react';
import { useProjectStore, Member } from '@/store/useProjectStore';
import { getMasterDimensions } from '@/constants/masterData';
import { isMissingDimension } from '@/utils/memberInputStatus';
import { CommitField } from './CommitField';

interface DimensionSectionProps {
    member: Member;
    readOnly?: boolean;
}

export const DimensionSection: React.FC<DimensionSectionProps> = ({ member, readOnly = false }) => {
    const { updateMember } = useProjectStore();
    const isDisabled = readOnly || member.is_locked || member.is_deleted;

    const getStandard = (key: 'width' | 'height' | 'depth') => {
        const defaults = getMasterDimensions(member.name, member.type) as Record<string, number | null>;
        return defaults[key];
    };

    const applyStandard = (field: 'width' | 'height' | 'depth', val: number) => {
        updateMember(member.id, { [field]: val });
    };

    const renderInput = (label: string, field: 'width' | 'height' | 'depth') => {
        // 必要なのに未入力の寸法は、保存値が 0 でも 0 と出さない（表のセルと同じ判定）
        const currentValue = isMissingDimension(member, field) ? null : (member[field] ?? null);
        const standardValue = getStandard(field);

        // Check difference against the COMMITTED member value, not local value (to show "unsaved" vs "non-standard")
        // But here we want to show if it differs from Standard
        const isDiff = standardValue !== undefined && standardValue !== null && (
            currentValue === null || Math.abs(currentValue - standardValue) > 0.001
        );

        const inputId = `dimension-${field}-${member.id}`;

        return (
            <div>
                <div className="flex justify-between items-center mb-0.5 h-4">
                    <label htmlFor={inputId} className="text-xs text-gray-500">{label}</label>
                    {isDiff && standardValue !== null && !isDisabled && (
                        <button
                            onClick={() => applyStandard(field, standardValue)}
                            className="text-[10px] text-blue-400 hover:text-blue-300 hover:underline flex items-center gap-1"
                            title={`図面の読取値ではない参考値 (${standardValue}m) を適用。原図との照合が必要です`}
                        >
                            <span>参考: {standardValue}</span>
                            <span>↺</span>
                        </button>
                    )}
                </div>
                <CommitField
                    key={member.id}
                    id={inputId}
                    kind="number"
                    emptyAs="revert"
                    min={0}
                    label={label}
                    title={label}
                    placeholder="未入力"
                    value={currentValue}
                    readOnly={isDisabled}
                    disabled={isDisabled}
                    onCommit={(value) => updateMember(member.id, { [field]: value as number })}
                    className={`w-full bg-secondary border rounded px-2 py-1 text-sm transition-colors
                        ${isDisabled ? 'cursor-not-allowed opacity-50' : 'hover:border-primary focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary'}
                        ${isDiff ? 'border-blue-500/30 bg-blue-900/5' : 'border-border'}
                    `}
                />
            </div>
        );
    };

    return (
        <div className="p-4 border-b border-border">
            <h4 className="text-xs text-gray-400 mb-2">寸法 (m)</h4>
            <div className="grid grid-cols-2 gap-2">
                {renderInput('幅', 'width')}
                {renderInput('高さ', 'height')}
                {renderInput('奥行き', 'depth')}
            </div>
        </div>
    );
};
