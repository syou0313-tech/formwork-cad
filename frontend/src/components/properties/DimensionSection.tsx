'use client';

import React, { useState, useEffect } from 'react';
import { useProjectStore, Member } from '@/store/useProjectStore';
import { getMasterDimensions } from '@/constants/masterData';

interface DimensionSectionProps {
    member: Member;
    readOnly?: boolean;
}

export const DimensionSection: React.FC<DimensionSectionProps> = ({ member, readOnly = false }) => {
    const { updateMember } = useProjectStore();
    const isDisabled = readOnly || member.is_locked || member.is_deleted;

    // Local state for inputs to allow smooth typing
    const [localValues, setLocalValues] = useState<{ [key: string]: string | number | undefined }>({});

    // Sync local state when member changes
    useEffect(() => {
        setLocalValues({
            width: member.width,
            height: member.height,
            depth: member.depth
        });
    }, [member.id, member.width, member.height, member.depth]);

    const handleChange = (field: string, val: string) => {
        setLocalValues(prev => ({ ...prev, [field]: val }));
    };

    const handleBlur = (field: string, val: string) => {
        const numVal = parseFloat(val);
        if (isNaN(numVal)) return; // Or handle reset

        // Only update if changed
        const currentMemberValue = member[field as keyof Member];
        if (typeof currentMemberValue === 'number') {
            if (Math.abs(numVal - currentMemberValue) > 0.001) {
                updateMember(member.id, { [field]: numVal });
            }
        } else if (currentMemberValue === undefined || currentMemberValue === null) {
            updateMember(member.id, { [field]: numVal });
        }
    };

    const getStandard = (key: 'width' | 'height' | 'depth') => {
        const defaults = getMasterDimensions(member.name, member.type) as Record<string, number | null>;
        return defaults[key];
    };

    const applyStandard = (field: 'width' | 'height' | 'depth', val: number) => {
        updateMember(member.id, { [field]: val });
    };

    const renderInput = (label: string, field: 'width' | 'height' | 'depth') => {
        // Always render input even if value is undefined (allow creation/fixing)

        const currentValue = localValues[field] ?? '';
        const standardValue = getStandard(field);

        // Check difference against the COMMITTED member value, not local value (to show "unsaved" vs "non-standard")
        // But here we want to show if it differs from Standard
        const isDiff = standardValue !== undefined && standardValue !== null && (
            currentValue === '' || Math.abs(Number(currentValue) - standardValue) > 0.001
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
                            title={`クリックしてマスター値 (${standardValue}m) を適用`}
                        >
                            <span>Std: {standardValue}</span>
                            <span>↺</span>
                        </button>
                    )}
                </div>
                <input
                    id={inputId}
                    title={label}
                    placeholder={standardValue ? `Std: ${standardValue}` : label}
                    type="number"
                    step="0.01"
                    value={currentValue}
                    readOnly={isDisabled}
                    disabled={isDisabled}
                    onChange={(e) => handleChange(field, e.target.value)}
                    onBlur={(e) => handleBlur(field, e.target.value)}
                    onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                            e.currentTarget.blur();
                        }
                    }}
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
